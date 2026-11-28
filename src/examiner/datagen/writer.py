"""Write generated rows as landing files (CSV or JSON lines).

Pure Python, so it works on a local folder (tests) and on a UC Volume
(/Volumes/... is a normal file path on Databricks serverless).

File names are batch IDs: <SOURCE>-<file date>-<seq>, e.g. CORE-20261130-01.json.
Bronze reads the file name back as batch_id, so batch IDs are deterministic.
"""

from __future__ import annotations

import csv
import json
import os
from datetime import date, datetime
from decimal import Decimal

from ..schemas import DATASETS


def format_value(value):
    """Python value -> text as the source system would send it. None stays None."""
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.strftime("%Y-%m-%dT%H:%M:%SZ")  # UTC, ISO 8601
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, Decimal):
        return f"{value:.2f}"
    return str(value)  # already-bad values (e.g. "12,00x") are kept as they are


def write_csv(path: str, rows: list[dict], columns: list[str]) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(columns)
        for row in rows:
            # None -> empty field; Spark reads an empty CSV field as NULL.
            writer.writerow(["" if format_value(row.get(c)) is None else format_value(row.get(c))
                             for c in columns])


def write_jsonl(path: str, rows: list[dict], columns: list[str]) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps({c: format_value(row.get(c)) for c in columns}) + "\n")


def landing_plan(data: dict, drop: int) -> list[tuple[str, str, list[dict]]]:
    """Which files to write for a drop: (dataset, file name, rows).

    Drop 1 = all source datasets + the first transaction file.
    Drop 2 = the second transaction file only (incremental + late + corrections).
    """
    d1 = data["file_dates"]["drop1"]
    d2 = data["file_dates"]["drop2"]
    if drop == 1:
        return [
            ("customer_account", f"CORE-{d1}-01.csv", data["customer_account"]),
            ("employee_access", f"IAM-{d1}-01.csv", data["employee_access"]),
            ("control_catalogue", f"GRC-{d1}-01.csv", data["control_catalogue"]),
            ("compliance_issues", f"GRC-{d2}-01.csv", data["compliance_issues"]),
            ("regulatory_reporting", f"REGRPT-{d2}-01.csv", data["regulatory_reporting"]),
            ("transaction", f"CORE-{d1}-01.json", data["transaction_drop1"]),
        ]
    if drop == 2:
        return [("transaction", f"CORE-{d2}-01.json", data["transaction_drop2"])]
    raise ValueError("drop must be 1 or 2")


def write_landing_files(data: dict, landing_root: str, drop: int) -> list[str]:
    """Write the files of one drop under landing_root/<dataset>/. Returns the paths."""
    written = []
    for dataset, file_name, rows in landing_plan(data, drop):
        spec = DATASETS[dataset]
        path = os.path.join(landing_root, spec["folder"], file_name)
        if spec["file_format"] == "csv":
            write_csv(path, rows, spec["columns"])
        else:
            write_jsonl(path, rows, spec["columns"])
        written.append(path)
    return written
