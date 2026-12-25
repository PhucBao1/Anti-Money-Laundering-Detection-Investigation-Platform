"""
Golden Path demo: drive one transaction through the live scoring service and show the
decision, the risk score, and the features that drove it.

To show a genuine BLOCK rather than a staged one, this first writes a money-mule's
state into Redis THE SAME WAY the batch and streaming paths do — via the feature
materializer's sink, so the keys and fields are real, not hand-rolled. The scoring
service then reads that state on its own and reaches its own conclusion. Nothing about
the decision is faked; we only arrange the account history that a mule would have.

Contrast is the point: the same endpoint scores a cold, ordinary transfer as ALLOW and
the mule-shaped one as BLOCK/REVIEW, from the state each account carries.

    python scripts/demo/inject_fraud.py
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))

from services.feature_materializer.src.redis_sink import RedisFeatureSink  # noqa: E402

# A mule mid gather-scatter: fills up from many senders, sprays out to many receivers,
# crossing banks every time, in the last hour. These are the shapes the model was
# trained to catch, expressed as the state the online store would hold.
MULE_SENDER = ("66", "MULE_OUT")
MULE_RECEIVER = ("77", "MULE_IN")

SENDER_STATE = {"out_degree": 1400, "out_amount": 9_200_000.0, "in_degree": 1350, "in_amount": 9_000_000.0}
SENDER_VELOCITY = {
    "tx_count_1h": 90, "total_amount_1h": 8_000_000.0, "avg_amount_1h": 88_888.0,
    "max_amount_1h": 300_000.0, "distinct_receivers_1h": 47, "distinct_banks_1h": 30,
    "cross_bank_ratio_1h": 1.0,
}
RECEIVER_FANIN = {
    "tx_count_in_1h": 61, "total_amount_in_1h": 7_500_000.0, "avg_amount_in_1h": 122_950.0,
    "distinct_senders_1h": 52, "distinct_sender_banks_1h": 33,
}


def node(bank_account: tuple[str, str]) -> str:
    return f"{bank_account[0]}_{bank_account[1]}"


def seed_mule() -> None:
    """Write the mule's account state and velocity into Redis, as the pipeline would."""
    sink = RedisFeatureSink(host=os.getenv("REDIS_HOST", "localhost"))
    sink.write_account_state(node(MULE_SENDER), SENDER_STATE)
    sink.write_account_state(node(MULE_RECEIVER), {"out_degree": 0, "out_amount": 0.0,
                                                   "in_degree": 1350, "in_amount": 9_000_000.0})
    sink.write_features(node(MULE_SENDER), SENDER_VELOCITY)
    sink.write_features(node(MULE_RECEIVER), RECEIVER_FANIN)


def transaction(from_bank, from_account, to_bank, to_account, amount) -> dict:
    return {
        "event_time": datetime.now(timezone.utc).isoformat(),
        "from_bank": from_bank, "from_account": from_account,
        "to_bank": to_bank, "to_account": to_account,
        "amount_paid": amount, "pay_currency": "US Dollar",
        "amount_received": amount, "recv_currency": "US Dollar",
        "payment_format": "wire",
    }


def decide(url: str, api_key: str, tx: dict) -> dict:
    request = urllib.request.Request(
        f"{url}/api/v1/decide", data=json.dumps(tx).encode(),
        headers={"Content-Type": "application/json", "X-API-Key": api_key}, method="POST")
    with urllib.request.urlopen(request, timeout=10) as response:
        return json.loads(response.read())


def show(label: str, tx: dict, result: dict) -> None:
    scores = result["scores"]
    print(f"\n  {label}")
    print(f"    {tx['from_bank']}_{tx['from_account']} -> {tx['to_bank']}_{tx['to_account']}"
          f"  ${tx['amount_paid']:,.0f} {tx['payment_format']}")
    print(f"    decision  : {result['decision']}")
    print(f"    model {scores['model_score']:.4f}   rules {scores['rule_score']:.2f}"
          f"   risk {result['risk_score']:.4f}   ({result['latency_ms']} ms)")
    # SHAP contributions, signed: which features pushed this decision, and which way.
    top = ", ".join(f"{f['feature']}{f['contribution']:+.2f}"
                    for f in result.get("top_features", [])[:4])
    print(f"    why       : {top}")


def main() -> None:
    p = argparse.ArgumentParser(description="Golden Path fraud demo")
    p.add_argument("--url", default=f"http://localhost:{os.getenv('SCORING_PORT', '8002')}")
    p.add_argument("--api-key", default=os.getenv("API_KEY"))
    args = p.parse_args()

    print("seeding a money-mule's state into Redis (via the real materializer sink)...")
    seed_mule()

    quiet = transaction("10", "RETAIL_01", "20", "SHOP_42", 240.0)
    mule = transaction(*MULE_SENDER, *MULE_RECEIVER, 175_000.0)

    try:
        show("ordinary transfer (cold account)", quiet, decide(args.url, args.api_key, quiet))
        show("money-mule transfer (gather-scatter state)", mule, decide(args.url, args.api_key, mule))
    except urllib.error.URLError as exc:
        sys.exit(f"\nscoring service unreachable at {args.url} — is `make up` done? ({exc})")

    print("\nsame endpoint, same model — the decision follows the state each account carries.\n")


if __name__ == "__main__":
    main()
