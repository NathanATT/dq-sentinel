"""Score the monitor against the generator's ground truth.

The scoring window starts after the warm-up, since metric alerts and history
checks are switched off before then. Everything is counted per store-day,
because that is how incidents are opened.
"""

from __future__ import annotations

import json
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path

import duckdb
import pandas as pd

from dq_sentinel.checks.base import STORE_IDS
from dq_sentinel.config import DAYS, SEED, START_DATE, THRESHOLDS

GOALS = {
    "G1": ("Detect planted incidents", "at least 95% raise their expected alert"),
    "G2": ("Stay quiet on clean data", "fewer than 1 false failure per 30 store-days"),
    "G3": ("Name the right cause", "ranked first for at least 90% of metric-moving incidents"),
    "G4": ("Never invent a cause", "0 business changes blamed on the data"),
    "G5": ("Explain every alert", "100% of alerts with a message, owner and report"),
}


@dataclass
class TypeScore:
    planted: int = 0
    detected: int = 0
    moves_metric: int = 0
    cause_first: int = 0
    tiers: Counter = field(default_factory=Counter)


@dataclass
class EvalResult:
    profile: str
    window: tuple[date, date]
    store_days: int
    by_type: dict[str, TypeScore]
    decoys: list[dict]
    false_fail_days: list[tuple[date, str, str]]
    false_warn_days: list[tuple[date, str, str]]
    unexplained_alerts: int
    total_alerts: int
    missed: list[str]
    wrong_cause: list[str]
    wrong_detail: list[str] = field(default_factory=list)

    @property
    def planted(self) -> int:
        return sum(t.planted for t in self.by_type.values())

    @property
    def detected(self) -> int:
        return sum(t.detected for t in self.by_type.values())

    @property
    def metric_incidents(self) -> int:
        return sum(t.moves_metric for t in self.by_type.values())

    @property
    def cause_first(self) -> int:
        return sum(t.cause_first for t in self.by_type.values())

    @property
    def decoys_blamed(self) -> int:
        return sum(d["blamed"] for d in self.decoys)

    @property
    def false_per_30(self) -> float:
        return len(self.false_fail_days) / self.store_days * 30

    def goals(self) -> dict[str, tuple[str, bool]]:
        g1 = self.detected / self.planted if self.planted else 1.0
        g3 = self.cause_first / self.metric_incidents if self.metric_incidents else 1.0
        g5 = 1 - self.unexplained_alerts / self.total_alerts if self.total_alerts else 1.0
        return {
            "G1": (f"{self.detected} of {self.planted} ({g1:.0%})", g1 >= 0.95),
            "G2": (
                f"{self.false_per_30:.2f} per 30 store-days "
                f"({len(self.false_fail_days)} of {self.store_days})",
                self.false_per_30 < 1,
            ),
            "G3": (f"{self.cause_first} of {self.metric_incidents} ({g3:.0%})", g3 >= 0.9),
            "G4": (
                f"{self.decoys_blamed} of {sum(d['days'] for d in self.decoys)} decoy store-days",
                self.decoys_blamed == 0,
            ),
            "G5": (f"{g5:.0%} of {self.total_alerts} alerts", g5 == 1.0),
        }

    @property
    def all_met(self) -> bool:
        return all(ok for _, ok in self.goals().values())


def _days(start: str, end: str) -> list[date]:
    a, b = date.fromisoformat(start), date.fromisoformat(end)
    return [a + timedelta(days=i) for i in range((b - a).days + 1)]


def evaluate(truth_path: Path, db_path: Path, profile: str = "standard") -> EvalResult:
    truth = pd.read_csv(truth_path, keep_default_na=False)
    con = duckdb.connect(str(db_path), read_only=True)
    first = START_DATE + timedelta(days=THRESHOLDS.warmup_days)
    last = START_DATE + timedelta(days=DAYS - 1)

    checks = con.execute(
        "SELECT run_date, check_id, scope, status, message FROM check_result "
        "WHERE status IN ('warn', 'fail') AND run_date >= ?",
        [first],
    ).df()
    checks["run_date"] = checks["run_date"].dt.date
    alerts = con.execute(
        "SELECT run_date, store_id, metric, severity FROM metric_alert WHERE run_date >= ?",
        [first],
    ).df()
    alerts["run_date"] = alerts["run_date"].dt.date
    incidents = con.execute(
        "SELECT incident_id, run_date, store_id, tier, root_cause_check_id, owner, report_md, "
        "candidates "
        "FROM incident WHERE run_date >= ?",
        [first],
    ).df()
    incidents["run_date"] = incidents["run_date"].dt.date
    by_id = incidents.set_index("incident_id")

    covered: set[tuple[date, str]] = set()
    by_type: dict[str, TypeScore] = {}
    decoys, missed, wrong, wrong_detail = [], [], [], []
    planted = truth[truth["kind"] == "incident"]
    for row in truth.itertuples():
        days = _days(row.start_date, row.end_date)
        stores = row.stores.split(";")
        covered |= {(d, s) for d in days for s in stores}
        if row.kind == "decoy":
            tiers = [
                by_id.loc[f"{d:%Y%m%d}-{s}", "tier"] if f"{d:%Y%m%d}-{s}" in by_id.index else "none"
                for d in days
                for s in stores
            ]
            blamed = sum(t in ("explained", "probable") for t in tiers)
            decoys.append(
                {"id": row.incident_id, "type": row.type, "days": len(tiers),
                 "tiers": Counter(tiers), "blamed": blamed, "text": row.description}
            )  # fmt: skip
            continue

        score = by_type.setdefault(row.type, TypeScore())
        score.planted += 1
        expected = set(row.expected_checks.split(";"))
        hits = checks[
            checks["run_date"].isin(days)
            & checks["scope"].isin([*stores, "ALL"])
            & checks["check_id"].isin(expected)
            & (checks["status"] == row.expected_level)
        ]
        if len(hits):
            score.detected += 1
        else:
            missed.append(row.incident_id)

        keys = [f"{d:%Y%m%d}-{s}" for d in days for s in stores]
        if row.source != "pos_sales" and not row.moves_metric:
            keys.append(f"{days[0]:%Y%m%d}-ALL")
        found = [by_id.loc[k] for k in keys if k in by_id.index]
        for inc in found:
            score.tiers[inc["tier"]] += 1
        if str(row.moves_metric) == "True":
            score.moves_metric += 1
            causes = [
                by_id.loc[k, "root_cause_check_id"] if k in by_id.index else None for k in keys
            ]
            if causes and all(c in expected for c in causes):
                score.cause_first += 1
            else:
                wrong.append(row.incident_id)
                wrong_detail.append(_why_wrong(row, keys, expected, by_id, planted))

    def flagged_days(level: str) -> set[tuple[date, str, str]]:
        out: set[tuple[date, str, str]] = set()
        rows = checks[checks["status"] == level]
        for r in rows.itertuples():
            for s in STORE_IDS if r.scope == "ALL" else [r.scope]:
                out.add((r.run_date, s, r.check_id))
        for r in alerts[alerts["severity"] == level].itertuples():
            out.add((r.run_date, r.store_id, f"metric:{r.metric}"))
        return {x for x in out if (x[0], x[1]) not in covered}

    def per_store_day(items: set[tuple[date, str, str]]) -> list[tuple[date, str, str]]:
        grouped: dict[tuple[date, str], list[str]] = {}
        for d, s, what in items:
            grouped.setdefault((d, s), []).append(what)
        return sorted((d, s, ", ".join(sorted(w))) for (d, s), w in grouped.items())

    no_message = int((checks["message"].fillna("") == "").sum())
    no_owner = int(((incidents["tier"] != "review") & (incidents["owner"] == "")).sum())
    no_report = int((incidents["report_md"].fillna("") == "").sum())
    total_alerts = len(checks) + len(incidents)

    store_days = ((last - first).days + 1) * len(STORE_IDS)
    return EvalResult(
        profile=profile,
        window=(first, last),
        store_days=store_days,
        by_type=by_type,
        decoys=decoys,
        false_fail_days=per_store_day(flagged_days("fail")),
        false_warn_days=per_store_day(flagged_days("warn")),
        unexplained_alerts=no_message + no_owner + no_report,
        total_alerts=total_alerts,
        missed=missed,
        wrong_cause=wrong,
        wrong_detail=wrong_detail,
    )


def _why_wrong(row, keys, expected, by_id, planted) -> str:
    """Say what happened to an incident whose cause wasn't ranked first."""
    head = f"{row.incident_id} {row.type.replace('_', ' ')} ({row.stores}, {row.start_date})"
    others = planted[
        (planted["start_date"] <= row.end_date)
        & (planted["end_date"] >= row.start_date)
        & planted["stores"].apply(lambda s: bool(set(s.split(";")) & set(row.stores.split(";"))))
        & (planted["incident_id"] != row.incident_id)
    ]["incident_id"].tolist()
    found = [by_id.loc[k] for k in keys if k in by_id.index]
    if not found:
        return f"{head}: no incident opened."
    listed = [
        inc
        for inc in found
        if inc["tier"] == "probable" and set(json.loads(inc["candidates"])) & expected
    ]
    if others and len(listed) == len(found):
        ranks = [
            next(i for i, c in enumerate(json.loads(inc["candidates"]), 1) if c in expected)
            for inc in listed
        ]
        return (
            f"{head}: shares the store-day with {', '.join(others)}; tier probable, "
            f"listed as cause {', '.join(map(str, ranks))}."
        )
    return f"{head}: ranked first was {found[0]['root_cause_check_id']} ({found[0]['tier']})."


def to_markdown(r: EvalResult) -> str:
    first, last = r.window
    lines = [
        f"# Evaluation results: {r.profile} dataset",
        "",
        f"Seed {SEED}. {DAYS} days of data from {START_DATE:%d %b %Y}; scored from "
        f"{first:%d %b} to {last:%d %b %Y} after a {THRESHOLDS.warmup_days}-day warm-up. "
        f"{len(STORE_IDS)} stores, {r.store_days} store-days scored. "
        f"{r.planted} planted incidents, {len(r.decoys)} decoys.",
        "",
        "| Goal | Target | Result | Met |",
        "|---|---|---|---|",
    ]
    for key, (result, ok) in r.goals().items():
        name, target = GOALS[key]
        lines.append(f"| {key} {name} | {target} | {result} | {'yes' if ok else '**no**'} |")
    lines += [
        "",
        "## By incident type",
        "",
        "| Incident type | Planted | Detected | Moves a metric | Cause ranked first "
        "| Tiers (per store-day) |",
        "|---|---|---|---|---|---|",
    ]
    for kind, s in sorted(r.by_type.items()):
        tiers = ", ".join(f"{n} {t}" for t, n in sorted(s.tiers.items())) or "-"
        cause = f"{s.cause_first} of {s.moves_metric}" if s.moves_metric else "-"
        lines.append(
            f"| {kind.replace('_', ' ')} | {s.planted} | {s.detected} | {s.moves_metric} | "
            f"{cause} | {tiers} |"
        )
    lines += ["", "## Decoys (real business changes)", ""]
    lines += ["| Decoy | Store-days | Tiers given | Blamed on data |", "|---|---|---|---|"]
    for d in r.decoys:
        tiers = ", ".join(f"{n} {t}" for t, n in sorted(d["tiers"].items()))
        lines.append(f"| {d['text']} | {d['days']} | {tiers} | {d['blamed']} |")
    lines += ["", "## Alerts on store-days with nothing planted", ""]
    if not r.false_fail_days and not r.false_warn_days:
        lines.append("None.")
    for d, s, what in r.false_fail_days:
        lines.append(f"- **failure** {d:%a %d %b} {s}: {what}")
    for d, s, what in r.false_warn_days:
        lines.append(f"- warning {d:%a %d %b} {s}: {what}")
    if r.missed or r.wrong_cause:
        lines += ["", "## Misses", ""]
        lines += [f"- Not detected at the expected level: {i}" for i in r.missed]
        lines += [f"- Cause not ranked first: {d}" for d in r.wrong_detail]
    return "\n".join(lines) + "\n"
