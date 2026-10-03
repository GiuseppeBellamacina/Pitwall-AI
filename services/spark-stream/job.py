"""Spark Structured Streaming job: two streaming queries on the same Kafka cluster.

1. Telemetry: f1.telemetry -> 10 s tumbling windows per driver (event time + watermark)
   -> f1.telemetry.agg.
2. Strategy: f1.timing -> per-driver stateful processing (applyInPandasWithState running the
   pure `strategy.step`) -> f1.insights, f1.events, and f1.dlq for invalid rows (Dead Letter Queue).

The session is dynamic: the driver follows the control topic f1.session. On every
`session_start` it stops the queries and restarts them with a fresh checkpoint, reading only
from the instant the session was announced (Kafka `startingTimestamp`) and only that session's
rows, then replies `processor_ready` so the replayer starts the race (handshake). A fresh
checkpoint per session matters: races are replayed in a loop and their dates go backwards,
which an old watermark would treat as late data.
"""
import json, os, shutil, time
from pathlib import Path

from confluent_kafka import OFFSET_BEGINNING, Consumer, KafkaError, Producer, TopicPartition

import pandas as pd
import pyspark
from pyspark.sql import SparkSession, functions as F
from pyspark.sql.streaming.state import GroupStateTimeout

from strategy import step

KAFKA = os.getenv("KAFKA", "kafka:9092")
CHECKPOINTS = Path("/checkpoints")


def spark_session():
    """Create the Spark session with the Kafka connector matching the installed PySpark.

    Returns:
        The SparkSession.
    """
    return (SparkSession.builder.appName("pitwall")
            .config("spark.jars.packages", f"org.apache.spark:spark-sql-kafka-0-10_2.13:{pyspark.__version__}")
            .config("spark.sql.shuffle.partitions", "4")
            .getOrCreate())


def source(spark, topic, session: int, since_ms: int):
    """Open a streaming read of a Kafka topic for one session.

    Args:
        spark: Active SparkSession.
        topic: Kafka topic to subscribe to.
        session: Session key to keep.
        since_ms: Start reading at this Kafka timestamp (the session announcement), so a new
            session never reprocesses the backlog of earlier races.

    Returns:
        A streaming DataFrame with a single string column `value` (the JSON message).
    """
    return (spark.readStream.format("kafka").option("kafka.bootstrap.servers", KAFKA).option("subscribe", topic)
            .option("startingTimestamp", str(since_ms)).option("startingOffsetsByTimestampStrategy", "latest")
            .option("failOnDataLoss", "false")  # old segments are deleted by retention while looping
            .load()
            .select(F.col("value").cast("string").alias("value"))
            .where(F.get_json_object("value", "$.session_key") == str(session)))


def sink(df, ckpt: Path, name, topic=None, mode="append"):
    """Start a Kafka sink with its own checkpoint and a 2 s trigger.

    Args:
        df: Streaming DataFrame with `key`/`value` (and `topic` if `topic` is None).
        ckpt: Checkpoint directory of the current session.
        name: Query name, used for the checkpoint sub-directory.
        topic: Fixed destination topic; if None the `topic` column of each row is used.
        mode: Spark output mode.

    Returns:
        The running StreamingQuery.
    """
    w = (df.writeStream.format("kafka").outputMode(mode).option("kafka.bootstrap.servers", KAFKA)
         .option("checkpointLocation", str(ckpt / name)).trigger(processingTime="2 seconds"))
    return (w.option("topic", topic) if topic else w).start()


def telemetry(spark, session: int, since_ms: int, ckpt: Path):
    """Aggregate car telemetry into 10 s windows per driver.

    Computes average/max speed, average throttle, braking ratio and DRS-open ratio, with a
    5 s watermark on the event time.

    Args:
        spark: Active SparkSession.
        session: Session key.
        since_ms: Kafka timestamp to start from.
        ckpt: Checkpoint directory of the session.

    Returns:
        The running StreamingQuery writing to f1.telemetry.agg.
    """
    schema = "date timestamp, driver_number int, speed int, throttle int, brake int, drs int"
    t = source(spark, "f1.telemetry", session, since_ms).select(F.from_json("value", schema).alias("t")).select("t.*")
    agg = (t.withWatermark("date", "5 seconds")
           .groupBy(F.window("date", "10 seconds"), "driver_number")
           .agg(F.round(F.avg("speed"), 1).alias("avg_speed"), F.max("speed").alias("max_speed"),
                F.round(F.avg("throttle"), 1).alias("avg_throttle"),
                F.round(F.avg((F.col("brake") > 0).cast("int")), 2).alias("brake_ratio"),
                F.round(F.avg((F.col("drs") >= 10).cast("int")), 2).alias("drs_ratio")))
    out = agg.select(F.col("driver_number").cast("string").alias("key"), F.to_json(F.struct(
        F.col("window.end").alias("date"), F.lit(session).alias("session_key"), "driver_number",
        "avg_speed", "max_speed", "avg_throttle", "brake_ratio", "drs_ratio")).alias("value"))
    return sink(out, ckpt, "telemetry", "f1.telemetry.agg")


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


def strategy(spark, session: int, since_ms: int, ckpt: Path):
    """Run the per-driver stateful strategy query on f1.timing.

    Args:
        spark: Active SparkSession.
        session: Session key.
        since_ms: Kafka timestamp to start from.
        ckpt: Checkpoint directory of the session.

    Returns:
        The running StreamingQuery. The destination topic is a column of each row
        (f1.insights, f1.events or f1.dlq).
    """
    t = source(spark, "f1.timing", session, since_ms).withColumn("driver_number", F.get_json_object("value", "$.driver_number"))
    out = t.groupBy("driver_number").applyInPandasWithState(
        update, outputStructType="topic string, key string, value string", stateStructType="state string",
        outputMode="update", timeoutConf=GroupStateTimeout.NoTimeout)
    return sink(out, ckpt, "strategy", mode="update")


class Processor:
    """Owns the two streaming queries and restarts them whenever a new session is announced."""

    def __init__(self, spark):
        """Prepare the Kafka control consumer (whole f1.session) and the reply producer.

        Args:
            spark: Active SparkSession.
        """
        self.spark, self.queries, self.session = spark, [], None
        self.producer = Producer({"bootstrap.servers": KAFKA})
        self.control = Consumer({"bootstrap.servers": KAFKA, "group.id": "spark-control", "enable.auto.commit": False,
                                 "enable.partition.eof": True})
        self.control.assign([TopicPartition("f1.session", 0, OFFSET_BEGINNING)])

    def latest_start(self):
        """Read f1.session to its end and return the last `session_start` (or None).

        Returns:
            (session_key, kafka_timestamp_ms) of the latest announced session, or None.
        """
        last = None
        while True:
            m = self.control.poll(2.0)
            if m is None or (m.error() and m.error().code() == KafkaError._PARTITION_EOF):
                return last
            if not m.error():
                v = json.loads(m.value())
                if v.get("type") == "session_start":
                    last = (v["session_key"], m.timestamp()[1])

    def wait_warm(self, timeout: float = 60.0):
        """Block until the strategy query has processed its first rows (or `timeout` expires).

        The replayer sends the pre-start state before waiting for the handshake, so "ready" means the
        starting grid is already computed. Without this the first batch (Python workers cold start,
        about 25 s) would land after lights out and the standings would stay empty for the first laps.

        Args:
            timeout: Maximum seconds to wait.
        """
        q, deadline = self.queries[1], time.time() + timeout
        while time.time() < deadline and q.isActive and not any(p["numInputRows"] > 0 for p in q.recentProgress):
            time.sleep(0.5)

    def switch(self, session: int, since_ms: int, announce: bool = True):
        """Restart both queries for `session` with a fresh checkpoint, then confirm readiness.

        Args:
            session: Session key announced by the replayer.
            since_ms: Kafka timestamp of the announcement.
            announce: Publish processor_ready (False when only restarting a crashed query).
        """
        for q in self.queries:
            q.stop()
        for old in CHECKPOINTS.glob("*"):  # previous sessions' state is no longer needed
            shutil.rmtree(old, ignore_errors=True)
        ckpt = CHECKPOINTS / f"{session}-{int(time.time())}"
        self.queries = [telemetry(self.spark, session, since_ms, ckpt), strategy(self.spark, session, since_ms, ckpt)]
        self.session = (session, since_ms)
        if announce:
            self.wait_warm()
            self.producer.produce("f1.session", key="race", value=json.dumps({"type": "processor_ready", "session_key": session}))
            self.producer.flush()
        print(f"queries running for session {session}", flush=True)

    def run(self):
        """Follow f1.session forever: switch on every new session, restart crashed queries."""
        current = self.latest_start()
        if current:
            self.switch(*current)
        while True:
            m = self.control.poll(1.0)
            if m is not None and not m.error():
                v = json.loads(m.value())
                if v.get("type") == "session_start":
                    self.switch(v["session_key"], m.timestamp()[1])
            if self.session and any(not q.isActive for q in self.queries):
                print("a query stopped unexpectedly: restarting it", flush=True)
                self.switch(*self.session, announce=False)


if __name__ == "__main__":
    spark = spark_session()
    spark.sparkContext.setLogLevel("WARN")
    Processor(spark).run()
