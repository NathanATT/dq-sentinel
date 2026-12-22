"""Land one business day's files into staging, and log when each one arrived.

The daily run for business date D starts at 10:00 on D+1. Files are due by 06:00.
A file that arrives between the two is late but still loaded. A file that has not
arrived by the run is missing. A file whose header lacks a column staging needs
cannot be loaded either; the schema check reports it.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path

import duckdb
import pandas as pd

from dq_sentinel.config import THRESHOLDS
from dq_sentinel.generate.files import expected_file_names

# Staging columns per source, with the type each raw text column is cast to.
STAGING: dict[str, dict[str, str]] = {
    "pos_sales": {
        "line_id": "TEXT",
        "order_id": "TEXT",
        "store_id": "TEXT",
        "business_date": "DATE",
        "sale_ts": "TIMESTAMP",
        "product_id": "TEXT",
        "qty": "INTEGER",
        "unit_price_cents": "INTEGER",
    },
    "deliveries": {
        "delivery_line_id": "TEXT",
        "delivery_id": "TEXT",
        "store_id": "TEXT",
        "supplier_id": "TEXT",
        "ingredient_id": "TEXT",
        "qty": "DOUBLE",
        "unit": "TEXT",
        "unit_cost_cents": "INTEGER",
        "delivery_date": "DATE",
    },
    "stock_counts": {
        "store_id": "TEXT",
        "count_date": "DATE",
        "ingredient_id": "TEXT",
        "on_hand_qty": "DOUBLE",
        "unit": "TEXT",
    },
    "waste_log": {
        "waste_id": "TEXT",
        "store_id": "TEXT",
        "waste_date": "DATE",
        "ingredient_id": "TEXT",
        "qty": "DOUBLE",
        "unit": "TEXT",
        "reason": "TEXT",
    },
}

# Columns that only feed `business_date` in staging.
DATE_COLUMNS = {"business_date", "delivery_date", "count_date", "waste_date"}


@dataclass
class LandedFile:
    business_date: date
    file: str
    source: str
    store_id: str | None
    landed_at: datetime | None
    status: str  # on_time, late or missing
    loaded: bool
    columns: list[str]
    row_count: int
    note: str = ""


def source_of(file: str) -> tuple[str, str | None]:
    if file.startswith("pos_sales_"):
        return "pos_sales", file.removeprefix("pos_sales_").removesuffix(".csv")
    return file.removesuffix(".csv"), None


def read_manifest(data_dir: Path) -> pd.DataFrame:
    m = pd.read_csv(data_dir / "landing_manifest.csv", parse_dates=["landed_at"])
    m["business_date"] = pd.to_datetime(m["business_date"]).dt.date
    return m


def arrival_status(day: date, landed_at: datetime | None) -> str:
    deadline = datetime.combine(day + timedelta(days=1), THRESHOLDS.file_deadline)
    run_at = datetime.combine(day + timedelta(days=1), THRESHOLDS.run_time)
    if landed_at is None or landed_at > run_at:
        return "missing"
    return "on_time" if landed_at <= deadline else "late"


def land_day(
    con: duckdb.DuckDBPyConnection, data_dir: Path, day: date, manifest: pd.DataFrame
) -> list[LandedFile]:
    todays = manifest[manifest["business_date"] == day].set_index("file")["landed_at"]
    results = []
    for file in expected_file_names():
        source, store_id = source_of(file)
        landed_at = todays.get(file)
        landed_at = None if landed_at is None or pd.isna(landed_at) else landed_at.to_pydatetime()
        status = arrival_status(day, landed_at)
        result = LandedFile(day, file, source, store_id, landed_at, status, False, [], 0)
        if status != "missing":
            _load_file(con, data_dir / "landing" / day.isoformat() / file, day, result)
        results.append(result)
        con.execute(
            "INSERT INTO landing_log VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [
                day,
                file,
                source,
                store_id,
                result.landed_at,
                result.status,
                result.loaded,
                ",".join(result.columns),
                result.row_count,
                result.note,
            ],
        )
    return results


def _load_file(con: duckdb.DuckDBPyConnection, path: Path, day: date, result: LandedFile) -> None:
    raw = f"read_csv('{path}', all_varchar=true, header=true)"
    result.columns = [row[0] for row in con.execute(f"DESCRIBE SELECT * FROM {raw}").fetchall()]
    result.row_count = con.execute(f"SELECT count(*) FROM {raw}").fetchone()[0]
    wanted = STAGING[result.source]
    missing = [c for c in wanted if c not in result.columns]
    if missing:
        result.note = "missing columns: " + ", ".join(missing)
        return
    select = ", ".join(
        f"TRY_CAST({col} AS {typ}) AS {col}"
        for col, typ in wanted.items()
        if col not in DATE_COLUMNS
    )
    columns = ", ".join(c for c in wanted if c not in DATE_COLUMNS)
    con.execute(
        f"INSERT INTO stg_{result.source} (business_date, {columns}, file) "
        f"SELECT ?::DATE, {select}, ? FROM {raw}",
        [day, result.file],
    )
    result.loaded = True
