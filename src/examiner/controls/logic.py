"""Pure-Python control logic: everything after the SQL has found the failing rows.

Spark runs the population and exception SQL over the full Silver tables. The failing rows
("hits") are few by design, so the engine collects them and this module turns them into:
- test results (rate, PASS / FAIL / NO_POPULATION)
- one exception per (control_id, entity_id, period), with stable keys and IDs
- issue links, repeat counts
- evidence rows (SOURCE_RECORD, RELATED_RECORD, GAP) with lineage and completeness

No Spark here, so every rule is unit-tested locally (tests/unit/test_control_logic.py).

Governance rule (ADR-014): the system may only write OPEN, UNDER_REVIEW or ESCALATED.
VALIDATED and CLOSED are human-only and nothing in this module can produce them.
"""

from __future__ import annotations

import hashlib
import re
from decimal import Decimal

SYSTEM_STATUSES = ("OPEN", "UNDER_REVIEW", "ESCALATED")
HUMAN_ONLY_STATUSES = ("VALIDATED", "CLOSED")
SEVERITY_NUM = {"LOW": 1, "MEDIUM": 2, "HIGH": 3, "CRITICAL": 4}
FIRST_EXCEPTION_NUMBER = 10001
EXCEPTION_ID = re.compile(r"^EXC-(\d{5})$")


# ----------------------------------------------------------------------------
# Status
# ----------------------------------------------------------------------------
def system_status(status: str) -> str:
    """Return the status if the system may write it; raise otherwise (ADR-014)."""
    if status not in SYSTEM_STATUSES:
        raise ValueError(f"The system may not set status {status!r}. "
                         f"Allowed: {SYSTEM_STATUSES}. {HUMAN_ONLY_STATUSES} are human-only.")
    return status


def evaluate_test(population_count: int, exception_count: int, threshold) -> tuple[float | None, str]:
    """(exception_rate, status). FAIL if rate > threshold. No population -> NO_POPULATION."""
    if population_count == 0:
        return None, "NO_POPULATION"
    rate = exception_count / population_count
    return rate, ("FAIL" if rate > float(threshold) else "PASS")


# ----------------------------------------------------------------------------
# Keys and IDs (ADR-005)
# ----------------------------------------------------------------------------
def exception_key(control_id: str, entity_id: str, period: str) -> str:
    """sha2(control_id || entity_id || period), with '||' as separator. Stable on reruns.

    Same result as Spark: sha2(concat_ws('||', control_id, entity_id, period), 256).
    """
    return hashlib.sha256("||".join([control_id, entity_id, period]).encode("utf-8")).hexdigest()


def exception_number(exception_id: str) -> int:
    m = EXCEPTION_ID.match(exception_id or "")
    if not m:
        raise ValueError(f"Bad exception_id {exception_id!r} (expected EXC-nnnnn)")
    return int(m.group(1))


def assign_exception_ids(new_exceptions: list[dict], existing_ids: list[str],
                         pinned: dict[tuple[str, str, str], str]) -> dict[str, str]:
    """Give an ID to each new exception. Returns {exception_key: exception_id}.

    - new_exceptions: dicts with control_id, entity_id, period, exception_key, and NOT yet
      in the table (exceptions already in the table keep their ID: the MERGE never changes it).
    - pinned: (control_id, entity_id, period) -> reserved ID (reference.pinned_exception_ids).
    Rules: a pinned key gets its reserved ID. Other keys get max(existing) + 1, + 2, ... in a
    fixed order (period, control_id, entity_id), and never a pinned value or a used value.
    """
    used = {exception_number(i) for i in existing_ids}
    reserved = {exception_number(i) for i in pinned.values()}
    next_number = max(used, default=FIRST_EXCEPTION_NUMBER - 1) + 1
    result = {}
    for e in sorted(new_exceptions, key=lambda e: (e["period"], e["control_id"], e["entity_id"])):
        pinned_id = pinned.get((e["control_id"], e["entity_id"], e["period"]))
        if pinned_id:
            result[e["exception_key"]] = pinned_id
            continue
        while next_number in reserved or next_number in used:
            next_number += 1
        result[e["exception_key"]] = f"EXC-{next_number}"
        used.add(next_number)
    return result


# ----------------------------------------------------------------------------
# Aggregation: hits -> one exception per (control_id, entity_id, period)
# ----------------------------------------------------------------------------
def aggregate_hits(hits: list[dict], control: dict, period: str) -> list[dict]:
    """Group the hits of one control by entity.

    Each hit is one failing row of one sub-rule: subtype, priority, severity, entity_id,
    source_record_id, business_unit, actual_condition, impact_amount_cad, detection_confidence.
    control: control_id, control_name. Rules when an entity fails several sub-rules:
    - exception_subtype lists all sub-rules by priority; the first one is the primary
    - severity = the highest severity of those sub-rules
    - detection_confidence = the highest confidence
    - impact = sum over distinct source records (a record that fails 2 sub-rules counts once)
    """
    by_entity: dict[str, list[dict]] = {}
    for h in hits:
        by_entity.setdefault(h["entity_id"], []).append(h)

    exceptions = []
    for entity_id in sorted(by_entity):
        rows = sorted(by_entity[entity_id], key=lambda h: (h["priority"], h["source_record_id"] or ""))
        subtypes = []
        for h in rows:
            if h["subtype"] not in subtypes:
                subtypes.append(h["subtype"])
        impact_per_record: dict[str, Decimal] = {}
        for h in rows:
            amount = Decimal(str(h["impact_amount_cad"] or 0))
            rec = h["source_record_id"] or entity_id
            impact_per_record[rec] = max(impact_per_record.get(rec, Decimal("0")), amount)
        actuals = list(dict.fromkeys(h["actual_condition"] for h in rows if h["actual_condition"]))
        severity = max((h["severity"] for h in rows), key=lambda s: SEVERITY_NUM[s])
        exceptions.append({
            "control_id": control["control_id"],
            "entity_id": entity_id,
            "period": period,
            "exception_key": exception_key(control["control_id"], entity_id, period),
            "subtypes": subtypes,
            "exception_subtype": ",".join(subtypes),
            "primary_subtype": subtypes[0],
            "business_unit": rows[0]["business_unit"],
            "severity": severity,
            "impact_amount_cad": sum(impact_per_record.values(), Decimal("0")),
            "detection_confidence": max(float(h["detection_confidence"]) for h in rows),
            "exception_description": (f"{control['control_name']} ({', '.join(subtypes)}): "
                                      f"{'; '.join(actuals)}")[:2000],
            "status": system_status("OPEN"),  # status for a NEW exception only
        })
    return exceptions


# ----------------------------------------------------------------------------
# Issue links and repeats
# ----------------------------------------------------------------------------
def _like(value: str, pattern: str) -> bool:
    """SQL LIKE: % = any text, _ = one character."""
    regex = "".join(".*" if c == "%" else "." if c == "_" else re.escape(c) for c in pattern)
    return re.fullmatch(regex, value) is not None


def link_issue(subtypes: list[str], entity_id: str, issue_links: list[dict]) -> str | None:
    """First issue link that matches, checking the sub-rules in priority order. Else None."""
    for subtype in subtypes:
        for link in issue_links:
            if link["subtype"] == subtype and _like(entity_id, link.get("entity_like", "%")):
                return link["issue_id"]
    return None


def months_back(period: str, n: int) -> str:
    year, month = (int(p) for p in period.split("-"))
    index = year * 12 + (month - 1) - n
    return f"{index // 12:04d}-{index % 12 + 1:02d}"


def repeat_count(control_id: str, entity_id: str, period: str,
                 history: set[tuple[str, str, str]]) -> int:
    """Number of earlier periods (last 12 months) with the same control_id + entity_id."""
    earliest = months_back(period, 12)
    return sum(1 for (c, e, p) in history
               if c == control_id and e == entity_id and earliest <= p < period)


# ----------------------------------------------------------------------------
# Evidence (REQ-E01..E03)
# ----------------------------------------------------------------------------
def lineage_ref(table: str, version, batch_id: str | None, record_hash: str | None) -> str:
    """<table>@v<delta version>|batch=<bronze batch>|hash=<bronze record hash>."""
    return f"{table}@v{version}|batch={batch_id or 'n/a'}|hash={record_hash or 'n/a'}"


def build_evidence(exception: dict, hits: list[dict], items: list[dict],
                   related: dict[str, list[dict]], versions: dict[str, int],
                   related_logic: dict[str, str], policy_reference: str,
                   evidence_timestamp) -> list[dict]:
    """Evidence rows for one exception, in item order. evidence_id = EVD-<exc number>-NN.

    - SOURCE_RECORD: one row per failing source record (all its sub-rules combined)
    - RELATED_RECORD: one row per related record found (e.g. HR termination, transaction)
    - GAP: one row per expected item with no record
    evidence_completeness = items present / items expected (same value on every row).
    """
    rows = []
    present = 0
    for item in items:
        if item["type"] == "SOURCE_RECORD":
            present += 1
            by_record: dict[tuple, list[dict]] = {}
            for h in sorted(hits, key=lambda h: (h["priority"], h["source_record_id"] or "")):
                by_record.setdefault((h["source_table"], h["source_record_id"]), []).append(h)
            for (table, record_id) in sorted(by_record, key=lambda k: (k[0], k[1] or "")):
                group = by_record[(table, record_id)]
                first = group[0]
                rows.append({
                    "evidence_type": "SOURCE_RECORD", "evidence_item": item["name"],
                    "source_table": table, "source_record_id": record_id,
                    "control_logic_applied": "\n\n".join(
                        f"-- sub-rule {h['subtype']}\n{h['control_logic']}" for h in group),
                    "expected_condition": " | ".join(dict.fromkeys(h["expected_condition"] for h in group)),
                    "actual_condition": " | ".join(dict.fromkeys(h["actual_condition"] or "" for h in group)),
                    "variance": " | ".join(dict.fromkeys(h["variance"] or "" for h in group)),
                    "relevant_timestamps": first.get("relevant_timestamps") or {},
                    "evidence_summary": (f"{item['name']}: {table} {record_id} failed "
                                         f"{', '.join(h['subtype'] for h in group)}"),
                    "lineage_ref": lineage_ref(table, versions[table], first["bronze_batch_id"],
                                               first["bronze_record_hash"]),
                })
            continue

        # RELATED_RECORD item: rows found by the item's lookup SQL, or a GAP.
        found = {}
        for r in sorted(related.get(item["name"], []),
                        key=lambda r: (r["record_id"] or "", r.get("bronze_record_hash") or "")):
            found.setdefault(r["record_id"], r)  # one row per record
        if found:
            present += 1
        for record_id, r in found.items():
            rows.append({
                "evidence_type": "RELATED_RECORD", "evidence_item": item["name"],
                "source_table": r["source_table"], "source_record_id": record_id,
                "control_logic_applied": related_logic[item["name"]],
                "expected_condition": f"{item['name']} exists for {exception['entity_id']}",
                "actual_condition": f"Found: {r['summary']}",
                "variance": None,
                "relevant_timestamps": {"record_timestamp": r.get("record_timestamp")},
                "evidence_summary": f"{item['name']}: {r['summary']}",
                "lineage_ref": lineage_ref(r["source_table"], versions[r["source_table"]],
                                           r.get("bronze_batch_id"), r.get("bronze_record_hash")),
            })
        if not found:
            rows.append({
                "evidence_type": "GAP", "evidence_item": item["name"],
                "source_table": item["source_table"], "source_record_id": None,
                "control_logic_applied": related_logic[item["name"]],
                "expected_condition": f"{item['name']} exists for {exception['entity_id']}",
                "actual_condition": "Not found",
                "variance": "Missing expected evidence",
                "relevant_timestamps": {},
                "evidence_summary": (f"GAP: expected {item['name']} not found for "
                                     f"{exception['entity_id']} in {item['source_table']}"),
                # The table version where the absence was observed.
                "lineage_ref": lineage_ref(item["source_table"], versions[item["source_table"]], None, None),
            })

    completeness = round(present / len(items), 4)
    number = exception_number(exception["exception_id"])
    refs = [f"{r['source_table']}:{r['source_record_id']}" for r in rows if r["source_record_id"]]
    for n, r in enumerate(rows, start=1):
        own = f"{r['source_table']}:{r['source_record_id']}"
        r.update({
            "evidence_id": f"EVD-{number}-{n:02d}",
            "exception_id": exception["exception_id"],
            "control_id": exception["control_id"],
            "period": exception["period"],
            "related_records": [x for x in refs if x != own],
            "policy_reference": policy_reference,
            "evidence_timestamp": evidence_timestamp,
            "evidence_completeness": completeness,
            "review_status": "PENDING_REVIEW",
        })
    return rows
