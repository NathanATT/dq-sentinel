"""Checks on the values themselves: freshness, referential integrity and ranges."""

from __future__ import annotations

from datetime import datetime, timedelta

from dq_sentinel.checks.base import ALL, CheckResult, Context, sample_rows, staging
from dq_sentinel.checks.structural import _per_store, _row_share_status
from dq_sentinel.config import THRESHOLDS
from dq_sentinel.contracts import Check


def freshness(ctx: Context, check: Check) -> list[CheckResult]:
    """Each file landed by its deadline (late is a warning, not arriving is a failure)."""
    deadline = datetime.combine(ctx.day + timedelta(days=1), ctx.contracts[check.table].deadline)
    out = []
    for f in ctx.files_for(check.table):
        scope = f.store_id or ALL
        if f.status == "missing":
            status, minutes = "fail", None
            text = f"{f.file} had not arrived by the {THRESHOLDS.run_time:%H:%M} run."
        else:
            minutes = max(0.0, (f.landed_at - deadline).total_seconds() / 60)
            status = "warn" if f.status == "late" else "pass"
            text = (
                f"{f.file} landed at {f.landed_at:%H:%M}, {minutes:.0f} minutes after the "
                f"{deadline:%H:%M} deadline."
                if status == "warn"
                else ""
            )
        out.append(
            ctx.result(
                check,
                scope,
                status,
                observed=minutes,
                expected=f"by {deadline:%H:%M}",
                message=text,
            )
        )
    return out


def referential(ctx: Context, check: Check) -> list[CheckResult]:
    col, ref_table, ref_col = check.column, check.params["table"], check.params["column"]
    bad_sql = f"{col} IS NOT NULL AND {col} NOT IN (SELECT {ref_col} FROM {ref_table})"
    out = []
    for store, total, bad in _per_store(ctx, check, bad_sql, []):
        sample = []
        if bad:
            sample = sample_rows(
                ctx.con,
                f"SELECT * FROM {staging(check.table)} "
                f"WHERE business_date = ? AND store_id = ? AND {bad_sql}",
                [ctx.day, store],
            )
        unknown = sorted({str(r[col]) for r in sample})
        out.append(
            ctx.result(
                check,
                store,
                _row_share_status(bad, total),
                observed=bad / total if total else 0.0,
                expected=f"every {col} in {ref_table}",
                failed_rows=bad,
                total_rows=total,
                message=(
                    f"{bad} of {total} rows have {col} values that aren't in {ref_table} "
                    f"(for example {', '.join(unknown)})."
                    if bad
                    else ""
                ),
                sample=sample,
            )
        )
    return out


def range_(ctx: Context, check: Check) -> list[CheckResult]:
    """Values sit inside fixed limits, or inside the band of their key's recent clean history."""
    col, table = check.column, staging(check.table)
    if "key" in check.params:
        keys = check.params["key"]
        keys = [keys] if isinstance(keys, str) else list(keys)
        if ctx.day_index < 7:
            return [ctx.result(check, s, "skip", message="Not enough history yet.")
                    for s in ctx.loaded_stores(check.table)]  # fmt: skip
        bounds_sql, params, expected = _history_band(ctx, check, col, keys)
        if check.params.get("side") == "upper":
            outside = f"t.{col} > b.hi"
            expected = "below " + expected.split(" to ", 1)[1]
        else:
            outside = f"(t.{col} < b.lo OR t.{col} > b.hi)"
        join = " AND ".join(f"t.{k} = b.{k}" for k in keys)
        rows_sql = f"""
            SELECT t.*, b.lo, b.hi FROM {table} t JOIN ({bounds_sql}) b ON {join}
            WHERE t.business_date = ? AND t.store_id = ?
              AND {outside}
        """
        bad_sql = f"""
            SELECT t.store_id, count(*) FROM {table} t JOIN ({bounds_sql}) b ON {join}
            WHERE t.business_date = ? AND {outside}
            GROUP BY t.store_id
        """
        bad_params = [*params, ctx.day]
    else:
        lo, hi = check.params.get("min"), check.params.get("max")
        cond = " OR ".join(
            part for part, v in ((f"{col} < {lo}", lo), (f"{col} > {hi}", hi)) if v is not None
        )
        expected = f"between {lo} and {hi}"
        rows_sql = f"SELECT * FROM {table} WHERE business_date = ? AND store_id = ? AND ({cond})"
        bad_sql = f"""SELECT store_id, count(*) FROM {table}
                      WHERE business_date = ? AND ({cond}) GROUP BY store_id"""
        params, bad_params = [], [ctx.day]

    bad = dict(ctx.con.execute(bad_sql, bad_params).fetchall())
    totals = dict(
        ctx.con.execute(
            f"SELECT store_id, count(*) FROM {table} WHERE business_date = ? GROUP BY store_id",
            [ctx.day],
        ).fetchall()
    )
    out = []
    for store in ctx.loaded_stores(check.table):
        n_bad, total = bad.get(store, 0), totals.get(store, 0)
        sample = sample_rows(ctx.con, rows_sql, [*params, ctx.day, store]) if n_bad else []
        worst = ""
        if sample:
            r = sample[0]
            if "lo" not in r:
                band = ""
            elif check.params.get("side") == "upper":
                band = f" (expected at most {r['hi']:.4g})"
            else:
                band = f" (expected {r['lo']:.4g} to {r['hi']:.4g})"
            worst = f" For example {col} = {r[col]:.4g}{band}."
        out.append(
            ctx.result(
                check,
                store,
                "fail" if n_bad else "pass",
                observed=float(n_bad),
                expected=expected,
                failed_rows=n_bad,
                total_rows=total,
                message=f"{n_bad} of {total} rows have {col} out of range.{worst}" if n_bad else "",
                sample=sample,
            )
        )
    return out


def _history_band(
    ctx: Context, check: Check, col: str, keys: list[str]
) -> tuple[str, list[object], str]:
    """Band per key from the last N days, leaving out store-days where this check failed."""
    f = THRESHOLDS.range_factor
    key_sql = ", ".join(keys)
    sql = f"""
        SELECT {key_sql},
               quantile_cont({col}, 0.01) / {f} AS lo,
               quantile_cont({col}, 0.99) * {f} AS hi
        FROM {staging(check.table)} h
        WHERE h.business_date >= ? AND h.business_date < ? AND h.{col} IS NOT NULL
          AND NOT EXISTS (
              SELECT 1 FROM check_result r
              WHERE r.check_id = ? AND r.status = 'fail'
                AND r.run_date = h.business_date AND r.scope = h.store_id)
        GROUP BY {key_sql}
        HAVING count(*) >= 5
    """
    start = ctx.day - timedelta(days=THRESHOLDS.range_history_days)
    expected = (
        f"P1/{f:g} to P99x{f:g} of the last {THRESHOLDS.range_history_days} days per {key_sql}"
    )
    return sql, [start, ctx.day, check.check_id], expected
