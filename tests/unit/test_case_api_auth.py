"""Case API access control, with tokens signed by a real key."""
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient

from fincrime_core.contracts.case import Case
from case_manager import api, auth

ISSUER = "http://localhost:8180/realms/fincrime"
KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
OTHER_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)


def token(*roles, key=KEY, algorithm="RS256", **overrides):
    now = datetime.now(timezone.utc)
    claims = {"iss": ISSUER, "aud": "case-api", "sub": "user-1", "iat": now,
              "exp": now + timedelta(minutes=5), "preferred_username": "lan.investigator",
              "realm_access": {"roles": list(roles)}, **overrides}
    return jwt.encode({k: v for k, v in claims.items() if v is not None}, key, algorithm=algorithm)


def row(**overrides):
    now = datetime.now(timezone.utc)
    return {"case_id": "case_1", "party_id": "P1", "status": "in_review", "version": 1,
            "origin": "alert", "score_display": "after_assessment", "risk_score": 0.9,
            "opened_at": now, "due_at": now, "due_reason": "transfer", "updated_at": now,
            "assignee_id": "someone-else", **overrides}


@pytest.fixture
def client(monkeypatch):
    keys = SimpleNamespace(
        get_signing_key_from_jwt=lambda _: SimpleNamespace(key=KEY.public_key()))
    api.app.dependency_overrides[auth.get_verifier] = lambda: auth.TokenVerifier(
        ISSUER, "case-api", keys)
    monkeypatch.setattr(api.store, "get_row", lambda _: row())
    monkeypatch.setattr(api.views, "queue", lambda *_: [])
    monkeypatch.setattr(api.staff, "remember", lambda _: None)
    recorded = []
    monkeypatch.setattr(api.audit, "record_now",
                        lambda user, action, **fields: recorded.append((user.username, action, fields)))
    api.app.state.recorded = recorded
    # No `with`: the lifespan would need a database.
    yield TestClient(api.app)
    api.app.dependency_overrides.clear()


QUEUE = "/api/v1/queues/open/cases"


def bearer(value):
    return {"Authorization": f"Bearer {value}"}


def test_every_route_under_the_api_prefix_needs_a_token(client):
    spec = client.get("/openapi.json").json()["paths"]
    routes = [(m, p) for p, ops in spec.items() if p.startswith("/api/") for m in ops]
    assert len(routes) >= 20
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
    assert client.get(QUEUE, headers=bearer(bad)).status_code == 401


@pytest.mark.parametrize("role,status", [
    ("investigator", 200), ("controller", 200), ("legal_representative", 200),
    ("detection_manager", 200), ("auditor", 200),
    ("fraud_analyst", 403), ("kyc_analyst", 403), ("offline_access", 403)])
def test_only_aml_roles_can_see_that_a_case_exists(client, role, status):
    assert client.get(QUEUE, headers=bearer(token(role))).status_code == status


def test_the_actor_comes_from_the_token_and_never_from_the_body(client, monkeypatch):
    actors = []

    def conclude(case_id, version, conclusion, reason, crime_signs, user):
        actors.append((user.id, user.username))
        return Case(**row(status="closed"))

    monkeypatch.setattr(api.workflow, "conclude", conclude)
    url, headers = "/api/v1/cases/case_1:conclude", bearer(token("investigator"))
    body = {"version": 1, "conclusion": "not_suspicious", "reason": "payroll"}

    assert client.post(url, json={**body, "analyst": "someone.else"},
                       headers=headers).status_code == 422
    assert client.post(url, json=body, headers=headers).status_code == 200
    assert actors == [("user-1", "lan.investigator")]


INVESTIGATOR_ACTIONS = {
    ":assess": {"leaning": "unsure", "reason": "x"},
    ":conclude": {"conclusion": "suspicious", "reason": "x"},
    ":submit": {},
    ":snooze": {"until": "2030-01-01T00:00:00Z", "reason": "x"},
    ":resume": {},
    "/information-requests": {"recipient": "x", "question": "x", "due_at": "2030-01-01T00:00:00Z"},
}


@pytest.mark.parametrize("action", INVESTIGATOR_ACTIONS)
@pytest.mark.parametrize("role", ["controller", "legal_representative", "detection_manager",
                                  "auditor"])
def test_only_an_investigator_works_a_case(client, role, action):
    body = {"version": 1, **INVESTIGATOR_ACTIONS[action]}
    response = client.post(f"/api/v1/cases/case_1{action}", json=body,
                           headers=bearer(token(role)))
    assert response.status_code == 403


def test_a_refusal_by_role_is_recorded(client):
    client.post("/api/v1/cases/case_1:assess", headers=bearer(token("auditor")),
                json={"version": 1, "leaning": "unsure", "reason": "x"})
    assert client.app.state.recorded == [
        ("lan.investigator", "assess", {"result": "denied", "case_id": "case_1", "why": "role"})]


def test_an_investigator_cannot_assign(client):
    response = client.post("/api/v1/cases/case_1:assign", headers=bearer(token("investigator")),
                           json={"version": 1, "username": "lan.investigator"})
    assert response.status_code == 403


@pytest.mark.parametrize("refusal,status", [
    (api.workflow.NotFound("x"), 404), (api.workflow.Forbidden("x"), 403),
    (api.workflow.Refused("x"), 409), (api.workflow.Invalid("x"), 422)])
def test_each_refusal_has_its_status(client, monkeypatch, refusal, status):
    def refuse(*_):
        raise refusal

    monkeypatch.setattr(api.workflow, "approve", refuse)
    response = client.post("/api/v1/cases/case_1:approve", json={"version": 1},
                           headers=bearer(token("controller")))
    assert response.status_code == status


@pytest.mark.parametrize("path,body", [
    ("/scores", None), ("/assistant", None), ("/assistant:brief", {}),
    ("/assistant:draft-report", {}), ("/assistant:ask", {"question": "why?"})])
def test_scores_and_the_assistant_stay_closed_before_an_assessment(client, monkeypatch, path, body):
    monkeypatch.setattr(api.views, "may_see_scores", lambda *_: False)
    monkeypatch.setattr(api.store, "alerts_of", lambda _: pytest.fail("must not be read"))
    response = client.request("GET" if body is None else "POST", f"/api/v1/cases/case_1{path}", json=body,
                              headers=bearer(token("investigator")))
    assert response.status_code == 409
    assert client.app.state.recorded[-1][2]["result"] == "denied"


def test_a_view_that_cannot_be_recorded_is_not_shown(client, monkeypatch):
    def down(*_, **__):
        raise api.psycopg2.OperationalError("down")

    monkeypatch.setattr(api.audit, "record_now", down)
    response = client.get("/api/v1/cases/case_1/evidence", headers=bearer(token("investigator")))
    assert response.status_code == 503


@pytest.mark.parametrize("role,status", [
    ("investigator", 403), ("detection_manager", 403), ("auditor", 200), ("controller", 200)])
def test_who_reads_the_log_of_someone_elses_case(client, monkeypatch, role, status):
    monkeypatch.setattr(api.audit, "of_case", lambda _: [])
    response = client.get("/api/v1/cases/case_1/audit", headers=bearer(token(role)))
    assert response.status_code == status


def test_unreachable_signing_keys_are_not_reported_as_a_bad_token(client):
    def unreachable(_):
        raise jwt.PyJWKClientConnectionError("refused")

    api.app.dependency_overrides[auth.get_verifier] = lambda: auth.TokenVerifier(
        ISSUER, "case-api", SimpleNamespace(get_signing_key_from_jwt=unreachable))
    assert client.get(QUEUE, headers=bearer(token("investigator"))).status_code == 503


def test_a_database_outage_asks_the_caller_to_retry(client, monkeypatch):
    def down(*_):
        raise api.psycopg2.OperationalError("connection refused at cases-db")

    monkeypatch.setattr(api.views, "queue", down)
    response = client.get(QUEUE, headers=bearer(token("investigator")))
    assert response.status_code == 503 and "Retry-After" in response.headers
    assert "cases-db" not in response.text


def test_showing_an_account_number_is_recorded(client):
    response = client.post("/api/v1/accounts/20_ABC:reveal?case_id=case_1",
                           headers=bearer(token("investigator")))
    assert response.status_code == 204
    (who, _, fields), = client.app.state.recorded
    assert who == "lan.investigator" and "20_ABC" in str(fields)


@pytest.mark.parametrize("role,status", [("detection_manager", 200), ("investigator", 403)])
def test_only_a_manager_lists_the_investigators(client, monkeypatch, role, status):
    monkeypatch.setattr(api.staff, "investigators", lambda: ["lan.investigator"])
    assert client.get("/api/v1/staff/investigators",
                      headers=bearer(token(role))).status_code == status


def test_a_refusal_carries_a_code_the_console_can_translate(client, monkeypatch):
    def refuse(*_):
        raise api.workflow.Refused("changed", code="stale")

    monkeypatch.setattr(api.workflow, "submit", refuse)
    answer = client.post("/api/v1/cases/case_1:submit", headers=bearer(token("investigator")),
                         json={"version": 1}).json()
    assert (answer["code"], answer["words"]) == ("stale", [])
    assert client.get(QUEUE, headers=bearer("nope")).json()["code"] == "sign_in"


@pytest.mark.parametrize("role", ["detection_manager", "auditor"])
def test_only_those_who_work_a_case_spend_money_on_the_assistant(client, role):
    response = client.post("/api/v1/cases/case_1/assistant:ask", json={"question": "why?"},
                           headers=bearer(token(role)))
    assert response.status_code == 403


RULE_CHANGES = {"": {"based_on": 1}, "/2:edit": {"revision": 1, "edits": {}},
                "/2:simulate": {"revision": 1}, "/2:submit": {"revision": 1, "reason": "x"},
                "/2:approve": {"revision": 1}, "/2:return": {"revision": 1, "reason": "x"},
                "/2:discard": {"revision": 1}}


@pytest.mark.parametrize("path", RULE_CHANGES)
@pytest.mark.parametrize("role", ["investigator", "auditor"])
def test_only_a_manager_changes_the_rules(client, role, path):
    response = client.post(f"/api/v1/rules{path}", json=RULE_CHANGES[path],
                           headers=bearer(token(role)))
    assert response.status_code == 403


@pytest.mark.parametrize("role,status", [("auditor", 200), ("investigator", 403)])
def test_an_investigator_does_not_learn_what_the_rules_look_for(client, monkeypatch, role, status):
    monkeypatch.setattr(api.rules, "versions", lambda: [])
    assert client.get("/api/v1/rules", headers=bearer(token(role))).status_code == status
