"""Watch the business metrics at the end of the pipeline for unusual days.

Each store's metric is compared with the same weekday over the previous weeks,
using a median and MAD (robust z-score), so busy Saturdays are not alerts and
one bad day in the history barely moves the baseline. Days on which the store's
data failed a check, or the metric itself failed, are left out of the baseline.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta

import duckdb

from dq_sentinel.config import THRESHOLDS
from dq_sentinel.stats import robust_z

METRICS = {
    "revenue_cents": "revenue",
    "covers": "orders",
    "avg_ticket_cents": "average order value",
    "food_cost_pct": "food cost",
    "waste_pct": "waste",
}


def floor_share(metric: str) -> float:
    if metric == "waste_pct":
        return THRESHOLDS.waste_mad_floor_share
    return THRESHOLDS.mad_floor_share


def format_metric(metric: str, value: float) -> str:
    if metric in ("revenue_cents", "avg_ticket_cents"):
        return f"${value / 100:,.0f}" if metric == "revenue_cents" else f"${value / 100:,.2f}"
    if metric.endswith("_pct"):
        return f"{value:,.1f}%"
    return f"{value:,.0f}"


@dataclass
class MetricAlert:
    run_date: date
    store_id: str
    metric: str
    value: float
    baseline: float
    robust_z: float
    severity: str  # warn or fail
    direction: str  # up or down

    @property
    def label(self) -> str:
        return METRICS[self.metric]

    def describe(self) -> str:
        return (
            f"{self.label.capitalize()} at {self.store_id} was "
            f"{format_metric(self.metric, self.value)} against a usual "
            f"{format_metric(self.metric, self.baseline)}"
        )

    def as_row(self) -> list[object]:
        return [
            self.run_date,
            self.store_id,
            self.metric,
            self.value,
            self.baseline,
            self.robust_z,
            self.severity,
            self.direction,
        ]


def _clean_store_days(con: duckdb.DuckDBPyConnection, store: str) -> set[date]:
    rows = con.execute(
        """
        SELECT run_date FROM check_result WHERE scope IN (?, 'ALL') AND status = 'fail'
        UNION
        SELECT run_date FROM metric_alert WHERE store_id = ? AND severity = 'fail'
        """,
        [store, store],
    ).fetchall()
    return {r[0] for r in rows}


def detect(con: duckdb.DuckDBPyConnection, day: date, day_index: int) -> list[MetricAlert]:
    if day_index < THRESHOLDS.warmup_days:
        return []
    weeks = [day - timedelta(weeks=w) for w in range(1, THRESHOLDS.baseline_weeks + 1)]
    kpis = con.execute(
        "SELECT * FROM daily_store_kpis WHERE business_date IN (SELECT unnest(?::DATE[]))",
        [[day, *weeks]],
    ).df()
    alerts = []
    for store, rows in kpis.groupby("store_id", sort=True):
        dirty = _clean_store_days(con, store)
        dates = rows["business_date"].dt.date
        today = rows[dates == day]
        history = rows[(dates != day) & ~dates.isin(dirty)]
        if today.empty or len(history) < THRESHOLDS.min_baseline_points:
            continue
        for metric in METRICS:
            value = today[metric].iloc[0]
            past = history[metric].dropna()
            if value is None or value != value or len(past) < THRESHOLDS.min_baseline_points:
                continue
            z, median = robust_z(float(value), past.tolist(), floor_share(metric))
            if abs(z) < THRESHOLDS.z_warn:
                continue
            alerts.append(
                MetricAlert(
                    day,
                    store,
                    metric,
                    float(value),
                    median,
                    round(z, 2),
                    "fail" if abs(z) >= THRESHOLDS.z_fail else "warn",
                    "up" if z > 0 else "down",
                )
            )
    return alerts


def save_alerts(con: duckdb.DuckDBPyConnection, alerts: list[MetricAlert]) -> None:
    if alerts:
        con.executemany(
            "INSERT INTO metric_alert VALUES (?, ?, ?, ?, ?, ?, ?, ?)", [a.as_row() for a in alerts]
        )
