"""Checks on AEMO's price and demand feed, run for every market day at once.

The feed is a published archive rather than a nightly drop, so each check runs
over the whole staging table with one query and returns one result per market
day (and region), the same shape the café pipeline's checks return per store-day.

Thresholds for the stuck and step checks were set from October 2021 to June 2024
only, before any of the glitches this repository reports, and then left alone:

- the largest 5-minute change in Victorian demand in that period was 525 MW
  (16 November 2022), and the storms of 13 February 2024, which cut power to
  hundreds of thousands of homes, moved it by 524 MW. A step of 750 MW warns and
  1,000 MW fails, so a real storm stays well inside the limit.
- demand never repeated the exact same value (to 0.01 MW) for more than three
  intervals in a row. Four in a row warns and six (half an hour) fails.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import date

import duckdb
import pandas as pd

from dq_sentinel.aemo.limits import MARKET_FLOOR, MARKET_PRICE_CAP
from dq_sentinel.checks.base import CheckResult
from dq_sentinel.config import THRESHOLDS
from dq_sentinel.contracts import Check, Contract

STG = "stg_price_and_demand"
# How far back or forward a step check looks for the edge of a glitch.
MAX_EXCURSION_INTERVALS = 36


def _result(day: date, check: Check, scope: str, status: str, **kw) -> CheckResult:
    return CheckResult(day, check.check_id, check.table, check.kind, scope, status, **kw)


def _days(con: duckdb.DuckDBPyConnection) -> list[tuple[date, str, int]]:
    return con.execute(
        f"""SELECT market_day, region, count(*) FROM {STG} WHERE market_day IS NOT NULL
            GROUP BY ALL ORDER BY ALL"""
    ).fetchall()


def _share_status(bad: int, total: int) -> str:
    if bad == 0:
        return "pass"
    return "fail" if total == 0 or bad / total > THRESHOLDS.row_share_fail else "warn"


def _mw(v: float) -> str:
    return f"{v:,.0f} MW"


def _hhmm(ts: pd.Timestamp) -> str:
    return "24:00" if (ts.hour, ts.minute) == (0, 0) else f"{ts:%H:%M}"


def schema(con, check: Check, contract: Contract) -> list[CheckResult]:
    """Every file has the contract's columns."""
    wanted = contract.column_names()
    out = []
    files = con.execute("SELECT file, columns, row_count FROM landing_log ORDER BY file").fetchall()
    days = con.execute(
        f"SELECT DISTINCT file, market_day, region FROM {STG} ORDER BY ALL"
    ).fetchall()
    by_file: dict[str, list[tuple[date, str]]] = {}
    for f, d, r in days:
        by_file.setdefault(f, []).append((d, r))
    for name, header, rows in files:
        cols = header.split(",")
        missing = [c for c in wanted if c not in cols]
        extra = [c for c in cols if c not in wanted]
        if missing:
            status, text = "fail", f"{name} is missing column {', '.join(missing)}."
        elif extra:
            status, text = "warn", f"{name} has unexpected column {', '.join(extra)}."
        else:
            status, text = "pass", f"{name} has the expected columns."
        for d, region in by_file.get(name, []):
            out.append(
                _result(
                    d,
                    check,
                    region or "ALL",
                    status,
                    observed=float(len(missing)),
                    expected=", ".join(wanted),
                    total_rows=rows,
                    message=text,
                )
            )
    return out


def not_null(con, check: Check, contract: Contract) -> list[CheckResult]:
    col = check.column
    rows = con.execute(
        f"""SELECT market_day, region, count(*), count(*) FILTER (WHERE {col} IS NULL)
            FROM {STG} WHERE market_day IS NOT NULL GROUP BY ALL ORDER BY ALL"""
    ).fetchall()
    out = []
    for d, region, total, bad in rows:
        status = _share_status(bad, total)
        text = (
            f"{bad} of {total} intervals have a blank or unreadable {col}."
            if bad
            else f"No blank {col}."
        )
        out.append(
            _result(
                d,
                check,
                region,
                status,
                observed=float(bad),
                failed_rows=bad,
                total_rows=total,
                message=text,
            )
        )
    return out


def unique(con, check: Check, contract: Contract) -> list[CheckResult]:
    cols = check.params.get("columns", ["region", "settlementdate"])
    keys = ", ".join(cols)
    dupes = dict(
        ((d, r), n)
        for d, r, n in con.execute(
            f"""SELECT market_day, region, sum(n - 1) FROM (
                    SELECT market_day, region, {keys}, count(*) AS n FROM {STG}
                    WHERE market_day IS NOT NULL GROUP BY ALL HAVING count(*) > 1)
                GROUP BY ALL"""
        ).fetchall()
    )
    out = []
    for d, region, total in _days(con):
        bad = int(dupes.get((d, region), 0))
        text = f"{bad} intervals appear more than once." if bad else "Every interval appears once."
        out.append(
            _result(
                d,
                check,
                region,
                "fail" if bad else "pass",
                observed=float(bad),
                failed_rows=bad,
                total_rows=total,
                message=text,
            )
        )
    return out


def accepted_values(con, check: Check, contract: Contract) -> list[CheckResult]:
    col, values = check.column, list(check.params["values"])
    rows = con.execute(
        f"""SELECT market_day, region, count(*),
                   count(*) FILTER (WHERE {col} IS NOT NULL AND {col} NOT IN (SELECT unnest(?))),
                   list(DISTINCT {col}) FILTER (WHERE {col} NOT IN (SELECT unnest(?)))
            FROM {STG} WHERE market_day IS NOT NULL GROUP BY ALL ORDER BY ALL""",
        [values, values],
    ).fetchall()
    out = []
    for d, region, total, bad, found in rows:
        text = (
            f"{bad} of {total} intervals have {col} outside {', '.join(values)} "
            f"(found {', '.join(map(str, found))})."
            if bad
            else f"{col} is always {', '.join(values)}."
        )
        out.append(
            _result(
                d,
                check,
                region,
                _share_status(bad, total),
                observed=float(bad),
                failed_rows=bad,
                total_rows=total,
                message=text,
            )
        )
    return out


def completeness(con, check: Check, contract: Contract) -> list[CheckResult]:
    """A market day has one row per interval: 288 at 5 minutes, 48 at 30."""
    rows = con.execute(
        f"""SELECT market_day, region, count(DISTINCT settlementdate),
                   median(interval_minutes)::INTEGER
            FROM {STG} WHERE market_day IS NOT NULL GROUP BY ALL ORDER BY ALL"""
    ).fetchall()
    out = []
    for i, (d, region, n, minutes) in enumerate(rows):
        expected = 1440 // (minutes or 5)
        missing = max(expected - n, 0)
        # The first day of the archive starts wherever the first file does.
        if i == 0 and missing:
            out.append(
                _result(
                    d,
                    check,
                    region,
                    "skip",
                    observed=float(n),
                    expected=str(expected),
                    message="First day of the archive: starts part-way.",
                )
            )
            continue
        status = "pass" if missing == 0 else ("warn" if missing <= 2 else "fail")
        text = (
            f"{n} of {expected} intervals present ({missing} missing)."
            if missing
            else f"All {expected} intervals present."
        )
        out.append(
            _result(
                d,
                check,
                region,
                status,
                observed=float(n),
                expected=str(expected),
                failed_rows=missing,
                total_rows=expected,
                message=text,
            )
        )
    return out


def interval(con, check: Check, contract: Contract) -> list[CheckResult]:
    """The interval length stays the same from one day to the next."""
    rows = con.execute(
        f"""SELECT market_day, region, median(interval_minutes)::INTEGER
            FROM {STG} WHERE market_day IS NOT NULL GROUP BY ALL ORDER BY region, market_day"""
    ).fetchall()
    out, last = [], {}
    for d, region, minutes in rows:
        before = last.get(region)
        if before is not None and minutes != before:
            text = (
                f"Interval length changed from {before} to {minutes} minutes: "
                f"{1440 // before} rows a day became {1440 // minutes}."
            )
            status = "warn"
        else:
            text, status = f"{minutes}-minute intervals, as the day before.", "pass"
        out.append(
            _result(
                d,
                check,
                region,
                status,
                observed=float(minutes),
                expected=str(before or minutes),
                message=text,
            )
        )
        last[region] = minutes
    return out


def range_(con, check: Check, contract: Contract) -> list[CheckResult]:
    col = check.column
    lo, hi = check.params.get("min"), check.params.get("max")
    cond = " OR ".join(
        ([f"{col} < {float(lo)}"] if lo is not None else [])
        + ([f"{col} > {float(hi)}"] if hi is not None else [])
    )
    rows = con.execute(
        f"""SELECT market_day, region, count(*), count(*) FILTER (WHERE {cond}),
                   min({col}), max({col})
            FROM {STG} WHERE market_day IS NOT NULL GROUP BY ALL ORDER BY ALL"""
    ).fetchall()
    bounds = " to ".join(str(b) for b in (lo, hi) if b is not None)
    out = []
    for d, region, total, bad, mn, mx in rows:
        text = (
            f"{bad} intervals have {col} outside {bounds} (from {mn:,.2f} to {mx:,.2f})."
            if bad
            else f"{col} within limits."
        )
        out.append(
            _result(
                d,
                check,
                region,
                "fail" if bad else "pass",
                observed=float(bad),
                expected=bounds,
                failed_rows=bad,
                total_rows=total,
                message=text,
            )
        )
    return out


def market_limits(con, check: Check, contract: Contract) -> list[CheckResult]:
    """A price must sit between the market floor and that financial year's price cap."""
    caps = pd.DataFrame({"fy": list(MARKET_PRICE_CAP), "cap": list(MARKET_PRICE_CAP.values())})
    con.register("price_caps", caps)
    rows = con.execute(
        f"""
        WITH s AS (
            SELECT market_day, region, rrp,
                   CASE WHEN month(settlementdate - INTERVAL 1 SECOND) >= 7
                        THEN year(settlementdate - INTERVAL 1 SECOND)
                        ELSE year(settlementdate - INTERVAL 1 SECOND) - 1 END AS fy
            FROM {STG} WHERE market_day IS NOT NULL)
        SELECT market_day, region, count(*),
               count(*) FILTER (WHERE rrp < {MARKET_FLOOR} OR rrp > cap OR cap IS NULL),
               max(rrp), min(rrp), max(cap),
               count(*) FILTER (WHERE rrp >= cap), count(*) FILTER (WHERE rrp <= {MARKET_FLOOR})
        FROM s LEFT JOIN price_caps USING (fy) GROUP BY ALL ORDER BY ALL
        """
    ).fetchall()
    con.unregister("price_caps")
    out = []
    for d, region, total, bad, mx, mn, cap, at_cap, at_floor in rows:
        if bad:
            text = (
                f"{bad} intervals priced outside the market limits (${MARKET_FLOOR:,.0f} to "
                f"${cap:,.0f}/MWh): from ${mn:,.2f} to ${mx:,.2f}."
            )
        else:
            text = f"Prices within the market limits (${mn:,.2f} to ${mx:,.2f}/MWh)."
            if at_cap or at_floor:
                text += f" {at_cap} intervals at the cap and {at_floor} at the floor, both real."
        out.append(
            _result(
                d,
                check,
                region,
                "fail" if bad else "pass",
                observed=float(bad),
                expected=f"{MARKET_FLOOR:,.0f} to {cap:,.0f}",
                failed_rows=bad,
                total_rows=total,
                message=text,
            )
        )
    return out


def _series(con) -> pd.DataFrame:
    return con.execute(
        f"""SELECT market_day, region, settlementdate, totaldemand, interval_minutes FROM {STG}
            WHERE market_day IS NOT NULL AND totaldemand IS NOT NULL
            ORDER BY region, settlementdate"""
    ).df()


def stuck(con, check: Check, contract: Contract, flagged: list) -> list[CheckResult]:
    """The same value, to the last digit, for several intervals in a row.

    Demand is measured, so it never holds perfectly still. A frozen value means
    the measurement stopped updating while the market carried on.
    """
    warn_n, fail_n = int(check.params["warn_intervals"]), int(check.params["fail_intervals"])
    col = check.column
    df = _series(con)
    df["run"] = ((df[col] != df[col].shift()) | (df.region != df.region.shift())).cumsum()
    runs = df.groupby("run").agg(
        region=("region", "first"),
        day=("market_day", "first"),
        start=("settlementdate", "first"),
        end=("settlementdate", "last"),
        n=("settlementdate", "size"),
        value=(col, "first"),
    )
    long = runs[runs.n >= warn_n]
    worst_by_day: dict[tuple, list] = {}
    for run_id, r in long.iterrows():
        worst_by_day.setdefault((r.day.date(), r.region), []).append(r)
        members = df[df.run == run_id].iloc[1:]  # the first reading may be genuine
        flagged.extend(
            (m.market_day.date(), m.region, m.settlementdate, check.check_id)
            for m in members.itertuples()
        )
    out = []
    for d, region, total in _days(con):
        found = worst_by_day.get((d, region), [])
        if not found:
            out.append(
                _result(
                    d,
                    check,
                    region,
                    "pass",
                    observed=0.0,
                    total_rows=total,
                    message=f"{col} never froze.",
                )
            )
            continue
        r = max(found, key=lambda x: x.n)
        status = "fail" if r.n >= fail_n else "warn"
        minutes = int((r.end - r.start).total_seconds() // 60) + 5
        text = (
            f"Demand stayed at exactly {r.value:,.2f} MW for {r.n} intervals in a row "
            f"({minutes} minutes, intervals ending {_hhmm(r.start)} to {_hhmm(r.end)})."
        )
        sample = [{"settlementdate": str(r.start), "totaldemand": r.value, "intervals": int(r.n)}]
        out.append(
            _result(
                d,
                check,
                region,
                status,
                observed=float(r.n),
                expected=f"fewer than {warn_n} identical in a row",
                failed_rows=int(sum(x.n - 1 for x in found)),
                total_rows=total,
                message=text,
                sample=sample,
            )
        )
    return out


def _excursion(values: list[float], t: int, step: float) -> tuple[int, int]:
    """The run of intervals that a big step at index `t` ends or starts, as (first, last).

    A glitch is a short stretch that sits away from the level on both sides of it.
    Walk back from the step while values stay far from the level after it, and
    forward while they stay far from the level before it: the shorter walk is the
    glitch, because real demand carries on at its new level for hours.
    """
    half = abs(step) / 2
    i = t - 1
    while i > 0 and t - i < MAX_EXCURSION_INTERVALS and abs(values[i - 1] - values[t]) > half:
        i -= 1
    j = t
    while (
        j + 1 < len(values)
        and j - t + 1 < MAX_EXCURSION_INTERVALS
        and abs(values[j + 1] - values[t - 1]) > half
    ):
        j += 1
    if (t - i) <= (j - t + 1):
        return i, t - 1
    return t, j


def step(con, check: Check, contract: Contract, flagged: list) -> list[CheckResult]:
    """Demand jumps further in one interval than the grid physically allows.

    Limits are per 5 minutes and scale with the interval length.
    """
    warn_mw, fail_mw = float(check.params["warn_mw"]), float(check.params["fail_mw"])
    col = check.column
    df = _series(con)
    found: dict[tuple, list] = {}
    for region, g in df.groupby("region", sort=True):
        g = g.reset_index(drop=True)
        values = g[col].tolist()
        diff = g[col].diff()
        scale = g.interval_minutes / 5.0
        for t in g.index[(diff.abs() >= warn_mw * scale)]:
            row = g.loc[t]
            size = float(diff[t])
            status = "fail" if abs(size) >= fail_mw * scale[t] else "warn"
            item = {
                "t": t,
                "row": row,
                "size": size,
                "status": status,
                "prev": values[t - 1],
                "now": values[t],
            }
            if status == "fail":
                first, last = _excursion(values, t, size)
                item["window"] = (g.settlementdate[first], g.settlementdate[last], last - first + 1)
                for k in range(first, last + 1):
                    flagged.append(
                        (g.market_day[k].date(), region, g.settlementdate[k], check.check_id)
                    )
            found.setdefault((row.market_day.date(), region), []).append(item)
    out = []
    for d, region, total in _days(con):
        items = found.get((d, region), [])
        if not items:
            out.append(
                _result(
                    d,
                    check,
                    region,
                    "pass",
                    observed=0.0,
                    total_rows=total,
                    message="No implausible jumps in demand.",
                )
            )
            continue
        it = max(items, key=lambda x: abs(x["size"]))
        verb = "rose" if it["size"] > 0 else "fell"
        minutes = int(it["row"].interval_minutes)
        text = (
            f"Demand {verb} {abs(it['size']):,.0f} MW in {minutes} minutes "
            f"({_mw(it['prev'])} to {_mw(it['now'])} at {_hhmm(it['row'].settlementdate)})."
        )
        if "window" in it:
            a, b, n = it["window"]
            text += (
                f" The {n} intervals from {_hhmm(a)} to {_hhmm(b)} sit apart from the level "
                f"on either side, so they look like a glitch rather than real use."
            )
        sample = [
            {
                "settlementdate": str(it["row"].settlementdate),
                "before_mw": it["prev"],
                "after_mw": it["now"],
                "change_mw": round(it["size"], 2),
            }
        ]
        out.append(
            _result(
                d,
                check,
                region,
                it["status"],
                observed=abs(it["size"]),
                expected=f"under {warn_mw:,.0f} MW per 5 minutes",
                failed_rows=len(items),
                total_rows=total,
                message=text,
                sample=sample,
            )
        )
    return out


CheckFn = Callable[..., list[CheckResult]]
REGISTRY: dict[str, CheckFn] = {
    "schema": schema,
    "not_null": not_null,
    "unique": unique,
    "accepted_values": accepted_values,
    "completeness": completeness,
    "interval": interval,
    "range": range_,
    "market_limits": market_limits,
}
FLAGGING: dict[str, CheckFn] = {"stuck": stuck, "step": step}


def run_checks(con: duckdb.DuckDBPyConnection, contract: Contract) -> list[CheckResult]:
    results: list[CheckResult] = []
    flagged: list[tuple] = []
    for check in contract.checks():
        if check.kind in FLAGGING:
            results.extend(FLAGGING[check.kind](con, check, contract, flagged))
        else:
            results.extend(REGISTRY[check.kind](con, check, contract))
    con.execute("DELETE FROM flagged_interval")
    if flagged:
        con.executemany("INSERT INTO flagged_interval VALUES (?, ?, ?, ?)", flagged)
    con.execute("DELETE FROM check_result")
    con.executemany(
        "INSERT INTO check_result VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [r.as_row() for r in results],
    )
    return results


def flagged_summary(con: duckdb.DuckDBPyConnection) -> str:
    rows = con.execute("SELECT check_id, count(*) FROM flagged_interval GROUP BY 1").fetchall()
    return json.dumps(dict(rows))
