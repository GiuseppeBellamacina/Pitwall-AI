"""Spark Structured Streaming job: telemetry 10 s windows (f1.telemetry.agg) and per-driver strategy (f1.insights, f1.events, f1.dlq).
On every `session_start` on f1.session the queries restart with a fresh checkpoint (loops replay dates backwards,
which an old watermark would drop as late data), then `processor_ready` is published for the replayer.
"""

from streaming.processor import Processor
from streaming.spark import spark_session

if __name__ == "__main__":
    spark = spark_session()
    spark.sparkContext.setLogLevel("WARN")
    Processor(spark).run()
