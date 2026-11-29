"""Split policy markdown files into section chunks (REQ-A01, REQ-A02).

Policy file layout (data/policies/*.md):

    ---                      <- YAML front matter: doc_id, title, version, effective_date,
    doc_id: POL-REM-005         owner, access_classification, related_controls
    ...
    ---
    # POL-REM-005 Issue Remediation Procedure      <- H1 title and note: not a chunk
    ## 6 Closure requirements                       <- one chunk per "##" section
    An issue or exception can be closed only when ...

One section = one chunk. The chunk text starts with "<doc title> — §<section> <heading>",
so the title and the section number are part of what the retriever matches.
chunk_id = "<doc_id>-§<section>", e.g. "POL-REM-005-§6" (primary key of serving.policy_chunks).
Pure Python except write_chunks(), which takes a Spark session.
"""

from __future__ import annotations

import hashlib
import os
import re
from datetime import date

CHUNKS_DDL = (
    "chunk_id STRING, doc_id STRING, title STRING, version STRING, "
    "effective_date DATE, owner STRING, section STRING, section_heading STRING, "
    "access_classification STRING, related_controls ARRAY<STRING>, chunk_text STRING, "
    "source_file STRING, chunk_hash STRING, ingested_at TIMESTAMP"
)
# Columns that make up the content of a chunk. A rerun with the same files gives the same hash.
HASH_COLUMNS = ("doc_id", "title", "version", "effective_date", "owner", "section",
                "section_heading", "access_classification", "chunk_text")
REQUIRED_FRONT_MATTER = ("doc_id", "title", "version", "effective_date", "owner",
                         "access_classification")
CLASSIFICATIONS = ("PUBLIC", "INTERNAL", "CONFIDENTIAL", "RESTRICTED")

# "## 3.2 Privileged access review frequency" -> section "3.2", heading "Privileged access ..."
SECTION_RE = re.compile(r"^##\s+(\d+(?:\.\d+)*)\s+(.+?)\s*$")


def parse_front_matter(text: str) -> tuple[dict, str]:
    """Return (metadata, body). The front matter is the YAML between the first two '---' lines."""
    import yaml

    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        raise ValueError("Policy file must start with a '---' YAML front matter block")
    end = next((i for i in range(1, len(lines)) if lines[i].strip() == "---"), None)
    if end is None:
        raise ValueError("Front matter has no closing '---'")
    meta = yaml.safe_load("\n".join(lines[1:end])) or {}
    missing = [k for k in REQUIRED_FRONT_MATTER if not meta.get(k)]
    if missing:
        raise ValueError(f"Front matter is missing {missing}")
    if meta["access_classification"] not in CLASSIFICATIONS:
        raise ValueError(f"Unknown access_classification {meta['access_classification']!r}")
    # YAML reads 2026-04-01 as a date and "1.3" as a string; keep both as plain values.
    meta["version"] = str(meta["version"])
    if isinstance(meta["effective_date"], str):
        meta["effective_date"] = date.fromisoformat(meta["effective_date"])
    meta["related_controls"] = list(meta.get("related_controls") or [])
    return meta, "\n".join(lines[end + 1:])


def split_sections(body: str) -> list[tuple[str, str, str]]:
    """[(section, heading, text)] for every '## <number> <heading>' block, in file order."""
    sections, current = [], None
    for line in body.splitlines():
        m = SECTION_RE.match(line)
        if m:
            current = [m.group(1), m.group(2), []]
            sections.append(current)
        elif line.startswith("## "):
            raise ValueError(f"Section heading without a number: {line!r}")
        elif current is not None:
            current[2].append(line)
        # Lines before the first "##" (H1 title, the "synthetic" note) are not chunked.
    return [(s, h, "\n".join(t).strip()) for s, h, t in sections]


def chunk_hash(chunk: dict) -> str:
    """SHA-256 over the content columns (same idea as Bronze record_hash)."""
    joined = "||".join("<NULL>" if chunk[c] is None else str(chunk[c]) for c in HASH_COLUMNS)
    return hashlib.sha256(joined.encode("utf-8")).hexdigest()


def chunk_policy(text: str, source_file: str) -> list[dict]:
    """All section chunks of one policy file."""
    meta, body = parse_front_matter(text)
    chunks, seen = [], set()
    for section, heading, section_text in split_sections(body):
        if section in seen:
            raise ValueError(f"{meta['doc_id']}: section {section} appears twice")
        seen.add(section)
        chunk = {
            "chunk_id": f"{meta['doc_id']}-§{section}",
            "doc_id": meta["doc_id"],
            "title": meta["title"],
            "version": meta["version"],
            "effective_date": meta["effective_date"],
            "owner": meta["owner"],
            "section": section,
            "section_heading": heading,
            "access_classification": meta["access_classification"],
            "related_controls": meta["related_controls"],
            # The prefix puts the document title and section into the searchable text.
            "chunk_text": f"{meta['title']} — §{section} {heading}\n{section_text}",
            "source_file": source_file,
        }
        chunk["chunk_hash"] = chunk_hash(chunk)
        chunks.append(chunk)
    return chunks


def load_policy_chunks(folder: str) -> list[dict]:
    """Chunk every *.md file in a folder (the policies Volume, or data/policies locally)."""
    files = sorted(f for f in os.listdir(folder) if f.endswith(".md"))
    if not files:
        raise FileNotFoundError(f"No policy files (*.md) in {folder}")
    chunks = []
    for name in files:
        path = os.path.join(folder, name)
        with open(path, encoding="utf-8") as f:
            chunks.extend(chunk_policy(f.read(), path))
    ids = [c["chunk_id"] for c in chunks]
    if len(ids) != len(set(ids)):
        raise ValueError("Duplicate chunk_id across policy files")
    return chunks


def body_text(chunk: dict) -> str:
    """The section text without the '<title> — §<section>' prefix line."""
    return chunk["chunk_text"].split("\n", 1)[1] if "\n" in chunk["chunk_text"] else chunk["chunk_text"]


# ----------------------------------------------------------------------------
# Delta write (Spark)
# ----------------------------------------------------------------------------
def write_chunks(spark, table_name: str, chunks: list[dict], ingested_at) -> None:
    """Idempotent MERGE into serving.policy_chunks (Change Data Feed on, for Delta Sync).

    - new chunk          -> insert
    - changed content    -> update (chunk_hash differs)
    - section removed    -> delete (WHEN NOT MATCHED BY SOURCE)
    A rerun with the same files changes nothing, so the Vector Search sync has no work.
    """
    from ..datagen.common import to_tuples

    spark.sql(f"""
        CREATE TABLE IF NOT EXISTS {table_name} ({CHUNKS_DDL}) USING DELTA
        COMMENT 'Policy sections, one row per ## section. Source of the Vector Search index'
        TBLPROPERTIES (delta.enableChangeDataFeed = true)
    """)
    # Also set it on a table that existed before (no-op if already on).
    spark.sql(f"ALTER TABLE {table_name} SET TBLPROPERTIES (delta.enableChangeDataFeed = true)")
    rows = [{**c, "ingested_at": ingested_at} for c in chunks]
    spark.createDataFrame(to_tuples(rows, CHUNKS_DDL), CHUNKS_DDL).createOrReplaceTempView("src_chunks")
    spark.sql(f"""
        MERGE INTO {table_name} t USING src_chunks s ON t.chunk_id = s.chunk_id
        WHEN MATCHED AND t.chunk_hash <> s.chunk_hash THEN UPDATE SET *
        WHEN NOT MATCHED THEN INSERT *
        WHEN NOT MATCHED BY SOURCE THEN DELETE
    """)
