"""Shared helpers and constants for the synthetic data generator.

All data is synthetic. Planted scenario IDs (controls_spec.md §3) are stable: the demo
and the tests depend on them. Random parts use seed 42, so every run gives the same files.
"""

from __future__ import annotations

import random
from datetime import date, datetime, time, timedelta
from decimal import ROUND_HALF_UP, Decimal

# ----------------------------------------------------------------------------
# Demo dates (match config/environment.yml; generate_all() receives the real values)
# ----------------------------------------------------------------------------
AS_OF = date(2026, 12, 2)
DATA_START = date(2026, 9, 1)
DATA_END = date(2026, 11, 30)
PERIOD_START = date(2026, 11, 1)

# ----------------------------------------------------------------------------
# Planted IDs (controls_spec.md §3). Do not rename.
# ----------------------------------------------------------------------------
TXN_LARGE_NO_APPROVAL = "TXN-50012"            # PS-01
STRUCTURING_CUSTOMER = "CUST-0042"            # PS-02a
STRUCTURING_TXNS = ["TXN-50421", "TXN-50422", "TXN-50423"]
GEO_CUSTOMER, GEO_ACCOUNT, GEO_TXN = "CUST-0077", "ACC-7702", "TXN-50345"   # PS-02b
DORMANT_ACCOUNT, DORMANT_TXN = "ACC-7781", "TXN-50388"                    # PS-03
TERMINATED_EMPLOYEE = "EMP-1033"              # PS-04 -> EXC-10025
SOD_EMPLOYEE = "EMP-2210"                     # PS-05 -> EXC-10031
SOD_OTHER_EMPLOYEES = ["EMP-1052", "EMP-1088"]
TXN_MISSING_LCTR = "TXN-50077"                # PS-06a
TXN_LATE_LCTR, REPORT_LATE = "TXN-50151", "REP-LCTR-0051"        # PS-06b
TXN_UNAPPROVED_EFTR, REPORT_UNAPPROVED = "TXN-50133", "REP-EFTR-0033"  # PS-06c
REPORT_UNRECONCILED = "REP-OSFI-LIQ-2026-11"  # PS-06d
TXN_CORRECTED = "TXN-50090"                   # PS-10: PENDING in drop 1, COMPLETED in drop 2

# Transaction IDs used by planted rows; the random generator skips them.
RESERVED_TXN_NUMBERS = {
    50012, 50077, 50090, 50133, 50151, 50345, 50388, 50421, 50422, 50423,
}

# ----------------------------------------------------------------------------
# FX rates to CAD: one rate per currency per month (reference.fx_rates).
# Silver joins on (currency_code, first day of the transaction month).
# ----------------------------------------------------------------------------
FX_RATES = {
    "CAD": {"2026-09": "1.000000", "2026-10": "1.000000", "2026-11": "1.000000"},
    "USD": {"2026-09": "1.365000", "2026-10": "1.372000", "2026-11": "1.381000"},
    "EUR": {"2026-09": "1.495000", "2026-10": "1.501000", "2026-11": "1.488000"},
    "GBP": {"2026-09": "1.742000", "2026-10": "1.751000", "2026-11": "1.738000"},
}

CENT = Decimal("0.01")


def money(value) -> Decimal:
    """Round to 2 decimals, half up (the same rounding as Spark DECIMAL casts)."""
    return Decimal(str(value)).quantize(CENT, rounding=ROUND_HALF_UP)


def to_cad(amount: Decimal, currency: str, on_date: date) -> Decimal:
    """Convert an amount to CAD with the monthly rate (same logic as Silver)."""
    rate = Decimal(FX_RATES[currency][on_date.strftime("%Y-%m")])
    return money(amount * rate)


def from_cad(amount_cad: Decimal, currency: str, on_date: date) -> Decimal:
    """Inverse of to_cad(), used to create a foreign amount near a CAD target."""
    rate = Decimal(FX_RATES[currency][on_date.strftime("%Y-%m")])
    return money(amount_cad / rate)


# ----------------------------------------------------------------------------
# Random helpers
# ----------------------------------------------------------------------------
def make_rng(seed: int, name: str) -> random.Random:
    """One random generator per module. A change in one module does not move the others."""
    return random.Random(f"{seed}-{name}")


def random_date(rng: random.Random, start: date, end: date) -> date:
    """Uniform random date between start and end (both included)."""
    return start + timedelta(days=rng.randint(0, (end - start).days))


def random_time(rng: random.Random, start_hour: int = 6, end_hour: int = 22) -> time:
    seconds = rng.randint(start_hour * 3600, end_hour * 3600)
    return time(seconds // 3600, (seconds % 3600) // 60, seconds % 60)


def at(d: date, t: time) -> datetime:
    return datetime.combine(d, t)


def add_business_days(d: date, days: int) -> date:
    """Add Mon–Fri days (no holiday calendar in the prototype)."""
    current = d
    while days > 0:
        current += timedelta(days=1)
        if current.weekday() < 5:
            days -= 1
    return current


def month_of(d: date) -> str:
    return d.strftime("%Y-%m")


def month_end(period: str) -> date:
    year, month = (int(p) for p in period.split("-"))
    first_next = date(year + (month == 12), month % 12 + 1, 1)
    return first_next - timedelta(days=1)


class IdSequence:
    """Sequential IDs such as TXN-50001, TXN-50002 ... that skip reserved numbers."""

    def __init__(self, prefix: str, start: int, width: int, reserved: set | None = None):
        self.prefix, self.next_number, self.width = prefix, start, width
        self.reserved = reserved or set()

    def next(self) -> str:
        while self.next_number in self.reserved:
            self.next_number += 1
        value = f"{self.prefix}{self.next_number:0{self.width}d}"
        self.next_number += 1
        return value


# Synthetic names for PII columns (masked later in Gold / governance).
FIRST_NAMES = [
    "Avery", "Jordan", "Riley", "Morgan", "Casey", "Quinn", "Taylor", "Jamie",
    "Rowan", "Parker", "Reese", "Skyler", "Emerson", "Finley", "Hayden", "Kendall",
    "Logan", "Micah", "Noel", "Peyton", "Sasha", "Tatum", "Blake", "Cameron",
    "Dakota", "Ellis", "Harper", "Jules", "Kai", "Remy",
]
LAST_NAMES = [
    "Ashford", "Bellamy", "Calder", "Delacroix", "Ellery", "Fairbanks", "Garnier",
    "Halloway", "Ingram", "Jessup", "Kingsley", "Lindqvist", "Marchetti", "Northcott",
    "Okafor", "Pemberton", "Quintero", "Rousseau", "Sandoval", "Thornbury", "Underhill",
    "Valcourt", "Whitlock", "Yardley", "Zielinski", "Abernathy", "Brightwater",
    "Castellano", "Duquette", "Everly",
]


def random_name(rng: random.Random) -> tuple[str, str]:
    return rng.choice(FIRST_NAMES), rng.choice(LAST_NAMES)


def ddl_columns(ddl: str) -> list[str]:
    """'a STRING, b DECIMAL(18,2), c MAP<STRING, STRING>' -> ['a', 'b', 'c'].

    Commas inside (...) or <...> are part of a type, not a column separator.
    """
    depth, parts, current = 0, [], ""
    for ch in ddl:
        depth += ch in "(<"
        depth -= ch in ")>"
        if ch == "," and depth == 0:
            parts.append(current)
            current = ""
        else:
            current += ch
    parts.append(current)
    return [p.strip().split()[0] for p in parts if p.strip()]


def to_tuples(rows: list[dict], ddl: str) -> list[tuple]:
    """Dict rows -> tuples in DDL column order, for spark.createDataFrame(rows, ddl)."""
    cols = ddl_columns(ddl)
    return [tuple(r.get(c) for c in cols) for r in rows]
