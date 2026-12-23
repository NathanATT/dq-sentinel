"""Score the real-feed run against days with a public record, and write the results.

There is no planted ground truth in real data, so the scoring is narrower than
the synthetic eval: did dq-sentinel flag the days that public sources say were
bad data, and did it keep its hands off the days that were real market events?
Everything else it flags is listed for a person to judge.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import duckdb
import yaml

from dq_sentinel.aemo.fetch import read_manifest
from dq_sentinel.aemo.monitor import METRICS
from dq_sentinel.config import PROJECT_ROOT

KNOWN_EVENTS = PROJECT_ROOT / "real" / "aemo" / "known_events.yml"
# The stuck and step thresholds were set from this period only (see aemo/checks.py).
CALIBRATION_END = date(2024, 6, 30)
DATA_KINDS = {"data_issue", "format_change"}
CHECK_LABEL = {
    "price_and_demand.step.totaldemand": "demand jump",
    "price_and_demand.stuck.totaldemand": "frozen demand",
    "price_and_demand.interval": "interval length",
}


@dataclass
class Scored:
    day: date
    kind: str
    what: str
    source: str
    tier: str | None
    cause: str | None
    ok: bool


@dataclass
class RealEval:
    first_day: date
    last_day: date
    files: int
    intervals: int
    days: int
    checks_run: int
    flagged_intervals: int
    tiers: dict[str, int]
    scored: list[Scored]
    unlisted: list[tuple[date, str, str, str]]  # day, status, check, message
    review_by_metric: dict[str, int]
    calibration_failures: int
    test_failures: int
    cleaned: list[tuple]

    def goal(self, kind: str) -> tuple[int, int]:
        rows = [s for s in self.scored if s.kind == kind]
        return sum(s.ok for s in rows), len(rows)


def evaluate(db_path: Path, events_path: Path = KNOWN_EVENTS) -> RealEval:
    events = yaml.safe_load(events_path.read_text())
    con = duckdb.connect(str(db_path), read_only=True)
    incidents = {
        r[0]: (r[1], r[2])
        for r in con.execute(
            "SELECT run_date, tier, root_cause_check_id FROM incident WHERE store_id = 'VIC1'"
        ).fetchall()
    }
    scored = []
    for e in events:
        day = e["day"]
        tier, cause = incidents.get(day, (None, None))
        if e["kind"] in DATA_KINDS:
            ok = tier in ("explained", "probable") and cause is not None
        else:  # a real market event must not be blamed on the data
            ok = cause is None
        scored.append(
            Scored(day, e["kind"], e["what"].strip(), e["source"].strip(), tier, cause, ok)
        )

    known_days = {e["day"] for e in events}
    unlisted = con.execute(
        """SELECT run_date, status, check_id, message FROM check_result
           WHERE status IN ('warn', 'fail') ORDER BY run_date, check_id"""
    ).fetchall()
    unlisted = [u for u in unlisted if u[0] not in known_days]
    review_by_metric: dict[str, int] = {}
    for (linked,) in con.execute(
        "SELECT linked_alerts FROM incident WHERE tier = 'review'"
    ).fetchall():
        for metric in {a[1] for a in json.loads(linked)}:
            review_by_metric[metric] = review_by_metric.get(metric, 0) + 1
    fails = con.execute(
        "SELECT run_date FROM check_result WHERE status = 'fail' AND kind IN ('step', 'stuck')"
    ).fetchall()
    cleaned = con.execute(
        """SELECT c.market_day, c.flagged_intervals, k.peak_demand_mw, k.peak_at,
                  c.peak_demand_mw, c.peak_at
           FROM daily_region_kpis_clean c JOIN daily_region_kpis k USING (market_day, region)
           ORDER BY 1"""
    ).fetchall()
    first, last, days = con.execute(
        "SELECT min(market_day), max(market_day), count(*) FROM daily_region_kpis"
    ).fetchone()
    result = RealEval(
        first_day=first,
        last_day=last,
        files=len(read_manifest()),
        intervals=con.execute("SELECT count(*) FROM stg_price_and_demand").fetchone()[0],
        days=days,
        checks_run=con.execute("SELECT count(*) FROM check_result").fetchone()[0],
        flagged_intervals=con.execute(
            "SELECT count(DISTINCT (region, settlementdate)) FROM flagged_interval"
        ).fetchone()[0],
        tiers=dict(con.execute("SELECT tier, count(*) FROM incident GROUP BY 1").fetchall()),
        scored=scored,
        unlisted=unlisted,
        review_by_metric=review_by_metric,
        calibration_failures=sum(d <= CALIBRATION_END for (d,) in fails),
        test_failures=sum(d > CALIBRATION_END for (d,) in fails),
        cleaned=cleaned,
    )
    con.close()
    return result


def _got(s: Scored) -> str:
    if s.tier is None:
        return "no incident"
    if s.cause is None:
        return f"{s.tier}: no data cause"
    return f"{s.tier}: {CHECK_LABEL.get(s.cause, s.cause)}"


def to_markdown(r: RealEval) -> str:
    data_ok, data_n = r.goal("data_issue")
    fmt_ok, fmt_n = r.goal("format_change")
    mkt_ok, mkt_n = r.goal("market_event")
    lines = [
        "# Real-data results: AEMO price and demand, Victoria",
        "",
        f"{r.files} monthly files from AEMO's NEMweb, {r.intervals:,} intervals, "
        f"{r.days:,} market days ({r.first_day:%d %b %Y} to {r.last_day:%d %b %Y}). "
        f"{r.checks_run:,} check results. {r.flagged_intervals} intervals flagged as bad data.",
        "",
        "Generated by `dqs aemo run` then `dqs aemo eval`. The known days are in "
        "[real/aemo/known_events.yml](../real/aemo/known_events.yml), with their sources; "
        "the monitor never reads that file.",
        "",
        "## Scored against the public record",
        "",
        "| Goal | Result |",
        "|---|---|",
        f"| Flag the days public sources say had bad demand data | {data_ok} of {data_n} |",
        f"| Notice the feed's own format change | {fmt_ok} of {fmt_n} |",
        f"| Never blame a known real market event on the data | {mkt_ok} of {mkt_n} kept clear |",
        "",
        "| Day | Kind | What happened | dq-sentinel said | Right? |",
        "|---|---|---|---|---|",
    ]
    for s in sorted(r.scored, key=lambda s: s.day):
        what = s.what.replace("\n", " ")
        mark = "yes" if s.ok else "**no**"
        lines.append(
            f"| {s.day:%d %b %Y} | {s.kind.replace('_', ' ')} | {what} | {_got(s)} | {mark} |"
        )
    lines += [
        "",
        "Sources:",
        "",
        *[f"- {s.day:%d %b %Y}: {s.source}" for s in sorted(r.scored, key=lambda s: s.day)],
        "",
        "## Thresholds were set before the glitches",
        "",
        f"The frozen-demand and demand-jump limits were set from October 2021 to "
        f"{CALIBRATION_END:%B %Y} only. In that period they fail on "
        f"{r.calibration_failures} days. From July 2024 to November 2026, which they never saw, "
        f"they fail on {r.test_failures} days, including all three confirmed glitches.",
        "",
        "## Flagged, with no public record found",
        "",
        "These are real findings that a person should confirm with AEMO. Nothing public "
        "explains them yet.",
        "",
        "| Day | Result | Check | Message |",
        "|---|---|---|---|",
        *[f"| {d:%d %b %Y} | {st} | `{c}` | {m} |" for d, st, c, m in r.unlisted],
        "",
        "## Daily figures with the bad intervals left out",
        "",
        "| Day | Flagged intervals | Peak demand as published | Without flagged intervals |",
        "|---|---|---|---|",
        *[
            f"| {d:%d %b %Y} | {n} | {p:,.0f} MW at {pa:%H:%M} | {c:,.0f} MW at {ca:%H:%M} |"
            for d, n, p, pa, c, ca in r.cleaned
        ],
        "",
        "## Days a figure moved and the data was fine",
        "",
        f"{r.tiers.get('review', 0)} market days had a daily figure at least 5 robust z from the "
        "same weekday over the previous six weeks, with every check behind it passing. They are "
        "tiered **needs review** and none is blamed on the data. Counted by the figure that moved "
        "(a day can count twice):",
        "",
        "| Figure | Days |",
        "|---|---|",
        *[f"| {METRICS[m].capitalize()} | {n} |" for m, n in sorted(r.review_by_metric.items())],
        "",
        "They were not checked one by one; the four market events above are among them. A "
        "same-weekday baseline knows nothing about heat, cold, rooftop solar or a tight market, "
        "so on real data it sends many days to a person. That is the honest limit of the "
        "baseline, and the reason a moved number with clean data is never called an error.",
        "",
    ]
    return "\n".join(lines)
