"""The real-feed checks, run on months of AEMO's real files.

Most tests load a real month from real/aemo/raw. The edge-case tests copy a real
month and change one thing in it, so each check is seen failing at least once.
"""

from __future__ import annotations

import shutil
from datetime import date
from pathlib import Path

import pandas as pd
import pytest

from dq_sentinel.aemo import checks, fetch, warehouse
from dq_sentinel.aemo.limits import price_cap
from dq_sentinel.aemo.monitor import CONTRACTS, SOURCE
from dq_sentinel.contracts import load_contracts

CONTRACT = load_contracts(CONTRACTS)[SOURCE]


def raw(month: str) -> Path:
    return next(fetch.RAW_DIR.glob(f"PRICE_AND_DEMAND_{month}_VIC1.*"))


def run(tmp_path: Path, *files: Path):
    folder = tmp_path / "raw"
    folder.mkdir(exist_ok=True)
    for f in files:
        if f.parent != folder:
            shutil.copy(f, folder / f.name)
    con = warehouse.connect()
    warehouse.land(con, folder)
    warehouse.build_kpis(con)
    results = checks.run_checks(con, CONTRACT)
    warehouse.build_clean_kpis(con)
    return con, results


def flagged(results, day: date, status=("warn", "fail")):
    return {r.check_id: r for r in results if r.run_date == day and r.status in status}


def edited(tmp_path: Path, month: str, change) -> Path:
    """A copy of a real month with one change applied to its rows."""
    df = pd.read_csv(raw(month), dtype=str)
    df = change(df)
    folder = tmp_path / "raw"
    folder.mkdir(exist_ok=True)
    out = folder / raw(month).name
    df.to_csv(out, index=False)
    return out


def test_committed_files_match_the_manifest() -> None:
    assert fetch.verify() == []
    assert fetch.months("202111", "202202") == ["202111", "202112", "202201", "202202"]


def test_phantom_demand_on_9_december_2024(tmp_path: Path) -> None:
    con, results = run(tmp_path, raw("202412"))
    bad = flagged(results, date(2024, 12, 9))
    assert list(bad) == ["price_and_demand.step.totaldemand"]
    step = bad["price_and_demand.step.totaldemand"]
    assert step.status == "fail"
    assert "fell 3,100 MW in 5 minutes" in step.message
    assert "14:20 to 14:40" in step.message
    peak, at = con.execute(
        "SELECT peak_demand_mw, peak_at FROM daily_region_kpis_clean WHERE market_day = ?",
        [date(2024, 12, 9)],
    ).fetchone()
    assert peak == pytest.approx(5273.54)
    assert f"{at:%H:%M}" == "19:35"
    # Every other day of the month is clean.
    others = [
        r for r in results if r.status in ("warn", "fail") and r.run_date != date(2024, 12, 9)
    ]
    assert others == []


def test_frozen_demand_on_5_september_2024(tmp_path: Path) -> None:
    _, results = run(tmp_path, raw("202409"))
    stuck = flagged(results, date(2024, 9, 5))["price_and_demand.stuck.totaldemand"]
    assert stuck.status == "fail"
    assert stuck.observed == 10
    assert "5,508.15 MW" in stuck.message


def test_storm_day_is_not_a_data_problem(tmp_path: Path) -> None:
    # 13 Feb 2024: transmission towers down, prices at the cap. Real, not a glitch.
    _, results = run(tmp_path, raw("202402"))
    assert flagged(results, date(2024, 2, 13)) == {}


def test_five_minute_settlement_changes_the_interval(tmp_path: Path) -> None:
    _, results = run(tmp_path, raw("202109"), raw("202110"))
    switch = flagged(results, date(2021, 10, 1))
    assert list(switch) == ["price_and_demand.interval"]
    assert "from 30 to 5 minutes" in switch["price_and_demand.interval"].message
    complete = [r for r in results if r.kind == "completeness" and r.status not in ("pass", "skip")]
    assert complete == []


def test_repeated_and_missing_intervals(tmp_path: Path) -> None:
    def change(df):
        dupe = df.iloc[[400]]
        return pd.concat([df.drop(index=[500]), dupe]).reset_index(drop=True)

    _, results = run(tmp_path, edited(tmp_path, "202412", change))
    bad = flagged(results, date(2024, 12, 2))
    assert bad["price_and_demand.unique.interval"].status == "fail"
    assert bad["price_and_demand.completeness"].status == "warn"
    assert "287 of 288" in bad["price_and_demand.completeness"].message


def test_price_above_the_cap_fails_and_at_the_cap_passes(tmp_path: Path) -> None:
    def change(df):
        df.loc[10, "RRP"] = "17500"  # exactly the 2024-25 cap: real
        df.loc[400, "RRP"] = "30000"  # above any cap so far
        return df

    _, results = run(tmp_path, edited(tmp_path, "202412", change))
    assert "price_and_demand.market_limits.rrp" not in flagged(results, date(2024, 12, 1))
    limits = flagged(results, date(2024, 12, 2))["price_and_demand.market_limits.rrp"]
    assert limits.status == "fail"
    assert price_cap(pd.Timestamp("2024-12-02")) == 17_500


def test_renamed_column_fails_schema_and_blanks(tmp_path: Path) -> None:
    def change(df):
        return df.rename(columns={"TOTALDEMAND": "DEMAND"})

    _, results = run(tmp_path, edited(tmp_path, "202412", change))
    bad = flagged(results, date(2024, 12, 3))
    assert bad["price_and_demand.schema"].status == "fail"
    assert "missing column totaldemand" in bad["price_and_demand.schema"].message
    assert bad["price_and_demand.not_null.totaldemand"].status == "fail"


def test_excursion_picks_the_short_side() -> None:
    # A short climb then a fall back to the old level: the climb is the glitch.
    level = [2500.0] * 10 + [3000.0, 3500.0, 4200.0, 5500.0] + [2450.0] * 30
    assert checks._excursion(level, 14, level[14] - level[13]) == (12, 13)
    # A jump up that comes back three intervals later: the stretch after the jump.
    level = [2500.0] * 30 + [4000.0] * 3 + [2500.0] * 3
    assert checks._excursion(level, 30, 1500.0) == (30, 32)
