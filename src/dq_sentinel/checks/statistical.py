"""Checks against each store's own recent history: row volume and the hour-of-day profile."""

from __future__ import annotations

from datetime import timedelta

import numpy as np

from dq_sentinel.checks.base import CheckResult, Context, staging
from dq_sentinel.config import THRESHOLDS
from dq_sentinel.contracts import Check
from dq_sentinel.stats import robust_z, total_variation

WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]


def clean_days(ctx: Context, source: str, store: str, days: list) -> list:
    """The subset of `days` on which this store's data for `source` failed no check."""
    if not days:
        return []
    failed = {
        r[0]
        for r in ctx.con.execute(
            """SELECT DISTINCT run_date FROM check_result
               WHERE source = ? AND scope IN (?, 'ALL') AND status = 'fail'""",
            [source, store],
        ).fetchall()
    }
    return [d for d in days if d not in failed]


def volume(ctx: Context, check: Check) -> list[CheckResult]:
    """Today's row count against the same weekday in recent weeks."""
    table = staging(check.table)
    out = []
    for store in ctx.loaded_stores(check.table):
        if ctx.day_index < THRESHOLDS.warmup_days:
            out.append(ctx.result(check, store, "skip", message="Warm-up: building history."))
            continue
        weeks = [ctx.day - timedelta(weeks=w) for w in range(1, THRESHOLDS.baseline_weeks + 1)]
        days = clean_days(ctx, check.table, store, weeks)
        counts = dict(
            ctx.con.execute(
                f"""SELECT business_date, count(*) FROM {table}
                    WHERE store_id = ? AND business_date IN (SELECT unnest(?::DATE[]))
                    GROUP BY 1""",
                [store, days],
            ).fetchall()
        )
        history = [counts.get(d, 0) for d in days]
        today = ctx.con.execute(
            f"SELECT count(*) FROM {table} WHERE store_id = ? AND business_date = ?",
            [store, ctx.day],
        ).fetchone()[0]
        if len(history) < THRESHOLDS.min_baseline_points:
            out.append(ctx.result(check, store, "skip", message="Not enough clean history."))
            continue
        z, median = robust_z(today, history, THRESHOLDS.mad_floor_share)
        status = _z_status(z)
        weekday = WEEKDAYS[ctx.day.weekday()]
        out.append(
            ctx.result(
                check,
                store,
                status,
                observed=float(today),
                expected=f"about {median:.0f} rows (robust z {z:+.1f})",
                total_rows=today,
                message=(
                    f"{store} sent {today} sales lines; a usual {weekday} has about "
                    f"{median:.0f} (robust z {z:+.1f})."
                    if status != "pass"
                    else ""
                ),
            )
        )
    return out


def _z_status(z: float) -> str:
    if abs(z) >= THRESHOLDS.z_fail:
        return "fail"
    return "warn" if abs(z) >= THRESHOLDS.z_warn else "pass"


def distribution(ctx: Context, check: Check) -> list[CheckResult]:
    """Share of today's rows in each hour of the day, against the store's recent profile."""
    table, col = staging(check.table), check.column
    out = []
    for store in ctx.loaded_stores(check.table):
        today = _hour_counts(ctx, table, col, store, [ctx.day])
        if ctx.day_index < 7 or today.sum() < THRESHOLDS.distribution_min_rows:
            out.append(ctx.result(check, store, "skip", message="Too little data to compare."))
            continue
        window = [ctx.day - timedelta(days=d) for d in range(1, THRESHOLDS.range_history_days + 1)]
        baseline = _hour_counts(ctx, table, col, store, clean_days(ctx, check.table, store, window))
        if baseline.sum() == 0:
            out.append(ctx.result(check, store, "skip", message="No clean history."))
            continue
        tvd = total_variation(today, baseline)
        status = (
            "fail"
            if tvd >= THRESHOLDS.distribution_fail
            else "warn"
            if tvd >= THRESHOLDS.distribution_warn
            else "pass"
        )
        usual = baseline / baseline.sum()
        now = today / today.sum()
        busiest_now, busiest_usual = int(np.argmax(now)), int(np.argmax(usual))
        out.append(
            ctx.result(
                check,
                store,
                status,
                observed=round(tvd, 4),
                expected=f"distance below {THRESHOLDS.distribution_warn}",
                total_rows=int(today.sum()),
                message=(
                    f"{store}'s sales by hour look unlike its usual day (distance {tvd:.2f}). "
                    f"Busiest hour is {busiest_now:02d}:00 instead of {busiest_usual:02d}:00."
                    if status != "pass"
                    else ""
                ),
            )
        )
    return out


def _hour_counts(ctx: Context, table: str, col: str, store: str, days: list) -> np.ndarray:
    counts = np.zeros(24)
    if not days:
        return counts
    rows = ctx.con.execute(
        f"""SELECT hour({col}) AS h, count(*) FROM {table}
            WHERE store_id = ? AND business_date IN (SELECT unnest(?::DATE[]))
              AND {col} IS NOT NULL
            GROUP BY 1""",
        [store, days],
    ).fetchall()
    for h, n in rows:
        counts[int(h)] = n
    return counts
