"""Run the checks that the contracts ask for."""

from __future__ import annotations

from collections.abc import Callable

from dq_sentinel.checks import balance, statistical, structural, values
from dq_sentinel.checks.base import CheckResult, Context

CheckFn = Callable[[Context, object], list[CheckResult]]

REGISTRY: dict[str, CheckFn] = {
    "schema": structural.schema,
    "not_null": structural.not_null,
    "unique": structural.unique,
    "accepted_values": structural.accepted_values,
    "freshness": values.freshness,
    "referential": values.referential,
    "range": values.range_,
    "volume": statistical.volume,
    "distribution": statistical.distribution,
    "balance": balance.balance,
}


def run_checks(ctx: Context) -> list[CheckResult]:
    results: list[CheckResult] = []
    for contract in ctx.contracts.values():
        for check in contract.checks():
            fn = REGISTRY.get(check.kind)
            if fn is not None:
                results.extend(fn(ctx, check))
    return results


def save_results(ctx: Context, results: list[CheckResult]) -> None:
    if results:
        ctx.con.executemany(
            "INSERT INTO check_result VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [r.as_row() for r in results],
        )
