"""Group a day's alerts into incidents and write a plain-English report for each.

One store-day with anything flagged becomes one incident, so one broken file
doesn't produce eight separate alerts. A shared file that is late or broken
with no effect on any metric becomes a single incident for all stores. Metric
warnings on their own don't open an incident; they stay on the scorecard.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import duckdb
from jinja2 import Environment, FileSystemLoader

from dq_sentinel.checks.base import ALL, STORE_IDS, CheckResult
from dq_sentinel.contracts import Contract
from dq_sentinel.lineage import Lineage
from dq_sentinel.metrics import MetricAlert, format_metric
from dq_sentinel.trace import EXPLAINED, PROBABLE, REVIEW, Trace, trace

TEMPLATES = Path(__file__).parent / "templates"
TIER_LABEL = {EXPLAINED: "Explained", PROBABLE: "Probable cause", REVIEW: "Needs review"}

NEXT_STEP = {
    "schema": "Ask {owner} to re-send the file with the agreed columns, then re-run the day.",
    "freshness_fail": (
        "Chase {owner} for the missing file. Until it arrives, treat this day's numbers "
        "for the store as incomplete."
    ),
    "freshness_warn": (
        "Nothing to fix today: the file was loaded. If it keeps happening, raise the "
        "deadline with {owner}."
    ),
    "unique": (
        "Remove the duplicate load and re-run the day. The dashboard double-counts until then."
    ),
    "accepted_values": (
        "Ask {owner} to confirm the unit and correct the file. Numbers built on it are wrong."
    ),
    "range": "Check the flagged rows with {owner}, correct them at the source and re-run the day.",
    "referential": (
        "Add the missing codes to the master list, or fix them on the till, so these sales "
        "count towards stock usage."
    ),
    "not_null": "Find out why the till sent blank codes, and fix the rows at the source.",
    "distribution": "Check the till's clock and time zone setting with {owner}.",
    "balance": (
        "Recount the flagged items, and check yesterday's count, before trusting today's food cost."
    ),
    "review": (
        "Ask the store whether something changed (a closure, a promotion, broken "
        "equipment) before acting on the number."
    ),
}


@dataclass
class Incident:
    incident_id: str
    run_date: date
    store_id: str
    tier: str
    confidence: str
    root_cause_check_id: str | None
    owner: str
    headline: str
    metrics_moved: int
    candidates: list[str]
    alerts: list[MetricAlert]
    report_md: str

    def as_row(self) -> list[object]:
        return [
            self.incident_id,
            self.run_date,
            self.store_id,
            self.tier,
            self.confidence,
            self.root_cause_check_id,
            self.owner,
            self.headline,
            self.metrics_moved,
            json.dumps(self.candidates),
            json.dumps([a.as_row()[1:] for a in self.alerts], default=str),
            self.report_md,
        ]


def _store_names(con: duckdb.DuckDBPyConnection) -> dict[str, str]:
    return dict(con.execute("SELECT store_id, store_name FROM stores").fetchall())


def _alert_text(a: MetricAlert) -> str:
    verb = "rose" if a.direction == "up" else "fell"
    return (
        f"{a.label.capitalize()} {verb} to {format_metric(a.metric, a.value)} against a usual "
        f"{format_metric(a.metric, a.baseline)} (robust z {a.robust_z:+.1f})."
    )


def _headline(t: Trace, where: str) -> str:
    if t.alerts:
        a = max(t.alerts, key=lambda x: abs(x.robust_z))
        verb = "jumped" if a.direction == "up" else "dropped"
        return (
            f"{a.label.capitalize()} at {where} {verb} to {format_metric(a.metric, a.value)} "
            f"(usual {format_metric(a.metric, a.baseline)})"
        )
    if t.root_cause:
        return f"Data issue at {where}, no effect on the dashboard"
    return f"Unusual data at {where}"


def _next_step(t: Trace, contracts: dict[str, Contract]) -> str:
    if t.root_cause is None:
        return NEXT_STEP["review"]
    kind = t.root_cause.kind
    if kind == "freshness":
        kind = f"freshness_{t.root_cause.status}"
    owner = contracts[t.root_cause.source].owner
    return NEXT_STEP[kind].format(owner=owner)


def _sample_table(check: CheckResult) -> tuple[list[str], list[list[str]]]:
    if not check.sample:
        return [], []
    columns = [c for c in check.sample[0] if c not in ("lo", "hi")][:8]
    rows = []
    for r in check.sample[:3]:
        rows.append([_fmt(r.get(c)) for c in columns])
    return columns, rows


def _fmt(v: object) -> str:
    if v is None:
        return "(blank)"
    if isinstance(v, float):
        return f"{v:.4g}"
    return str(v).replace("T00:00:00.000", "").replace(".000", "")


def render(
    incident_id: str,
    t: Trace,
    contracts: dict[str, Contract],
    store_names: dict[str, str],
) -> Incident:
    where = "every store" if t.store_id == ALL else f"{store_names[t.store_id]} ({t.store_id})"
    owner = steward = ""
    if t.root_cause:
        contract = contracts[t.root_cause.source]
        owner, steward = contract.owner, contract.steward
    causes = [c.check for c in t.candidates] if t.tier == PROBABLE else [t.root_cause]
    columns, sample = _sample_table(t.root_cause) if t.root_cause else ([], [])
    env = Environment(loader=FileSystemLoader(TEMPLATES), keep_trailing_newline=True)
    headline = _headline(t, where)
    report = env.get_template("incident.md.j2").render(
        headline=headline,
        where=where,
        day=f"{t.run_date:%a %d %b %Y}",
        tier=t.tier,
        tier_label=TIER_LABEL[t.tier],
        incident_id=incident_id,
        alerts=[{"text": _alert_text(a)} for a in sorted(t.alerts, key=lambda a: a.metric)],
        cause=t.root_cause,
        causes=[c for c in causes if c is not None],
        owner=owner,
        steward=steward,
        sample=sample,
        sample_columns=columns,
        others=t.other_checks,
        next_step=_next_step(t, contracts),
    )
    return Incident(
        incident_id=incident_id,
        run_date=t.run_date,
        store_id=t.store_id,
        tier=t.tier,
        confidence=t.confidence,
        root_cause_check_id=t.root_cause.check_id if t.root_cause else None,
        owner=owner,
        headline=headline,
        metrics_moved=len(t.alerts),
        candidates=[c.check.check_id for c in t.candidates],
        alerts=t.alerts,
        report_md=report,
    )


def build_incidents(
    con: duckdb.DuckDBPyConnection,
    day: date,
    results: list[CheckResult],
    alerts: list[MetricAlert],
    lineage: Lineage,
    contracts: dict[str, Contract],
) -> list[Incident]:
    traces: list[Trace] = []
    shared_only: list[CheckResult] = []
    for store in STORE_IDS:
        checks = [r for r in results if r.scope in (store, ALL)]
        flagged = [c for c in checks if c.status in ("warn", "fail")]
        store_alerts = [a for a in alerts if a.store_id == store]
        # Warnings on metrics alone stay on the scorecard; an incident needs a failure.
        if not any(a.severity == "fail" for a in store_alerts):
            store_alerts = []
        if not flagged and not store_alerts:
            continue
        if not store_alerts and flagged and all(c.scope == ALL for c in flagged):
            shared_only.extend(c for c in flagged if c not in shared_only)
            continue
        traces.append(trace(day, store, checks, store_alerts, lineage))
    if shared_only:
        traces.append(trace(day, ALL, shared_only, [], lineage))

    names = _store_names(con)
    return [render(f"{day:%Y%m%d}-{t.store_id}", t, contracts, names) for t in traces]


def save_incidents(con: duckdb.DuckDBPyConnection, incidents: list[Incident]) -> None:
    if incidents:
        con.executemany(
            "INSERT INTO incident VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [i.as_row() for i in incidents],
        )
