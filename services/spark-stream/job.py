"""Spark Structured Streaming job: two streaming queries on the same Kafka cluster.

1. Telemetry: f1.telemetry -> 10 s tumbling windows per driver (event time + watermark)
   -> f1.telemetry.agg.
2. Strategy: f1.timing -> per-driver stateful processing (applyInPandasWithState running the
   pure `strategy.step`) -> f1.insights, f1.events, and f1.dlq for invalid rows (Dead Letter Queue).

Both queries read from the earliest offset and keep only the configured SESSION_KEY.
"""
import json, os

import pandas as pd
import pyspark
from pyspark.sql import SparkSession, functions as F
from pyspark.sql.streaming.state import GroupStateTimeout

from strategy import step

KAFKA = os.getenv("KAFKA", "kafka:9092")
SESSION = os.getenv("SESSION_KEY", "9590")
CKPT = f"/checkpoints/{SESSION}"  # one checkpoint per session: a new replay restarts event time


def spark_session():
    """Create the Spark session with the Kafka connector matching the installed PySpark.

    Returns:
        The SparkSession.
    """
    return (SparkSession.builder.appName("pitwall")
            .config("spark.jars.packages", f"org.apache.spark:spark-sql-kafka-0-10_2.13:{pyspark.__version__}")
            .config("spark.sql.shuffle.partitions", "4")
            .getOrCreate())


def source(spark, topic):
    """Open a streaming read of a Kafka topic, filtered on the current session.

    Args:
        spark: Active SparkSession.
        topic: Kafka topic to subscribe to.

    Returns:
        A streaming DataFrame with a single string column `value` (the JSON message).
    """
    return (spark.readStream.format("kafka").option("kafka.bootstrap.servers", KAFKA)
            .option("subscribe", topic).option("startingOffsets", "earliest").load()
            .select(F.col("value").cast("string").alias("value"))
            .where(F.get_json_object("value", "$.session_key") == SESSION))


def sink(df, name, topic=None, mode="append"):
    """Start a Kafka sink with its own checkpoint and a 2 s trigger.

    Args:
        df: Streaming DataFrame with `key`/`value` (and `topic` if `topic` is None).
        name: Query name, used for the checkpoint sub-directory.
        topic: Fixed destination topic; if None the `topic` column of each row is used.
        mode: Spark output mode.

    Returns:
        The running StreamingQuery.
    """
    w = (df.writeStream.format("kafka").outputMode(mode).option("kafka.bootstrap.servers", KAFKA)
         .option("checkpointLocation", f"{CKPT}/{name}").trigger(processingTime="2 seconds"))
    return (w.option("topic", topic) if topic else w).start()


def telemetry(spark):
    """Aggregate car telemetry into 10 s windows per driver.

    Computes average/max speed, average throttle, braking ratio and DRS-open ratio, with a
    5 s watermark on the event time.

    Args:
        spark: Active SparkSession.

    Returns:
        The running StreamingQuery writing to f1.telemetry.agg.
    """
    schema = "date timestamp, driver_number int, speed int, throttle int, brake int, drs int"
    t = source(spark, "f1.telemetry").select(F.from_json("value", schema).alias("t")).select("t.*")
    agg = (t.withWatermark("date", "5 seconds")
           .groupBy(F.window("date", "10 seconds"), "driver_number")
           .agg(F.round(F.avg("speed"), 1).alias("avg_speed"), F.max("speed").alias("max_speed"),
                F.round(F.avg("throttle"), 1).alias("avg_throttle"),
                F.round(F.avg((F.col("brake") > 0).cast("int")), 2).alias("brake_ratio"),
                F.round(F.avg((F.col("drs") >= 10).cast("int")), 2).alias("drs_ratio")))
    out = agg.select(F.col("driver_number").cast("string").alias("key"), F.to_json(F.struct(
        F.col("window.end").alias("date"), F.lit(int(SESSION)).alias("session_key"), "driver_number",
        "avg_speed", "max_speed", "avg_throttle", "brake_ratio", "drs_ratio")).alias("value"))
    return sink(out, "telemetry", "f1.telemetry.agg")


def update(key, pdfs, state):
    """applyInPandasWithState callback: advance one driver's strategy state.

    The state is stored as a single JSON string. Rows that fail to parse or lack the
    required fields are routed to the Dead Letter Queue instead of failing the query.

    Args:
        key: Grouping key (driver_number), unused.
        pdfs: Iterator of pandas DataFrames with a `value` column of JSON strings.
        state: Spark GroupState holding the serialized driver state.

    Yields:
        A pandas DataFrame with columns topic, key, value (insights, events and DLQ rows).
    """
    s = json.loads(state.get[0]) if state.exists else {}
    rows, bad = [], []
    for pdf in pdfs:
        for v in pdf["value"]:
            try:
                r = json.loads(v)
                assert r["driver_number"] is not None and r["type"] and r["date"], "missing required fields"
                rows.append(r)
            except Exception as e:
                bad.append(("f1.dlq", "", json.dumps({"source": "spark-stream", "error": repr(e), "value": v})))
    s, out = step(s, rows) if rows else (s, [])
    state.update((json.dumps(s),))
    yield pd.DataFrame(out + bad, columns=["topic", "key", "value"])


def strategy(spark):
    """Run the per-driver stateful strategy query on f1.timing.

    Args:
        spark: Active SparkSession.

    Returns:
        The running StreamingQuery. The destination topic is a column of each row
        (f1.insights, f1.events or f1.dlq).
    """
    t = source(spark, "f1.timing").withColumn("driver_number", F.get_json_object("value", "$.driver_number"))
    out = t.groupBy("driver_number").applyInPandasWithState(
        update, outputStructType="topic string, key string, value string", stateStructType="state string",
        outputMode="update", timeoutConf=GroupStateTimeout.NoTimeout)
    return sink(out, "strategy", mode="update")


if __name__ == "__main__":
    spark = spark_session()
    spark.sparkContext.setLogLevel("WARN")
    telemetry(spark)
    strategy(spark)
    spark.streams.awaitAnyTermination()
