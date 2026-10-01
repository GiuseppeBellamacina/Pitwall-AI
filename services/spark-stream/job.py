"""Spark Structured Streaming: due query sullo stesso Kafka.

1. telemetria -> finestre di 10s per pilota (event time + watermark) -> f1.telemetry.agg
2. timing    -> stato per pilota (applyInPandasWithState + strategy.step) -> f1.insights / f1.events / f1.dlq
"""
import json, os

import pandas as pd
import pyspark
from pyspark.sql import SparkSession, functions as F
from pyspark.sql.streaming.state import GroupStateTimeout

from strategy import step

KAFKA = os.getenv("KAFKA", "kafka:9092")
SESSION = os.getenv("SESSION_KEY", "9590")
CKPT = f"/checkpoints/{SESSION}"  # nuova sessione / nuovo replay => nuovo checkpoint (il tempo non torna indietro)


def spark_session():
    return (SparkSession.builder.appName("pitwall")
            .config("spark.jars.packages", f"org.apache.spark:spark-sql-kafka-0-10_2.13:{pyspark.__version__}")
            .config("spark.sql.shuffle.partitions", "4")
            .getOrCreate())


def source(spark, topic):
    return (spark.readStream.format("kafka").option("kafka.bootstrap.servers", KAFKA)
            .option("subscribe", topic).option("startingOffsets", "earliest").load()
            .select(F.col("value").cast("string").alias("value"))
            .where(F.get_json_object("value", "$.session_key") == SESSION))


def sink(df, name, topic=None, mode="append"):
    w = (df.writeStream.format("kafka").outputMode(mode).option("kafka.bootstrap.servers", KAFKA)
         .option("checkpointLocation", f"{CKPT}/{name}").trigger(processingTime="2 seconds"))
    return (w.option("topic", topic) if topic else w).start()


def telemetry(spark):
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
    """Stato per pilota serializzato come JSON. Righe non valide -> Dead Letter Queue."""
    s = json.loads(state.get[0]) if state.exists else {}
    rows, bad = [], []
    for pdf in pdfs:
        for v in pdf["value"]:
            try:
                r = json.loads(v)
                assert r["driver_number"] is not None and r["type"] and r["date"], "campi obbligatori"
                rows.append(r)
            except Exception as e:
                bad.append(("f1.dlq", "", json.dumps({"source": "spark-stream", "error": repr(e), "value": v})))
    s, out = step(s, rows) if rows else (s, [])
    state.update((json.dumps(s),))
    yield pd.DataFrame(out + bad, columns=["topic", "key", "value"])


def strategy(spark):
    t = source(spark, "f1.timing").withColumn("driver_number", F.get_json_object("value", "$.driver_number"))
    out = t.groupBy("driver_number").applyInPandasWithState(
        update, outputStructType="topic string, key string, value string", stateStructType="state string",
        outputMode="update", timeoutConf=GroupStateTimeout.NoTimeout)
    return sink(out, "strategy", mode="update")  # il topic di destinazione è una colonna: insights, events o dlq


if __name__ == "__main__":
    spark = spark_session()
    spark.sparkContext.setLogLevel("WARN")
    telemetry(spark)
    strategy(spark)
    spark.streams.awaitAnyTermination()
