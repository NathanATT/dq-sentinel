"""Settings shared by the generator, the pipeline and the monitor.

Every threshold the monitor uses lives here, so the README can quote them and
a reviewer can change them in one place.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, time
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
CONTRACTS_DIR = PROJECT_ROOT / "contracts"
LINEAGE_FILE = PROJECT_ROOT / "lineage.yml"

SEED = 20261222
START_DATE = date(2026, 1, 5)  # a Monday
DAYS = 90


@dataclass(frozen=True)
class Thresholds:
    # Files for business date D are due by 06:00 on D+1. The daily run starts at
    # 10:00, so a file landing between the two is late, and one not there is missing.
    file_deadline: time = time(6, 0)
    run_time: time = time(10, 0)

    # Days of history before statistical checks and metric alerts switch on.
    warmup_days: int = 28

    # Robust z-score levels for row volume and business metrics.
    z_warn: float = 3.0
    z_fail: float = 5.0
    # Same-weekday history used for volume and metric baselines.
    baseline_weeks: int = 6
    min_baseline_points: int = 3
    # The MAD is never allowed below this share of the median, so a very steady
    # series doesn't turn ordinary noise into an alert.
    mad_floor_share: float = 0.05
    # Logged waste is noisy day to day, so its metric gets a wider floor.
    waste_mad_floor_share: float = 0.15

    # Range checks: a value is out of range when it sits outside
    # [P1 / range_factor, P99 * range_factor] of the key's recent clean history.
    range_factor: float = 3.0
    range_history_days: int = 28

    # Referential and not-null checks fail above this share of rows, warn below.
    row_share_fail: float = 0.005

    # Hour-of-day profile: total variation distance from the baseline profile.
    distribution_warn: float = 0.20
    distribution_fail: float = 0.35
    distribution_min_rows: int = 50

    # Stock balance: gap between counted and expected stock, as a share of the
    # ingredient's average daily usage.
    balance_warn: float = 0.5
    balance_fail: float = 1.0


THRESHOLDS = Thresholds()
