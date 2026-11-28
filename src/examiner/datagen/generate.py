"""generate_all(): build every synthetic dataset in memory, in dependency order.

Order: customers -> employees/access -> transactions (need accounts + approvers)
-> report calendar and reports (need transactions) -> GRC -> reference -> ML training set.
"""

from __future__ import annotations

from datetime import date, timedelta

from . import access, customers, grc, reference, reporting, training, transactions
from .common import month_of


def generate_all(seed: int = 42, data_start: date = date(2026, 9, 1),
                 data_end: date = date(2026, 11, 30)) -> dict:
    accounts_rows, accounts = customers.generate_customers(seed)
    employees = access.generate_employees(seed)
    access_rows, attestations = access.generate_access(seed, employees)

    txns = transactions.generate_transactions(
        seed, accounts, access.approver_ids(employees), data_start, data_end)

    periods = sorted({month_of(data_start + timedelta(days=n))
                      for n in range((data_end - data_start).days + 1)})
    calendar = reporting.build_report_calendar(seed, txns["clean"], periods)
    reports = reporting.generate_reports(seed, calendar, txns["clean"])

    return {
        # Landing files (source feeds -> Bronze)
        "customer_account": accounts_rows,
        "employee_access": access_rows,
        "regulatory_reporting": reports,
        "control_catalogue": grc.control_catalogue(),
        "compliance_issues": grc.compliance_issues(),
        "transaction_drop1": txns["drop1"],
        "transaction_drop2": txns["drop2"],
        # File dates used in the batch IDs: drop 1 = last data day, drop 2 = next day.
        "file_dates": {"drop1": data_end.strftime("%Y%m%d"),
                       "drop2": (data_end + timedelta(days=1)).strftime("%Y%m%d")},
        # Reference tables (written straight to Delta)
        "reference": {
            "fx_rates": reference.fx_rates(),
            "high_risk_countries": reference.high_risk_countries(),
            "role_entitlement_matrix": reference.role_entitlement_matrix(),
            "sod_conflict_matrix": reference.sod_conflict_matrix(),
            "report_calendar": reporting.calendar_rows(calendar),
            "pinned_exception_ids": reference.pinned_exception_ids(),
            "manager_attestations": attestations,
        },
        # ML training data (ml.exception_training_set)
        "exception_training_set": training.generate_training_set(seed),
        # Ground truth for tests and summaries (not written anywhere)
        "truth": {
            "accounts": accounts,
            "employees": employees,
            "transactions_clean": txns["clean"],
            "late_ids": txns["late_ids"],
            "malformed_ids": txns["malformed_ids"],
        },
    }
