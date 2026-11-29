"""ADR-009 / ADR-024: the chat client returns the text, and refuses a cut-off answer."""

import sys
import types

import pytest

from examiner.llm import make_chat_model


def _fake_mlflow(monkeypatch, finish_reason):
    sent = {}

    class Client:
        def predict(self, endpoint, inputs):
            sent.update(endpoint=endpoint, **inputs)
            return {"choices": [{"message": {"content": "answer"}, "finish_reason": finish_reason}]}

    deployments = types.ModuleType("mlflow.deployments")
    deployments.get_deploy_client = lambda target: Client()
    monkeypatch.setitem(sys.modules, "mlflow", types.ModuleType("mlflow"))
    monkeypatch.setitem(sys.modules, "mlflow.deployments", deployments)
    return sent


def test_returns_the_text_with_temperature_and_max_tokens(monkeypatch):
    sent = _fake_mlflow(monkeypatch, "stop")
    chat = make_chat_model("chat-endpoint", temperature=0, max_tokens=50)
    assert chat([{"role": "user", "content": "q"}]) == "answer"
    assert sent["endpoint"] == "chat-endpoint" and sent["temperature"] == 0 and sent["max_tokens"] == 50


def test_cut_off_answer_raises(monkeypatch):
    _fake_mlflow(monkeypatch, "length")
    with pytest.raises(ValueError, match="cut off at max_tokens=50"):
        make_chat_model("chat-endpoint", max_tokens=50)([{"role": "user", "content": "q"}])
