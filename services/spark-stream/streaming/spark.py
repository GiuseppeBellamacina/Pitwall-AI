"""The SparkSession of the job (the Kafka connector is fetched at image build time)."""

import pyspark
from pyspark.sql import SparkSession


def spark_session():
    return (
        SparkSession.builder.appName("pitwall")
        .config("spark.jars.packages", f"org.apache.spark:spark-sql-kafka-0-10_2.13:{pyspark.__version__}")
        .config("spark.sql.shuffle.partitions", "4")
        .config("spark.driver.memory", "1536m")  # the JVM default (1 GB) leaves the container limit half unused and the GC always busy
        .getOrCreate()
    )
