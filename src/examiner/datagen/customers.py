"""customer_account dataset (~200 customers, ~300 accounts).

Planted:
- CUST-0042 owns ACC-7781, DORMANT since 2024-06 (PS-03) and an active account (PS-02a).
- CUST-0077 owns ACC-7702, an active business account (PS-02b).
- 3 accounts are 'A' (active) in the source but have no activity for > 365 days,
  so Silver derives DORMANT (business rule demo).
- 2 malformed rows (impossible dates) go to quarantine in Bronze.
"""

from __future__ import annotations

from datetime import date

from .common import (
    DORMANT_ACCOUNT, GEO_ACCOUNT, GEO_CUSTOMER, STRUCTURING_CUSTOMER,
    IdSequence, make_rng, random_date, random_name,
)

N_CUSTOMERS = 200
PRODUCTS = ["CHEQUING", "SAVINGS", "BUSINESS", "INVESTMENT"]

# The source system uses mixed codes for the same status; Silver standardizes them.
RAW_STATUS = {
    "ACTIVE": ["A", "ACTIVE", "Active"],
    "DORMANT": ["D", "DORMANT", "Dormant"],
    "CLOSED": ["C", "CLOSED", "Closed"],
}


def generate_customers(seed: int) -> tuple[list[dict], list[dict]]:
    """Return (file_rows, accounts).

    file_rows: rows for the landing CSV (includes 2 malformed rows).
    accounts:  clean account list with the *effective* status, used by the
               transaction generator (random activity goes to ACTIVE accounts only).
    """
    rng = make_rng(seed, "customers")
    account_ids = IdSequence("ACC-", 7001, 4)
    rows, accounts = [], []

    def add_account(customer: dict, account_id: str, status: str, product: str,
                    open_date: date, last_activity: date, close_date=None, raw_status=None):
        rows.append({
            **customer,
            "account_id": account_id,
            "account_status": raw_status or rng.choice(RAW_STATUS[status]),
            "account_open_date": open_date,
            "account_close_date": close_date,
            "product_type": product,
            "last_customer_activity_date": last_activity,
        })
        accounts.append({"account_id": account_id, "customer_id": customer["customer_id"],
                         "status": status})

    for i in range(1, N_CUSTOMERS + 1):
        customer_id = f"CUST-{i:04d}"
        first, last = random_name(rng)
        customer = {
            "customer_id": customer_id,
            "customer_name": f"{first} {last}",
            "date_of_birth": random_date(rng, date(1950, 1, 1), date(2002, 12, 31)),
            "email": f"{first}.{last}{i}@example.com".lower(),
            "risk_rating": rng.choices(["LOW", "MEDIUM", "HIGH"], weights=[60, 30, 10])[0],
            "country_code": "CA" if rng.random() < 0.92 else "US",
        }
        planted = customer_id in (STRUCTURING_CUSTOMER, GEO_CUSTOMER)
        if customer_id == STRUCTURING_CUSTOMER:
            customer["risk_rating"] = "MEDIUM"
            customer["country_code"] = "CA"
        if customer_id == GEO_CUSTOMER:
            customer["risk_rating"] = "HIGH"
            customer["country_code"] = "CA"

        n_accounts = 1 if planted else rng.choice([1, 2])
        for _ in range(n_accounts):
            r = 1.0 if planted else rng.random()  # planted customers keep an ACTIVE account
            if r < 0.06:
                open_date = random_date(rng, date(2015, 1, 1), date(2023, 12, 31))
                close = random_date(rng, date(2024, 1, 1), date(2026, 8, 31))
                add_account(customer, account_ids.next(), "CLOSED", rng.choice(PRODUCTS),
                            open_date, close, close_date=close)
            elif r < 0.14:
                # No customer activity for 14+ months -> DORMANT in the source.
                open_date = random_date(rng, date(2015, 1, 1), date(2022, 12, 31))
                last_act = random_date(rng, date(2023, 1, 1), date(2025, 9, 30))
                add_account(customer, account_ids.next(), "DORMANT", rng.choice(PRODUCTS),
                            open_date, last_act)
            else:
                open_date = random_date(rng, date(2015, 1, 1), date(2026, 6, 30))
                last_act = random_date(rng, date(2026, 10, 1), date(2026, 11, 30))
                add_account(customer, account_ids.next(), "ACTIVE", rng.choice(PRODUCTS),
                            open_date, last_act)

        # Planted accounts with fixed IDs.
        if customer_id == STRUCTURING_CUSTOMER:
            add_account(customer, DORMANT_ACCOUNT, "DORMANT", "SAVINGS",
                        date(2019, 3, 11), date(2024, 6, 14), raw_status="D")
        if customer_id == GEO_CUSTOMER:
            add_account(customer, GEO_ACCOUNT, "ACTIVE", "BUSINESS",
                        date(2021, 5, 20), date(2026, 11, 21), raw_status="ACTIVE")

    # Business rule demo: 3 accounts are 'A' in the source but inactive > 365 days.
    # Silver derives DORMANT. The transaction generator treats them as dormant (no activity).
    candidates = [a for a in accounts if a["status"] == "ACTIVE"
                  and a["customer_id"] not in (STRUCTURING_CUSTOMER, GEO_CUSTOMER)]
    for acc in rng.sample(candidates, 3):
        row = next(r for r in rows if r["account_id"] == acc["account_id"])
        row["account_status"] = "A"
        row["last_customer_activity_date"] = random_date(rng, date(2025, 3, 1), date(2025, 8, 31))
        acc["status"] = "DORMANT"

    # Malformed rows (PS-10 style data-quality defects): impossible dates.
    template = dict(rows[0])
    rows.append({**template, "customer_id": "CUST-0201", "account_id": "ACC-7990",
                 "account_open_date": "2025-02-30"})
    rows.append({**template, "customer_id": "CUST-0202", "account_id": "ACC-7991",
                 "date_of_birth": "1988-13-01"})
    return rows, accounts
