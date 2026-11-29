"""Policy retrievers: one interface, two implementations, one fallback wrapper (ADR-021).

    retriever.search(query, allowed_classifications, top_k, doc_id=None) -> (hits, backend)

- hits: list of dicts, best first: chunk_id, doc_id, title, version, section, section_heading,
  access_classification, effective_date, chunk_text, score.
- The classification filter is applied INSIDE the search, before ranking. A chunk with a
  classification the role may not see is never scored, so it can never be returned (REQ-A06).
- backend: "vector_search" or "tfidf". It says which backend served this query.

VectorSearchRetriever  Databricks Vector Search, Delta Sync index with managed embeddings.
TfidfRetriever         scikit-learn TF-IDF + cosine similarity. Works locally and in the workspace.
FallbackRetriever      tries Vector Search; on any error logs it and answers with TF-IDF.
"""

from __future__ import annotations

import logging
import time

log = logging.getLogger(__name__)

HIT_COLUMNS = ["chunk_id", "doc_id", "title", "version", "section", "section_heading",
               "access_classification", "effective_date", "chunk_text"]


class Retriever:
    """The interface. Subclasses set `backend` and implement search()."""

    backend = "none"

    def search(self, query: str, allowed_classifications: list[str], top_k: int,
               doc_id: str | None = None) -> tuple[list[dict], str]:
        raise NotImplementedError


# ----------------------------------------------------------------------------
# TF-IDF (scikit-learn)
# ----------------------------------------------------------------------------
class TfidfRetriever(Retriever):
    """Keyword retriever. Same filter as Vector Search, scores = cosine similarity 0–1."""

    backend = "tfidf"

    def __init__(self, chunks: list[dict], ngram_max: int = 2):
        from sklearn.feature_extraction.text import TfidfVectorizer

        if not chunks:
            raise ValueError("TfidfRetriever needs at least one chunk")
        self.chunks = [{c: chunk.get(c) for c in HIT_COLUMNS} for chunk in chunks]
        self.vectorizer = TfidfVectorizer(stop_words="english", ngram_range=(1, ngram_max),
                                          sublinear_tf=True)
        self.matrix = self.vectorizer.fit_transform([c["chunk_text"] for c in self.chunks])

    def search(self, query, allowed_classifications, top_k, doc_id=None):
        from sklearn.metrics.pairwise import cosine_similarity

        allowed = set(allowed_classifications)
        scores = cosine_similarity(self.vectorizer.transform([query]), self.matrix)[0]
        hits = []
        for chunk, score in zip(self.chunks, scores):
            # Filter first: a chunk the role cannot see is never a candidate.
            if chunk["access_classification"] not in allowed:
                continue
            if doc_id and chunk["doc_id"] != doc_id:
                continue
            hits.append({**chunk, "score": round(float(score), 4)})
        hits.sort(key=lambda h: (-h["score"], h["chunk_id"]))  # stable order on ties
        return hits[:top_k], self.backend


# ----------------------------------------------------------------------------
# Databricks Vector Search (databricks-vectorsearch, %pip install in the notebook)
# ----------------------------------------------------------------------------
class VectorSearchRetriever(Retriever):
    """Delta Sync index on serving.policy_chunks with managed embeddings (REQ-A03)."""

    backend = "vector_search"

    def __init__(self, vs_cfg: dict, source_table: str, embedding_model: str, client=None):
        if client is None:
            from databricks.vector_search.client import VectorSearchClient
            client = VectorSearchClient(disable_notice=True)
        self.client = client
        self.cfg = vs_cfg
        self.endpoint = vs_cfg["endpoint_name"]
        self.index_name = vs_cfg["index_name"]
        self.source_table = source_table
        self.embedding_model = embedding_model
        self.index = None

    # --- setup ---------------------------------------------------------------
    def _deadline(self) -> float:
        return time.time() + 60 * float(self.cfg["ready_timeout_minutes"])

    def ensure_endpoint(self, deadline: float) -> None:
        """Reuse the endpoint if it exists (Free Edition allows one); else create it. Wait for ONLINE."""
        names = [e["name"] for e in self.client.list_endpoints().get("endpoints", [])]
        if self.endpoint not in names:
            log.info("Creating Vector Search endpoint %s", self.endpoint)
            self.client.create_endpoint(name=self.endpoint, endpoint_type=self.cfg["endpoint_type"])
        while True:
            state = (self.client.get_endpoint(self.endpoint).get("endpoint_status", {})
                     .get("state", "UNKNOWN"))
            if state == "ONLINE":
                return
            if "FAIL" in state.upper() or time.time() > deadline:
                raise TimeoutError(f"Endpoint {self.endpoint} is {state} (not ONLINE)")
            time.sleep(self.cfg["poll_seconds"])

    def ensure_index(self, create: bool = True) -> None:
        """Get the index; create the Delta Sync index (managed embeddings) if it does not exist."""
        existing = [i["name"] for i in
                    self.client.list_indexes(name=self.endpoint).get("vector_indexes", [])]
        if self.index_name in existing:
            self.index = self.client.get_index(endpoint_name=self.endpoint, index_name=self.index_name)
            return
        if not create:
            raise LookupError(f"Index {self.index_name} does not exist")
        log.info("Creating Delta Sync index %s", self.index_name)
        self.index = self.client.create_delta_sync_index(
            endpoint_name=self.endpoint,
            source_table_name=self.source_table,
            index_name=self.index_name,
            pipeline_type=self.cfg["pipeline_type"],            # TRIGGERED: sync on demand
            primary_key="chunk_id",
            embedding_source_column="chunk_text",               # managed embeddings
            embedding_model_endpoint_name=self.embedding_model,
            columns_to_sync=HIT_COLUMNS,                        # only what search() returns
        )

    def wait_until_ready(self, deadline: float) -> dict:
        """Poll the index status until it is ready (ONLINE...) or the deadline passes."""
        while True:
            status = self.index.describe().get("status", {})
            state = status.get("detailed_state", "UNKNOWN")
            if status.get("ready") or state.startswith("ONLINE"):
                return status
            if "FAIL" in state.upper() or time.time() > deadline:
                raise TimeoutError(f"Index {self.index_name} is {state}: {status.get('message', '')}")
            time.sleep(self.cfg["poll_seconds"])

    def setup(self, create: bool = True, sync: bool = True) -> dict:
        """Endpoint ONLINE -> index exists -> index ready -> sync. Returns the index status.

        create=False (notebook 07) only connects: it never creates an endpoint or an index.
        Raises on timeout or error; the caller falls back to TF-IDF.
        """
        deadline = self._deadline()
        if create:
            self.ensure_endpoint(deadline)
        self.ensure_index(create=create)
        status = self.wait_until_ready(deadline)
        if sync:
            self.index.sync()  # TRIGGERED pipeline: pick up the latest policy_chunks changes
            status = self.wait_until_ready(deadline)
        return status

    # --- query ---------------------------------------------------------------
    def search(self, query, allowed_classifications, top_k, doc_id=None):
        if self.index is None:
            raise RuntimeError("Vector Search index is not set up")
        # The filter is part of the index query: rows outside the role are never returned.
        filters = {"access_classification": list(allowed_classifications)}
        if doc_id:
            filters["doc_id"] = doc_id
        response = self.index.similarity_search(query_text=query, columns=HIT_COLUMNS,
                                                filters=filters, num_results=top_k)
        columns = [c["name"] for c in response["manifest"]["columns"]]
        hits = []
        for row in response.get("result", {}).get("data_array", []) or []:
            hit = dict(zip(columns, row))
            hit["score"] = round(float(hit.pop("score")), 4)
            hit["version"] = str(hit["version"])
            hits.append(hit)
        # Defence in depth: drop anything the role may not see, even if the index returned it.
        allowed = set(allowed_classifications)
        hits = [h for h in hits if h["access_classification"] in allowed]
        return hits, self.backend


# ----------------------------------------------------------------------------
# Fallback wrapper
# ----------------------------------------------------------------------------
class FallbackRetriever(Retriever):
    """Primary (Vector Search) first; on any error use the fallback (TF-IDF) for that query."""

    def __init__(self, primary: Retriever | None, fallback: Retriever, reason: str | None = None):
        self.primary, self.fallback = primary, fallback
        self.reason = reason            # why the primary is not used at all (setup failed)
        self.events: list[str] = []     # query-time failures, for the notebook printout

    @property
    def backend(self) -> str:
        return self.primary.backend if self.primary else self.fallback.backend

    def search(self, query, allowed_classifications, top_k, doc_id=None):
        if self.primary is not None:
            try:
                return self.primary.search(query, allowed_classifications, top_k, doc_id)
            except Exception as exc:  # noqa: BLE001 — any failure: answer with TF-IDF instead
                msg = f"vector_search query failed, used tfidf: {type(exc).__name__}: {exc}"
                log.warning(msg)
                self.events.append(msg[:300])
        return self.fallback.search(query, allowed_classifications, top_k, doc_id)


def build_retriever(rag: dict, chunks: list[dict], source_table: str, embedding_model: str,
                    create: bool = True, vs_client=None) -> FallbackRetriever:
    """The retriever the notebooks use.

    backend = tfidf          -> TF-IDF only.
    backend = vector_search  -> set up Vector Search (timeboxed). If that fails and
                                auto_fallback is on, log the reason and use TF-IDF.
    """
    tfidf = TfidfRetriever(chunks, ngram_max=rag["tfidf"]["ngram_max"])
    if rag["backend"] == "tfidf":
        return FallbackRetriever(None, tfidf, reason="rag.yml backend = tfidf")
    try:
        vs = VectorSearchRetriever(rag["vector_search"], source_table, embedding_model, client=vs_client)
        vs.setup(create=create, sync=create)   # notebook 07 only connects: no create, no sync
        return FallbackRetriever(vs, tfidf)
    except Exception as exc:  # noqa: BLE001
        if not rag["auto_fallback"]:
            raise
        reason = f"Vector Search not available, using TF-IDF: {type(exc).__name__}: {exc}"
        log.warning(reason)
        return FallbackRetriever(None, tfidf, reason=reason[:500])
