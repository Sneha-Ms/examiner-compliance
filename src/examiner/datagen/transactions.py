"""transaction dataset (~5,000 rows, 2026-09-01 → 2026-11-30) in 2 JSON file drops.

Random activity is "clean" by design, so only the planted rows break the controls:
- every transaction >= CAD 9,000 gets an approval and an evidence document
- random cash deposits never fall in the structuring band 9,000–9,999.99
- random counterparties are never in the high-risk country list
- random activity only uses ACTIVE accounts (no dormant-account activity)

Planted (controls_spec.md §3): PS-01, PS-02a, PS-02b, PS-03, PS-06a/b/c (source rows), PS-10.

Drops:
- drop 1 (file date 2026-11-30): almost everything + ~2% exact duplicates + ~1% malformed rows
- drop 2 (file date 2026-12-01): 25 late arrivals dated 2026-11-29/30, the corrected
  TXN-50090 (PENDING -> COMPLETED), 10 re-sent exact duplicates and 5 malformed rows
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from decimal import Decimal

from .common import (
    DORMANT_ACCOUNT, DORMANT_TXN, GEO_ACCOUNT, GEO_CUSTOMER, GEO_TXN,
    RESERVED_TXN_NUMBERS, STRUCTURING_CUSTOMER, STRUCTURING_TXNS, TXN_CORRECTED,
    TXN_LARGE_NO_APPROVAL, TXN_LATE_LCTR, TXN_MISSING_LCTR, TXN_UNAPPROVED_EFTR,
    IdSequence, at, from_cad, make_rng, money, random_time, to_cad,
)

APPROVAL_LIMIT_CAD = Decimal("9000")  # generator gives approvals above this (control limit is 10,000)

TYPE_WEIGHTS = {
    "CARD": 34, "TRANSFER": 15, "EFT_IN": 10, "EFT_OUT": 10,
    "CASH_DEPOSIT": 12, "CASH_WITHDRAWAL": 11, "WIRE_IN": 4, "WIRE_OUT": 4,
}
SOURCE_SYSTEM = {"CARD": "CARDS", "WIRE_IN": "SWIFT", "WIRE_OUT": "SWIFT"}  # default CORE_BANKING
FOREIGN = {"US": "USD", "GB": "GBP", "FR": "EUR", "DE": "EUR", "MX": "USD", "JP": "USD"}

# How the source sends a COMPLETED status (Silver maps all of these to COMPLETED).
RAW_COMPLETED = ["COMPLETED"] * 23 + ["completed", "Posted"]


def _amount_cad(rng, tx_type: str) -> Decimal:
    """Random amount in CAD terms. Large bands start at 10,500 to stay clear of the limit."""
    r = rng.random()
    if tx_type == "CARD":
        return money(rng.uniform(5, 600))
    if tx_type == "CASH_DEPOSIT":  # never in the 9,000–9,999.99 structuring band
        if r < 0.80:
            return money(rng.uniform(20, 3000))
        if r < 0.985:
            return money(rng.uniform(3000, 8900))
        return money(rng.uniform(10500, 30000))
    if tx_type == "CASH_WITHDRAWAL":
        return money(rng.uniform(20, 2000)) if r < 0.99 else money(rng.uniform(10500, 20000))
    if tx_type in ("WIRE_IN", "WIRE_OUT"):
        return money(rng.uniform(1000, 8500)) if r < 0.87 else money(rng.uniform(10500, 120000))
    # TRANSFER, EFT_IN, EFT_OUT
    return money(rng.uniform(50, 8000)) if r < 0.97 else money(rng.uniform(10500, 60000))


def _channel(rng, tx_type: str) -> str:
    if tx_type.startswith("CASH"):
        return rng.choice(["BRANCH", "ATM"])
    if tx_type.startswith("WIRE"):
        return "WIRE"
    return rng.choice(["ONLINE", "MOBILE"])


def _country(rng, tx_type: str) -> str:
    if tx_type.startswith("WIRE"):
        return "CA" if rng.random() < 0.45 else rng.choice(list(FOREIGN))
    if tx_type.startswith("EFT"):
        return "CA" if rng.random() < 0.90 else rng.choice(list(FOREIGN))
    if tx_type == "CARD":
        return "CA" if rng.random() < 0.95 else "US"
    return "CA"


def _txn(txn_id, account, ts: datetime, tx_type, amount: Decimal, currency, country,
         channel, status, approval=None, approver=None, evidence=None) -> dict:
    return {
        "transaction_id": txn_id,
        "customer_id": account["customer_id"],
        "account_id": account["account_id"],
        "transaction_timestamp": ts,
        "transaction_type": tx_type,
        "amount": amount,
        "currency_code": currency,
        "country_code": country,
        "channel": channel,
        "status": status,
        "source_system": SOURCE_SYSTEM.get(tx_type, "CORE_BANKING"),
        "approval_id": approval,
        "approver_employee_id": approver,
        "evidence_id": evidence,
    }


def generate_transactions(seed: int, accounts: list[dict], approvers: list[str],
                          start: date, end: date) -> dict:
    """Return {'clean', 'drop1', 'drop2', 'late_ids', 'malformed_ids'}.

    clean: one final row per transaction_id (what Silver should end up with).
    """
    rng = make_rng(seed, "transactions")
    txn_ids = IdSequence("TXN-", 50001, 5, reserved=RESERVED_TXN_NUMBERS)
    approval_ids = IdSequence("APR-", 300001, 6)
    evidence_ids = IdSequence("DOC-", 700001, 6)
    by_id = {a["account_id"]: a for a in accounts}
    active = [a for a in accounts if a["status"] == "ACTIVE"]
    first_active = {}
    for a in active:
        first_active.setdefault(a["customer_id"], a)

    def approval():
        return approval_ids.next(), rng.choice(approvers), evidence_ids.next()

    clean = []

    # ---- Random daily activity --------------------------------------------
    types, weights = list(TYPE_WEIGHTS), list(TYPE_WEIGHTS.values())
    day = start
    while day <= end:
        for _ in range(rng.randint(48, 62)):
            account = rng.choice(active)
            tx_type = rng.choices(types, weights=weights)[0]
            country = _country(rng, tx_type)
            currency = FOREIGN.get(country, "CAD") if rng.random() < 0.7 else "CAD"
            if tx_type.startswith("CASH"):
                currency = "CAD"
            amount = from_cad(_amount_cad(rng, tx_type), currency, day)
            amount_cad = to_cad(amount, currency, day)

            r = rng.random()
            status = "REVERSED" if r < 0.02 else "FAILED" if r < 0.04 else rng.choice(RAW_COMPLETED)
            if day >= end - timedelta(days=2) and rng.random() < 0.10:
                status = "PENDING"

            apr = approval() if amount_cad >= APPROVAL_LIMIT_CAD else (None, None, None)
            clean.append(_txn(txn_ids.next(), account, at(day, random_time(rng)), tx_type,
                              amount, currency, country, _channel(rng, tx_type), status, *apr))
        day += timedelta(days=1)

    # ---- Planted scenarios (fixed IDs, CAD amounts so amount_cad is exact) ----
    exclude = {STRUCTURING_CUSTOMER, GEO_CUSTOMER}
    plain = [a for a in active if a["customer_id"] not in exclude]

    # PS-01: 25,000 wire released with no second approval.
    _, _, doc = approval()
    clean.append(_txn(TXN_LARGE_NO_APPROVAL, plain[10], datetime(2026, 11, 3, 15, 42, 10),
                      "WIRE_OUT", money(25000), "CAD", "CA", "WIRE", "COMPLETED",
                      None, None, doc))
    # PS-01: about 14 more large domestic payments with no approval (10) or no evidence (4).
    for n in range(14):
        acc = rng.choice(plain)
        ts = at(date(2026, 11, rng.randint(2, 27)), random_time(rng, 8, 18))
        tx_type = rng.choice(["TRANSFER", "EFT_OUT"])
        apr_id, approver, doc = approval()
        if n < 10:
            apr_id, approver = None, None
        else:
            doc = None
        clean.append(_txn(txn_ids.next(), acc, ts, tx_type, money(rng.uniform(10500, 60000)),
                          "CAD", "CA", rng.choice(["ONLINE", "BRANCH"]), "COMPLETED",
                          apr_id, approver, doc))

    # PS-02a: structuring by CUST-0042: 3 cash deposits just under 10,000 within 6 hours.
    acc42 = first_active[STRUCTURING_CUSTOMER]
    for txn_id, amount, hh, mm in zip(STRUCTURING_TXNS, [9500, 9800, 9700], [10, 12, 15], [5, 40, 55]):
        clean.append(_txn(txn_id, acc42, datetime(2026, 11, 12, hh, mm, 0), "CASH_DEPOSIT",
                          money(amount), "CAD", "CA", "BRANCH", "COMPLETED"))

    # PS-02b: 47,500 wire to a high-risk country (IR). Approved, so only the AML rule fires.
    clean.append(_txn(GEO_TXN, by_id[GEO_ACCOUNT], datetime(2026, 11, 21, 14, 10, 0), "WIRE_OUT",
                      money(47500), "CAD", "IR", "WIRE", "COMPLETED", *approval()))

    # PS-03: 40,000 online withdrawal from dormant ACC-7781 (CUST-0042), at 02:14.
    clean.append(_txn(DORMANT_TXN, by_id[DORMANT_ACCOUNT], datetime(2026, 11, 18, 2, 14, 0),
                      "EFT_OUT", money(40000), "CAD", "CA", "ONLINE", "COMPLETED", *approval()))

    # PS-06a: 12,000 cash deposit; the LCTR is never filed.
    clean.append(_txn(TXN_MISSING_LCTR, plain[20], datetime(2026, 11, 3, 11, 20, 0), "CASH_DEPOSIT",
                      money(12000), "CAD", "CA", "BRANCH", "COMPLETED", *approval()))
    # PS-06b: 15,000 cash deposit on 2026-11-01; its LCTR (REP-LCTR-0051) is filed late.
    clean.append(_txn(TXN_LATE_LCTR, plain[30], datetime(2026, 11, 1, 13, 30, 0), "CASH_DEPOSIT",
                      money(15000), "CAD", "CA", "BRANCH", "COMPLETED", *approval()))
    # PS-06c: 18,000 international wire; its EFTR (REP-EFTR-0033) is submitted unapproved.
    clean.append(_txn(TXN_UNAPPROVED_EFTR, plain[40], datetime(2026, 11, 10, 16, 0, 0), "WIRE_OUT",
                      money(18000), "CAD", "US", "WIRE", "COMPLETED", *approval()))

    # PS-10: TXN-50090 is PENDING in drop 1, COMPLETED in drop 2 (latest wins in Silver).
    corrected = _txn(TXN_CORRECTED, plain[50], datetime(2026, 11, 27, 9, 15, 0), "TRANSFER",
                     money(3250), "CAD", "CA", "ONLINE", "COMPLETED")
    clean.append(corrected)

    # Orphans: 3 card payments on accounts that are not in customer_account.
    for n in range(3):
        ghost = {"customer_id": f"CUST-990{n + 1}", "account_id": f"ACC-990{n + 1}"}
        clean.append(_txn(txn_ids.next(), ghost, at(date(2026, 11, 5 + n), random_time(rng)),
                          "CARD", money(rng.uniform(20, 400)), "CAD", "CA", "ONLINE", "COMPLETED"))

    clean.sort(key=lambda t: t["transaction_timestamp"])

    # ---- Late arrivals: 25 small transactions from 2026-11-29/30 arrive only in drop 2.
    # (No approval = below CAD 9,000. No planted row is dated 2026-11-29/30.)
    late_pool = [t for t in clean
                 if t["transaction_timestamp"].date() >= end - timedelta(days=1)
                 and t["approval_id"] is None and t["status"] != "PENDING"]
    late = rng.sample(late_pool, 25)
    late_ids = {t["transaction_id"] for t in late}

    drop1 = [t for t in clean if t["transaction_id"] not in late_ids]
    drop1 = [{**t, "status": "PENDING"} if t["transaction_id"] == TXN_CORRECTED else t for t in drop1]

    # ---- Exact duplicates: ~2% of drop 1 rows are sent twice in the same file.
    dup_rows = rng.sample(drop1, round(len(clean) * 0.02))
    drop1 = drop1 + [dict(t) for t in dup_rows]
    drop1.sort(key=lambda t: t["transaction_timestamp"])

    # ---- Malformed rows: ~1% (bad amount, impossible date, missing ID or amount).
    bad_ids = IdSequence("TXN-", 59001, 5)
    malformed = []
    for n in range(50):
        base = dict(rng.choice(clean))
        base["transaction_id"] = bad_ids.next()
        kind = n % 4
        if kind == 0:
            base["amount"] = "12,00x"
        elif kind == 1:
            base["transaction_timestamp"] = "2026-13-45T10:00:00Z"
        elif kind == 2:
            base["transaction_id"] = None
        else:
            base["amount"] = None
        malformed.append(base)
    malformed_ids = [m["transaction_id"] for m in malformed if m["transaction_id"]]

    # ---- Drop 2: late arrivals + correction + 10 re-sent duplicates + 5 malformed.
    resent = rng.sample([t for t in drop1 if t["transaction_id"] != TXN_CORRECTED], 10)
    drop2 = late + [corrected] + [dict(t) for t in resent] + malformed[45:]
    drop1 = drop1 + malformed[:45]

    return {"clean": clean, "drop1": drop1, "drop2": drop2,
            "late_ids": sorted(late_ids), "malformed_ids": malformed_ids}
