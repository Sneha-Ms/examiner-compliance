"""Policy retrieval (RAG) for Examiner (ADR-010, ADR-015, ADR-021…ADR-023).

- chunker.py     policy markdown -> one chunk per "##" section (pure Python) + Delta write
- retriever.py   one Retriever interface: VectorSearchRetriever, TfidfRetriever, FallbackRetriever
- answer.py      grounded answer with citations, "not found" path, template fallback
- evaluation.py  the RAG evaluation set and its metrics

Every search applies the access classification filter of the user's role.
"""

from __future__ import annotations

import os

from ..config import REPO_ROOT

DEFAULT_RAG_PATH = os.path.join(REPO_ROOT, "config", "rag.yml")
LOCAL_POLICIES_PATH = os.path.join(REPO_ROOT, "data", "policies")
BACKENDS = ("vector_search", "tfidf")


def load_rag_config(path: str | None = None, catalog: str | None = None) -> dict:
    """Read config/rag.yml. With a catalog, fill {catalog} in the index name."""
    import yaml

    with open(path or DEFAULT_RAG_PATH, encoding="utf-8") as f:
        rag = yaml.safe_load(f)
    if rag["backend"] not in BACKENDS:
        raise ValueError(f"rag.yml backend must be one of {BACKENDS}, not {rag['backend']!r}")
    if catalog:
        rag["vector_search"]["index_name"] = rag["vector_search"]["index_name"].format(catalog=catalog)
    return rag


def allowed_classifications(rag: dict, role: str) -> list[str]:
    """Classifications a role may see. Unknown role -> ValueError (fail closed)."""
    if role not in rag["roles"]:
        raise ValueError(f"Unknown role {role!r}. Known roles: {sorted(rag['roles'])}")
    return list(rag["roles"][role])
