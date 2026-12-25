"""HTTP calls the end-to-end tests make against a running platform. Ports come from .env."""
from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

SCORING_URL = f"http://localhost:{os.getenv('SCORING_PORT', '8002')}"
CASES_URL = f"http://localhost:{os.getenv('CASES_PORT', '8003')}"
KEYCLOAK_URL = f"http://localhost:{os.getenv('KEYCLOAK_PORT', '8180')}"


def call(url: str, body: dict | None = None, headers: dict | None = None,
         timeout: float = 15, method: str | None = None) -> tuple[int, dict]:
    """Return (status, JSON body), for error statuses too."""
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(url, data=data, method=method, headers={
        "Content-Type": "application/json", **(headers or {})})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, json.loads(response.read())
    except urllib.error.HTTPError as error:
        return error.code, json.loads(error.read() or b"{}")


def is_ready(*base_urls: str) -> bool:
    try:
        return all(call(f"{url}/ready", timeout=3)[0] == 200 for url in base_urls)
    except (OSError, ValueError):
        return False


def sign_in(username: str) -> dict:
    """Return the Authorization header for a demo user."""
    form = urllib.parse.urlencode({
        "grant_type": "password", "client_id": "local-cli",
        "username": username, "password": os.environ["DEMO_USER_PASSWORD"]}).encode()
    url = f"{KEYCLOAK_URL}/realms/fincrime/protocol/openid-connect/token"
    with urllib.request.urlopen(urllib.request.Request(url, data=form), timeout=15) as response:
        return {"Authorization": f"Bearer {json.loads(response.read())['access_token']}"}


def transfer(sender: tuple[str, str], receiver: tuple[str, str], amount: float) -> dict:
    return {"event_time": datetime.now(timezone.utc).isoformat(),
            "from_bank": sender[0], "from_account": sender[1],
            "to_bank": receiver[0], "to_account": receiver[1],
            "amount_paid": amount, "pay_currency": "US Dollar",
            "amount_received": amount, "recv_currency": "US Dollar",
            "payment_format": "wire"}


def decide(payment: dict) -> dict:
    status, body = call(f"{SCORING_URL}/api/v1/decide", payment,
                        {"X-API-Key": os.environ["API_KEY"]})
    assert status == 200, body
    return body


def wait_for(check, timeout: float = 60, interval: float = 1):
    """Poll until `check` returns something truthy, and return it."""
    deadline = time.monotonic() + timeout
    while True:
        result = check()
        if result:
            return result
        assert time.monotonic() < deadline, f"nothing within {timeout:.0f}s"
        time.sleep(interval)


def case_for(transaction_id: str, headers: dict) -> str | None:
    """Return the id of the open case holding a transfer of the test's own accounts."""
    code, cases = call(f"{CASES_URL}/api/v1/queues/open/cases?limit=500", headers=headers)
    assert code not in (401, 403), f"the case API refused the caller: {code}"
    if code != 200:
        return None
    # Reading the evidence of every open case takes longer than the seeded features live.
    for case in cases:
        if not case["party_id"].endswith(("_MULE_OUT", "_MULE_IN")):
            continue
        _, alerts = call(f"{CASES_URL}/api/v1/cases/{case['case_id']}/evidence", headers=headers)
        if any(alert["transaction_id"] == transaction_id for alert in alerts):
            return case["case_id"]
    return None


def evidence(case_id: str, headers: dict) -> list[dict]:
    status, alerts = call(f"{CASES_URL}/api/v1/cases/{case_id}/evidence", headers=headers)
    assert status == 200, alerts
    return alerts
