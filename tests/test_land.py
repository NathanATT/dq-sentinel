import copy
from datetime import date, datetime

from conftest import START, write_small

from dq_sentinel.pipeline.land import arrival_status, land_day, read_manifest
from dq_sentinel.pipeline.warehouse import connect, load_reference


def test_arrival_status_windows() -> None:
    day = date(2026, 2, 1)
    assert arrival_status(day, datetime(2026, 2, 2, 5, 59)) == "on_time"
    assert arrival_status(day, datetime(2026, 2, 2, 6, 1)) == "late"
    assert arrival_status(day, datetime(2026, 2, 2, 10, 1)) == "missing"
    assert arrival_status(day, None) == "missing"


def test_land_day_loads_every_file(tmp_path, small_files) -> None:
    data = write_small(tmp_path / "d", small_files)
    con = connect()
    load_reference(con, data)
    results = land_day(con, data, START, read_manifest(data))
    assert len(results) == 7
    assert all(r.loaded and r.status == "on_time" for r in results)
    landed = con.execute("SELECT count(*) FROM stg_pos_sales").fetchone()[0]
    assert landed == sum(r.row_count for r in results if r.source == "pos_sales")


def test_renamed_column_blocks_the_load(tmp_path, small_files) -> None:
    files = copy.deepcopy(small_files)
    target = next(f for f in files if f.name == "pos_sales_S2.csv" and f.business_date == START)
    target.frame = target.frame.rename(columns={"qty": "quantity"})
    data = write_small(tmp_path / "d", files)
    con = connect()
    results = {r.file: r for r in land_day(con, data, START, read_manifest(data))}
    assert not results["pos_sales_S2.csv"].loaded
    assert "qty" in results["pos_sales_S2.csv"].note
    stores = {r[0] for r in con.execute("SELECT DISTINCT store_id FROM stg_pos_sales").fetchall()}
    assert "S2" not in stores
