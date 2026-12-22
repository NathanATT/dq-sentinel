"""Checks on the shape of the data: schema, not null, unique and accepted values."""

from __future__ import annotations

from dq_sentinel.checks.base import ALL, CheckResult, Context, sample_rows, staging
from dq_sentinel.config import THRESHOLDS
from dq_sentinel.contracts import Check


def schema(ctx: Context, check: Check) -> list[CheckResult]:
    """Every column in the contract is in the file's header."""
    wanted = ctx.contracts[check.table].column_names()
    out = []
    for f in ctx.files_for(check.table):
        scope = f.store_id or ALL
        if f.status == "missing":
            out.append(ctx.result(check, scope, "skip", message=f"{f.file} has not arrived."))
            continue
        missing = [c for c in wanted if c not in f.columns]
        extra = [c for c in f.columns if c not in wanted]
        if missing:
            text = f"{f.file} is missing column {', '.join(missing)}"
            text += f" (found {', '.join(extra)} instead)." if extra else "."
            status = "fail"
        elif extra:
            text, status = f"{f.file} has unexpected column {', '.join(extra)}.", "warn"
        else:
            text, status = f"{f.file} has the expected columns.", "pass"
        out.append(
            ctx.result(
                check,
                scope,
                status,
                observed=float(len(missing)),
                expected=", ".join(wanted),
                failed_rows=f.row_count if missing else 0,
                total_rows=f.row_count,
                message=text,
            )
        )
    return out


def _per_store(ctx: Context, check: Check, bad_sql: str, params: list[object]):
    """Run a 'count bad rows' query per store for today's staging rows."""
    table = staging(check.table)
    rows = ctx.con.execute(
        f"""
        SELECT store_id, count(*) AS total, count(*) FILTER (WHERE {bad_sql}) AS bad
        FROM {table} WHERE business_date = ? GROUP BY store_id
        """,
        [*params, ctx.day],
    ).fetchall()
    found = {store: (total, bad) for store, total, bad in rows}
    return [(s, *found.get(s, (0, 0))) for s in ctx.loaded_stores(check.table)]


def _row_share_status(bad: int, total: int) -> str:
    if bad == 0:
        return "pass"
    return "fail" if total == 0 or bad / total > THRESHOLDS.row_share_fail else "warn"


def not_null(ctx: Context, check: Check) -> list[CheckResult]:
    col = check.column
    out = []
    for store, total, bad in _per_store(ctx, check, f"{col} IS NULL", []):
        status = _row_share_status(bad, total)
        sample = []
        if bad:
            sample = sample_rows(
                ctx.con,
                f"SELECT * FROM {staging(check.table)} "
                f"WHERE business_date = ? AND store_id = ? AND {col} IS NULL",
                [ctx.day, store],
            )
        out.append(
            ctx.result(
                check,
                store,
                status,
                observed=bad / total if total else 0.0,
                expected="no blanks",
                failed_rows=bad,
                total_rows=total,
                message=f"{bad} of {total} rows have no {col}." if bad else "",
                sample=sample,
            )
        )
    return out


def unique(ctx: Context, check: Check) -> list[CheckResult]:
    keys = check.params.get("columns", [check.column])
    key_sql = ", ".join(keys)
    table = staging(check.table)
    rows = ctx.con.execute(
        f"""
        SELECT store_id, count(*) AS total, count(*) - count(DISTINCT ({key_sql})) AS dupes
        FROM {table} WHERE business_date = ? GROUP BY store_id
        """,
        [ctx.day],
    ).fetchall()
    found = {store: (total, dupes) for store, total, dupes in rows}
    out = []
    for store in ctx.loaded_stores(check.table):
        total, dupes = found.get(store, (0, 0))
        sample = []
        if dupes:
            sample = sample_rows(
                ctx.con,
                f"""SELECT {key_sql}, count(*) AS copies FROM {table}
                    WHERE business_date = ? AND store_id = ?
                    GROUP BY {key_sql} HAVING count(*) > 1""",
                [ctx.day, store],
            )
        out.append(
            ctx.result(
                check,
                store,
                "fail" if dupes else "pass",
                observed=float(dupes),
                expected=f"one row per {key_sql}",
                failed_rows=dupes,
                total_rows=total,
                message=f"{dupes} of {total} rows repeat an existing {key_sql}." if dupes else "",
                sample=sample,
            )
        )
    return out


def accepted_values(ctx: Context, check: Check) -> list[CheckResult]:
    col, values = check.column, list(check.params["values"])
    placeholders = ", ".join("?" for _ in values)
    bad_sql = f"{col} IS NOT NULL AND {col} NOT IN ({placeholders})"
    out = []
    for store, total, bad in _per_store(ctx, check, bad_sql, values):
        sample = []
        if bad:
            sample = sample_rows(
                ctx.con,
                f"SELECT * FROM {staging(check.table)} "
                f"WHERE business_date = ? AND store_id = ? AND {bad_sql}",
                [ctx.day, store, *values],
            )
        found = sorted({str(r[col]) for r in sample})
        out.append(
            ctx.result(
                check,
                store,
                "fail" if bad else "pass",
                observed=float(bad),
                expected=", ".join(values),
                failed_rows=bad,
                total_rows=total,
                message=(
                    f"{bad} of {total} rows have a {col} outside {', '.join(values)} "
                    f"(found {', '.join(found)})."
                    if bad
                    else ""
                ),
                sample=sample,
            )
        )
    return out
