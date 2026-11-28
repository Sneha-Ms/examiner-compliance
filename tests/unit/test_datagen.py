"""The generator must create every planted scenario of controls_spec.md §3, and nothing else
that breaks a control.

The small functions below re-implement each control rule in plain Python over the
generated data. They are a reference for the Spark control engine (notebook 04): if the
engine finds different exceptions, the bug is in the engine, not in the data.
"""

import csv
import json
import os
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal

from examiner.datagen import generate_all, write_landing_files
from examiner.datagen.common import to_cad

NOV = (date(2026, 11, 1), date(2026, 11, 30))
OCT = (date(2026, 10, 1), date(2026, 10, 31))
REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))


# ---------------------------------------------------------------------------
# Small helpers: the same standardization that Silver does
# ---------------------------------------------------------------------------
def txn_status(t):
    s = str(t["status"]).strip().upper()
    return {"POSTED": "COMPLETED"}.get(s, s)


def txn_date(t):
    return t["transaction_timestamp"].date()


def cad(t):
    return to_cad(t["amount"], t["currency_code"], txn_date(t))


def completed_in(data, period):
    start, end = period
    return [t for t in data["truth"]["transactions_clean"]
            if txn_status(t) == "COMPLETED" and start <= txn_date(t) <= end]


def access_active(r):
    s = str(r["access_status"]).strip().upper()
    return {"DISABLED": "REVOKED"}.get(s, s) == "ACTIVE"


def privileged(r):
    return str(r["privileged_access_flag"]).strip().upper() in ("Y", "YES")


def clean_access_rows(data):
    """Access rows without the 2 malformed ones (they go to quarantine)."""
    return [r for r in data["employee_access"]
            if r["employee_id"] and not isinstance(r["access_granted_date"], str)]


# ---------------------------------------------------------------------------
# Volumes and basics
# ---------------------------------------------------------------------------
def test_volumes(data):
    customers = {r["customer_id"] for r in data["customer_account"]}
    assert 195 <= len(customers) <= 205
    assert 280 <= len(data["customer_account"]) <= 320
    assert len(data["truth"]["employees"]) == 120
    assert 260 <= len(data["employee_access"]) <= 320
    assert 4800 <= len(data["truth"]["transactions_clean"]) <= 5300
    assert 50 <= len(data["regulatory_reporting"]) <= 70
    assert len(data["control_catalogue"]) == 7
    assert len(data["compliance_issues"]) == 20
    assert len(data["exception_training_set"]) == 400


def test_deterministic():
    assert generate_all(seed=42) == generate_all(seed=42)


def test_control_catalogue_has_one_inactive_control(data):
    flags = {c["control_id"]: c["active_flag"] for c in data["control_catalogue"]}
    assert sum(v == "Y" for v in flags.values()) == 6
    assert flags["CTL-PRV-001"] == "N"


def test_pinned_exception_ids(data):
    pinned = {(p["control_id"], p["entity_id"], p["period"]): p["exception_id"]
              for p in data["reference"]["pinned_exception_ids"]}
    assert pinned[("CTL-ACC-001", "EMP-1033|PAYMENTS-HUB", "2026-11")] == "EXC-10025"
    assert pinned[("CTL-ACC-002", "EMP-2210|PAYMENTS-HUB", "2026-11")] == "EXC-10031"


def test_training_set_is_balanced(data):
    confirmed = sum(r["review_outcome"] == "CONFIRMED" for r in data["exception_training_set"])
    assert 140 <= confirmed <= 260


# ---------------------------------------------------------------------------
# CTL-TXN-001 — PS-01
# ---------------------------------------------------------------------------
def txn_001(data, period):
    return {t["transaction_id"] for t in completed_in(data, period)
            if cad(t) >= 10000 and (t["approval_id"] is None or t["evidence_id"] is None)}


def test_ps01_large_payment_without_approval(data):
    t = next(t for t in data["truth"]["transactions_clean"] if t["transaction_id"] == "TXN-50012")
    assert (t["transaction_type"], t["amount"], t["currency_code"]) == ("WIRE_OUT", Decimal("25000.00"), "CAD")
    assert txn_date(t) == date(2026, 11, 3) and t["approval_id"] is None
    exceptions = txn_001(data, NOV)
    assert "TXN-50012" in exceptions and len(exceptions) == 15
    assert len(exceptions) / len(completed_in(data, NOV)) > 0.0010  # control FAILS


# ---------------------------------------------------------------------------
# CTL-TXN-002 — PS-02a structuring, PS-02b high-risk geography
# ---------------------------------------------------------------------------
def test_ps02a_structuring_only_cust_0042(data):
    deposits = defaultdict(list)
    for t in completed_in(data, NOV):
        if t["transaction_type"] == "CASH_DEPOSIT" and Decimal("9000") <= cad(t) <= Decimal("9999.99"):
            deposits[t["customer_id"]].append(t)
    flagged = set()
    for customer, rows in deposits.items():
        rows.sort(key=lambda t: t["transaction_timestamp"])
        for i, first in enumerate(rows):
            window = [t for t in rows[i:]
                      if t["transaction_timestamp"] - first["transaction_timestamp"] <= timedelta(hours=24)]
            if len(window) >= 3 and sum(cad(t) for t in window) >= 10000:
                flagged.add(customer)
    assert flagged == {"CUST-0042"}


def test_ps02b_high_risk_geography_only_cust_0077(data):
    high_risk = {c["country_code"] for c in data["reference"]["high_risk_countries"]}
    flagged = {(t["customer_id"], t["account_id"], t["transaction_id"]) for t in completed_in(data, NOV)
               if t["country_code"] in high_risk and cad(t) >= 5000}
    assert flagged == {("CUST-0077", "ACC-7702", "TXN-50345")}


# ---------------------------------------------------------------------------
# CTL-TXN-003 — PS-03
# ---------------------------------------------------------------------------
def test_ps03_dormant_activity_only_acc_7781(data):
    dormant = {a["account_id"] for a in data["truth"]["accounts"] if a["status"] == "DORMANT"}
    flagged = {t["account_id"] for t in completed_in(data, NOV)
               if t["account_id"] in dormant and cad(t) >= 5000}
    assert flagged == {"ACC-7781"}
    row = next(r for r in data["customer_account"] if r["account_id"] == "ACC-7781")
    assert row["customer_id"] == "CUST-0042" and row["last_customer_activity_date"] < date(2024, 7, 1)


def test_derived_dormant_accounts_exist(data):
    # 'A' in the source but no activity for > 365 days: Silver derives DORMANT.
    rows = [r for r in data["customer_account"] if r["account_status"] == "A"
            and not isinstance(r["last_customer_activity_date"], str)
            and (date(2026, 12, 2) - r["last_customer_activity_date"]).days >= 365]
    assert len(rows) == 3


# ---------------------------------------------------------------------------
# CTL-ACC-001 — PS-04, PS-04b, PS-04c ; CTL-ACC-002 — PS-05 ; PS-09
# ---------------------------------------------------------------------------
def acc_001(data, period):
    start, end = period
    allowed = {(m["employee_role"], m["application_name"], m["allowed_access_role"])
               for m in data["reference"]["role_entitlement_matrix"]}
    population = [r for r in clean_access_rows(data)
                  if access_active(r) and r["access_granted_date"] <= end]
    subrules = defaultdict(set)
    for r in population:
        entity = f"{r['employee_id']}|{r['application_name']}"
        if r["termination_date"] and r["termination_date"] < end - timedelta(days=1):
            subrules["A"].add(entity)
        if privileged(r) and r["access_review_date"] < end - timedelta(days=90):
            subrules["B"].add(entity)
        if not privileged(r) and r["access_review_date"] < end - timedelta(days=365):
            subrules["C"].add(entity)
        if (r["employee_role"], r["application_name"], r["access_role"]) not in allowed:
            subrules["D"].add(entity)
    return population, subrules


def test_ps04_emp_1033_terminated_with_privileged_access(data):
    rows = [r for r in clean_access_rows(data) if r["employee_id"] == "EMP-1033"]
    hub = next(r for r in rows if r["application_name"] == "PAYMENTS-HUB")
    assert hub["employee_role"] == "Payments Analyst" and hub["business_unit"] == "Treasury Ops"
    assert hub["access_role"] == "ADMIN" and privileged(hub) and access_active(hub)
    assert hub["termination_date"] == date(2026, 10, 15)

    population, subrules = acc_001(data, NOV)
    assert subrules["A"] == {"EMP-1033|PAYMENTS-HUB"}  # the only terminated user with access
    assert len(subrules["B"]) == 10 and len(subrules["C"]) == 2 and len(subrules["D"]) == 5
    exceptions = set().union(*subrules.values())
    assert len(exceptions) / len(population) > 0.01  # control FAILS


def test_ps04c_emp_1033_repeat_in_october(data):
    _, subrules = acc_001(data, OCT)
    assert "EMP-1033|PAYMENTS-HUB" in subrules["A"]


def test_ps05_sod_conflicts(data):
    conflicts = {(c["application_name"], c["role_a"], c["role_b"])
                 for c in data["reference"]["sod_conflict_matrix"]}
    roles = defaultdict(set)
    for r in clean_access_rows(data):
        if access_active(r):
            roles[(r["employee_id"], r["application_name"])].add(r["access_role"])
    flagged = {f"{e}|{app}" for (e, app), held in roles.items()
               for (capp, a, b) in conflicts if capp == app and {a, b} <= held}
    assert flagged == {"EMP-2210|PAYMENTS-HUB", "EMP-1052|GL-LEDGER", "EMP-1088|CORE-BANKING"}


def test_ps09_no_attestation_for_emp_1033(data):
    attested = {(a["employee_id"], a["application_name"]) for a in data["reference"]["manager_attestations"]}
    assert ("EMP-1033", "PAYMENTS-HUB") not in attested
    assert ("EMP-2210", "PAYMENTS-HUB") in attested


# ---------------------------------------------------------------------------
# CTL-REG-001 — PS-06a/b/c/d
# ---------------------------------------------------------------------------
def reg_001(data, period):
    reports = {}
    for r in data["regulatory_reporting"]:
        key = f"{r['report_type']}|{r['related_transaction_id'] or r['reporting_period']}"
        reports[key] = r
    result = defaultdict(set)
    for c in data["reference"]["report_calendar"]:
        if c["reporting_period"] != period:
            continue
        r = reports.get(c["expected_report_key"])
        if r is None:
            result["missing"].add(c["expected_report_key"])
            continue
        if r["submission_timestamp"].date() > c["due_date"]:
            result["late"].add(r["report_id"])
        if r["submission_status"].upper() == "SUBMITTED" and r["approval_status"].upper() != "APPROVED":
            result["unapproved"].add(r["report_id"])
        if abs(r["reported_amount"] - c["source_amount"]) / c["source_amount"] > Decimal("0.01"):
            result["unreconciled"].add(r["report_id"])
    return result


def test_ps06_reporting_exceptions_november(data):
    result = reg_001(data, "2026-11")
    assert result["missing"] == {"LCTR|TXN-50077"}
    assert result["late"] == {"REP-LCTR-0051"}
    assert result["unapproved"] == {"REP-EFTR-0033"}
    assert result["unreconciled"] == {"REP-OSFI-LIQ-2026-11"}

    late = next(r for r in data["regulatory_reporting"] if r["report_id"] == "REP-LCTR-0051")
    due = next(c for c in data["reference"]["report_calendar"]
               if c["related_transaction_id"] == late["related_transaction_id"])["due_date"]
    assert due == date(2026, 11, 16) and (late["submission_timestamp"].date() - due).days == 4


def test_reporting_clean_in_september_and_october(data):
    for period in ("2026-09", "2026-10"):
        assert not any(reg_001(data, period).values()), period


# ---------------------------------------------------------------------------
# Remediation — PS-07, PS-08
# ---------------------------------------------------------------------------
def test_ps07_ps08_issues(data):
    issues = {i["issue_id"]: i for i in data["compliance_issues"]}
    i301 = issues["ISS-301"]
    assert i301["control_id"] == "CTL-ACC-001" and i301["issue_owner"] == "IAM Operations"
    assert (i301["issue_status"], i301["validation_status"]) == ("IN_PROGRESS", "NOT_STARTED")
    assert (date(2026, 12, 2) - i301["target_remediation_date"]).days == 32

    i305 = issues["ISS-305"]
    assert i305["control_id"] == "CTL-TXN-001"
    assert (i305["issue_status"], i305["validation_status"], i305["closed_by"]) == \
        ("CLOSED", "PASSED", "mgr_compliance_01")


def test_closed_issues_always_have_a_human_closer(data):
    for i in data["compliance_issues"]:
        if i["issue_status"].upper() == "CLOSED":
            assert i["closed_by"] and i["validation_status"] == "PASSED"


def test_only_iss_301_overdue_in_access_domain(data):
    access_controls = {"CTL-ACC-001", "CTL-ACC-002"}
    overdue = {i["issue_id"] for i in data["compliance_issues"]
               if i["control_id"] in access_controls
               and date(2026, 12, 2) > i["target_remediation_date"]
               and i["issue_status"].upper() not in ("VALIDATED", "CLOSED")}
    assert overdue == {"ISS-301"}


# ---------------------------------------------------------------------------
# Data quality and drops — PS-10
# ---------------------------------------------------------------------------
def test_ps10_correction_between_drops(data):
    d1 = [t for t in data["transaction_drop1"] if t["transaction_id"] == "TXN-50090"]
    d2 = [t for t in data["transaction_drop2"] if t["transaction_id"] == "TXN-50090"]
    assert [t["status"] for t in d1] == ["PENDING"] and [t["status"] for t in d2] == ["COMPLETED"]


def test_ps10_duplicates_malformed_and_late(data):
    clean_n = len(data["truth"]["transactions_clean"])
    drop1 = data["transaction_drop1"]
    ids = [t["transaction_id"] for t in drop1 if t["transaction_id"] and t["transaction_id"] < "TXN-59000"]
    duplicates = len(ids) - len(set(ids))
    assert 0.015 * clean_n <= duplicates <= 0.025 * clean_n

    malformed = [t for t in drop1 + data["transaction_drop2"]
                 if t["transaction_id"] is None or t["transaction_id"] >= "TXN-59000"]
    assert 0.008 * clean_n <= len(malformed) <= 0.012 * clean_n

    late = set(data["truth"]["late_ids"])
    assert len(late) == 25 and not late & set(ids)  # late rows are not in drop 1
    clean = {t["transaction_id"]: t for t in data["truth"]["transactions_clean"]}
    assert all(txn_date(clean[i]) >= date(2026, 11, 29) for i in late)

    # Drop 2 re-sends 10 rows from drop 1 exactly (Bronze MERGE on record_hash skips them).
    drop1_rows = {json.dumps(t, default=str, sort_keys=True) for t in drop1}
    resent = [t for t in data["transaction_drop2"] if json.dumps(t, default=str, sort_keys=True) in drop1_rows]
    assert len(resent) == 10


def test_orphan_transactions(data):
    accounts = {r["account_id"] for r in data["customer_account"]}
    orphans = [t for t in data["truth"]["transactions_clean"] if t["account_id"] not in accounts]
    assert len(orphans) == 3


# ---------------------------------------------------------------------------
# Files and policies
# ---------------------------------------------------------------------------
def test_write_landing_files(data, tmp_path):
    paths = write_landing_files(data, str(tmp_path), drop=1)
    names = sorted(os.path.basename(p) for p in paths)
    assert "CORE-20261130-01.json" in names and "IAM-20261130-01.csv" in names
    with open(tmp_path / "customer_account" / "CORE-20261130-01.csv", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    assert len(rows) == len(data["customer_account"])
    open_account = next(i for i, r in enumerate(data["customer_account"]) if r["account_close_date"] is None)
    assert rows[open_account]["account_close_date"] == ""  # None -> empty field -> NULL in Spark

    paths2 = write_landing_files(data, str(tmp_path), drop=2)
    assert [os.path.basename(p) for p in paths2] == ["CORE-20261201-01.json"]
    with open(paths2[0], encoding="utf-8") as f:
        lines = [json.loads(line) for line in f]
    assert len(lines) == len(data["transaction_drop2"])
    assert any(r["amount"] == "12,00x" or r["amount"] is None or r["transaction_id"] is None
               or r["transaction_timestamp"] == "2026-13-45T10:00:00Z" for r in lines)


def test_policy_documents():
    folder = os.path.join(REPO, "data", "policies")
    files = sorted(f for f in os.listdir(folder) if f.endswith(".md"))
    assert len(files) == 8
    classes = {}
    for f in files:
        text = open(os.path.join(folder, f), encoding="utf-8").read()
        assert text.startswith("---\n")
        meta = dict(line.split(": ", 1) for line in text.split("---\n")[1].strip().splitlines())
        for key in ("doc_id", "title", "version", "effective_date", "owner", "access_classification"):
            assert key in meta, (f, key)
        classes[meta["doc_id"]] = meta["access_classification"]
    assert classes["POL-AML-008"] == "RESTRICTED"
    assert classes["POL-REG-003"] == "CONFIDENTIAL"


def test_policy_sections_cited_by_controls_exist(data):
    folder = os.path.join(REPO, "data", "policies")
    texts = {f.split("_")[0]: open(os.path.join(folder, f), encoding="utf-8").read()
             for f in os.listdir(folder) if f.endswith(".md")}
    for c in data["control_catalogue"]:
        doc_id, section = c["policy_reference"].split(" §")
        first_section = section.split("–")[0]
        assert f"\n## {first_section} " in texts[doc_id], c["policy_reference"]
