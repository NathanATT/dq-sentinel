"""What a check gets to look at, and what it gives back."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import date

import duckdb

from dq_sentinel.contracts import Check, Contract
from dq_sentinel.generate.reference import STORES
from dq_sentinel.pipeline.land import LandedFile

ALL = "ALL"
STORE_IDS = [s for s, *_ in STORES]
STATUS_ORDER = {"pass": 0, "skip": 0, "warn": 1, "fail": 2}


@dataclass
class CheckResult:
    run_date: date
    check_id: str
    source: str
    kind: str
    scope: str  # a store id, or ALL for a file shared by every store
    status: str  # pass, warn, fail or skip
    observed: float | None = None
    expected: str = ""
    failed_rows: int = 0
    total_rows: int = 0
    message: str = ""
    sample: list[dict] = field(default_factory=list)

    def as_row(self) -> list[object]:
        return [
            self.run_date,
            self.check_id,
            self.source,
            self.kind,
            self.scope,
            self.status,
            self.observed,
            self.expected,
            self.failed_rows,
            self.total_rows,
            self.message,
            json.dumps(self.sample, default=str),
        ]


@dataclass
class Context:
    con: duckdb.DuckDBPyConnection
    day: date
    contracts: dict[str, Contract]
    landed: list[LandedFile]
    day_index: int = 0  # days since the first business date

    def files_for(self, source: str) -> list[LandedFile]:
        return [f for f in self.landed if f.source == source]

    def loaded_stores(self, source: str) -> list[str]:
        """Stores whose data for this source made it into staging today."""
        stores: list[str] = []
        for f in self.files_for(source):
            if f.loaded:
                stores.extend([f.store_id] if f.store_id else STORE_IDS)
        return sorted(set(stores))

    def result(self, check: Check, scope: str, status: str, **kw) -> CheckResult:
        return CheckResult(self.day, check.check_id, check.table, check.kind, scope, status, **kw)


def staging(table: str) -> str:
    return f"stg_{table}"


def worst(statuses: list[str]) -> str:
    return max(statuses, key=lambda s: STATUS_ORDER[s]) if statuses else "pass"


def sample_rows(
    con: duckdb.DuckDBPyConnection, sql: str, params: list[object], limit: int = 5
) -> list[dict]:
    """Up to `limit` rows behind a failure, in a stable order."""
    df = con.execute(f"SELECT * FROM ({sql}) ORDER BY ALL LIMIT {limit}", params).df()
    df = df.drop(columns=[c for c in ("file", "business_date") if c in df.columns])
    return json.loads(df.to_json(orient="records", date_format="iso"))
