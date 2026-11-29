"""Read config/control_rules.yml and render its SQL templates safely.

Templates may use only 4 parameters: {catalog}, {period_start}, {period_end}, {as_of_date}.
render() rejects any other placeholder, and each value is checked (identifier or ISO date),
so a template can never inject free text into the SQL.

Pure Python (no Spark), so it is unit-tested locally.
"""

from __future__ import annotations

import os
import re
from datetime import date

from ..config import REPO_ROOT, period_bounds

DEFAULT_RULES_PATH = os.path.join(REPO_ROOT, "config", "control_rules.yml")

ALLOWED_PARAMS = ("catalog", "period_start", "period_end", "as_of_date")
PLACEHOLDER = re.compile(r"\{([A-Za-z_][A-Za-z0-9_]*)\}")
IDENTIFIER = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
SUBTYPE = re.compile(r"^[A-Z][A-Z0-9_]*$")

CONTROL_KEYS = ("rule_version", "entity_type", "entity_id_expr", "source_table",
                "source_record_id_expr", "business_unit_expr", "timestamps_expr",
                "population_sql", "sub_rules", "evidence_items", "issue_links")
SUB_RULE_KEYS = ("subtype", "priority", "expected_condition", "exception_sql",
                 "actual_condition_expr", "variance_expr", "impact_expr", "detection_confidence")
# Keys a sub-rule may override from the control block.
OVERRIDABLE = ("source_table", "source_record_id_expr", "business_unit_expr", "timestamps_expr")
SEVERITIES = ("LOW", "MEDIUM", "HIGH", "CRITICAL")


# ----------------------------------------------------------------------------
# Parameters and rendering
# ----------------------------------------------------------------------------
def sql_params(catalog: str, period: str, as_of: date | str) -> dict:
    """The 4 template parameters for one control run, as validated strings."""
    start, end = period_bounds(period)
    params = {"catalog": catalog, "period_start": start.isoformat(),
              "period_end": end.isoformat(), "as_of_date": str(as_of)}
    _check_values(params)
    return params


def _check_values(params: dict) -> None:
    if not IDENTIFIER.match(str(params.get("catalog", ""))):
        raise ValueError(f"catalog must be a plain identifier: {params.get('catalog')!r}")
    for name in ("period_start", "period_end", "as_of_date"):
        value = str(params.get(name, ""))
        if not ISO_DATE.match(value):
            raise ValueError(f"{name} must be an ISO date (YYYY-MM-DD): {value!r}")
        date.fromisoformat(value)  # also rejects 2026-13-45


def render(template: str, params: dict) -> str:
    """Replace {name} placeholders. Unknown names or stray braces raise ValueError."""
    unknown = sorted({m for m in PLACEHOLDER.findall(template) if m not in ALLOWED_PARAMS})
    if unknown:
        raise ValueError(f"Unknown template parameter(s): {unknown}. Allowed: {list(ALLOWED_PARAMS)}")
    _check_values(params)
    rendered = PLACEHOLDER.sub(lambda m: str(params[m.group(1)]), template)
    # Anything like {0}, { catalog } or {catalog!r} is not a valid placeholder: reject it.
    if "{" in rendered or "}" in rendered:
        raise ValueError("Template has a brace that is not a valid {parameter}")
    return rendered


# ----------------------------------------------------------------------------
# Loading and validation
# ----------------------------------------------------------------------------
def load_rules(path: str | None = None) -> dict:
    """Read and validate control_rules.yml. Returns {'engine_version', 'controls': {...}}."""
    import yaml

    with open(path or DEFAULT_RULES_PATH, encoding="utf-8") as f:
        rules = yaml.safe_load(f)
    validate_rules(rules)
    return rules


def validate_rules(rules: dict) -> None:
    """Fail fast on a broken rule file (missing keys, duplicate priorities, bad types)."""
    if "engine_version" not in rules or not rules.get("controls"):
        raise ValueError("control_rules.yml needs engine_version and controls")
    for control_id, ctl in rules["controls"].items():
        missing = [k for k in CONTROL_KEYS if k not in ctl]
        if missing:
            raise ValueError(f"{control_id}: missing keys {missing}")
        if not ctl["sub_rules"]:
            raise ValueError(f"{control_id}: needs at least one sub-rule")
        priorities = []
        for sub in ctl["sub_rules"]:
            missing = [k for k in SUB_RULE_KEYS if k not in sub]
            if missing:
                raise ValueError(f"{control_id}/{sub.get('subtype')}: missing keys {missing}")
            if sub.get("severity") and sub["severity"] not in SEVERITIES:
                raise ValueError(f"{control_id}/{sub['subtype']}: bad severity {sub['severity']}")
            if not 0 <= float(sub["detection_confidence"]) <= 1:
                raise ValueError(f"{control_id}/{sub['subtype']}: detection_confidence must be 0–1")
            if not SUBTYPE.match(str(sub["subtype"])):
                raise ValueError(f"{control_id}: subtype must be UPPER_SNAKE_CASE: {sub['subtype']!r}")
            priorities.append(int(sub["priority"]))
        if len(set(priorities)) != len(priorities):
            raise ValueError(f"{control_id}: sub-rule priorities must be unique")
        types = [item["type"] for item in ctl["evidence_items"]]
        if types.count("SOURCE_RECORD") != 1:
            raise ValueError(f"{control_id}: needs exactly one SOURCE_RECORD evidence item")
        for item in ctl["evidence_items"]:
            if item["type"] == "RELATED_RECORD" and not (item.get("sql") and item.get("source_table")):
                raise ValueError(f"{control_id}/{item['name']}: RELATED_RECORD needs sql and source_table")
        subtypes = {s["subtype"] for s in ctl["sub_rules"]}
        for link in ctl["issue_links"]:
            if link["subtype"] not in subtypes:
                raise ValueError(f"{control_id}: issue link to unknown sub-rule {link['subtype']}")


def sub_rule_setting(ctl: dict, sub: dict, key: str):
    """A sub-rule value, or the control value when the sub-rule does not override it."""
    return sub[key] if key in OVERRIDABLE and key in sub else ctl[key]


def exception_query(ctl: dict, sub: dict) -> str:
    """The control logic of one sub-rule: population CTE + exception SQL (still a template)."""
    return f"WITH population AS (\n{ctl['population_sql'].rstrip()}\n)\n{sub['exception_sql'].rstrip()}"


def hits_query(ctl: dict) -> str:
    """All sub-rules of one control as ONE query: UNION ALL of the sub-rule hits.

    Every branch returns the same standard columns, so the engine reads one result:
      WITH population AS (...), hits_1 AS (<sub-rule 1>), hits_2 AS (<sub-rule 2>)
      SELECT 'SUBTYPE_1' AS subtype, ... FROM hits_1
      UNION ALL
      SELECT 'SUBTYPE_2' AS subtype, ... FROM hits_2
    The result is still a template: pass it to render().
    """
    ctes = [f"population AS (\n{ctl['population_sql'].rstrip()}\n)"]
    branches = []
    for n, sub in enumerate(ctl["sub_rules"], start=1):
        ctes.append(f"hits_{n} AS (\n{sub['exception_sql'].rstrip()}\n)")
        record_id = sub_rule_setting(ctl, sub, "source_record_id_expr")
        business_unit = sub_rule_setting(ctl, sub, "business_unit_expr")
        timestamps = sub_rule_setting(ctl, sub, "timestamps_expr")
        branches.append(
            f"SELECT '{sub['subtype']}' AS subtype,\n"
            f"       CAST({ctl['entity_id_expr']} AS STRING) AS entity_id,\n"
            f"       CAST({record_id} AS STRING) AS source_record_id,\n"
            f"       CAST({business_unit} AS STRING) AS business_unit,\n"
            f"       CAST({sub['actual_condition_expr']} AS STRING) AS actual_condition,\n"
            f"       CAST({sub['variance_expr']} AS STRING) AS variance,\n"
            f"       CAST({sub['impact_expr']} AS DECIMAL(18,2)) AS impact_amount_cad,\n"
            f"       CAST({timestamps} AS MAP<STRING, STRING>) AS relevant_timestamps,\n"
            f"       CAST(bronze_batch_id AS STRING) AS bronze_batch_id,\n"
            f"       CAST(bronze_record_hash AS STRING) AS bronze_record_hash\n"
            f"FROM hits_{n}"
        )
    return "WITH " + ",\n".join(ctes) + "\n" + "\nUNION ALL\n".join(branches)


def population_query(ctl: dict) -> str:
    """Count of distinct entities in the population (still a template)."""
    return (f"WITH population AS (\n{ctl['population_sql'].rstrip()}\n)\n"
            f"SELECT count(DISTINCT {ctl['entity_id_expr']}) AS population_count FROM population")
