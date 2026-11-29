"""Examiner agent: deterministic orchestrator over six read-only tools (ADR-008, ADR-025…ADR-027).

- db.py            Db interface (query(sql, params)); SparkDb with named parameter markers
- guardrails.py    allowlist, input validation, request refusal, output wording, PII masking
- tools.py         the 6 read-only tools (fixed SELECTs)
- response.py      the 11-section format: render, parse, validate
- orchestrator.py  scope parsing, fixed plan, template response, optional LLM rewrite, audit rows
- store.py         Delta writes: audit log, summary (PENDING_REVIEW), eval results
- review.py        record_human_review(): a human decision, NOT an agent tool
- evaluation.py    the agent evaluation set (required scenario + 6 negatives)

The agent never closes an issue, never makes a final determination and never acts without
human review. Every output says "Human Review Required: YES".
"""

from __future__ import annotations

import os

from ..config import REPO_ROOT

DEFAULT_AGENT_PATH = os.path.join(REPO_ROOT, "config", "agent.yml")


def load_agent_config(path: str | None = None) -> dict:
    import yaml

    with open(path or DEFAULT_AGENT_PATH, encoding="utf-8") as f:
        return yaml.safe_load(f)
