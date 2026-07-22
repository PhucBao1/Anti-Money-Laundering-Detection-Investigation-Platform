import requests
import time
import uuid
import random
from datetime import datetime, timezone


# Giả sử đây là endpoint API FastAPI của bạn (thay đổi url/path cho đúng code của bạn nhé)
API_URL = "http://localhost:8000/api/v1/transactions" 

def trigger_fraud():
    print("🔥 Đang mô phỏng hacker spam thẻ...")
    account_id = "ACC_HACKER_999" # Cố định 1 tài khoản để thoả điều kiện Gom nhóm (group_by)
    timestamp = datetime.now(timezone.utc).isoformat()
    # Bắn liên tục 6 giao dịch trong vài giây (vượt mức >=5 của Flink)
    for i in range(1, 11):
        payload = {
            "transaction_id": str(uuid.uuid4()),
            "account_id": account_id,
            "customer_name": "Nguyen Van Lua Dao",
            "amount": round(random.uniform(10.0, 500.0), 2),
            #"device_type": "MOBILE"
            #"timestamp": datetime.now(timezone.utc).isoformat()
            "timestamp": timestamp
        }
        
        response = requests.post(API_URL, json=payload)
        print(f"Giao dịch {i} - Status: {response.status_code}")
        time.sleep(0.2) # Nghỉ 1 giây giữa mỗi lần quẹt

if __name__ == "__main__":
    trigger_fraud()