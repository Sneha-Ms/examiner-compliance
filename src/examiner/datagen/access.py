"""employee_access dataset (~120 employees, ~300 access rows) + manager attestations.

Source: IAM extract, enriched with the HR termination date.

Planted:
- PS-04  EMP-1033, Payments Analyst, Treasury Ops, terminated 2026-10-15, still has
         ACTIVE privileged ADMIN on PAYMENTS-HUB  -> EXC-10025 (also flagged in 2026-10: PS-04c).
- PS-04b 10 privileged rows with review > 90 days old, 5 unauthorized roles,
         2 standard rows with review > 365 days old.
- PS-05  EMP-2210 holds PAYMENT_INITIATE + PAYMENT_APPROVE on PAYMENTS-HUB; EMP-1052
         and EMP-1088 hold 2 more conflicting pairs  -> EXC-10031 for EMP-2210.
- PS-09  No manager attestation for EMP-1033 (evidence gap).
- 2 malformed rows (bad date, missing employee_id) go to quarantine.
"""

from __future__ import annotations

from datetime import date

from .common import (
    SOD_EMPLOYEE, TERMINATED_EMPLOYEE, IdSequence, make_rng, random_date, random_name,
)
from .reference import ROLE_ENTITLEMENTS

# (business_unit, employee_role, headcount). Total = 119 (+ EMP-2210 = 120).
WORKFORCE = [
    ("Treasury Ops", "Payments Analyst", 18),
    ("Treasury Ops", "Treasury Manager", 6),
    ("Retail Banking", "Teller", 26),
    ("Retail Banking", "Branch Manager", 6),
    ("Wealth", "Wealth Advisor", 14),
    ("Wealth", "Wealth Manager", 3),
    ("Technology", "Developer", 16),
    ("Technology", "Database Administrator", 5),
    ("Technology", "IAM Analyst", 4),
    ("Technology", "Technology Manager", 3),
    ("Compliance", "Compliance Analyst", 14),
    ("Compliance", "Compliance Manager", 4),
]
MANAGER_ROLE = {
    "Treasury Ops": "Treasury Manager", "Retail Banking": "Branch Manager",
    "Wealth": "Wealth Manager", "Technology": "Technology Manager",
    "Compliance": "Compliance Manager",
}
PRIVILEGED_ROLES = {"ADMIN", "DBA"}

# Employees with fixed roles for the planted scenarios.
FIXED_EMPLOYEES = {
    TERMINATED_EMPLOYEE: ("Treasury Ops", "Payments Analyst"),
    "EMP-1052": ("Treasury Ops", "Treasury Manager"),
    "EMP-1088": ("Technology", "Database Administrator"),
    SOD_EMPLOYEE: ("Treasury Ops", "Treasury Manager"),
}

# Role + application + access role combinations that are NOT in the entitlement matrix.
UNAUTHORIZED = [
    ("Teller", "PAYMENTS-HUB", "PAYMENT_APPROVE"),
    ("Developer", "CORE-BANKING", "ADMIN"),
    ("Wealth Advisor", "CRM", "ADMIN"),
    ("Compliance Analyst", "GL-LEDGER", "PAYMENT_INITIATE"),
    ("Developer", "PAYMENTS-HUB", "PAYMENT_INITIATE"),
]

# Raw values as the IAM system sends them (Silver standardizes).
RAW_ACTIVE = ["ACTIVE"] * 8 + ["Active", "active"]
RAW_REVOKED = ["REVOKED"] * 8 + ["Revoked", "DISABLED"]


def _raw_flag(rng, privileged: bool) -> str:
    if privileged:
        return rng.choice(["Y"] * 9 + ["Yes"])
    return rng.choice(["N"] * 9 + ["No"])


def generate_employees(seed: int) -> list[dict]:
    """One dict per employee: id, name, role, business unit, manager, termination date."""
    rng = make_rng(seed, "employees")
    slots = [(bu, role) for bu, role, n in WORKFORCE for _ in range(n)]
    rng.shuffle(slots)

    employees = []
    for i, (bu, role) in enumerate(slots):
        employee_id = f"EMP-{1001 + i}"
        bu, role = FIXED_EMPLOYEES.get(employee_id, (bu, role))
        first, last = random_name(rng)
        employees.append({"employee_id": employee_id, "employee_name": f"{first} {last}",
                          "employee_role": role, "business_unit": bu, "termination_date": None})
    first, last = random_name(rng)
    bu, role = FIXED_EMPLOYEES[SOD_EMPLOYEE]
    employees.append({"employee_id": SOD_EMPLOYEE, "employee_name": f"{first} {last}",
                      "employee_role": role, "business_unit": bu, "termination_date": None})

    # Managers: a manager-role employee in the same business unit (not themselves).
    managers = {}
    for e in employees:
        if e["employee_role"] == MANAGER_ROLE[e["business_unit"]]:
            managers.setdefault(e["business_unit"], []).append(e["employee_id"])
    for e in employees:
        options = [m for m in managers[e["business_unit"]] if m != e["employee_id"]]
        e["manager_id"] = rng.choice(options) if options else None

    # Leavers: 7 random employees (all access revoked = correct path) + EMP-1033 (PS-04).
    fixed = set(FIXED_EMPLOYEES)
    leavers = rng.sample([e for e in employees if e["employee_id"] not in fixed], 7)
    for e in leavers:
        e["termination_date"] = random_date(rng, date(2026, 8, 1), date(2026, 11, 20))
    next(e for e in employees if e["employee_id"] == TERMINATED_EMPLOYEE)["termination_date"] = \
        date(2026, 10, 15)
    return employees


def generate_access(seed: int, employees: list[dict]) -> tuple[list[dict], list[dict]]:
    """Return (file_rows, attestations). file_rows includes 2 malformed rows."""
    rng = make_rng(seed, "access")
    ids = IdSequence("ACR-", 88001, 5)
    rows = []

    def add(e: dict, app: str, access_role: str, status: str, granted: date, reviewed: date):
        privileged = access_role in PRIVILEGED_ROLES
        rows.append({
            "access_record_id": ids.next(),
            "employee_id": e["employee_id"],
            "employee_name": e["employee_name"],
            "employee_role": e["employee_role"],
            "business_unit": e["business_unit"],
            "access_role": access_role,
            "application_name": app,
            "access_status": rng.choice(RAW_ACTIVE if status == "ACTIVE" else RAW_REVOKED),
            "access_granted_date": granted,
            "access_review_date": reviewed,
            "termination_date": e["termination_date"],
            "privileged_access_flag": _raw_flag(rng, privileged),
            "manager_id": e["manager_id"],
        })

    def recent_review(granted: date, privileged: bool) -> date:
        # Privileged: reviewed in the last ~80 days. Standard: in the last ~10 months.
        start = date(2026, 9, 10) if privileged else date(2026, 1, 15)
        return random_date(rng, max(granted, start), date(2026, 11, 25))

    fixed = set(FIXED_EMPLOYEES)
    for e in employees:
        if e["employee_id"] in fixed:
            continue
        apps = list(ROLE_ENTITLEMENTS[e["employee_role"]].items())
        for app, allowed in rng.sample(apps, min(len(apps), rng.choice([2, 3]))):
            # One access role per application. VIEWER is the most common.
            weights = [6 if r == "VIEWER" else 2 if r in PRIVILEGED_ROLES else 3 for r in allowed]
            access_role = rng.choices(allowed, weights=weights)[0]
            granted = random_date(rng, date(2019, 1, 1), date(2026, 10, 31))
            if e["termination_date"]:
                status = "REVOKED"  # leaver handled correctly
            else:
                status = "REVOKED" if rng.random() < 0.05 else "ACTIVE"
            add(e, app, access_role, status, granted,
                recent_review(granted, access_role in PRIVILEGED_ROLES))

    by_id = {e["employee_id"]: e for e in employees}

    # PS-04: EMP-1033. The CORE-BANKING viewer was revoked; the privileged ADMIN was missed.
    emp = by_id[TERMINATED_EMPLOYEE]
    add(emp, "PAYMENTS-HUB", "ADMIN", "ACTIVE", date(2023, 4, 17), date(2026, 9, 30))
    add(emp, "CORE-BANKING", "VIEWER", "REVOKED", date(2023, 4, 17), date(2026, 6, 30))

    # PS-05: segregation-of-duties conflicts. Each role is allowed alone; the pair is not.
    add(by_id[SOD_EMPLOYEE], "PAYMENTS-HUB", "PAYMENT_INITIATE", "ACTIVE", date(2024, 2, 5), date(2026, 10, 20))
    add(by_id[SOD_EMPLOYEE], "PAYMENTS-HUB", "PAYMENT_APPROVE", "ACTIVE", date(2025, 8, 11), date(2026, 10, 20))
    add(by_id[SOD_EMPLOYEE], "CORE-BANKING", "VIEWER", "ACTIVE", date(2024, 2, 5), date(2026, 3, 2))
    add(by_id["EMP-1052"], "GL-LEDGER", "PAYMENT_INITIATE", "ACTIVE", date(2022, 9, 1), date(2026, 9, 15))
    add(by_id["EMP-1052"], "GL-LEDGER", "PAYMENT_APPROVE", "ACTIVE", date(2025, 1, 20), date(2026, 9, 15))
    add(by_id["EMP-1052"], "PAYMENTS-HUB", "VIEWER", "ACTIVE", date(2022, 9, 1), date(2026, 5, 4))
    add(by_id["EMP-1088"], "CORE-BANKING", "ADMIN", "ACTIVE", date(2021, 6, 14), date(2026, 10, 2))
    add(by_id["EMP-1088"], "CORE-BANKING", "DBA", "ACTIVE", date(2021, 6, 14), date(2026, 10, 2))

    # Rows that the next planted steps may change: random, active, current employees.
    def candidates(privileged: bool) -> list[dict]:
        return [r for r in rows
                if r["employee_id"] not in fixed
                and r["access_status"] in RAW_ACTIVE
                and by_id[r["employee_id"]]["termination_date"] is None
                and (r["access_role"] in PRIVILEGED_ROLES) == privileged]

    # PS-04b: 10 privileged reviews older than 90 days.
    # 5 are older than 90 days at 2026-10-31 too (repeat in the 2026-10 run), 5 are new in 2026-11.
    overdue = rng.sample(candidates(True), 10)
    for n, r in enumerate(overdue):
        r["access_review_date"] = (random_date(rng, date(2026, 5, 1), date(2026, 7, 31)) if n < 5
                                   else random_date(rng, date(2026, 8, 5), date(2026, 8, 30)))
        r["access_granted_date"] = min(r["access_granted_date"], r["access_review_date"])
    touched = {r["access_record_id"] for r in overdue}

    # Standard (non-privileged) reviews older than 365 days: 2 rows.
    stale = rng.sample([r for r in candidates(False) if r["access_record_id"] not in touched], 2)
    for r, review in zip(stale, [date(2025, 8, 15), date(2025, 10, 1)]):
        r["access_review_date"] = review
        r["access_granted_date"] = min(r["access_granted_date"], review)

    # PS-04b: 5 unauthorized roles (not in the entitlement matrix), added as an extra row
    # ("role creep"). Reviews are recent, so the only failing sub-rule is D.
    used = set()
    for role, app, access_role in UNAUTHORIZED:
        options = [e for e in employees
                   if e["employee_role"] == role and e["employee_id"] not in fixed | used
                   and e["termination_date"] is None]
        e = rng.choice(options)
        used.add(e["employee_id"])
        granted = random_date(rng, date(2025, 6, 1), date(2026, 9, 30))
        add(e, app, access_role, "ACTIVE", granted,
            recent_review(granted, access_role in PRIVILEGED_ROLES))

    # PS-09: managers attest each active access. EMP-1033 has no attestation (evidence gap).
    attestations, seen = [], set()
    for r in rows:
        key = (r["employee_id"], r["application_name"])
        if (r["access_status"] in RAW_ACTIVE and r["employee_id"] != TERMINATED_EMPLOYEE
                and key not in seen and r["manager_id"]):
            seen.add(key)
            attestations.append({"employee_id": r["employee_id"],
                                 "application_name": r["application_name"],
                                 "attested_by": r["manager_id"],
                                 "attested_date": r["access_review_date"]})

    # Malformed rows -> quarantine.
    template = dict(rows[0])
    rows.append({**template, "access_record_id": ids.next(), "access_granted_date": "2026-02-30"})
    rows.append({**template, "access_record_id": ids.next(), "employee_id": None})
    return rows, attestations


def approver_ids(employees: list[dict]) -> list[str]:
    """Treasury managers approve large payments (second approver, POL-AML-001 §4.2)."""
    return [e["employee_id"] for e in employees
            if e["employee_role"] == "Treasury Manager" and e["employee_id"] != SOD_EMPLOYEE]
