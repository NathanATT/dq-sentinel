from datetime import date

import pandas as pd

from dq_sentinel.checks import save_results
from dq_sentinel.checks.base import CheckResult, Context
from dq_sentinel.evaluate import evaluate, to_markdown
from dq_sentinel.pipeline.warehouse import connect, save_copy

DAY = date(2026, 3, 2)


def truth_row(**kw):
    row = {
        "incident_id": "INC01", "kind": "incident", "type": "duplicate_file",
        "start_date": "2026-03-02", "end_date": "2026-03-02", "stores": "S1",
        "source": "pos_sales", "expected_level": "fail",
        "expected_checks": "pos_sales.unique.line_id", "moves_metric": True, "description": "x",
    }  # fmt: skip
    row.update(kw)
    return row


def write_db(tmp_path, results, incidents):
    con = connect()
    save_results(Context(con, DAY, {}, []), results)
    for row in incidents:
        con.execute(
            "INSERT INTO incident VALUES (?, ?, ?, ?, 'high', ?, 'Store Operations', 'h', 1, "
            "'[]', '[]', 'report')",
            row,
        )
    path = tmp_path / "dq.duckdb"
    save_copy(con, path)
    return path


def test_detected_and_named(tmp_path) -> None:
    results = [
        CheckResult(DAY, "pos_sales.unique.line_id", "pos_sales", "unique", "S1", "fail",
                    message="dupes"),
    ]  # fmt: skip
    db = write_db(tmp_path, results, [["20260302-S1", DAY, "S1", "explained",
                                       "pos_sales.unique.line_id"]])  # fmt: skip
    truth = tmp_path / "truth.csv"
    pd.DataFrame([truth_row()]).to_csv(truth, index=False)
    r = evaluate(truth, db)
    assert (r.detected, r.cause_first, r.false_fail_days) == (1, 1, [])
    assert r.all_met
    assert "| duplicate file | 1 | 1 | 1 | 1 of 1 |" in to_markdown(r)


def test_failures_on_clean_days_and_blamed_decoys_count_against(tmp_path) -> None:
    results = [
        CheckResult(DAY, "pos_sales.volume", "pos_sales", "volume", "S2", "fail", message="v"),
    ]
    db = write_db(tmp_path, results, [["20260302-S3", DAY, "S3", "explained",
                                       "pos_sales.freshness"]])  # fmt: skip
    truth = tmp_path / "truth.csv"
    decoy = truth_row(incident_id="DEC01", kind="decoy", type="promo_week", stores="S3",
                      expected_level="review", expected_checks="", source="business")  # fmt: skip
    pd.DataFrame([truth_row(stores="S1"), decoy]).to_csv(truth, index=False)
    r = evaluate(truth, db)
    assert r.missed == ["INC01"]
    assert [(d, s) for d, s, _ in r.false_fail_days] == [(DAY, "S2")]
    assert r.decoys_blamed == 1
    assert not r.all_met
