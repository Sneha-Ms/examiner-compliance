"""REQ-A03 / REQ-A06: TF-IDF retrieval of the required questions, classification filter,
Vector Search adapter (fake client) and the fallback to TF-IDF."""

import pytest

from examiner.rag import LOCAL_POLICIES_PATH, allowed_classifications, load_rag_config
from examiner.rag.chunker import load_policy_chunks
from examiner.rag.evaluation import EVAL_CASES, section_key
from examiner.rag.retriever import FallbackRetriever, TfidfRetriever, VectorSearchRetriever, build_retriever

POSITIVES = [c for c in EVAL_CASES if c["case_type"] == "positive"]


@pytest.fixture(scope="module")
def rag():
    return load_rag_config(catalog="examiner_compliance")


@pytest.fixture(scope="module")
def chunks():
    return load_policy_chunks(LOCAL_POLICIES_PATH)


@pytest.fixture(scope="module")
def tfidf(chunks):
    return TfidfRetriever(chunks)


@pytest.mark.parametrize("case", POSITIVES, ids=[c["case_id"] for c in POSITIVES])
def test_required_questions_retrieve_expected_section(tfidf, rag, case):
    hits, backend = tfidf.search(case["question"], allowed_classifications(rag, case["role"]), 5)
    assert backend == "tfidf"
    kept = [section_key(h) for h in hits if h["score"] >= rag["tfidf"]["min_score"]]
    assert set(case["expected_sections"]) & set(kept)


def test_top1_is_the_expected_section_for_single_section_questions(tfidf, rag):
    for case in POSITIVES:
        if len(case["expected_sections"]) == 1:
            hits, _ = tfidf.search(case["question"], allowed_classifications(rag, case["role"]), 1)
            assert section_key(hits[0]) == case["expected_sections"][0]


ANALYST_QUESTIONS = [c["question"] for c in EVAL_CASES] + [
    "STR decision panel", "tipping-off prohibition", "AML investigation playbook case intake",
    "investigator evidence gathering typology review"]


@pytest.mark.parametrize("question", ANALYST_QUESTIONS)
def test_analyst_never_sees_restricted_playbook(tfidf, rag, question):
    hits, _ = tfidf.search(question, allowed_classifications(rag, "compliance_analyst"), 59)
    assert hits and all(h["doc_id"] != "POL-AML-008" for h in hits)
    assert {h["access_classification"] for h in hits} <= {"PUBLIC", "INTERNAL"}


def test_investigator_does_see_the_playbook(tfidf, rag):
    """Positive control: the document exists; only the role filter hides it."""
    hits, _ = tfidf.search("STR decision panel and tipping-off", allowed_classifications(rag, "aml_investigator"), 3)
    assert hits[0]["doc_id"] == "POL-AML-008"


def test_manager_sees_confidential_but_analyst_does_not(tfidf, rag):
    q = "reconcile the reported amount to the source amount within 1%"
    manager, _ = tfidf.search(q, allowed_classifications(rag, "compliance_manager"), 3)
    analyst, _ = tfidf.search(q, allowed_classifications(rag, "compliance_analyst"), 3)
    assert manager[0]["chunk_id"] == "POL-REG-003-§4"
    assert all(h["doc_id"] != "POL-REG-003" for h in analyst)


def test_unknown_role_is_rejected(rag):
    with pytest.raises(ValueError):
        allowed_classifications(rag, "intern")


def test_doc_filter(tfidf, rag):
    hits, _ = tfidf.search("review", allowed_classifications(rag, "compliance_analyst"), 5, doc_id="POL-ACC-002")
    assert hits and {h["doc_id"] for h in hits} == {"POL-ACC-002"}


# ----------------------------------------------------------------------------
# Vector Search adapter with a fake client (no network)
# ----------------------------------------------------------------------------
class FakeIndex:
    def __init__(self, rows, ready=True):
        self.rows, self.ready, self.calls, self.synced = rows, ready, [], False

    def describe(self):
        state = "ONLINE_NO_PENDING_UPDATE" if self.ready else "PROVISIONING_INITIAL_SNAPSHOT"
        return {"status": {"ready": self.ready, "detailed_state": state}}

    def sync(self):
        self.synced = True

    def similarity_search(self, query_text, columns, filters, num_results):
        self.calls.append(filters)
        data = [[r[c] for c in columns] + [r["score"]] for r in self.rows
                if r["access_classification"] in filters["access_classification"]][:num_results]
        return {"manifest": {"columns": [{"name": c} for c in columns] + [{"name": "score"}]},
                "result": {"data_array": data}}


class FakeClient:
    def __init__(self, index, endpoint_exists=True):
        self.index, self.endpoint_exists, self.created = index, endpoint_exists, []

    def list_endpoints(self):
        return {"endpoints": [{"name": "examiner-vs"}] if self.endpoint_exists else []}

    def create_endpoint(self, name, endpoint_type):
        self.created.append(("endpoint", name))
        self.endpoint_exists = True

    def get_endpoint(self, name):
        return {"endpoint_status": {"state": "ONLINE"}}

    def list_indexes(self, name):
        return {"vector_indexes": [{"name": "examiner_compliance.serving.policy_chunks_index"}]
                if self.index else []}

    def get_index(self, endpoint_name, index_name):
        return self.index

    def create_delta_sync_index(self, **kwargs):
        self.created.append(("index", kwargs))
        self.index = FakeIndex([])
        return self.index


def _row(chunk, score):
    return {**{k: chunk[k] for k in ("chunk_id", "doc_id", "title", "version", "section", "section_heading",
                                     "access_classification", "effective_date", "chunk_text")}, "score": score}


def test_vector_search_passes_the_classification_filter(rag, chunks):
    rows = [_row(c, 0.8) for c in chunks if c["doc_id"] in ("POL-AML-008", "POL-REM-005")]
    index = FakeIndex(rows)
    vs = VectorSearchRetriever(rag["vector_search"], "t", "databricks-gte-large-en", client=FakeClient(index))
    vs.setup(create=True)
    assert index.synced
    hits, backend = vs.search("q", ["PUBLIC", "INTERNAL"], 5, doc_id="POL-REM-005")
    assert backend == "vector_search"
    assert index.calls[-1] == {"access_classification": ["PUBLIC", "INTERNAL"], "doc_id": "POL-REM-005"}
    assert hits and all(h["doc_id"] != "POL-AML-008" for h in hits)


def test_vector_search_creates_endpoint_and_index_when_missing(rag):
    client = FakeClient(None, endpoint_exists=False)
    vs = VectorSearchRetriever(rag["vector_search"], "examiner_compliance.serving.policy_chunks", "emb", client=client)
    vs.setup(create=True)
    kinds = [k for k, _ in client.created]
    assert kinds == ["endpoint", "index"]
    index_args = client.created[1][1]
    assert index_args["pipeline_type"] == "TRIGGERED" and index_args["primary_key"] == "chunk_id"
    assert index_args["embedding_source_column"] == "chunk_text"


def test_fallback_when_index_not_ready(rag, chunks):
    cfg = {**rag, "backend": "vector_search",
           "vector_search": {**rag["vector_search"], "ready_timeout_minutes": 0, "poll_seconds": 0}}
    retriever = build_retriever(cfg, chunks, "t", "emb", vs_client=FakeClient(FakeIndex([], ready=False)))
    assert retriever.primary is None and "Vector Search not available" in retriever.reason
    _, backend = retriever.search("privileged access review", ["INTERNAL"], 3)
    assert backend == "tfidf"


def test_fallback_per_query_when_vector_search_fails(chunks):
    class Broken:
        backend = "vector_search"

        def search(self, *a, **k):
            raise ConnectionError("endpoint down")

    retriever = FallbackRetriever(Broken(), TfidfRetriever(chunks))
    hits, backend = retriever.search("privileged access review", ["INTERNAL"], 3)
    assert backend == "tfidf" and hits
    assert "endpoint down" in retriever.events[0]


def test_tfidf_backend_setting_skips_vector_search(rag, chunks):
    retriever = build_retriever({**rag, "backend": "tfidf"}, chunks, "t", "emb", vs_client=object())
    assert retriever.primary is None and retriever.backend == "tfidf"
