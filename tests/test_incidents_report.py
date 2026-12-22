from datetime import date

from helpers import make_ctx

from dq_sentinel.checks.base import CheckResult
from dq_sentinel.contracts import load_contracts
from dq_sentinel.incidents import build_incidents
from dq_sentinel.lineage import Lineage
from dq_sentinel.metrics import MetricAlert

DAY = date(2026, 3, 2)


def chk(check_id, scope="S1", status="fail", message="", rows=0, sample=None):
    source, kind = check_id.split(".")[:2]
    return CheckResult(DAY, check_id, source, kind, scope, status, failed_rows=rows,
                       message=message, sample=sample or [])  # fmt: skip


def build(results, alerts):
    ctx = make_ctx()
    return build_incidents(ctx.con, DAY, results, alerts, Lineage.load(), load_contracts())


def test_one_incident_per_store_day_with_a_readable_report() -> None:
    results = [
        chk("pos_sales.unique.line_id", rows=500, message="500 of 1000 rows repeat a line_id.",
            sample=[{"line_id": "S1-1", "copies": 2}]),
        chk("pos_sales.volume", message="S1 sent 1000 lines."),
        chk("pos_sales.unique.line_id", scope="S2", status="pass"),
    ]  # fmt: skip
    alerts = [MetricAlert(DAY, "S1", "revenue_cents", 1_000_000, 500_000, 20.0, "fail", "up")]
    (incident,) = build(results, alerts)
    assert incident.incident_id == "20260302-S1"
    assert incident.tier == "explained"
    assert incident.owner == "Store Operations"
    report = incident.report_md
    assert "Revenue at Fitzroy (S1) jumped to $10,000 (usual $5,000)" in report
    assert "500 of 1000 rows repeat a line_id." in report
    assert "| S1-1 | 2 |" in report
    assert "Remove the duplicate load" in report


def test_a_late_shared_file_is_one_incident_for_every_store() -> None:
    (incident,) = build([chk("deliveries.freshness", scope="ALL", status="warn")], [])
    assert incident.store_id == "ALL"
    assert "every store" in incident.headline
    assert "Nothing to fix today" in incident.report_md


def test_metric_warnings_alone_open_nothing() -> None:
    alerts = [MetricAlert(DAY, "S2", "revenue_cents", 560_000, 500_000, 3.4, "warn", "up")]
    assert build([], alerts) == []


def test_a_real_change_asks_for_review() -> None:
    alerts = [MetricAlert(DAY, "S4", "covers", 0, 280, -20.0, "fail", "down")]
    (incident,) = build([chk("pos_sales.volume", scope="S4", message="S4 sent 0 lines.")], alerts)
    assert incident.tier == "review"
    assert incident.root_cause_check_id is None
    assert "The change may be real" in incident.report_md
    assert "Ask the store whether something changed" in incident.report_md
