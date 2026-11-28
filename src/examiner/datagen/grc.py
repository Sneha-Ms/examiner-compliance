"""GRC datasets: control_catalogue (7 controls) and compliance_issues (20 issues).

Both are small and written as static tables, so the demo story is fully controlled.

Planted:
- CTL-PRV-001 is inactive (active_flag = N): proves the engine filter.
- PS-07 ISS-301 "Terminated users keep access": target 2026-10-31, IN_PROGRESS,
        validation NOT_STARTED -> 32 days overdue at as_of_date 2026-12-02.
- PS-08 ISS-305: VALIDATED then CLOSED by a human (closed_by = mgr_compliance_01).
In the ACCESS domain, ISS-301 is the only overdue issue.
"""

from __future__ import annotations

from datetime import date

# controls_spec.md §1, column for column.
CONTROL_CATALOGUE = [
    ("CTL-TXN-001", "Large transaction approval", "AML", "HIGH", "SQL_RULE", "0.0010", "DAILY",
     "Payments Operations", "POL-AML-001 §4.2",
     "Obtain retroactive approval; review payment; file report if required", "Y"),
    ("CTL-TXN-002", "Unusual transaction pattern", "AML", "HIGH", "PATTERN_RULE", "0.0020", "DAILY",
     "AML Monitoring Unit", "POL-AML-001 §5.1–5.3",
     "Investigate; decide on STR (human)", "Y"),
    ("CTL-TXN-003", "Dormant-account activity", "AML", "MEDIUM", "SQL_RULE", "0.0050", "DAILY",
     "Retail Banking Ops", "POL-AML-001 §6.1",
     "Contact client; verify identity; hold if needed", "Y"),
    ("CTL-ACC-001", "Access recertification", "ACCESS", "CRITICAL", "SQL_RULE", "0.0100", "MONTHLY",
     "IAM Operations", "POL-ACC-002 §3.1–3.4",
     "Revoke access; complete recertification", "Y"),
    ("CTL-ACC-002", "Segregation of duties", "ACCESS", "HIGH", "SQL_RULE", "0.0000", "MONTHLY",
     "IAM Operations", "POL-ACC-002 §4.1",
     "Remove conflicting role; review past approvals", "Y"),
    ("CTL-REG-001", "Regulatory reporting completeness", "REPORTING", "CRITICAL", "RECON_RULE",
     "0.0000", "MONTHLY", "Regulatory Reporting", "POL-REG-003 §2–5",
     "Submit / approve / correct report; notify regulator if needed (human)", "Y"),
    ("CTL-PRV-001", "Data retention purge check", "PRIVACY", "MEDIUM", "SQL_RULE", "0.0000",
     "QUARTERLY", "Data Privacy Office", "POL-PRV-004 §3", "Purge expired records", "N"),
]
CATALOGUE_COLUMNS = [
    "control_id", "control_name", "control_domain", "severity", "test_type", "threshold",
    "frequency", "control_owner", "policy_reference", "remediation_action", "active_flag",
]

D = date  # short alias for the table below

# issue_id, control_id, title, owner, business_unit, severity, status (raw), opened, target,
# actual_remediation, validation_status (raw), closed_by
ISSUES = [
    ("ISS-301", "CTL-ACC-001", "Terminated users keep access", "IAM Operations", "Treasury Ops",
     "CRITICAL", "IN_PROGRESS", D(2026, 10, 1), D(2026, 10, 31), None, "NOT_STARTED", None),
    ("ISS-302", "CTL-ACC-002", "Payment initiate and approve roles not separated", "IAM Operations",
     "Treasury Ops", "HIGH", "OPEN", D(2026, 11, 5), D(2027, 1, 4), None, "NOT_STARTED", None),
    ("ISS-303", "CTL-TXN-002", "Structuring alerts not reviewed in time", "AML Monitoring Unit",
     "Retail Banking", "HIGH", "In Progress", D(2026, 9, 15), D(2026, 11, 14), None, "Not Started", None),
    ("ISS-304", "CTL-REG-001", "LCTR filed after the deadline", "Regulatory Reporting",
     "Retail Banking", "CRITICAL", "REMEDIATED", D(2026, 10, 20), D(2026, 11, 19), D(2026, 11, 17),
     "IN_PROGRESS", None),
    ("ISS-305", "CTL-TXN-001", "Large wires released without second approval", "Payments Operations",
     "Treasury Ops", "HIGH", "CLOSED", D(2026, 6, 2), D(2026, 8, 1), D(2026, 7, 20), "PASSED",
     "mgr_compliance_01"),
    ("ISS-306", "CTL-TXN-003", "Dormant account reactivated without ID check", "Retail Banking Ops",
     "Retail Banking", "MEDIUM", "IN_PROGRESS", D(2026, 10, 10), D(2027, 1, 8), None, "NOT_STARTED", None),
    ("ISS-307", "CTL-ACC-001", "Privileged access reviews late in Technology", "IAM Operations",
     "Technology", "CRITICAL", "VALIDATED", D(2026, 7, 1), D(2026, 7, 31), D(2026, 7, 28), "PASSED", None),
    ("ISS-308", "CTL-REG-001", "EFTR submitted without second approval", "Regulatory Reporting",
     "Treasury Ops", "CRITICAL", "OPEN", D(2026, 11, 20), D(2026, 12, 20), None, "NOT_STARTED", None),
    ("ISS-309", "CTL-TXN-001", "Missing payment evidence in branch transfers", "Payments Operations",
     "Retail Banking", "HIGH", "Open", D(2026, 11, 25), D(2027, 1, 24), None, "NOT_STARTED", None),
    ("ISS-310", "CTL-ACC-002", "DBA holds application admin on core banking", "IAM Operations",
     "Technology", "HIGH", "IN_PROGRESS", D(2026, 10, 15), D(2026, 12, 14), None, "NOT_STARTED", None),
    ("ISS-311", "CTL-TXN-002", "High-risk country list not updated", "AML Monitoring Unit", "Wealth",
     "HIGH", "CLOSED", D(2026, 4, 10), D(2026, 6, 9), D(2026, 5, 30), "PASSED", "mgr_compliance_02"),
    ("ISS-312", "CTL-REG-001", "OSFI return reconciliation not documented", "Regulatory Reporting",
     "Treasury Ops", "HIGH", "VALIDATED", D(2026, 5, 15), D(2026, 7, 14), D(2026, 7, 1), "PASSED", None),
    ("ISS-313", "CTL-TXN-003", "Dormant flag not refreshed after 12 months", "Retail Banking Ops",
     "Retail Banking", "MEDIUM", "REMEDIATED", D(2026, 8, 1), D(2026, 10, 30), D(2026, 10, 25),
     "IN_PROGRESS", None),
    ("ISS-314", "CTL-ACC-001", "Role entitlement matrix missing new roles", "IAM Operations", "Wealth",
     "HIGH", "OPEN", D(2026, 11, 10), D(2027, 1, 9), None, "NOT_STARTED", None),
    ("ISS-315", "CTL-TXN-001", "Approval limits not set for USD wires", "Payments Operations",
     "Treasury Ops", "HIGH", "CLOSED", D(2026, 3, 2), D(2026, 5, 1), D(2026, 4, 22), "PASSED",
     "mgr_compliance_01"),
    ("ISS-316", "CTL-TXN-002", "Cash deposit alert threshold too high", "AML Monitoring Unit",
     "Retail Banking", "MEDIUM", "OPEN", D(2026, 11, 18), D(2027, 2, 16), None, "NOT_STARTED", None),
    ("ISS-317", "CTL-REG-001", "Report calendar missing EFT reports", "Regulatory Reporting",
     "Compliance", "HIGH", "IN_PROGRESS", D(2026, 10, 5), D(2026, 12, 4), None, "NOT_STARTED", None),
    ("ISS-318", "CTL-ACC-002", "Branch managers approve own teller entries", "IAM Operations",
     "Retail Banking", "HIGH", "CLOSED", D(2026, 2, 14), D(2026, 4, 15), D(2026, 4, 1), "PASSED",
     "mgr_iam_01"),
    ("ISS-319", "CTL-TXN-003", "Dormant account list not sent to fraud team", "Retail Banking Ops",
     "Retail Banking", "LOW", "VALIDATED", D(2026, 6, 20), D(2026, 12, 17), D(2026, 9, 30), "PASSED", None),
    ("ISS-320", "CTL-TXN-001", "Second approver bypass in branch system", "Payments Operations",
     "Retail Banking", "HIGH", "IN_PROGRESS", D(2026, 9, 21), D(2026, 11, 20), None, "NOT_STARTED", None),
]
ISSUE_FIELDS = [
    "issue_id", "control_id", "issue_title", "issue_owner", "business_unit", "severity",
    "issue_status", "opened_date", "target_remediation_date", "actual_remediation_date",
    "validation_status", "closed_by",
]


def control_catalogue() -> list[dict]:
    return [dict(zip(CATALOGUE_COLUMNS, row)) for row in CONTROL_CATALOGUE]


def compliance_issues() -> list[dict]:
    # exception_id is an optional link; these issues pre-date the current exceptions.
    return [{**dict(zip(ISSUE_FIELDS, row)), "exception_id": None} for row in ISSUES]
