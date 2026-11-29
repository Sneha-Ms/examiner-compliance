"""Control engine: run every active control for one period and write the Gold tables.

Flow for one period (run_period):
1. Load active controls: silver_control_catalogue (business metadata) joined to
   config/control_rules.yml (technical logic). Inactive or undefined controls are skipped
   and logged in monitoring.pipeline_runs.
2. For each control: population_count (Spark SQL), then ONE query = UNION ALL of the
   sub-rule hits (Spark SQL). The hits are collected (they are few by design).
3. Pure-Python logic (logic.py): one exception per (control_id, entity_id, period),
   PASS/FAIL, IDs (pinned + sequential), issue links, repeat counts, evidence rows.
4. Writes, all idempotent:
   - gold_control_test_results: append with a new test_run_id, then set is_latest
   - gold_compliance_exceptions: MERGE on exception_key (IDs and status never change)
   - gold_compliance_evidence: MERGE on evidence_id
   - monitoring.notifications: MERGE, one row per CRITICAL exception (Simulated alert)
"""

from __future__ import annotations

import json
import re
from datetime import datetime

from ..datagen.common import to_tuples
from ..monitoring import log_step, utc_now
from . import logic
from .rules import exception_query, hits_query, population_query, render, sql_params

TEST_RESULTS_DDL = (
    "test_run_id STRING, control_id STRING, control_name STRING, control_domain STRING, "
    "period STRING, population_count BIGINT, exception_count BIGINT, exception_rate DOUBLE, "
    "threshold DECIMAL(9,4), test_status STRING, executed_at TIMESTAMP, is_latest BOOLEAN, "
    "engine_version STRING, rule_version STRING, run_parameters STRING"
)
EXCEPTIONS_DDL = (
    "exception_id STRING, exception_key STRING, test_run_id STRING, control_id STRING, "
    "control_domain STRING, exception_subtype STRING, entity_id STRING, entity_type STRING, "
    "business_unit STRING, period STRING, exception_description STRING, severity STRING, "
    "risk_score DOUBLE, risk_band STRING, evidence_ref STRING, owner STRING, status STRING, "
    "linked_issue_id STRING, impact_amount_cad DECIMAL(18,2), detection_confidence DOUBLE, "
    "evidence_completeness DOUBLE, created_at TIMESTAMP, last_seen_run_id STRING, "
    "repeat_count_12m INT"
)
EVIDENCE_DDL = (
    "evidence_id STRING, exception_id STRING, control_id STRING, period STRING, "
    "evidence_type STRING, evidence_item STRING, source_table STRING, source_record_id STRING, "
    "control_logic_applied STRING, expected_condition STRING, actual_condition STRING, "
    "variance STRING, relevant_timestamps MAP<STRING, STRING>, related_records ARRAY<STRING>, "
    "policy_reference STRING, evidence_summary STRING, evidence_timestamp TIMESTAMP, "
    "lineage_ref STRING, evidence_completeness DOUBLE, review_status STRING"
)
NOTIFICATIONS_DDL = (
    "notification_id STRING, exception_id STRING, control_id STRING, period STRING, "
    "severity STRING, channel STRING, recipient STRING, message STRING, "
    "delivery_status STRING, created_at TIMESTAMP"
)

# Columns the exceptions MERGE may update on a rerun. Not in this list, so never changed
# after insert: exception_id, exception_key, test_run_id, created_at, status, risk_score,
# risk_band (status belongs to the human reviewer; risk_* to 05_risk_scoring).
EXCEPTION_UPDATE_COLUMNS = [
    "control_domain", "exception_subtype", "entity_type", "business_unit",
    "exception_description", "severity", "evidence_ref", "owner", "linked_issue_id",
    "impact_amount_cad", "detection_confidence", "evidence_completeness",
    "last_seen_run_id", "repeat_count_12m",
]


def gold(cfg: dict, name: str) -> str:
    return f"{cfg['catalog']}.gold.{name}"


def ensure_tables(spark, cfg: dict) -> None:
    """Create the Gold and notification tables once (explicit schemas, safe to rerun)."""
    tables = {
        gold(cfg, "gold_control_test_results"): (TEST_RESULTS_DDL, "Control test results, one row per control per run"),
        gold(cfg, "gold_compliance_exceptions"): (EXCEPTIONS_DDL, "One row per control exception (control, entity, period)"),
        gold(cfg, "gold_compliance_evidence"): (EVIDENCE_DDL, "Evidence rows per exception: source, related and GAP"),
        f"{cfg['catalog']}.monitoring.notifications": (NOTIFICATIONS_DDL, "Simulated alerts for CRITICAL exceptions"),
    }
    for name, (ddl, comment) in tables.items():
        spark.sql(f"CREATE TABLE IF NOT EXISTS {name} ({ddl}) USING DELTA COMMENT '{comment}'")


def table_version(spark, catalog: str, table: str) -> int:
    """Current Delta version of <schema>.<table>, for lineage_ref (time travel)."""
    return int(spark.sql(f"DESCRIBE HISTORY {catalog}.{table} LIMIT 1").first()["version"])


# ----------------------------------------------------------------------------
# 1. Active controls
# ----------------------------------------------------------------------------
def load_active_controls(spark, cfg: dict, rules: dict) -> tuple[list[dict], list[tuple[str, str]]]:
    """(active controls with metadata + rules, skipped [(control_id, reason)])."""
    catalogue = spark.sql(f"""
        SELECT control_id, control_name, control_domain, severity, threshold, control_owner,
               policy_reference, remediation_action, is_active
        FROM {cfg['catalog']}.silver.silver_control_catalogue ORDER BY control_id
    """).collect()
    active, skipped = [], []
    for row in catalogue:
        meta = row.asDict()
        if not meta["is_active"]:
            skipped.append((meta["control_id"], "INACTIVE (active_flag = N)"))
        elif meta["control_id"] not in rules["controls"]:
            skipped.append((meta["control_id"], "NO_RULE_DEFINITION in control_rules.yml"))
        else:
            active.append({**meta, "rules": rules["controls"][meta["control_id"]]})
    known = {row["control_id"] for row in catalogue}
    for control_id in sorted(set(rules["controls"]) - known):
        skipped.append((control_id, "NOT_IN_CATALOGUE"))
    return active, skipped


# ----------------------------------------------------------------------------
# 2. Run one control (Spark SQL)
# ----------------------------------------------------------------------------
def run_control(spark, control: dict, params: dict) -> tuple[int, list[dict]]:
    """(population_count, hits). Each hit = one failing row of one sub-rule."""
    ctl = control["rules"]
    population_count = int(spark.sql(render(population_query(ctl), params)).first()[0])

    sub_rules = {s["subtype"]: s for s in ctl["sub_rules"]}
    hits, seen = [], set()
    for row in spark.sql(render(hits_query(ctl), params)).collect():
        h = row.asDict()
        key = (h["subtype"], h["entity_id"], h["source_record_id"])
        if key in seen:  # a join can return the same row twice (e.g. SoD pairs)
            continue
        seen.add(key)
        sub = sub_rules[h["subtype"]]
        h.update({
            "priority": int(sub["priority"]),
            "severity": sub.get("severity", control["severity"]),
            "detection_confidence": float(sub["detection_confidence"]),
            "expected_condition": sub["expected_condition"],
            "source_table": sub.get("source_table", ctl["source_table"]),
            "control_logic": render(exception_query(ctl, sub), params),
        })
        hits.append(h)
    return population_count, hits


def fetch_related(spark, control: dict, params: dict, entity_ids: list[str]) -> dict:
    """{item_name: {entity_id: [rows]}} for the RELATED_RECORD items of one control."""
    out = {}
    if not entity_ids:
        return out
    ids = spark.createDataFrame([(e,) for e in entity_ids], "entity_id STRING")
    for item in control["rules"]["evidence_items"]:
        if item["type"] != "RELATED_RECORD":
            continue
        rows = spark.sql(render(item["sql"], params)).join(ids, "entity_id", "left_semi").collect()
        grouped: dict[str, list[dict]] = {}
        for r in rows:
            grouped.setdefault(r["entity_id"], []).append(r.asDict())
        out[item["name"]] = grouped
    return out


# ----------------------------------------------------------------------------
# 3. Run all controls for one period
# ----------------------------------------------------------------------------
def run_period(spark, cfg: dict, rules: dict, period: str, run_id: str) -> dict:
    """Run every active control for `period` and write the Gold tables. Returns a summary."""
    catalog = cfg["catalog"]
    params = sql_params(catalog, period, cfg["as_of_date"])
    executed_at = utc_now()
    test_run_id = f"TR-{period}-{executed_at:%Y%m%dT%H%M%S}"
    ensure_tables(spark, cfg)

    controls, skipped = load_active_controls(spark, cfg, rules)
    for control_id, reason in skipped:
        log_step(spark, catalog, run_id, f"control:{control_id}:{period}", "SKIPPED",
                 None, None, executed_at, reason)
        print(f"SKIPPED {control_id}: {reason}")

    results, exceptions, hits_by_key = [], [], {}
    for control in controls:
        started = utc_now()
        population_count, hits = run_control(spark, control, params)
        agg = logic.aggregate_hits(hits, control, period)
        rate, status = logic.evaluate_test(population_count, len(agg), control["threshold"])
        results.append({
            "test_run_id": test_run_id, "control_id": control["control_id"],
            "control_name": control["control_name"], "control_domain": control["control_domain"],
            "period": period, "population_count": population_count, "exception_count": len(agg),
            "exception_rate": rate, "threshold": control["threshold"], "test_status": status,
            "executed_at": executed_at, "is_latest": True,
            "engine_version": rules["engine_version"], "rule_version": control["rules"]["rule_version"],
            "run_parameters": json.dumps({**params, "period": period, "run_id": run_id}),
        })
        for e in agg:
            e["_control"] = control
            hits_by_key[e["exception_key"]] = [h for h in hits if h["entity_id"] == e["entity_id"]]
        exceptions.extend(agg)
        log_step(spark, catalog, run_id, f"control:{control['control_id']}:{period}", "SUCCESS",
                 population_count, len(agg), started)
        print(f"{control['control_id']} {period}: population={population_count:5d} "
              f"exceptions={len(agg):3d} rate={rate if rate is None else round(rate, 4)} -> {status}")

    _assign_ids_links_repeats(spark, cfg, exceptions, period, test_run_id, executed_at)
    evidence = _build_all_evidence(spark, cfg, exceptions, hits_by_key, params, executed_at)

    write_test_results(spark, cfg, results, period)
    merge_exceptions(spark, cfg, exceptions)
    merge_evidence(spark, cfg, evidence, [e["exception_id"] for e in exceptions])
    merge_notifications(spark, cfg, exceptions, executed_at)
    return {"test_run_id": test_run_id, "results": results, "exceptions": exceptions,
            "evidence_rows": len(evidence), "skipped": skipped}


def _assign_ids_links_repeats(spark, cfg, exceptions, period, test_run_id, executed_at):
    """Add exception_id, linked_issue_id, repeat_count_12m and the static columns."""
    catalog = cfg["catalog"]
    existing = {r["exception_key"]: r["exception_id"] for r in spark.sql(
        f"SELECT exception_key, exception_id FROM {gold(cfg, 'gold_compliance_exceptions')}").collect()}
    pinned = {(r["control_id"], r["entity_id"], r["period"]): r["exception_id"] for r in spark.sql(
        f"SELECT control_id, entity_id, period, exception_id FROM {catalog}.reference.pinned_exception_ids"
    ).collect()}
    new = [e for e in exceptions if e["exception_key"] not in existing]
    new_ids = logic.assign_exception_ids(new, list(existing.values()), pinned)

    earliest = logic.months_back(period, 12)
    history = {(r["control_id"], r["entity_id"], r["period"]) for r in spark.sql(f"""
        SELECT DISTINCT control_id, entity_id, period FROM {gold(cfg, 'gold_compliance_exceptions')}
        WHERE period >= '{earliest}' AND period < '{period}'""").collect()}

    for e in exceptions:
        control = e["_control"]
        e.update({
            "exception_id": existing.get(e["exception_key"]) or new_ids[e["exception_key"]],
            "test_run_id": test_run_id,          # used on insert only
            "last_seen_run_id": test_run_id,
            "control_domain": control["control_domain"],
            "entity_type": control["rules"]["entity_type"],
            "owner": control["control_owner"],
            "linked_issue_id": logic.link_issue(e["subtypes"], e["entity_id"], control["rules"]["issue_links"]),
            "repeat_count_12m": logic.repeat_count(control["control_id"], e["entity_id"], period, history),
            "created_at": executed_at,           # used on insert only
            "risk_score": None, "risk_band": None,
        })


def _build_all_evidence(spark, cfg, exceptions, hits_by_key, params, executed_at) -> list[dict]:
    """Evidence rows for every exception; also sets evidence_ref and evidence_completeness."""
    catalog = cfg["catalog"]
    versions: dict[str, int] = {}

    def version(table):
        if table not in versions:
            versions[table] = table_version(spark, catalog, table)
        return versions[table]

    rows = []
    by_control: dict[str, list[dict]] = {}
    for e in exceptions:
        by_control.setdefault(e["control_id"], []).append(e)
    for control_id, excs in by_control.items():
        control = excs[0]["_control"]
        items = control["rules"]["evidence_items"]
        related = fetch_related(spark, control, params, [e["entity_id"] for e in excs])
        logic_sql = {i["name"]: render(i["sql"], params) for i in items if i["type"] == "RELATED_RECORD"}
        # Table versions for every table this control's evidence may point to.
        tables = {h["source_table"] for e in excs for h in hits_by_key[e["exception_key"]]}
        tables |= {i["source_table"] for i in items if i["type"] == "RELATED_RECORD"}
        tables |= {r["source_table"] for g in related.values() for rs in g.values() for r in rs}
        for t in tables:
            version(t)
        for e in excs:
            pack = logic.build_evidence(
                e, hits_by_key[e["exception_key"]], items,
                {name: g.get(e["entity_id"], []) for name, g in related.items()},
                versions, logic_sql, control["policy_reference"], executed_at)
            e["evidence_ref"] = ",".join(r["evidence_id"] for r in pack)
            e["evidence_completeness"] = pack[0]["evidence_completeness"]
            rows.extend(pack)
    return rows


# ----------------------------------------------------------------------------
# 4. Writes (idempotent)
# ----------------------------------------------------------------------------
def write_test_results(spark, cfg: dict, results: list[dict], period: str) -> None:
    """Append this run, then is_latest = TRUE only for this run's rows (per control + period)."""
    if not results:
        return
    target = gold(cfg, "gold_control_test_results")
    spark.createDataFrame(to_tuples(results, TEST_RESULTS_DDL), TEST_RESULTS_DDL) \
        .write.format("delta").mode("append").saveAsTable(target)
    test_run_id = results[0]["test_run_id"]
    controls = ", ".join(f"'{r['control_id']}'" for r in results)
    spark.sql(f"""
        UPDATE {target} SET is_latest = (test_run_id = '{test_run_id}')
        WHERE period = '{period}' AND control_id IN ({controls})
    """)


def merge_exceptions(spark, cfg: dict, exceptions: list[dict]) -> None:
    """MERGE on exception_key. Insert = status OPEN. Update = detection fields only."""
    if not exceptions:
        return
    for e in exceptions:
        logic.system_status(e["status"])  # guard: only OPEN / UNDER_REVIEW / ESCALATED
    target = gold(cfg, "gold_compliance_exceptions")
    spark.createDataFrame(to_tuples(exceptions, EXCEPTIONS_DDL), EXCEPTIONS_DDL) \
        .createOrReplaceTempView("src_exceptions")
    updates = ", ".join(f"t.{c} = s.{c}" for c in EXCEPTION_UPDATE_COLUMNS)
    spark.sql(f"""
        MERGE INTO {target} t USING src_exceptions s ON t.exception_key = s.exception_key
        WHEN MATCHED THEN UPDATE SET {updates}
        WHEN NOT MATCHED THEN INSERT *
    """)


def merge_evidence(spark, cfg: dict, evidence: list[dict], exception_ids: list[str]) -> None:
    """MERGE on evidence_id. Old rows of these exceptions that are no longer produced are removed."""
    if not evidence:
        return
    target = gold(cfg, "gold_compliance_evidence")
    spark.createDataFrame(to_tuples(evidence, EVIDENCE_DDL), EVIDENCE_DDL) \
        .createOrReplaceTempView("src_evidence")
    ids = [i for i in exception_ids if re.match(r"^EXC-\d{5}$", i)]  # safe SQL literals
    id_list = ", ".join(f"'{i}'" for i in ids)
    spark.sql(f"""
        MERGE INTO {target} t USING src_evidence s ON t.evidence_id = s.evidence_id
        WHEN MATCHED THEN UPDATE SET *
        WHEN NOT MATCHED THEN INSERT *
        WHEN NOT MATCHED BY SOURCE AND t.exception_id IN ({id_list}) THEN DELETE
    """)


def merge_notifications(spark, cfg: dict, exceptions: list[dict], created_at: datetime) -> None:
    """One simulated alert per CRITICAL exception. Insert-only MERGE: reruns add nothing."""
    rows = [{
        "notification_id": f"NTF-{e['exception_id']}", "exception_id": e["exception_id"],
        "control_id": e["control_id"], "period": e["period"], "severity": e["severity"],
        "channel": "EMAIL (simulated)", "recipient": e["owner"],
        "message": (f"CRITICAL exception {e['exception_id']} on {e['control_id']} for "
                    f"{e['entity_id']} ({e['period']}). Human review required."),
        "delivery_status": "SIMULATED", "created_at": created_at,
    } for e in exceptions if e["severity"] == "CRITICAL"]
    if not rows:
        return
    spark.createDataFrame(to_tuples(rows, NOTIFICATIONS_DDL), NOTIFICATIONS_DDL) \
        .createOrReplaceTempView("src_notifications")
    spark.sql(f"""
        MERGE INTO {cfg['catalog']}.monitoring.notifications t USING src_notifications s
        ON t.notification_id = s.notification_id
        WHEN NOT MATCHED THEN INSERT *
    """)
