#!/bin/bash
set -e

echo "🚀 Stopping all Airflow containers..."
#docker-compose down

echo "🧹 Cleaning Airflow logs and temporary files..."
# Đổi quyền ownership về user hiện tại và xóa logs
sudo chown -R $USER:$USER ./airflow/logs || true
sudo rm -rf ./airflow/logs/*

sudo chown -R $USER:$USER ./airflow/tmp || true
sudo rm -rf ./airflow/tmp/*

echo "🗑 Resetting Airflow metadata DB..."
docker-compose run --rm airflow-init airflow db reset -y

echo "✅ Removing example DAGs and unnecessary files..."
rm -f ./airflow/dags/example_*.py || true
rm -f ./airflow/dags/tutorial_*.py || true
rm -f ./airflow/dags/dag*demo*.py || true

echo "⚡ Starting Airflow fresh..."

echo "🎉 Airflow UI is now clean! Only your real DAGs and assets remain."