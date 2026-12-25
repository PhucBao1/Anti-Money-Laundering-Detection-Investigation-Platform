"""The model client returns parsed JSON or raises; it never returns nothing."""
import json
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from case_manager import llm


def _answers_with(monkeypatch, content):
    client = MagicMock()
    client.chat.completions.create.return_value = SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content=content))], usage=None)
    monkeypatch.setattr(llm, "_client", lambda: client)


@pytest.mark.parametrize("content", ['{"priority": 1}', '```json\n{"priority": 1}\n```'])
def test_a_json_answer_is_parsed(monkeypatch, content):
    _answers_with(monkeypatch, content)
    assert llm.complete_with("system", "case") == {"priority": 1}


def test_a_malformed_answer_raises(monkeypatch):
    _answers_with(monkeypatch, "I think this is suspicious.")
    with pytest.raises(json.JSONDecodeError):
        llm.complete_with("system", "case")
