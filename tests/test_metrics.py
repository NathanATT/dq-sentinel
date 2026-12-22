from datetime import timedelta

import pandas as pd
from helpers import DAY, make_ctx

from dq_sentinel import metrics
from dq_sentinel.checks import save_results
from dq_sentinel.checks.base import CheckResult


def kpi_rows(store: str, revenue_today: float, weeks: int = 6) -> pd.DataFrame:
    days = [DAY - timedelta(weeks=w) for w in range(weeks, 0, -1)] + [DAY]
    revenue = [500_000 + 2_000 * i for i in range(weeks)] + [revenue_today]
    return pd.DataFrame(
        {
            "business_date": days,
            "store_id": store,
            "revenue_cents": revenue,
            "covers": 300,
            "avg_ticket_cents": [r / 300 for r in revenue],
            "food_cost_pct": 30.0,
            "waste_pct": 1.0,
        }
    )


def test_a_doubled_revenue_fails_upwards() -> None:
    ctx = make_ctx(daily_store_kpis=kpi_rows("S1", 1_000_000))
    alerts = {a.metric: a for a in metrics.detect(ctx.con, DAY, 60)}
    assert alerts["revenue_cents"].severity == "fail"
    assert alerts["revenue_cents"].direction == "up"
    assert "covers" not in alerts


def test_an_ordinary_day_raises_nothing() -> None:
    ctx = make_ctx(daily_store_kpis=kpi_rows("S1", 507_000))
    assert metrics.detect(ctx.con, DAY, 60) == []


def test_warmup_raises_nothing() -> None:
    ctx = make_ctx(daily_store_kpis=kpi_rows("S1", 1_000_000))
    assert metrics.detect(ctx.con, DAY, 10) == []


def test_days_with_failed_checks_leave_the_baseline() -> None:
    rows = kpi_rows("S1", 650_000)
    rows.loc[rows.business_date != DAY, "revenue_cents"] = [500_000, 500_000, 500_000, 600_000,
                                                            600_000, 600_000]  # fmt: skip
    ctx = make_ctx(daily_store_kpis=rows)
    # With every week in the baseline, 650k is ordinary enough.
    assert not [a for a in metrics.detect(ctx.con, DAY, 60) if a.metric == "revenue_cents"]
    bad = [CheckResult(DAY - timedelta(weeks=w), "pos_sales.unique.line_id", "pos_sales",
                       "unique", "S1", "fail") for w in (1, 2, 3)]  # fmt: skip
    save_results(ctx, bad)
    # Leave out the three 600k weeks and today stands out.
    alerts = [a for a in metrics.detect(ctx.con, DAY, 60) if a.metric == "revenue_cents"]
    assert alerts and alerts[0].severity == "fail"


def test_format_metric() -> None:
    assert metrics.format_metric("revenue_cents", 123_456) == "$1,235"
    assert metrics.format_metric("food_cost_pct", 31.26) == "31.3%"
