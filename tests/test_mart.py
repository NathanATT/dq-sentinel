from datetime import timedelta

from conftest import START, write_small

from dq_sentinel.pipeline.land import land_day, read_manifest
from dq_sentinel.pipeline.mart import build_kpis
from dq_sentinel.pipeline.warehouse import connect, load_reference


def build(tmp_path, files, days=2):
    data = write_small(tmp_path / "d", files)
    con = connect()
    load_reference(con, data)
    manifest = read_manifest(data)
    for i in range(days):
        day = START + timedelta(days=i)
        land_day(con, data, day, manifest)
        build_kpis(con, day)
    return con


def test_revenue_matches_sales_lines(tmp_path, small_files) -> None:
    con = build(tmp_path, small_files)
    kpi = con.execute(
        "SELECT sum(revenue_cents) FROM daily_store_kpis WHERE business_date = ?", [START]
    ).fetchone()[0]
    lines = con.execute(
        "SELECT sum(qty * unit_price_cents) FROM stg_pos_sales WHERE business_date = ?", [START]
    ).fetchone()[0]
    assert kpi == lines


def test_food_cost_needs_yesterdays_count(tmp_path, small_files) -> None:
    con = build(tmp_path, small_files)
    first, second = con.execute(
        "SELECT business_date, avg(food_cost_pct) FROM daily_store_kpis GROUP BY 1 ORDER BY 1"
    ).fetchall()
    assert first[1] is None
    assert 20 < second[1] < 40  # a café's food cost sits around 30%


def test_one_row_per_store_per_day(tmp_path, small_files) -> None:
    con = build(tmp_path, small_files, days=3)
    assert con.execute("SELECT count(*) FROM daily_store_kpis").fetchone()[0] == 12
