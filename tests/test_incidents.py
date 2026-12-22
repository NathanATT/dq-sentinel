from datetime import date

import numpy as np
import pandas as pd

from dq_sentinel.generate.files import split_into_files
from dq_sentinel.generate.incidents import Plan, Planter
from dq_sentinel.generate.simulate import simulate

START = date(2026, 1, 5)


def planted(plan: Plan):
    world = simulate(3, START, 3)
    files = split_into_files(world, np.random.default_rng(1))
    planter = Planter(files, np.random.default_rng(2))
    before = {k: f.frame.copy() for k, f in planter.index.items()}
    (incident,) = planter.plant([plan])
    return planter, before, incident


def test_duplicate_file_doubles_the_rows() -> None:
    planter, before, inc = planted(Plan("duplicate_file", START, "S1"))
    key = (START, "pos_sales_S1.csv")
    assert len(planter.index[key].frame) == 2 * len(before[key])
    assert inc.expected_checks == ["pos_sales.unique.line_id"]


def test_missing_feed_never_lands() -> None:
    planter, _, inc = planted(Plan("missing_feed", START, "S2", {"days": 2}))
    assert planter.index[(START, "pos_sales_S2.csv")].landed_at is None
    assert inc.end == date(2026, 1, 6)


def test_late_file_lands_between_deadline_and_run() -> None:
    planter, _, inc = planted(Plan("late_file", START, "deliveries", {"minutes_late": 90}))
    landed = planter.index[(START, "deliveries.csv")].landed_at
    assert (landed.hour, landed.minute) == (7, 30)
    assert inc.expected_level == "warn"
    assert inc.stores == ["S1", "S2", "S3", "S4"]


def test_unit_change_only_touches_that_suppliers_kg_rows() -> None:
    planter, before, inc = planted(Plan("unit_change", START, "SUP2"))
    key = (START, "deliveries.csv")
    after = planter.index[key].frame
    changed = after["unit"] == "g"
    assert changed.any()
    assert set(after.loc[changed, "supplier_id"]) == {"SUP2"}
    pd.testing.assert_series_equal(
        after.loc[changed, "qty"], before[key].loc[changed, "qty"] * 1000
    )
    assert inc.stores


def test_stock_miskey_lasts_two_days() -> None:
    _, _, inc = planted(Plan("stock_miskey", START, "S1", {"ingredient": "I08"}))
    assert (inc.end - inc.start).days == 1


def test_timezone_shift_moves_times_by_eleven_hours() -> None:
    planter, before, _ = planted(Plan("timezone_shift", START, "S3"))
    key = (START, "pos_sales_S3.csv")
    a = pd.to_datetime(before[key]["sale_ts"])
    b = pd.to_datetime(planter.index[key].frame["sale_ts"])
    assert ((b - a) == pd.Timedelta(hours=11)).all()
