from datetime import datetime, timedelta

import pandas as pd
from helpers import DAY, by_scope, check, landed, make_ctx, pos_rows

from dq_sentinel.checks import values


def test_freshness_warns_when_late_and_fails_when_missing() -> None:
    files = landed("pos_sales")
    files[0].landed_at, files[0].status = datetime(2026, 3, 3, 7, 30), "late"
    files[1].landed_at, files[1].status, files[1].loaded = None, "missing", False
    ctx = make_ctx(landed_files=files)
    results = by_scope(values.freshness(ctx, check("pos_sales", "pos_sales.freshness")))
    assert results["S1"].status == "warn"
    assert results["S1"].observed == 90
    assert results["S2"].status == "fail"
    assert results["S3"].status == "pass"


def test_referential_lists_unknown_codes() -> None:
    sales = pos_rows("S2", DAY, 100)
    sales.loc[:7, "product_id"] = "P90"
    ctx = make_ctx(stg_pos_sales=sales)
    rule = check("pos_sales", "pos_sales.referential.product_id")
    result = by_scope(values.referential(ctx, rule))["S2"]
    assert result.status == "fail"
    assert result.failed_rows == 8
    assert "P90" in result.message


def test_referential_warns_on_a_single_stray_row() -> None:
    sales = pos_rows("S2", DAY, 1000)
    sales.loc[0, "product_id"] = "P90"
    ctx = make_ctx(stg_pos_sales=sales)
    rule = check("pos_sales", "pos_sales.referential.product_id")
    assert by_scope(values.referential(ctx, rule))["S2"].status == "warn"


def history_sales(days: int = 14) -> pd.DataFrame:
    parts = [pos_rows("S1", DAY - timedelta(days=d), 40) for d in range(1, days + 1)]
    return pd.concat(parts, ignore_index=True)


def test_range_against_history_catches_a_tenfold_price() -> None:
    today = pos_rows("S1", DAY, 40)
    today.loc[:4, "unit_price_cents"] = 5200
    ctx = make_ctx(stg_pos_sales=pd.concat([history_sales(), today]))
    rule = check("pos_sales", "pos_sales.range.unit_price_cents")
    result = by_scope(values.range_(ctx, rule))["S1"]
    assert result.status == "fail"
    assert result.failed_rows == 5
    assert "5200" in result.message


def test_range_skips_while_history_is_short() -> None:
    ctx = make_ctx(stg_pos_sales=pos_rows("S1", DAY, 40), day_index=3)
    rule = check("pos_sales", "pos_sales.range.unit_price_cents")
    assert by_scope(values.range_(ctx, rule))["S1"].status == "skip"


def test_upper_only_range_lets_low_stock_through() -> None:
    def counts(day, qty):
        return pd.DataFrame(
            {"business_date": day, "store_id": "S1", "ingredient_id": "I01",
             "on_hand_qty": qty, "unit": "L"}, index=[0]
        )  # fmt: skip

    history = [counts(DAY - timedelta(days=d), 50.0 + d) for d in range(1, 15)]
    ctx = make_ctx(stg_stock_counts=pd.concat([*history, counts(DAY, 0.5)]))
    rule = check("stock_counts", "stock_counts.range.on_hand_qty")
    assert by_scope(values.range_(ctx, rule))["S1"].status == "pass"
    ctx = make_ctx(stg_stock_counts=pd.concat([*history, counts(DAY, 600.0)]))
    assert by_scope(values.range_(ctx, rule))["S1"].status == "fail"


def test_static_range() -> None:
    ctx = make_ctx(stg_pos_sales=pos_rows("S4", DAY, 10, qty=[1] * 9 + [40]))
    result = by_scope(values.range_(ctx, check("pos_sales", "pos_sales.range.qty")))["S4"]
    assert (result.status, result.failed_rows) == ("fail", 1)
