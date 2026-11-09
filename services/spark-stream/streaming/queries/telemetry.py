"""Query 1: telemetry aggregated in 10 s windows per driver -> f1.telemetry.agg."""

from pathlib import Path

from pyspark.sql import functions as F

from streaming.kafka_io import sink, source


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
