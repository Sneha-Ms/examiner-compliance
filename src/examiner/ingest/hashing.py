"""record_hash: SHA-256 of the business columns of a row.

Rules (data_dictionary.md §0):
- values are joined in column order with the separator '||'
- a NULL becomes the token '<NULL>', so NULL and '' give different hashes
- the result is a 64-character lowercase hex string

Two versions give the same result:
- record_hash_py()  pure Python, used in unit tests (no Spark needed)
- record_hash_col() Spark Column, used in Bronze
"""

from __future__ import annotations

import hashlib

SEPARATOR = "||"
NULL_TOKEN = "<NULL>"


def record_hash_py(values: list) -> str:
    """Hash a list of values (None-safe)."""
    parts = [NULL_TOKEN if v is None else str(v) for v in values]
    return hashlib.sha256(SEPARATOR.join(parts).encode("utf-8")).hexdigest()


def record_hash_col(columns: list[str]):
    """Spark Column with the same hash as record_hash_py().

    concat_ws() silently drops NULLs, so each column is wrapped in
    coalesce(col, '<NULL>') first. That keeps the position of every column.
    """
    from pyspark.sql import functions as F  # imported here so unit tests need no Spark

    parts = [F.coalesce(F.col(c).cast("string"), F.lit(NULL_TOKEN)) for c in columns]
    return F.sha2(F.concat_ws(SEPARATOR, *parts), 256)
