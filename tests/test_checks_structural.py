import pandas as pd
from helpers import DAY, by_scope, check, landed, make_ctx, pos_rows

from dq_sentinel.checks import structural
from dq_sentinel.pipeline.land import STAGING


def test_schema_fails_on_a_renamed_column() -> None:
    files = landed("pos_sales")
    files[1].columns = [c if c != "qty" else "quantity" for c in STAGING["pos_sales"]]
    ctx = make_ctx(landed_files=files)
    results = by_scope(structural.schema(ctx, check("pos_sales", "pos_sales.schema")))
    assert results["S2"].status == "fail"
    assert "missing column qty" in results["S2"].message
    assert "quantity" in results["S2"].message
    assert results["S1"].status == "pass"


def test_schema_warns_on_an_extra_column() -> None:
    files = landed("waste_log")
    files[0].columns = [*STAGING["waste_log"], "notes"]
    ctx = make_ctx(landed_files=files)
    (result,) = structural.schema(ctx, check("waste_log", "waste_log.schema"))
    assert (result.scope, result.status) == ("ALL", "warn")


def test_not_null_fails_above_the_share_and_keeps_samples() -> None:
    sales = pos_rows("S1", DAY, 100)
    sales.loc[:9, "product_id"] = None
    ctx = make_ctx(stg_pos_sales=pd.concat([sales, pos_rows("S2", DAY, 100)]))
    results = by_scope(
        structural.not_null(ctx, check("pos_sales", "pos_sales.not_null.product_id"))
    )
    assert results["S1"].status == "fail"
    assert results["S1"].failed_rows == 10
    assert len(results["S1"].sample) == 5
    assert results["S2"].status == "pass"


def test_unique_catches_a_file_sent_twice() -> None:
    sales = pos_rows("S3", DAY, 50)
    ctx = make_ctx(stg_pos_sales=pd.concat([sales, sales]))
    results = by_scope(structural.unique(ctx, check("pos_sales", "pos_sales.unique.line_id")))
    assert results["S3"].status == "fail"
    assert results["S3"].failed_rows == 50
    assert results["S3"].sample[0]["copies"] == 2


def test_unique_on_two_columns() -> None:
    counts = pd.DataFrame(
        {
            "business_date": DAY,
            "store_id": ["S1", "S1", "S1"],
            "ingredient_id": ["I01", "I01", "I02"],
            "on_hand_qty": [1.0, 2.0, 3.0],
            "unit": "L",
        }
    )
    ctx = make_ctx(stg_stock_counts=counts)
    rule = check("stock_counts", "stock_counts.unique.store_ingredient")
    assert by_scope(structural.unique(ctx, rule))["S1"].status == "fail"


def test_accepted_values_names_what_it_found() -> None:
    deliveries = pd.DataFrame(
        {
            "business_date": DAY,
            "delivery_line_id": ["a", "b", "c"],
            "store_id": ["S1", "S1", "S2"],
            "ingredient_id": "I04",
            "qty": [1.0, 1000.0, 1.0],
            "unit": ["kg", "g", "kg"],
            "unit_cost_cents": 2300,
        }
    )
    ctx = make_ctx(stg_deliveries=deliveries)
    results = by_scope(
        structural.accepted_values(ctx, check("deliveries", "deliveries.accepted_values.unit"))
    )
    assert results["S1"].status == "fail"
    assert "found g" in results["S1"].message
    assert results["S2"].status == "pass"
    assert results["S4"].status == "pass"  # shared file loaded, no rows for S4
