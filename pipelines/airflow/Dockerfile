# Kế thừa image gốc từ dòng image trong file docker-compose của bạn
FROM apache/airflow:3.0.2

# Chuyển sang quyền root để cài đặt các thư viện cấp hệ thống
USER root

# Cài đặt OpenJDK (Java) - Bắt buộc để Spark có thể chạy được
RUN apt-get update \
  && apt-get install -y --no-install-recommends \
         openjdk-17-jre-headless \
  && apt-get autoremove -yqq --purge \
  && apt-get clean \
  && rm -rf /var/lib/apt/lists/*

# Thiết lập biến môi trường JAVA_HOME
ENV JAVA_HOME=/usr/lib/jvm/java-17-openjdk-amd64

# Trả lại quyền cho user airflow để cài đặt các gói Python an toàn
USER airflow

# Cài đặt Provider của Spark cho Airflow
RUN pip install --no-cache-dir apache-airflow-providers-apache-spark

RUN pip install --no-cache-dir "confluent-kafka[schema-registry]>=2.3.0" "fastavro>=1.6.0"