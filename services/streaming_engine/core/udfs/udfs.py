import redis
from pyflink.table.udf import ScalarFunction, udf
from pyflink.table import DataTypes
import os
import logging

# ==========================================
# 1. KẾT NỐI REDIS (FEAST ONLINE STORE)
# ==========================================
# Lưu ý: Ở môi trường Production, bạn NÊN dùng Connection Pool 
# thay vì tạo connection mới liên tục.
class GetAvgSpend(ScalarFunction):
    def __init__(self):
        # Lúc khởi tạo ban đầu, chưa mở kết nối vội
        self.redis_client = None
    
    def open(self,function_context):
        # Lấy thông tin từ biến môi trường, không nên hardcode trong code
        redis_host = os.environ.get('REDIS_HOST', 'redis')
        redis_port = int(os.environ.get('REDIS_PORT', 6379))
        
        # Khởi tạo Connection Pool thay vì Single Connection
        pool = redis.ConnectionPool(
            host=redis_host, 
            port=redis_port, 
            db=0, 
            decode_responses=True,
            max_connections=100 # Giới hạn số connection trên mỗi TaskManager
        )
        # Ở đây chúng ta mới bắt đầu tạo kết nối Redis
        self.redis_client = redis.Redis(connection_pool=pool)
    def eval(self, account_id: str) -> float:
        try:
            val = self.redis_client.hget(
                f"feast_features:{account_id}",
                "avg_30d_spend"
            )
            return float(val) if val is not None else 0.0
        except Exception as e:
            logging.error(f"Lỗi đọc Redis cho {account_id}: {e}")
            return 0.0


# 4. Đăng ký Class thành UDF để dùng trong main.py
get_historical_avg_spend = udf(GetAvgSpend(), result_type=DataTypes.DOUBLE())