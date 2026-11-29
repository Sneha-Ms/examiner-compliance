"""Read-only database access for the agent tools (ADR-025).

Db interface: query(sql, params) -> list[dict]

- The SQL is always one of the fixed SELECT statements in tools.py.
- Values travel as named parameters (:exception_id, :period, ...). Spark binds them
  (spark.sql(sql, args=params)); nothing from the user is ever formatted into SQL text.
- query() refuses anything that is not a single SELECT, as a second safety layer.

SparkDb runs in the workspace. Tests use a fake Db (tests/agent/fake_db.py, SQLite in memory)
that runs the same SQL.
"""

from __future__ import annotations

import re

_SINGLE_SELECT = re.compile(r"^\s*SELECT\b", re.IGNORECASE)


def check_read_only(sql: str) -> None:
    """Raise if the statement is not one plain SELECT."""
    if not _SINGLE_SELECT.match(sql) or ";" in sql or "--" in sql:
        raise PermissionError("The agent database is read-only: only one SELECT statement is allowed")


class Db:
    """The interface the tools depend on."""

    def query(self, sql: str, params: dict | None = None) -> list[dict]:
        raise NotImplementedError


class SparkDb(Db):
    """Runs the fixed SELECTs with Spark named parameter markers."""

    def __init__(self, spark):
        self.spark = spark

    def query(self, sql, params=None):
        check_read_only(sql)
        rows = self.spark.sql(sql, args=params or {}).collect()
        return [row.asDict(recursive=True) for row in rows]
