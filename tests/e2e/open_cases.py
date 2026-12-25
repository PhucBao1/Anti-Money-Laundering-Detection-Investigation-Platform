"""Open cases for the browser tests: `python -m tests.e2e.open_cases 5`."""
import os
import sys
import time

from feature_materializer.redis_sink import RedisFeatureSink
from tests.e2e.platform_client import decide, transfer


def open_case(name: str) -> None:
    """Send a transfer from an account that has just paid dozens of others."""
    sender = ("66", name)
    node = "_".join(sender)
    sink = RedisFeatureSink(host=os.getenv("REDIS_HOST", "localhost"))
    sink.write_account_state(node, {"out_degree": 1400, "out_amount": 9_200_000.0,
                                    "in_degree": 1350, "in_amount": 9_000_000.0})
    sink.write_features(node, {"tx_count_1h": 90, "total_amount_1h": 8_000_000.0,
                               "avg_amount_1h": 88_888.0, "max_amount_1h": 300_000.0,
                               "distinct_receivers_1h": 47, "distinct_banks_1h": 30,
                               "cross_bank_ratio_1h": 1.0})
    decision = decide(transfer(sender, ("77", "SHOP"), 175_000.0))
    sink.delete_account_state(node)
    assert decision["decision"] != "APPROVE", decision


if __name__ == "__main__":
    for n in range(int(sys.argv[1])):
        open_case(f"E2E{int(time.time())}{n}")
