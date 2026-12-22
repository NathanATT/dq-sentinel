"""Robust statistics shared by the volume check and the metric monitor."""

from __future__ import annotations

from collections.abc import Sequence

import numpy as np

MAD_SCALE = 1.4826  # makes the MAD comparable to a standard deviation for normal data


def robust_z(value: float, history: Sequence[float], floor_share: float) -> tuple[float, float]:
    """How unusual `value` is against `history`, as (z, median).

    Uses the median and the median absolute deviation, so one bad day in the
    history barely moves the baseline. The MAD is floored at `floor_share` of the
    median so a very steady series doesn't flag ordinary noise.
    """
    h = np.asarray(history, dtype=float)
    median = float(np.median(h))
    mad = float(np.median(np.abs(h - median))) * MAD_SCALE
    spread = max(mad, abs(median) * floor_share, 1e-9)
    return (value - median) / spread, median


def total_variation(p: Sequence[float], q: Sequence[float]) -> float:
    """Half the summed absolute difference between two distributions (0 = same, 1 = disjoint)."""
    a, b = np.asarray(p, dtype=float), np.asarray(q, dtype=float)
    a, b = a / a.sum(), b / b.sum()
    return float(0.5 * np.abs(a - b).sum())
