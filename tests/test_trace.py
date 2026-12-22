from datetime import date

from dq_sentinel.checks.base import CheckResult
from dq_sentinel.lineage import Lineage
from dq_sentinel.metrics import MetricAlert
from dq_sentinel.trace import EXPLAINED, PROBABLE, REVIEW, trace

DAY = date(2026, 3, 2)
LINEAGE = Lineage.load()


def chk(check_id: str, status: str = "fail", scope: str = "S1", rows: int = 10) -> CheckResult:
    source, kind = check_id.split(".")[:2]
    return CheckResult(DAY, check_id, source, kind, scope, status, failed_rows=rows)


def alert(metric: str, direction: str = "up", severity: str = "fail") -> MetricAlert:
    return MetricAlert(DAY, "S1", metric, 2.0, 1.0, 9.0, severity, direction)


def test_lineage_reaches_source_columns() -> None:
    cols = LINEAGE.source_columns("food_cost_pct")
    assert "stock_counts.on_hand_qty" in cols
    assert "pos_sales.unit_price_cents" in cols  # through revenue
    assert "pos_sales.sale_ts" not in cols
    assert LINEAGE.source_tables("revenue_cents") == {"pos_sales": 1}
    assert LINEAGE.source_columns("food_cost_pct")["pos_sales.qty"] == 3
    assert LINEAGE.source_columns("food_cost_pct")["deliveries.qty"] == 2


def test_duplicate_file_is_explained_by_the_unique_check() -> None:
    checks = [
        chk("pos_sales.unique.line_id"),
        chk("pos_sales.volume"),
        chk("stock_counts.balance"),
    ]
    t = trace(DAY, "S1", checks, [alert("revenue_cents", "up")], LINEAGE)
    assert t.tier == EXPLAINED
    assert t.root_cause.check_id == "pos_sales.unique.line_id"


def test_volume_alone_never_explains_a_metric() -> None:
    t = trace(DAY, "S1", [chk("pos_sales.volume")], [alert("revenue_cents", "down")], LINEAGE)
    assert t.tier == REVIEW
    assert t.root_cause is None


def test_balance_explains_only_when_its_inputs_are_clean() -> None:
    alone = trace(DAY, "S1", [chk("stock_counts.balance")], [alert("food_cost_pct")], LINEAGE)
    assert (alone.tier, alone.root_cause.check_id) == (EXPLAINED, "stock_counts.balance")
    with_range = trace(
        DAY,
        "S1",
        [chk("stock_counts.balance"), chk("stock_counts.range.on_hand_qty")],
        [alert("food_cost_pct")],
        LINEAGE,
    )
    assert with_range.root_cause.check_id == "stock_counts.range.on_hand_qty"


def test_checks_off_the_metrics_lineage_are_not_causes() -> None:
    t = trace(
        DAY,
        "S1",
        [chk("pos_sales.distribution.sale_hour")],
        [alert("revenue_cents", "down")],
        LINEAGE,
    )
    assert t.tier == REVIEW
    assert [c.check_id for c in t.other_checks] == ["pos_sales.distribution.sale_hour"]


def test_two_sources_failing_is_only_probable() -> None:
    checks = [chk("deliveries.range.qty"), chk("stock_counts.range.on_hand_qty")]
    t = trace(DAY, "S1", checks, [alert("food_cost_pct")], LINEAGE)
    assert t.tier == PROBABLE
    assert len(t.candidates) == 2


def test_direction_must_fit() -> None:
    t = trace(DAY, "S1", [chk("pos_sales.unique.line_id")], [alert("revenue_cents", "down")],
              LINEAGE)  # fmt: skip
    assert t.tier == PROBABLE


def test_a_lone_warning_without_metric_impact_is_explained() -> None:
    t = trace(DAY, "S1", [chk("pos_sales.freshness", "warn", rows=0)], [], LINEAGE)
    assert t.tier == EXPLAINED
    assert not t.moved_metrics


def test_two_problems_at_once_rank_the_one_behind_the_biggest_move_first() -> None:
    checks = [chk("pos_sales.range.unit_price_cents"), chk("deliveries.range.qty")]
    alerts = [
        MetricAlert(DAY, "S1", "revenue_cents", 2.0, 1.0, 9.0, "fail", "up"),
        MetricAlert(DAY, "S1", "food_cost_pct", 900.0, 30.0, 600.0, "fail", "up"),
    ]
    t = trace(DAY, "S1", checks, alerts, LINEAGE)
    assert t.tier == PROBABLE
    assert t.root_cause.check_id == "deliveries.range.qty"
