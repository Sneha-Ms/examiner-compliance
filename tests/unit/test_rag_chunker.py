"""REQ-A01 / REQ-A02: section chunking of the real policy files in data/policies."""

import pytest

from examiner.datagen.grc import control_catalogue
from examiner.rag import LOCAL_POLICIES_PATH
from examiner.rag.chunker import chunk_hash, chunk_policy, load_policy_chunks, parse_front_matter


@pytest.fixture(scope="module")
def chunks():
    return load_policy_chunks(LOCAL_POLICIES_PATH)


def _sections(chunks, doc_id):
    return [c["section"] for c in chunks if c["doc_id"] == doc_id]


def test_eight_documents_and_59_chunks(chunks):
    assert len({c["doc_id"] for c in chunks}) == 8
    assert len(chunks) == 59


@pytest.mark.parametrize("doc_id, expected", [
    ("POL-REM-005", ["1", "2", "3", "4", "5", "6", "7"]),
    ("POL-ACC-002", ["1", "2", "3.1", "3.2", "3.3", "3.4", "4.1", "4.2", "5"]),
    ("POL-AML-001", ["1", "2", "3", "4.1", "4.2", "4.3", "4.4", "5.1", "5.2", "5.3", "6.1", "7", "8"]),
    ("POL-HRV-007", ["1", "2", "3", "4", "5", "6", "7"]),
    ("POL-AI-006", ["1", "2", "3", "4", "5", "6", "7"]),
    ("POL-AML-008", ["1", "2", "3", "4", "5"]),
])
def test_expected_section_ids(chunks, doc_id, expected):
    assert _sections(chunks, doc_id) == expected


def test_chunk_id_prefix_and_metadata(chunks):
    c = next(c for c in chunks if c["chunk_id"] == "POL-REM-005-§6")
    assert c["chunk_text"].startswith("Issue Remediation Procedure — §6 Closure requirements\n")
    assert "never close an issue" in c["chunk_text"]
    assert (c["title"], c["version"], c["owner"], c["access_classification"]) == (
        "Issue Remediation Procedure", "1.3", "Chief Compliance Officer", "INTERNAL")
    assert c["effective_date"].isoformat() == "2026-04-01"
    assert "CTL-ACC-001" in c["related_controls"]


def test_chunk_ids_unique_and_classifications(chunks):
    ids = [c["chunk_id"] for c in chunks]
    assert len(ids) == len(set(ids))
    by_doc = {c["doc_id"]: c["access_classification"] for c in chunks}
    assert by_doc["POL-AML-008"] == "RESTRICTED"
    assert by_doc["POL-REG-003"] == "CONFIDENTIAL"


def test_every_catalogue_policy_reference_has_its_chunks(chunks):
    """The control catalogue points to sections that exist (e.g. POL-ACC-002 §3.1–3.4)."""
    ids = {c["chunk_id"] for c in chunks}
    for control in control_catalogue():
        doc, ref = control["policy_reference"].split(" ")
        first = ref.lstrip("§").split("–")[0]
        assert f"{doc}-§{first}" in ids, control["control_id"]


def test_hash_is_stable_and_content_sensitive(chunks):
    c = dict(chunks[0])
    assert chunk_hash(c) == c["chunk_hash"]
    c["chunk_text"] += " changed"
    assert chunk_hash(c) != chunks[0]["chunk_hash"]


def test_bad_files_are_rejected():
    with pytest.raises(ValueError):
        parse_front_matter("# no front matter")
    with pytest.raises(ValueError):
        parse_front_matter("---\ndoc_id: X\n---\n")  # missing fields
    good = ("---\ndoc_id: POL-TST-001\ntitle: T\nversion: 1\neffective_date: 2026-01-01\n"
            "owner: O\naccess_classification: INTERNAL\n---\n")
    with pytest.raises(ValueError):
        chunk_policy(good + "## Intro without number\ntext\n", "f.md")
    with pytest.raises(ValueError):
        chunk_policy(good + "## 1 A\nx\n## 1 B\ny\n", "f.md")
    assert chunk_policy(good + "# Title\n## 1 A\nx\n", "f.md")[0]["chunk_id"] == "POL-TST-001-§1"
