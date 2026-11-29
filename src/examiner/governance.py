"""Governance helpers for 08_gold_governance (ADR-029, ADR-030).

The governance SQL lives in plain .sql files (notebooks/sql/governance.sql and the
dashboard views in resources/dashboards/*.sql). This module:
1. load_governance_config()  config/governance.yml
2. render_sql()              fills ${name} placeholders; every value must match SAFE_VALUE
3. split_statements()        file -> [(section, statement)]; "-- @section <name>" starts a section
4. run_statements()          runs them with Spark; errors in "designed" sections are printed as
                             Designed (Free Edition limits), any other error stops the notebook
5. ensure_groups()           tries to create the workspace groups (Free Edition may refuse)
6. mask_preview_sql()        the mask rule evaluated for a reader you name (single-user demo)
7. quiet_spark_errors()      hides the Spark Connect client's error log lines for errors we expect

Pure Python except run_statements() and ensure_groups().
"""

from __future__ import annotations

import logging
import os
import re
from contextlib import contextmanager

from .config import REPO_ROOT

DEFAULT_GOVERNANCE_PATH = os.path.join(REPO_ROOT, "config", "governance.yml")
GOVERNANCE_SQL_PATH = os.path.join(REPO_ROOT, "notebooks", "sql", "governance.sql")
DASHBOARD_SQL_DIR = os.path.join(REPO_ROOT, "resources", "dashboards")

# Values that go into SQL text: identifiers, emails, numbers, the mask text ***MASKED***.
# No quotes, spaces, ';' or backticks, so a value can never end a string or a statement.
SAFE_VALUE = re.compile(r"^[A-Za-z0-9_.@+*\-]+$")
PLACEHOLDER = re.compile(r"\$\{([a-z_]+)\}")
SECTION = re.compile(r"^--\s*@section\s+([a-z_]+)\s*$")


def load_governance_config(path: str | None = None) -> dict:
    import yaml

    with open(path or DEFAULT_GOVERNANCE_PATH, encoding="utf-8") as f:
        return yaml.safe_load(f)


def sql_params(cfg: dict, gov: dict, current_user: str) -> dict:
    """The ${...} values for the SQL files. Blank identities = the user who runs 08."""
    return {
        "catalog": cfg["catalog"],
        "owner": gov.get("table_owner") or current_user,
        "pipeline_identity": gov.get("pipeline_identity") or current_user,
        "pii_reader_group": gov["pii_reader_group"],
        "mask_text": gov["mask_text"],
        "retention_days": str(int(gov["retention_days"])),
    }


def render_sql(text: str, params: dict) -> str:
    """Replace ${name} with params[name]. Unknown names and unsafe values raise ValueError."""
    def value(m):
        name = m.group(1)
        if name not in params:
            raise ValueError(f"Unknown SQL placeholder ${{{name}}}")
        v = str(params[name])
        if not SAFE_VALUE.match(v):
            raise ValueError(f"Unsafe value for ${{{name}}}: {v!r}")
        return v
    return PLACEHOLDER.sub(value, text)


def split_statements(text: str) -> list[tuple[str, str]]:
    """[(section, statement)]. Statements end with ';' at the end of a line.

    Full-line '--' comments are dropped (they document the file). The section is the last
    '-- @section <name>' line above the statement ('main' before the first one).
    """
    out, section, buf = [], "main", []
    for line in text.splitlines():
        m = SECTION.match(line.strip())
        if m:
            section = m.group(1)
            continue
        if line.strip().startswith("--") or not line.strip():
            continue
        buf.append(line.rstrip())
        if line.rstrip().endswith(";"):
            out.append((section, "\n".join(buf).rstrip(";").strip()))
            buf = []
    if buf:
        out.append((section, "\n".join(buf).strip()))
    return out


def load_sql_file(path: str, params: dict) -> list[tuple[str, str]]:
    with open(path, encoding="utf-8") as f:
        return split_statements(render_sql(f.read(), params))


# Loggers of the Spark Connect client (Databricks serverless). They print every server error as a
# JSON "GRPC Error received" line, even when our code catches the error on purpose.
SPARK_CONNECT_LOGGERS = ("pyspark.sql.connect.logging", "pyspark.sql.connect.client.logging")


@contextmanager
def quiet_spark_errors():
    """Hide the client's error log lines inside the block. The exception is still raised."""
    loggers = [logging.getLogger(name) for name in SPARK_CONNECT_LOGGERS]
    levels = [lg.level for lg in loggers]
    for lg in loggers:
        lg.setLevel(logging.CRITICAL)
    try:
        yield
    finally:
        for lg, level in zip(loggers, levels):
            lg.setLevel(level)


def run_statements(spark, statements: list[tuple[str, str]], designed_sections=(),
                   skip_sections=()) -> list[dict]:
    """Run each statement. Returns one result row per statement.

    status: OK | DESIGNED (error in a designed section, or the section was skipped).
    Any other error is raised, so a broken governance step fails the job.
    """
    results = []
    for section, sql in statements:
        first_line = sql.splitlines()[0][:110]
        if section in skip_sections:
            results.append({"section": section, "statement": sql, "status": "DESIGNED",
                            "error": "skipped: groups not available"})
            continue
        try:
            if section in designed_sections:     # a failure here is expected in Free Edition
                with quiet_spark_errors():
                    spark.sql(sql)
            else:
                spark.sql(sql)
            results.append({"section": section, "statement": sql, "status": "OK", "error": None})
        except Exception as exc:  # noqa: BLE001
            if section not in designed_sections:
                raise RuntimeError(f"[{section}] {first_line} -> {exc}") from exc
            results.append({"section": section, "statement": sql, "status": "DESIGNED",
                            "error": f"{type(exc).__name__}: {str(exc).splitlines()[0][:200]}"})
    return results


def ensure_groups(names: list[str], client=None) -> dict:
    """Create missing workspace groups. {name: 'EXISTS' | 'CREATED' | 'FAILED: <reason>'}.

    In Free Edition this creates workspace-local groups (there is no account console). Unity
    Catalog only grants to account-level principals, so the GRANTs then fail with
    PRINCIPAL_DOES_NOT_EXIST and are printed as Designed (seen on the workspace, 2026-11-29).
    """
    try:
        if client is None:
            from databricks.sdk import WorkspaceClient
            client = WorkspaceClient()
        existing = {g.display_name for g in client.groups.list(attributes="displayName")}
    except Exception as exc:  # noqa: BLE001
        return {n: f"FAILED: {type(exc).__name__}: {str(exc)[:150]}" for n in names}
    out = {}
    for name in names:
        if name in existing:
            out[name] = "EXISTS"
            continue
        try:
            client.groups.create(display_name=name)
            out[name] = "CREATED"
        except Exception as exc:  # noqa: BLE001
            out[name] = f"FAILED: {type(exc).__name__}: {str(exc)[:150]}"
    return out


def mask_preview_sql(catalog: str, table: str, column: str, reader: str, in_pii_group: bool) -> str:
    """SELECT that calls reference.pii_mask_preview() for a reader you name.

    One user cannot run a query as another user, so this shows the same rule as the column
    mask with the reader and group membership as parameters (governance.sql, section masks).
    """
    if not SAFE_VALUE.match(reader) or not re.match(r"^[a-z_]+\.[a-z_]+$", table) \
            or not re.match(r"^[a-z_]+$", column):
        raise ValueError("unsafe preview arguments")
    return (f"SELECT {column} AS value_you_see, "
            f"{catalog}.reference.pii_mask_preview({column}, '{reader}', {str(in_pii_group).upper()}) "
            f"AS value_{'pii_reader' if in_pii_group else 'other_reader'}_sees "
            f"FROM {catalog}.{table} WHERE {column} IS NOT NULL LIMIT 3")
