from datetime import date

from dq_sentinel.config import DAYS, START_DATE, THRESHOLDS


def test_start_date_is_a_monday() -> None:
    assert START_DATE.weekday() == 0
    assert START_DATE == date(2026, 1, 5)


def test_thresholds_are_ordered() -> None:
    assert THRESHOLDS.z_warn < THRESHOLDS.z_fail
    assert THRESHOLDS.distribution_warn < THRESHOLDS.distribution_fail
    assert THRESHOLDS.balance_warn < THRESHOLDS.balance_fail
    assert THRESHOLDS.warmup_days < DAYS
