"""
qa.ask() — a free-form question over one case, grounded the same way the automatic write-up is.
"""
from datetime import datetime, timezone

from libs.schemas.pydantic_models.case import Case
from services.case_manager.src import qa

SENDER = "0121523_80D1BD2F0"
RECEIVER = "0134266_814167590"
STRANGER = "0999999_8DEADBEEF"


def _case() -> Case:
    return Case.from_audit_event({
        "transaction_id": "t-1", "sender_node": SENDER, "receiver_node": RECEIVER,
        "decision": "REVIEW", "risk_score": 0.997,
        "scores": {"model_score": 0.09, "rule_score": 1.0},
        "rule_hits": [{"rule_id": "SCATTER_10", "typology": "FAN-OUT", "weight": 0.3,
                       "description": "paid 47 distinct counterparties in the last hour",
                       "evidence": {"distinct_receivers_1h": 47}}],
        "top_features": [{"feature": "src_amt_cum", "contribution": 3.7}],
        "feature_snapshot": {}, "timestamp": datetime.now(timezone.utc).isoformat(),
        "event_type": "audit",
    })


def _stub(monkeypatch, answers):
    calls = {"n": 0}

    def complete_with(_system, _content):
        answer = answers[min(calls["n"], len(answers) - 1)]
        calls["n"] += 1
        return dict(answer)

    monkeypatch.setattr("services.case_manager.src.qa.llm.complete_with", complete_with)
    return calls


def test_a_grounded_answer_is_returned(monkeypatch):
    _stub(monkeypatch, [{"answer": f"Tài khoản {SENDER} đã trả cho 47 người khác nhau.",
                         "citations": []}])

    result = qa.ask(_case(), "Vì sao case này bị gắn cờ?")

    assert result["grounded"] is True
    assert SENDER in result["answer"]


def test_an_invented_account_triggers_a_retry(monkeypatch):
    invented = {"answer": f"Liên quan tới {STRANGER}.", "citations": []}
    grounded = {"answer": f"Tài khoản {SENDER} là bên gửi.", "citations": []}
    calls = _stub(monkeypatch, [invented, grounded])

    result = qa.ask(_case(), "Ai gửi tiền?")

    assert calls["n"] == 2
    assert result["grounded"] is True
    assert STRANGER not in result["answer"]


def test_two_inventions_ship_a_refusal_not_a_third_guess(monkeypatch):
    invented = {"answer": f"Liên quan tới {STRANGER}.", "citations": []}
    _stub(monkeypatch, [invented, invented, invented])

    result = qa.ask(_case(), "Ai gửi tiền?")

    assert result["grounded"] is False
    assert STRANGER not in result["answer"]


def test_a_dead_model_server_ships_a_refusal_not_a_crash(monkeypatch):
    def explode(_system, _content):
        raise ConnectionError("model server unreachable")

    monkeypatch.setattr("services.case_manager.src.qa.llm.complete_with", explode)

    result = qa.ask(_case(), "Vì sao case này bị gắn cờ?")

    assert result["grounded"] is False


def test_an_english_answer_triggers_a_retry(monkeypatch):
    """A modest model sometimes ignores the Vietnamese instruction outright — this must be
    caught and retried the same way an invented account is, not shipped as-is."""
    english = {"answer": "This case was blocked because of a large first-time transfer.",
              "citations": []}
    vietnamese = {"answer": "Case này bị chặn vì có một khoản chuyển tiền lớn lần đầu.",
                 "citations": []}
    calls = _stub(monkeypatch, [english, vietnamese])

    result = qa.ask(_case(), "Vì sao case này bị chặn?")

    assert calls["n"] == 2
    assert result["grounded"] is True
    assert result["answer"] == vietnamese["answer"]


def test_a_fabricated_citation_is_rejected(monkeypatch):
    fabricated = {"answer": "Đây khớp với chỉ báo đã biết.",
                  "citations": ["FATF Recommendation 20"]}
    clean = {"answer": "Đây khớp với chỉ báo đã biết.", "citations": []}
    calls = _stub(monkeypatch, [fabricated, clean])

    result = qa.ask(_case(), "Có chỉ báo pháp lý nào không?")

    assert calls["n"] == 2
    assert result["citations"] == []
