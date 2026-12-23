"""Data contracts: what each source table must look like, who owns it, and what to check.

Contracts are YAML files in `contracts/`, one per source. They are validated with
pydantic when loaded, so a typo fails fast with a message that names the file.
"""

from __future__ import annotations

from datetime import time
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

from dq_sentinel.config import CONTRACTS_DIR

ColumnType = Literal["text", "integer", "double", "date", "timestamp"]
TableCheckKind = Literal[
    "schema", "freshness", "volume", "balance", "unique", "completeness", "interval"
]
ColumnCheckKind = Literal[
    "not_null",
    "unique",
    "accepted_values",
    "referential",
    "range",
    "distribution",
    "stuck",
    "step",
    "market_limits",
]

DUCKDB_TYPES = {
    "text": "TEXT",
    "integer": "INTEGER",
    "double": "DOUBLE",
    "date": "DATE",
    "timestamp": "TIMESTAMP",
}


class ContractError(ValueError):
    pass


class Check(BaseModel):
    """One check, from a contract. Column checks carry their column."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    kind: str
    table: str
    column: str | None = None
    label: str | None = None
    params: dict[str, Any] = Field(default_factory=dict)

    @property
    def check_id(self) -> str:
        suffix = self.label or self.column
        return f"{self.table}.{self.kind}" + (f".{suffix}" if suffix else "")


class Column(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    type: ColumnType
    description: str
    checks: list[str | dict[str, dict[str, Any]]] = Field(default_factory=list)


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid")

    table: str
    description: str
    grain: str
    owner: str
    steward: str
    files: str
    deadline: time
    scope_column: str | None = None
    columns: list[Column]
    table_checks: list[str | dict[str, dict[str, Any]]] = Field(default_factory=list)

    @field_validator("columns")
    @classmethod
    def _unique_columns(cls, columns: list[Column]) -> list[Column]:
        names = [c.name for c in columns]
        dupes = {n for n in names if names.count(n) > 1}
        if dupes:
            raise ValueError(f"duplicate columns: {sorted(dupes)}")
        return columns

    @model_validator(mode="after")
    def _known_check_kinds(self) -> Contract:
        for c in self.checks():
            allowed = TableCheckKind.__args__ if c.column is None else ColumnCheckKind.__args__
            if c.kind not in allowed:
                where = "table" if c.column is None else f"column {c.column}"
                raise ValueError(f"unknown check '{c.kind}' on {where}")
        return self

    def column(self, name: str) -> Column:
        return next(c for c in self.columns if c.name == name)

    def column_names(self) -> list[str]:
        return [c.name for c in self.columns]

    def checks(self) -> list[Check]:
        out = [_parse(spec, self.table, None) for spec in self.table_checks]
        for col in self.columns:
            out.extend(_parse(spec, self.table, col.name) for spec in col.checks)
        return out


def _parse(spec: str | dict[str, dict[str, Any]], table: str, column: str | None) -> Check:
    if isinstance(spec, str):
        return Check(kind=spec, table=table, column=column)
    if len(spec) != 1:
        raise ValueError(f"a check must have exactly one name, got {list(spec)}")
    ((kind, params),) = spec.items()
    params = dict(params or {})
    label = params.pop("label", None)
    return Check(kind=kind, table=table, column=column, label=label, params=params)


def load_contract(path: Path) -> Contract:
    try:
        return Contract.model_validate(yaml.safe_load(path.read_text()))
    except ValidationError as err:
        raise ContractError(f"{path.name}: {err}") from err


def load_contracts(folder: Path = CONTRACTS_DIR) -> dict[str, Contract]:
    contracts = {}
    for path in sorted(folder.glob("*.yml")):
        contract = load_contract(path)
        contracts[contract.table] = contract
    if not contracts:
        raise ContractError(f"no contracts found in {folder}")
    return contracts
