from datetime import timedelta

import pandas as pd
from helpers import DAY, by_scope, check, make_ctx, pos_rows

from dq_sentinel.checks import balance

RULE = ("stock_counts", "stock_counts.balance")


def scenario(count_today: float, delivered: float = 0.0) -> pd.DataFrame:
    """Coffee beans at S1: 40 long blacks a day use 0.8 kg (P04 = 0.02 kg each)."""
    sales = [pos_rows("S1", DAY - timedelta(days=d), 40, product_id="P04") for d in range(0, 8)]
    counts = pd.DataFrame(
        {
            "business_date": [DAY - timedelta(days=1), DAY],
            "store_id": "S1",
            "ingredient_id": "I08",
            "on_hand_qty": [10.0, count_today],
            "unit": "kg",
        }
    )
    tables = {"stg_pos_sales": pd.concat(sales), "stg_stock_counts": counts}
    if delivered:
        tables["stg_deliveries"] = pd.DataFrame(
            {"business_date": [DAY], "delivery_line_id": ["x"], "store_id": "S1",
             "ingredient_id": "I08", "qty": [delivered], "unit": "kg", "unit_cost_cents": 6000}
        )  # fmt: skip
    return make_ctx(**tables)


def test_stock_that_adds_up_passes() -> None:
    ctx = scenario(count_today=9.2)  # 10 - 0.8 used
    assert by_scope(balance.balance(ctx, check(*RULE)))["S1"].status == "pass"


def test_a_count_with_an_extra_zero_fails() -> None:
    ctx = scenario(count_today=92.0)
    result = by_scope(balance.balance(ctx, check(*RULE)))["S1"]
    assert result.status == "fail"
    assert "coffee beans" in result.message
    assert result.sample[0]["ingredient_id"] == "I08"


def test_deliveries_are_counted_in() -> None:
    ctx = scenario(count_today=14.2, delivered=5.0)
    assert by_scope(balance.balance(ctx, check(*RULE)))["S1"].status == "pass"


def test_a_delivery_logged_in_grams_fails() -> None:
    ctx = scenario(count_today=14.2, delivered=5000.0)
    assert by_scope(balance.balance(ctx, check(*RULE)))["S1"].status == "fail"
