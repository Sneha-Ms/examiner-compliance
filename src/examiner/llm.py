"""Chat model client (Databricks Foundation Model API, pay-per-token) — ADR-009.

make_chat_model() returns a plain function messages -> text. The RAG answer step and the
agent narrative step take this function as a parameter, so the tests pass a fake one and
the code never depends on a live endpoint. If the endpoint is missing or fails, or the answer
is cut off at max_tokens, the caller uses its template instead (generation = "template").
"""

from __future__ import annotations

from typing import Callable

ChatModel = Callable[[list], str]


def make_chat_model(endpoint: str, temperature: float = 0.0, max_tokens: int = 600) -> ChatModel:
    """Function that sends OpenAI-style chat messages to a Databricks serving endpoint."""
    from mlflow.deployments import get_deploy_client

    client = get_deploy_client("databricks")

    def chat(messages: list) -> str:
        response = client.predict(endpoint=endpoint, inputs={
            "messages": messages, "temperature": temperature, "max_tokens": max_tokens})
        choice = response["choices"][0]
        # A cut-off answer would fail validation anyway; say why, so the audit log shows it.
        if choice.get("finish_reason") == "length":
            raise ValueError(f"answer cut off at max_tokens={max_tokens}")
        return choice["message"]["content"]

    return chat
