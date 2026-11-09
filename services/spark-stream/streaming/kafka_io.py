"""Kafka source and sink shared by the streaming queries."""

from pathlib import Path

from pyspark.sql import functions as F

from streaming.config import KAFKA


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
