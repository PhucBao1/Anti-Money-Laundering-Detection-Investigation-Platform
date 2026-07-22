import argparse
from datetime import datetime
from pyspark.sql import SparkSession
from pyspark.sql import functions as F
from pyspark.sql.types import StructType, StructField, StringType, DoubleType, BooleanType, LongType

def create_spark_session() -> SparkSession:
    
    packages = [
    "org.apache.spark:spark-avro_2.12:3.5.5", 
    "org.apache.hadoop:hadoop-aws:3.3.4"     ,
    "com.amazonaws:aws-java-sdk-bundle:1.12.262" ,
    "org.apache.iceberg:iceberg-spark-runtime-3.5_2.12:1.5.0"
    ]
    
    """Khởi tạo Spark Session giao tiếp với MinIO (Data Lake)"""
    return SparkSession.builder \
        .appName("Fraud_Bronze_to_Silver_ETL") \
        .config("spark.hadoop.fs.s3a.endpoint", "http://minio:9000") \
        .config("spark.hadoop.fs.s3a.access.key", "admin") \
        .config("spark.hadoop.fs.s3a.secret.key", "password") \
        .config("spark.hadoop.fs.s3a.path.style.access", "true") \
        .config("spark.hadoop.fs.s3a.impl", "org.apache.hadoop.fs.s3a.S3AFileSystem") \
        .config("spark.jars.packages", ",".join(packages)) \
        .config("spark.sql.extensions", "org.apache.iceberg.spark.extensions.IcebergSparkSessionExtensions") \
        .config("spark.sql.catalog.my_catalog", "org.apache.iceberg.spark.SparkCatalog") \
        .config("spark.sql.catalog.my_catalog.type", "rest") \
        .config("spark.sql.catalog.my_catalog.uri", "http://rest:8181") \
        .config("spark.sql.catalog.my_catalog.io-impl", "org.apache.iceberg.aws.s3.S3FileIO") \
        .config("spark.sql.catalog.my_catalog.s3.endpoint", "http://minio:9000") \
        .config("spark.sql.defaultCatalog", "my_catalog") \
        .getOrCreate()
        

def run_bronze_to_silver(spark: SparkSession, run_date: str, bronze_path: str, silver_path: str):
    """
    Pipeline dọn dẹp dữ liệu: Bronze (JSON thô) -> Silver (Parquet sạch sẽ)
    """
    print(f"[{datetime.now()}] Bắt đầu dọn dẹp dữ liệu cho ngày: {run_date}")
    
    # 1. Định nghĩa Data Contract (Schema) cứng cho dữ liệu đến
    # Không để Spark tự đoán (inferSchema) vì sẽ rất chậm và dễ sai lệch

    # 2. Đọc dữ liệu Bronze (Giả sử Kafka dump ra dạng JSON)
    # Lấy đúng thư mục của ngày đang chạy để không quét toàn bộ Data Lake
    daily_bronze_path = f"{bronze_path}/partition=*/"
    print(f"Đang đọc dữ liệu thô từ: {daily_bronze_path}")
    
    try:
        df_raw = spark.read.format("avro").load(daily_bronze_path)
    except Exception as e:
        print(f"Lỗi hoặc không có dữ liệu để đọc: {e}")
        return

    # 3. QUÁ TRÌNH LÀM SẠCH (The Cleaning Process)
    df_clean = (
        df_raw
        # A. Loại bỏ dữ liệu trùng lặp (Deduplication) - Lỗi cực kỳ phổ biến của Kafka (At-least-once)
        .dropDuplicates(["transaction_id"])
        
        # B. Lọc bỏ các bản ghi bị rác/hỏng (ví dụ: mất ID)
        .filter(F.col("transaction_id").isNotNull() & F.col("account_id").isNotNull())
        
        # C. Chuẩn hóa thời gian từ Unix Epoch (Long) sang Timestamp chuẩn
        #.withColumn("tx_timestamp", F.to_timestamp("timestamp", "yyyy-MM-dd'T'HH:mm:ss.SSSSSS+00:00"))
        .withColumn("tx_timestamp", F.from_unixtime(F.col("timestamp") / 1000).cast("timestamp"))
        
        # D. Ép kiểu và xử lý dữ liệu âm vô lý
        .withColumn("amount", F.when(F.col("amount") < 0, 0.0).otherwise(F.col("amount")))
        
        # E. Bổ sung cột Metadata để tracking (Data Lineage)
        .withColumn("processed_at", F.current_timestamp())        
    )

    # 4. Ghi xuống tầng Silver (Lưu dạng Parquet, partition theo ngày)
    print(f"[{datetime.now()}] Ghi dữ liệu sạch xuống tầng Silver: {silver_path}")
    df_clean.write \
        .mode("overwrite") \
        .partitionBy("tx_timestamp") \
        .parquet(silver_path)

    print(f"[{datetime.now()}] Pipeline hoàn tất xuất sắc!")

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--run_date", type=str, required=True, help="Ngày chạy job (YYYY-MM-DD)")
    parser.add_argument("--bronze_path", type=str, default="s3a://warehouse/topics/transactions.raw")
    parser.add_argument("--silver_path", type=str, default="s3a://warehouse/silver/cleaned_transaction")
    
    args = parser.parse_args()
    
    spark = create_spark_session()
    run_bronze_to_silver(spark, args.run_date, args.bronze_path, args.silver_path)
    spark.stop()