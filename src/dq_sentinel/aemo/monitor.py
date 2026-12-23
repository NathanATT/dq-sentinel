"""Run dq-sentinel over the real feed: checks, unusual days, causes and reports.

The same rules as the café pipeline: a daily figure is compared with the same
weekday over the previous six weeks (median and MAD), days whose data failed a
check are left out of the baseline, and every flagged day is traced through the
lineage to the check most likely to explain it. If nothing in the data explains
a figure that moved, the day goes to a person: in a real market, prices and
demand really do move.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path

import duckdb
import pandas as pd
from jinja2 import Environment, FileSystemLoader

from dq_sentinel.aemo import checks as aemo_checks
from dq_sentinel.aemo import warehouse
from dq_sentinel.aemo.fetch import RAW_DIR
from dq_sentinel.checks.base import CheckResult
from dq_sentinel.config import PROJECT_ROOT, THRESHOLDS
from dq_sentinel.contracts import Contract, load_contracts
from dq_sentinel.lineage import Lineage
from dq_sentinel.metrics import MetricAlert
from dq_sentinel.stats import robust_z
from dq_sentinel.trace import EXPLAINED, PROBABLE, REVIEW, Trace, trace

CONTRACTS = PROJECT_ROOT / "contracts" / "aemo"
LINEAGE = PROJECT_ROOT / "lineage_aemo.yml"
TEMPLATES = Path(__file__).resolve().parents[1] / "templates"
SOURCE = "price_and_demand"
MART = "daily_region_kpis"

METRICS = {
    "avg_price": "average price",
    "peak_demand_mw": "peak demand",
    "min_demand_mw": "lowest demand",
    "energy_gwh": "energy used",
}
# Daily prices swing far more than demand, so their MAD floor is wider.
FLOOR_SHARE = {"avg_price": 0.25}
TIER_LABEL = {EXPLAINED: "Explained", PROBABLE: "Probable cause", REVIEW: "Needs review"}
REGION_NAME = {"VIC1": "Victoria"}

NEXT_STEP = {
    "step": (
        "Leave the flagged intervals out of any daily figure built on demand, and check "
        "AEMO's market notices for that day before quoting it."
    ),
    "stuck": (
        "Treat demand in the frozen stretch as missing, not as a real reading, and check "
        "AEMO's market notices for that day."
    ),
    "interval": (
        "Not an error in itself: make sure every count, sum and average uses the new interval "
        "length before comparing days either side of the change."
    ),
    "completeness": "Download the month again. If intervals are still missing, ask AEMO.",
    "unique": "Remove the repeated intervals before building daily figures.",
    "schema": "Download the file again and compare its header with the contract.",
    "market_limits": "A price outside the market limits cannot be real: ask AEMO.",
    "not_null": "Download the file again; blank values cannot be used in dispatch.",
    "accepted_values": "Check the file is for the right region.",
    "range": "Demand below zero cannot be real for this region: ask AEMO.",
    "review": (
        "Every check on the data passed, so the market itself probably moved. Look for the "
        "cause in AEMO's market notices or the weather before treating it as an error."
    ),
}


class Alert(MetricAlert):
    @property
    def label(self) -> str:
        return METRICS[self.metric]


def fmt(metric: str, value: float) -> str:
    if metric in ("avg_price",):
        return f"-${-value:,.2f}/MWh" if value < 0 else f"${value:,.2f}/MWh"
    if metric == "energy_gwh":
        return f"{value:,.1f} GWh"
    return f"{value:,.0f} MW"


def dirty_days(con: duckdb.DuckDBPyConnection) -> set:
    rows = con.execute(
        "SELECT DISTINCT run_date FROM check_result WHERE status = 'fail'"
    ).fetchall()
    return {r[0] for r in rows}


def detect(con: duckdb.DuckDBPyConnection) -> list[Alert]:
    kpis = con.execute(f"SELECT * FROM {MART} ORDER BY region, market_day").df()
    kpis["market_day"] = kpis.market_day.dt.date
    dirty = dirty_days(con)
    alerts: list[Alert] = []
    for region, g in kpis.groupby("region", sort=True):
        by_day = g.set_index("market_day")
        first = g.market_day.min()
        failed_metric: set = set()
        for day in g.market_day:
            if (day - first).days < THRESHOLDS.warmup_days:
                continue
            weeks = [day - timedelta(weeks=w) for w in range(1, THRESHOLDS.baseline_weeks + 1)]
            history = by_day.loc[
                [
                    d
                    for d in weeks
                    if d in by_day.index and d not in dirty and d not in failed_metric
                ]
            ]
            if len(history) < THRESHOLDS.min_baseline_points:
                continue
            for metric in METRICS:
                value = float(by_day.at[day, metric])
                z, median = robust_z(value, history[metric].tolist(), FLOOR_SHARE.get(metric, 0.05))
                if abs(z) < THRESHOLDS.z_warn:
                    continue
                severity = "fail" if abs(z) >= THRESHOLDS.z_fail else "warn"
                if severity == "fail":
                    failed_metric.add(day)
                alerts.append(
                    Alert(day, region, metric, value, median, round(z, 2), severity,
                          "up" if z > 0 else "down")
                )  # fmt: skip
    con.execute("DELETE FROM metric_alert")
    if alerts:
        con.executemany(
            "INSERT INTO metric_alert VALUES (?, ?, ?, ?, ?, ?, ?, ?)", [a.as_row() for a in alerts]
        )
    return alerts


@dataclass
class Incident:
    incident_id: str
    trace: Trace
    headline: str
    report_md: str

    def as_row(self, owner: str) -> list[object]:
        t = self.trace
        return [
            self.incident_id,
            t.run_date,
            t.store_id,
            t.tier,
            t.confidence,
            t.root_cause.check_id if t.root_cause else None,
            owner if t.root_cause else "",
            self.headline,
            len(t.alerts),
            json.dumps([c.check.check_id for c in t.candidates]),
            json.dumps([a.as_row()[1:] for a in t.alerts], default=str),
            self.report_md,
        ]


def _headline(t: Trace, where: str) -> str:
    if t.alerts:
        a = max(t.alerts, key=lambda x: abs(x.robust_z))
        verb = "jumped" if a.direction == "up" else "dropped"
        return (
            f"{a.label.capitalize()} in {where} {verb} to {fmt(a.metric, a.value)} "
            f"(usual {fmt(a.metric, a.baseline)})"
        )
    if t.root_cause is not None:
        kind = t.root_cause.kind
        what = {
            "step": "Demand data glitch",
            "stuck": "Demand reading froze",
            "interval": "Feed changed its interval length",
        }.get(kind, "Data issue")
        return f"{what} in {where}"
    return f"Unusual data in {where}"


def _impact(con: duckdb.DuckDBPyConnection, t: Trace, lineage: Lineage) -> list[str]:
    """Daily figures built on the column that failed, as published and without the bad rows."""
    c = t.root_cause
    if c is None or c.kind not in ("step", "stuck"):
        return []
    column = f"{c.source}.{c.check_id.split('.')[-1]}"
    hit = [m for m in METRICS if column in lineage.source_columns(m)]
    pub = con.execute(
        f"SELECT * FROM {MART} WHERE market_day = ? AND region = ?", [t.run_date, t.store_id]
    ).df()
    clean = con.execute(
        "SELECT * FROM daily_region_kpis_clean WHERE market_day = ? AND region = ?",
        [t.run_date, t.store_id],
    ).df()
    if pub.empty or clean.empty:
        return [f"Built on {column}: {', '.join(METRICS[m] for m in hit)}."]
    p, k = pub.iloc[0], clean.iloc[0]
    lines = [
        f"{int(k.flagged_intervals)} intervals flagged. Daily figures built on demand: "
        f"{', '.join(METRICS[m] for m in hit)}."
    ]
    if abs(p.peak_demand_mw - k.peak_demand_mw) > 0.5:
        lines.append(
            f"Peak demand as published: {fmt('peak_demand_mw', p.peak_demand_mw)} at "
            f"{p.peak_at:%H:%M}. Without the flagged intervals: "
            f"{fmt('peak_demand_mw', k.peak_demand_mw)} at {k.peak_at:%H:%M}."
        )
    if abs(p.min_demand_mw - k.min_demand_mw) > 0.5:
        lines.append(
            f"Lowest demand as published: {fmt('min_demand_mw', p.min_demand_mw)}. Without the "
            f"flagged intervals: {fmt('min_demand_mw', k.min_demand_mw)}."
        )
    return lines


def _alert_text(a: Alert) -> str:
    verb = "rose" if a.direction == "up" else "fell"
    return (
        f"{a.label.capitalize()} {verb} to {fmt(a.metric, a.value)} against a usual "
        f"{fmt(a.metric, a.baseline)} (robust z {a.robust_z:+.1f})."
    )


def build_incidents(
    con: duckdb.DuckDBPyConnection,
    results: list[CheckResult],
    alerts: list[Alert],
    lineage: Lineage,
    contract: Contract,
) -> list[Incident]:
    env = Environment(loader=FileSystemLoader(TEMPLATES), keep_trailing_newline=True)
    template = env.get_template("incident_aemo.md.j2")
    by_day: dict[tuple, list[CheckResult]] = {}
    for r in results:
        by_day.setdefault((r.run_date, r.scope), []).append(r)
    alerts_by_day: dict[tuple, list[Alert]] = {}
    for a in alerts:
        alerts_by_day.setdefault((a.run_date, a.store_id), []).append(a)
    out = []
    for key in sorted(set(by_day) | set(alerts_by_day)):
        day, region = key
        day_checks = by_day.get(key, [])
        day_alerts = alerts_by_day.get(key, [])
        flagged = [c for c in day_checks if c.status in ("warn", "fail")]
        # Metric warnings alone don't open an incident, as in the café pipeline.
        if not any(a.severity == "fail" for a in day_alerts):
            day_alerts = []
        if not flagged and not day_alerts:
            continue
        t = trace(day, region, day_checks, day_alerts, lineage)
        where = REGION_NAME.get(region, region)
        headline = _headline(t, where)
        kind = t.root_cause.kind if t.root_cause else "review"
        causes = [c.check for c in t.candidates] if t.tier == PROBABLE else [t.root_cause]
        report = template.render(
            headline=headline,
            where=where,
            day=f"{day:%a %d %b %Y}",
            tier=t.tier,
            tier_label=TIER_LABEL[t.tier],
            incident_id=f"{day:%Y%m%d}-{region}",
            alerts=[_alert_text(a) for a in sorted(t.alerts, key=lambda a: a.metric)],
            causes=[c for c in causes if c is not None],
            owner=contract.owner,
            steward=contract.steward,
            impact=_impact(con, t, lineage),
            others=t.other_checks,
            next_step=NEXT_STEP[kind],
        )
        out.append(Incident(f"{day:%Y%m%d}-{region}", t, headline, report))
    con.execute("DELETE FROM incident")
    if out:
        con.executemany(
            "INSERT INTO incident VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [i.as_row(contract.owner) for i in out],
        )
    return out


@dataclass
class RunSummary:
    files: int
    intervals: int
    days: int
    checks_run: int
    checks_warned: int
    checks_failed: int
    flagged_intervals: int
    metric_alerts: int
    incidents: dict[str, int]
    seconds: float


def run(db_path: Path, raw_dir: Path = RAW_DIR) -> RunSummary:
    t0 = time.perf_counter()
    con = warehouse.connect()
    files = warehouse.land(con, raw_dir)
    warehouse.build_kpis(con)
    contract = load_contracts(CONTRACTS)[SOURCE]
    lineage = Lineage.load(LINEAGE, sources=(SOURCE,), mart=MART)
    results = aemo_checks.run_checks(con, contract)
    warehouse.build_clean_kpis(con)
    alerts = detect(con)
    incidents = build_incidents(con, results, alerts, lineage, contract)
    tiers: dict[str, int] = {}
    for i in incidents:
        tiers[i.trace.tier] = tiers.get(i.trace.tier, 0) + 1
    (intervals,) = con.execute(f"SELECT count(*) FROM stg_{SOURCE}").fetchone()
    (days,) = con.execute(f"SELECT count(*) FROM {MART}").fetchone()
    (flagged,) = con.execute(
        "SELECT count(DISTINCT (region, settlementdate)) FROM flagged_interval"
    ).fetchone()
    summary = RunSummary(
        files,
        intervals,
        days,
        len(results),
        sum(r.status == "warn" for r in results),
        sum(r.status == "fail" for r in results),
        flagged,
        len(alerts),
        tiers,
        0.0,
    )
    warehouse.save_copy(con, db_path)
    con.close()
    summary.seconds = time.perf_counter() - t0
    return summary


def daily_figures(db_path: Path, first: str, last: str, metric: str) -> pd.DataFrame:
    """A run of daily figures as published, with the cleaned value where data was flagged."""
    con = duckdb.connect(str(db_path), read_only=True)
    df = con.execute(
        f"""SELECT k.market_day, k.{metric} AS published, c.{metric} AS without_flagged,
                   c.flagged_intervals
            FROM {MART} k LEFT JOIN daily_region_kpis_clean c USING (market_day, region)
            WHERE k.market_day BETWEEN ? AND ? ORDER BY 1""",
        [first, last],
    ).df()
    con.close()
    return df
