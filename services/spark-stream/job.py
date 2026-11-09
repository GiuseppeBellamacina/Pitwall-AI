"""Spark Structured Streaming job: telemetry 10 s windows (f1.telemetry.agg) and per-driver strategy (f1.insights, f1.events, f1.dlq).
On every `session_start` on f1.session the queries restart with a fresh checkpoint (loops replay dates backwards,
which an old watermark would drop as late data), then `processor_ready` is published for the replayer.
"""

import json
import os
import shutil
import time
from pathlib import Path

import pandas as pd
import pyspark
from confluent_kafka import OFFSET_BEGINNING, Consumer, KafkaError, Producer, TopicPartition
from pyspark.sql import SparkSession
from pyspark.sql import functions as F
from pyspark.sql.streaming.state import GroupStateTimeout
from strategy import step

KAFKA = os.getenv("KAFKA", "kafka:9092")
CHECKPOINTS = Path("/checkpoints")
HEARTBEAT = Path("/tmp/alive")  # touched by the control loop: the container healthcheck checks it is fresh
MAX_CRASHES = 5  # consecutive query crashes tolerated within one session


def spark_session():
    return (
        SparkSession.builder.appName("pitwall")
        .config("spark.jars.packages", f"org.apache.spark:spark-sql-kafka-0-10_2.13:{pyspark.__version__}")
        .config("spark.sql.shuffle.partitions", "4")
        .getOrCreate()
    )


def source(spark, topic, session: int, since_ms: int):
    """Streaming read of one session from the announcement timestamp, skipping earlier races' backlog."""
    return (
        spark.readStream.format("kafka")
        .option("kafka.bootstrap.servers", KAFKA)
        .option("subscribe", topic)
        .option("startingTimestamp", str(since_ms))
        .option("startingOffsetsByTimestampStrategy", "latest")
        .option("failOnDataLoss", "false")  # old segments are deleted by retention while looping
        .load()
        .select(F.col("value").cast("string").alias("value"))
        .where(F.get_json_object("value", "$.session_key") == str(session))
    )


def sink(df, ckpt: Path, name, topic=None, mode="append"):
    """Kafka sink with its own checkpoint and a 2 s trigger."""
    w = (
        df.writeStream.format("kafka")
        .outputMode(mode)
        .option("kafka.bootstrap.servers", KAFKA)
        .option("checkpointLocation", str(ckpt / name))
        .trigger(processingTime="2 seconds")
    )
    return (w.option("topic", topic) if topic else w).start()


def telemetry(spark, session: int, since_ms: int, ckpt: Path):
    schema = "date timestamp, driver_number int, speed int, throttle int, brake int, drs int"
    t = source(spark, "f1.telemetry", session, since_ms).select(F.from_json("value", schema).alias("t")).select("t.*")
    agg = (
        t.withWatermark("date", "5 seconds")
        .groupBy(F.window("date", "10 seconds"), "driver_number")
        .agg(
            F.round(F.avg("speed"), 1).alias("avg_speed"),
            F.max("speed").alias("max_speed"),
            F.round(F.avg("throttle"), 1).alias("avg_throttle"),
            F.round(F.avg((F.col("brake") > 0).cast("int")), 2).alias("brake_ratio"),
            F.round(F.avg((F.col("drs") >= 10).cast("int")), 2).alias("drs_ratio"),
        )
    )
    out = agg.select(
        F.col("driver_number").cast("string").alias("key"),
        F.to_json(
            F.struct(
                F.col("window.end").alias("date"),
                F.lit(session).alias("session_key"),
                "driver_number",
                "avg_speed",
                "max_speed",
                "avg_throttle",
                "brake_ratio",
                "drs_ratio",
            )
        ).alias("value"),
    )
    return sink(out, ckpt, "telemetry", "f1.telemetry.agg")


def update(key, pdfs, state):
    """Advance one driver's state (a JSON string); invalid rows go to the dead letter queue."""
    s = json.loads(state.get[0]) if state.exists else {}
    rows, bad = [], []
    for pdf in pdfs:
        for v in pdf["value"]:
            try:
                r = json.loads(v)
                if r["driver_number"] is None or not r["type"] or not r["date"]:
                    raise ValueError("missing required fields")
                rows.append(r)
            except Exception as e:
                bad.append(("f1.dlq", "", json.dumps({"source": "spark-stream", "error": repr(e), "value": v})))
    s, out = step(s, rows) if rows else (s, [])
    state.update((json.dumps(s),))
    yield pd.DataFrame(out + bad, columns=["topic", "key", "value"])


def strategy(spark, session: int, since_ms: int, ckpt: Path):
    t = source(spark, "f1.timing", session, since_ms).withColumn("driver_number", F.get_json_object("value", "$.driver_number"))
    out = t.groupBy("driver_number").applyInPandasWithState(
        update,
        outputStructType="topic string, key string, value string",
        stateStructType="state string",
        outputMode="update",
        timeoutConf=GroupStateTimeout.NoTimeout,
    )
    return sink(out, ckpt, "strategy", mode="update")


class Processor:
    """Owns the two streaming queries and restarts them whenever a new session is announced."""

    def __init__(self, spark):
        self.spark, self.queries, self.session = spark, [], None
        self.producer = Producer({"bootstrap.servers": KAFKA})
        self.control = Consumer(
            {"bootstrap.servers": KAFKA, "group.id": "spark-control", "enable.auto.commit": False, "enable.partition.eof": True}
        )
        self.control.assign([TopicPartition("f1.session", 0, OFFSET_BEGINNING)])

    def latest_start(self):
        """Last `session_start` on f1.session as (session_key, kafka timestamp ms), or None."""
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
        """Wait for the first rows: the Python workers' cold start (~25 s) would otherwise land after lights out."""
        q, deadline = self.queries[1], time.time() + timeout
        while time.time() < deadline and q.isActive and not any(p["numInputRows"] > 0 for p in q.recentProgress):
            HEARTBEAT.touch()
            time.sleep(0.5)

    def switch(self, session: int, since_ms: int, announce: bool = True):
        """Restart both queries on a fresh checkpoint; announce=False when only recovering a crashed query."""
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
        crashes = 0
        while True:
            HEARTBEAT.touch()
            m = self.control.poll(1.0)
            if m is not None and not m.error():
                v = json.loads(m.value())
                if v.get("type") == "session_start":
                    crashes = 0
                    self.switch(v["session_key"], m.timestamp()[1])
            if self.session and any(not q.isActive for q in self.queries):
                crashes += 1
                if crashes > MAX_CRASHES:  # permanent fault: let Docker restart the container
                    raise SystemExit("streaming queries keep stopping")
                print(f"a query stopped unexpectedly: restarting it ({crashes}/{MAX_CRASHES})", flush=True)
                for _ in range(5 * crashes):  # backoff, keeping the heartbeat alive
                    HEARTBEAT.touch()
                    time.sleep(1)
                self.switch(*self.session, announce=False)


if __name__ == "__main__":
    spark = spark_session()
    spark.sparkContext.setLogLevel("WARN")
    Processor(spark).run()
