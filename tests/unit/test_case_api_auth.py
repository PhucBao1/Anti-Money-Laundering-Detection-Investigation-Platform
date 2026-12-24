"""Case API access control, with tokens signed by a real key."""
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient

from libs.schemas.pydantic_models.case import Case, CaseOutcome, CaseStatus
from services.case_manager.src import api, auth

ISSUER = "http://localhost:8180/realms/fincrime"
KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
OTHER_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)


def token(*roles, key=KEY, algorithm="RS256", **overrides):
    now = datetime.now(timezone.utc)
    claims = {"iss": ISSUER, "aud": "case-api", "sub": "user-1", "iat": now,
              "exp": now + timedelta(minutes=5), "preferred_username": "lan.investigator",
              "realm_access": {"roles": list(roles)}, **overrides}
    return jwt.encode({k: v for k, v in claims.items() if v is not None}, key, algorithm=algorithm)


def case(**overrides):
    return Case(**{"case_id": "case_1", "transaction_id": "t1", "sender_node": "1_A",
                   "receiver_node": "2_B", "decision": "BLOCK", "risk_score": 0.9,
                   "model_score": 0.1, "rule_score": 0.9,
                   "decided_at": datetime.now(timezone.utc), **overrides})


@pytest.fixture
def client(monkeypatch):
    keys = SimpleNamespace(
        get_signing_key_from_jwt=lambda _: SimpleNamespace(key=KEY.public_key()))
    api.app.dependency_overrides[auth.get_verifier] = lambda: auth.TokenVerifier(
        ISSUER, "case-api", keys)
    monkeypatch.setattr(api.store, "queue", lambda **_: [case()])
    monkeypatch.setattr(api.store, "get", lambda _: case())
    # No `with`: the lifespan would need a database.
    yield TestClient(api.app)
    api.app.dependency_overrides.clear()


def bearer(value):
    return {"Authorization": f"Bearer {value}"}


def test_every_route_under_the_api_prefix_needs_a_token(client):
    spec = client.get("/openapi.json").json()["paths"]
    routes = [(m, p) for p, ops in spec.items() if p.startswith("/api/") for m in ops]
    assert len(routes) >= 8
    for method, path in routes:
        assert client.request(method, path.replace("{", "").replace("}", "")).status_code == 401


@pytest.mark.parametrize("bad", [
    token("investigator", key=OTHER_KEY),
    token("investigator", exp=datetime.now(timezone.utc) - timedelta(minutes=5)),
    token("investigator", aud="another-api"),
    token("investigator", iss="http://localhost:8180/realms/other"),
    token("investigator", exp=None),
    token("investigator", key="a" * 32, algorithm="HS256"),
    token("investigator", key=None, algorithm="none"),
    "not-a-token",
], ids=["wrong key", "expired", "wrong audience", "wrong issuer", "never expires", "hs256",
        "unsigned", "garbage"])
def test_a_token_that_fails_any_check_is_rejected(client, bad):
    assert client.get("/api/v1/cases", headers=bearer(bad)).status_code == 401


@pytest.mark.parametrize("role,status", [
    ("investigator", 200), ("controller", 200), ("legal_representative", 200),
    ("detection_manager", 200), ("auditor", 200),
    ("fraud_analyst", 403), ("kyc_analyst", 403), ("offline_access", 403)])
def test_only_aml_roles_can_see_that_a_case_exists(client, role, status):
    assert client.get("/api/v1/cases", headers=bearer(token(role))).status_code == status


def test_the_verdict_is_recorded_under_the_name_in_the_token(client, monkeypatch):
    recorded = {}

    def close(case_id, outcome, analyst, notes):
        recorded["analyst"] = analyst
        return case(status=CaseStatus.CLOSED, outcome=outcome, assignee=analyst)

    monkeypatch.setattr(api.store, "close", close)
    url, headers = "/api/v1/cases/case_1/close", bearer(token("investigator"))
    verdict = {"outcome": CaseOutcome.FALSE_POSITIVE.value}

    assert client.post(url, json={**verdict, "analyst": "someone.else"},
                       headers=headers).status_code == 422
    assert client.post(url, json=verdict, headers=headers).status_code == 200
    assert recorded == {"analyst": "lan.investigator"}


@pytest.mark.parametrize("role", ["controller", "legal_representative", "detection_manager",
                                  "auditor"])
def test_only_an_investigator_closes_a_case(client, role):
    response = client.post("/api/v1/cases/case_1/close", json={"outcome": "false_positive"},
                           headers=bearer(token(role)))
    assert response.status_code == 403


def test_unreachable_signing_keys_are_not_reported_as_a_bad_token(client):
    def unreachable(_):
        raise jwt.PyJWKClientConnectionError("refused")

    api.app.dependency_overrides[auth.get_verifier] = lambda: auth.TokenVerifier(
        ISSUER, "case-api", SimpleNamespace(get_signing_key_from_jwt=unreachable))
    assert client.get("/api/v1/cases", headers=bearer(token("investigator"))).status_code == 503


def test_a_database_outage_asks_the_caller_to_retry(client, monkeypatch):
    def down(**_):
        raise api.psycopg2.OperationalError("connection refused at cases-db")

    monkeypatch.setattr(api.store, "queue", down)
    response = client.get("/api/v1/cases", headers=bearer(token("investigator")))
    assert response.status_code == 503 and "Retry-After" in response.headers
    assert "cases-db" not in response.text
