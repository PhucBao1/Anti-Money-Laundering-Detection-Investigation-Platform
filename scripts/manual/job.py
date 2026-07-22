# job.py
from pyspark.sql import SparkSession
from pyspark.sql.functions import col

spark = SparkSession.builder \
    .appName("KafkaStream") \
    .getOrCreate()

df = spark.readStream \
    .format("kafka") \
    .option("kafka.bootstrap.servers", "broker:29092") \
    .option("subscribe", "transactions.raw") \
    .load()

df = df.selectExpr("CAST(value AS STRING)")

query = df.writeStream \
    .format("console") \
    .outputMode("append") \
    .start()

query.awaitTermination()