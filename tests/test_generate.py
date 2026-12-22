from datetime import date

import numpy as np
import pandas as pd

from dq_sentinel.generate import reference as ref
from dq_sentinel.generate.files import split_into_files
from dq_sentinel.generate.simulate import DemandEvent, simulate

START = date(2026, 1, 5)


def test_same_seed_same_world() -> None:
    a = simulate(7, START, 3)
    b = simulate(7, START, 3)
    pd.testing.assert_frame_equal(a.pos, b.pos)
    pd.testing.assert_frame_equal(a.stock, b.stock)


def test_line_ids_unique_and_products_known() -> None:
    w = simulate(7, START, 7)
    assert w.pos["line_id"].is_unique
    assert set(w.pos["product_id"]) <= {p[0] for p in ref.PRODUCTS}
    assert (w.stock["on_hand_qty"] >= 0).all()


def test_weekend_busier_than_monday() -> None:
    w = simulate(7, START, 7)
    per_day = w.pos.groupby("business_date")["order_id"].nunique()
    assert per_day["2026-01-10"] > per_day["2026-01-05"]  # Saturday vs Monday


def test_closed_store_sells_nothing_and_gets_no_deliveries() -> None:
    ev = DemandEvent("S4", START, START, closed=True)
    w = simulate(7, START, 2, [ev])
    day = START.isoformat()
    assert w.pos[(w.pos.store_id == "S4") & (w.pos.business_date == day)].empty
    assert w.deliveries[(w.deliveries.store_id == "S4") & (w.deliveries.delivery_date == day)].empty


def test_dropped_category_disappears() -> None:
    ev = DemandEvent("S1", START, START, drop_category="coffee")
    w = simulate(7, START, 1, [ev])
    coffee = {p[0] for p in ref.PRODUCTS if p[2] == "coffee"}
    s1 = w.pos[w.pos.store_id == "S1"]
    assert not set(s1["product_id"]) & coffee


def test_files_land_before_the_deadline() -> None:
    w = simulate(7, START, 2)
    files = split_into_files(w, np.random.default_rng(1))
    assert len(files) == 2 * 7
    assert all(f.landed_at.hour < 6 for f in files)
