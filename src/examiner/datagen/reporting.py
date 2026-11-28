"""regulatory_reporting dataset (~60 reports) + reference.report_calendar.

The calendar lists every report the bank *should* file (ADR-015):
- LCTR: each completed cash transaction >= CAD 10,000, due in 15 calendar days
- EFTR: each completed international EFT/wire >= CAD 10,000, due in 5 business days
- OSFI_LIQUIDITY and OSFI_CAPITAL: one return per month, due 30 days after month end

The 24-hour aggregation rule is covered by CTL-TXN-002 (structuring), not by the calendar.

Every expected report is filed on time, approved and reconciled, except the planted ones:
- PS-06a TXN-50077: LCTR missing
- PS-06b REP-LCTR-0051: due 2026-11-16, submitted 2026-11-20 (4 days late)
- PS-06c REP-EFTR-0033: SUBMITTED, approval PENDING
- PS-06d REP-OSFI-LIQ-2026-11: reported 1,200,000 vs source 1,250,000 (4%)
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from decimal import Decimal

from .common import (
    REPORT_LATE, REPORT_UNAPPROVED, REPORT_UNRECONCILED, TXN_LATE_LCTR, TXN_MISSING_LCTR,
    TXN_UNAPPROVED_EFTR, IdSequence, add_business_days, at, make_rng, money, month_end,
    month_of, random_time, to_cad,
)

REPORT_THRESHOLD_CAD = Decimal("10000")
EFT_TYPES = {"WIRE_IN", "WIRE_OUT", "EFT_IN", "EFT_OUT"}
CASH_TYPES = {"CASH_DEPOSIT", "CASH_WITHDRAWAL"}
COMPLETED = {"COMPLETED", "POSTED"}
LAST_SUBMISSION_DAY = date(2026, 12, 1)  # the reporting extract is dated 2026-12-01


def build_report_calendar(seed: int, clean_txns: list[dict], periods: list[str]) -> list[dict]:
    """One row per expected report."""
    rng = make_rng(seed, "calendar")
    calendar = []
    for t in clean_txns:
        if str(t["status"]).upper() not in COMPLETED:
            continue
        d = t["transaction_timestamp"].date()
        amount_cad = to_cad(t["amount"], t["currency_code"], d)
        if amount_cad < REPORT_THRESHOLD_CAD:
            continue
        if t["transaction_type"] in CASH_TYPES:
            report_type, due = "LCTR", d + timedelta(days=15)
        elif t["transaction_type"] in EFT_TYPES and t["country_code"] != "CA":
            report_type, due = "EFTR", add_business_days(d, 5)
        else:
            continue
        calendar.append({
            "expected_report_key": f"{report_type}|{t['transaction_id']}",
            "report_type": report_type,
            "reporting_period": month_of(d),
            "related_transaction_id": t["transaction_id"],
            "due_date": due,
            "source_amount": amount_cad,
            "_txn_date": d,  # helper for report generation; not written to the table
        })

    # OSFI monthly returns. source_amount = the figure in the source ledger.
    for period in periods:
        due = month_end(period) + timedelta(days=30)
        liquidity = money(rng.uniform(1150000, 1300000))
        if period == "2026-11":
            liquidity = money(1250000)  # PS-06d
        for report_type, amount in (("OSFI_LIQUIDITY", liquidity),
                                    ("OSFI_CAPITAL", money(rng.uniform(4800000, 5200000)))):
            calendar.append({
                "expected_report_key": f"{report_type}|{period}",
                "report_type": report_type,
                "reporting_period": period,
                "related_transaction_id": None,
                "due_date": due,
                "source_amount": amount,
                "_txn_date": month_end(period),
            })
    calendar.sort(key=lambda c: (c["due_date"], c["expected_report_key"]))
    return calendar


def generate_reports(seed: int, calendar: list[dict], clean_txns: list[dict]) -> list[dict]:
    """File one report for each expected report, with the planted defects."""
    rng = make_rng(seed, "reports")
    seq = {
        "LCTR": IdSequence("REP-LCTR-", 1, 4, reserved={51}),
        "EFTR": IdSequence("REP-EFTR-", 1, 4, reserved={33}),
    }
    reports = []
    for c in calendar:
        txn = c["related_transaction_id"]
        if txn == TXN_MISSING_LCTR:
            continue  # PS-06a: never filed

        # Normal case: submitted 1–5 days after the event, before the due date.
        sub_day = min(c["_txn_date"] + timedelta(days=rng.randint(1, 5)), c["due_date"],
                      LAST_SUBMISSION_DAY)
        submitted = at(sub_day, random_time(rng, 9, 17))
        amount = c["source_amount"]
        approval = rng.choice(["APPROVED"] * 9 + ["Approved"])
        status = rng.choice(["SUBMITTED"] * 9 + ["Submitted"])

        if c["report_type"] in seq:
            if txn == TXN_LATE_LCTR:
                report_id, submitted = REPORT_LATE, datetime(2026, 11, 20, 10, 30, 0)  # PS-06b
            elif txn == TXN_UNAPPROVED_EFTR:
                report_id, approval = REPORT_UNAPPROVED, "PENDING"  # PS-06c
            else:
                report_id = seq[c["report_type"]].next()
        else:
            short = "LIQ" if c["report_type"] == "OSFI_LIQUIDITY" else "CAP"
            report_id = f"REP-OSFI-{short}-{c['reporting_period']}"
            submitted = at(min(c["_txn_date"] + timedelta(days=20), LAST_SUBMISSION_DAY),
                           random_time(rng, 9, 17))
            if report_id == REPORT_UNRECONCILED:
                amount = money(1200000)  # PS-06d: 4% below the source figure

        reports.append({
            "report_id": report_id,
            "report_type": c["report_type"],
            "reporting_period": c["reporting_period"],
            "related_transaction_id": txn,
            "reported_amount": amount,
            "submission_status": status,
            "submission_timestamp": submitted,
            "approval_status": approval,
        })

    # Two suspicious transaction reports (STR). Filed by humans after investigation;
    # they are not in the calendar (no fixed deadline, "as soon as practicable").
    for n, period in enumerate(["2026-09", "2026-10"], start=1):
        pool = [t for t in clean_txns if month_of(t["transaction_timestamp"].date()) == period
                and t["transaction_type"] in CASH_TYPES]
        t = rng.choice(pool)
        d = t["transaction_timestamp"].date()
        reports.append({
            "report_id": f"REP-STR-{n:04d}", "report_type": "STR", "reporting_period": period,
            "related_transaction_id": t["transaction_id"],
            "reported_amount": to_cad(t["amount"], t["currency_code"], d),
            "submission_status": "SUBMITTED",
            "submission_timestamp": at(d + timedelta(days=12), random_time(rng, 9, 17)),
            "approval_status": "APPROVED",
        })
    return reports


def calendar_rows(calendar: list[dict]) -> list[dict]:
    """Drop helper fields before writing reference.report_calendar."""
    return [{k: v for k, v in c.items() if not k.startswith("_")} for c in calendar]
