from datetime import timedelta

import pandas as pd
import pytest
from helpers import DAY, by_scope, check, make_ctx, pos_rows

from dq_sentinel.checks import statistical
from dq_sentinel.stats import robust_z, total_variation


def test_robust_z_ignores_one_bad_day_in_history() -> None:
    z, median = robust_z(100, [100, 98, 102, 101, 400], floor_share=0.0)
    assert median == 101
    assert abs(z) < 1


def test_robust_z_floor_stops_tiny_spreads_flagging_noise() -> None:
    z, _ = robust_z(104, [100, 100, 100, 100], floor_share=0.05)
    assert z == pytest.approx(0.8)


def test_total_variation_bounds() -> None:
    assert total_variation([1, 1], [2, 2]) == 0
    assert total_variation([1, 0], [0, 1]) == 1


def weekly_history(store: str, n: int, weeks: int = 6) -> list[pd.DataFrame]:
    return [pos_rows(store, DAY - timedelta(weeks=w), n + w) for w in range(1, weeks + 1)]


def test_volume_fails_when_a_file_is_doubled() -> None:
    today = pos_rows("S1", DAY, 200)
    ctx = make_ctx(stg_pos_sales=pd.concat([*weekly_history("S1", 200), today, today]))
    result = by_scope(statistical.volume(ctx, check("pos_sales", "pos_sales.volume")))["S1"]
    assert result.status == "fail"
    assert "about 204" in result.message


def test_volume_passes_on_a_normal_day_and_skips_in_warmup() -> None:
    sales = pd.concat([*weekly_history("S1", 200), pos_rows("S1", DAY, 205)])
    rule = check("pos_sales", "pos_sales.volume")
    assert by_scope(statistical.volume(make_ctx(stg_pos_sales=sales), rule))["S1"].status == "pass"
    early = make_ctx(stg_pos_sales=sales, day_index=10)
    assert by_scope(statistical.volume(early, rule))["S1"].status == "skip"


def test_distribution_catches_times_shifted_by_eleven_hours() -> None:
    history = [pos_rows("S2", DAY - timedelta(days=d), 90) for d in range(1, 15)]
    today = pos_rows("S2", DAY, 90)
    today["sale_ts"] = today["sale_ts"] + pd.Timedelta(hours=11)
    ctx = make_ctx(stg_pos_sales=pd.concat([*history, today]))
    rule = check("pos_sales", "pos_sales.distribution.sale_hour")
    result = by_scope(statistical.distribution(ctx, rule))["S2"]
    assert result.status == "fail"
    assert result.observed == 1.0


def test_distribution_passes_on_the_usual_profile() -> None:
    history = [pos_rows("S2", DAY - timedelta(days=d), 90) for d in range(1, 15)]
    ctx = make_ctx(stg_pos_sales=pd.concat([*history, pos_rows("S2", DAY, 90)]))
    rule = check("pos_sales", "pos_sales.distribution.sale_hour")
    assert by_scope(statistical.distribution(ctx, rule))["S2"].status == "pass"


def test_failed_days_are_left_out_of_the_baseline() -> None:
    from dq_sentinel.checks import save_results
    from dq_sentinel.checks.base import CheckResult

    ctx = make_ctx()
    bad_day = DAY - timedelta(days=7)
    save_results(ctx, [CheckResult(bad_day, "pos_sales.unique.line_id", "pos_sales", "unique",
                                   "S1", "fail")])  # fmt: skip
    days = [DAY - timedelta(days=7), DAY - timedelta(days=14)]
    assert statistical.clean_days(ctx, "pos_sales", "S1", days) == [days[1]]
    assert statistical.clean_days(ctx, "pos_sales", "S2", days) == days
