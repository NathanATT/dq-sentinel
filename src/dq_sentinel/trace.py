"""Trace a store-day's alerts back to their most likely cause.

1. Collect the checks that warned or failed for the store (or for a file shared
   by every store) and the metrics that moved.
2. Drop symptoms. A volume change can be real trade, so it never explains
   anything on its own. The stock balance check reads four sources, so it only
   counts as a cause when none of those sources failed its own checks.
3. If metrics moved, keep only checks on columns the lineage says those metrics
   are built from.
4. Rank what is left: failures before warnings, then the check closest in the
   lineage to the metric that moved most, then closest to any moved metric,
   then the most specific kind of check. Then assign a tier:

   explained     one source fails, and the direction fits (with no metric moved,
                 one source with a warning or failure is enough)
   probable      several sources, or only warnings: listed in rank order
   needs review  metrics moved and no check explains it; the change may be real
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

from dq_sentinel.checks.base import CheckResult
from dq_sentinel.lineage import Lineage
from dq_sentinel.metrics import MetricAlert

EXPLAINED, PROBABLE, REVIEW = "explained", "probable", "review"
CONFIDENCE = {EXPLAINED: "high", PROBABLE: "medium", REVIEW: "low"}

SYMPTOMS = {"volume"}
DERIVED = {"balance"}
# Checks about whole rows or whole files relate to every column of their table.
TABLE_LEVEL = {"schema", "freshness", "unique", "volume", "balance", "completeness", "interval"}
SPECIFICITY = [
    "schema",
    "freshness",
    "completeness",
    "interval",
    "unique",
    "market_limits",
    "step",
    "stuck",
    "accepted_values",
    "range",
    "referential",
    "not_null",
    "distribution",
    "balance",
    "volume",
]
# For row-count metrics, some failures can only push the number one way.
DIRECTION = {"freshness": "down", "schema": "down", "unique": "up"}
COUNT_METRICS = {"revenue_cents", "covers"}


@dataclass
class Candidate:
    check: CheckResult
    distance: int | None
    distance_to_biggest: int | None = None

    @property
    def rank_key(self) -> tuple:
        return (
            0 if self.check.status == "fail" else 1,
            self.distance_to_biggest if self.distance_to_biggest is not None else 99,
            self.distance if self.distance is not None else 99,
            SPECIFICITY.index(self.check.kind),
            -(self.check.failed_rows or 0),
            self.check.check_id,
        )


@dataclass
class Trace:
    run_date: date
    store_id: str
    tier: str
    root_cause: CheckResult | None
    candidates: list[Candidate]
    alerts: list[MetricAlert]
    other_checks: list[CheckResult] = field(default_factory=list)

    @property
    def confidence(self) -> str:
        return CONFIDENCE[self.tier]

    @property
    def moved_metrics(self) -> bool:
        return bool(self.alerts)


def _column_of(check: CheckResult) -> str | None:
    parts = check.check_id.split(".")
    return parts[2] if len(parts) > 2 else None


def _distance(check: CheckResult, alerts: list[MetricAlert], lineage: Lineage) -> int | None:
    best = None
    for alert in alerts:
        if check.kind in TABLE_LEVEL:
            d = lineage.source_tables(alert.metric).get(check.source)
        else:
            column = check.check_id.split(".")[-1]
            if check.kind == "distribution":
                column = "sale_ts"
            d = lineage.source_columns(alert.metric).get(f"{check.source}.{column}")
        if d is not None and (best is None or d < best):
            best = d
    return best


def trace(
    run_date: date,
    store_id: str,
    checks: list[CheckResult],
    alerts: list[MetricAlert],
    lineage: Lineage,
) -> Trace:
    flagged = [c for c in checks if c.status in ("warn", "fail")]
    direct_sources = {c.source for c in flagged if c.kind not in SYMPTOMS | DERIVED}
    possible = []
    for c in flagged:
        if c.kind in SYMPTOMS:
            continue
        if c.kind in DERIVED and direct_sources & set(lineage.sources):
            continue
        possible.append(c)

    if alerts:
        biggest = max(alerts, key=lambda a: (abs(a.robust_z), a.metric))
        scored = [
            Candidate(c, _distance(c, alerts, lineage), _distance(c, [biggest], lineage))
            for c in possible
        ]
        candidates = [c for c in scored if c.distance is not None]
    else:
        candidates = [Candidate(c, None) for c in possible]
    candidates.sort(key=lambda c: c.rank_key)
    chosen = {id(c.check) for c in candidates}
    others = [c for c in flagged if id(c) not in chosen]

    if not candidates:
        tier = REVIEW if alerts else (REVIEW if others else EXPLAINED)
        return Trace(run_date, store_id, tier, None, [], alerts, others)

    top = candidates[0].check
    sources = {c.check.source for c in candidates}
    tier = EXPLAINED
    if len(sources) > 1 or (alerts and top.status != "fail"):
        tier = PROBABLE
    expected = DIRECTION.get(top.kind)
    if expected and any(a.metric in COUNT_METRICS and a.direction != expected for a in alerts):
        tier = PROBABLE
    return Trace(run_date, store_id, tier, top, candidates, alerts, others)
