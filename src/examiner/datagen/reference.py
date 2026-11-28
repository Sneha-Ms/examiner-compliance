"""Static reference tables (reference schema).

These are lookups that a real bank keeps in a reference-data system. The generator
writes them straight to Delta (they are not source feeds, so they skip Bronze).
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from .common import FX_RATES, SOD_EMPLOYEE, TERMINATED_EMPLOYEE

# Spark DDL for each reference table (used by 01_generate_data with createDataFrame).
REFERENCE_DDL = {
    "fx_rates": "currency_code STRING, rate_date DATE, rate_to_cad DECIMAL(12,6)",
    "high_risk_countries": "country_code STRING, risk_reason STRING",
    "role_entitlement_matrix": "employee_role STRING, application_name STRING, allowed_access_role STRING",
    "sod_conflict_matrix": "application_name STRING, role_a STRING, role_b STRING, conflict_description STRING",
    "report_calendar": (
        "expected_report_key STRING, report_type STRING, reporting_period STRING, "
        "related_transaction_id STRING, due_date DATE, source_amount DECIMAL(18,2)"
    ),
    "pinned_exception_ids": "control_id STRING, entity_id STRING, period STRING, exception_id STRING",
    "manager_attestations": "employee_id STRING, application_name STRING, attested_by STRING, attested_date DATE",
}

# Synthetic high-risk list for the demo (CTL-TXN-002 sub-rule B). Illustrative only.
HIGH_RISK_COUNTRIES = [
    ("IR", "Synthetic list: FATF call-for-action jurisdiction (illustrative)"),
    ("KP", "Synthetic list: FATF call-for-action jurisdiction (illustrative)"),
    ("MM", "Synthetic list: FATF call-for-action jurisdiction (illustrative)"),
    ("SY", "Synthetic list: sanctions exposure (illustrative)"),
    ("YE", "Synthetic list: conflict zone, weak AML regime (illustrative)"),
]

# Which access roles each job role may hold on each application (CTL-ACC-001 sub-rule D).
# Format: employee_role -> {application_name: [allowed access roles]}
ROLE_ENTITLEMENTS = {
    "Payments Analyst": {
        "PAYMENTS-HUB": ["VIEWER", "PAYMENT_INITIATE", "ADMIN"],  # ADMIN = app admin for senior analysts
        "CORE-BANKING": ["VIEWER"],
        "CRM": ["VIEWER"],
    },
    "Treasury Manager": {
        "PAYMENTS-HUB": ["VIEWER", "PAYMENT_INITIATE", "PAYMENT_APPROVE"],
        "GL-LEDGER": ["VIEWER", "PAYMENT_INITIATE", "PAYMENT_APPROVE"],
        "CORE-BANKING": ["VIEWER"],
    },
    "Teller": {"CORE-BANKING": ["VIEWER", "PAYMENT_INITIATE"], "CRM": ["VIEWER"]},
    "Branch Manager": {"CORE-BANKING": ["VIEWER", "PAYMENT_APPROVE"], "CRM": ["VIEWER", "ADMIN"]},
    "Wealth Advisor": {"CRM": ["VIEWER"], "CORE-BANKING": ["VIEWER"]},
    "Wealth Manager": {"CRM": ["VIEWER", "ADMIN"], "CORE-BANKING": ["VIEWER"]},
    "Developer": {"CORE-BANKING": ["VIEWER"], "PAYMENTS-HUB": ["VIEWER"], "CRM": ["VIEWER"]},
    "Database Administrator": {
        "CORE-BANKING": ["VIEWER", "ADMIN", "DBA"],
        "GL-LEDGER": ["DBA"],
        "PAYMENTS-HUB": ["DBA"],
    },
    "IAM Analyst": {"CORE-BANKING": ["VIEWER", "ADMIN"], "REG-PORTAL": ["VIEWER"], "CRM": ["ADMIN"]},
    "Technology Manager": {"CORE-BANKING": ["VIEWER"], "GL-LEDGER": ["VIEWER"]},
    "Compliance Analyst": {"REG-PORTAL": ["VIEWER"], "GL-LEDGER": ["VIEWER"], "CRM": ["VIEWER"]},
    "Compliance Manager": {"REG-PORTAL": ["VIEWER", "ADMIN"], "GL-LEDGER": ["VIEWER"]},
}

# Pairs of roles that one person must not hold on the same application (CTL-ACC-002).
SOD_CONFLICTS = [
    ("PAYMENTS-HUB", "PAYMENT_INITIATE", "PAYMENT_APPROVE", "Maker can approve own payment"),
    ("GL-LEDGER", "PAYMENT_INITIATE", "PAYMENT_APPROVE", "Maker can approve own journal entry"),
    ("CORE-BANKING", "ADMIN", "DBA", "Can change data and the audit settings that record the change"),
    ("CORE-BANKING", "PAYMENT_INITIATE", "PAYMENT_APPROVE", "Maker can approve own transaction"),
]


def fx_rates() -> list[dict]:
    rows = []
    for currency, by_month in FX_RATES.items():
        for month, rate in by_month.items():
            year, mon = (int(p) for p in month.split("-"))
            rows.append({"currency_code": currency, "rate_date": date(year, mon, 1),
                         "rate_to_cad": Decimal(rate)})
    return rows


def high_risk_countries() -> list[dict]:
    return [{"country_code": c, "risk_reason": r} for c, r in HIGH_RISK_COUNTRIES]


def role_entitlement_matrix() -> list[dict]:
    return [
        {"employee_role": role, "application_name": app, "allowed_access_role": access}
        for role, apps in ROLE_ENTITLEMENTS.items()
        for app, roles in apps.items()
        for access in roles
    ]


def sod_conflict_matrix() -> list[dict]:
    return [
        {"application_name": a, "role_a": r1, "role_b": r2, "conflict_description": d}
        for a, r1, r2, d in SOD_CONFLICTS
    ]


def pinned_exception_ids() -> list[dict]:
    """IDs that the demo depends on (ADR-005). The control engine reuses them."""
    return [
        {"control_id": "CTL-ACC-001", "entity_id": f"{TERMINATED_EMPLOYEE}|PAYMENTS-HUB",
         "period": "2026-11", "exception_id": "EXC-10025"},
        {"control_id": "CTL-ACC-002", "entity_id": f"{SOD_EMPLOYEE}|PAYMENTS-HUB",
         "period": "2026-11", "exception_id": "EXC-10031"},
    ]
