"""Build a full dataset: simulate, split into files, plant incidents, write."""

from __future__ import annotations

from pathlib import Path

import numpy as np

from dq_sentinel.config import DAYS, SEED, START_DATE
from dq_sentinel.generate.files import split_into_files, write_dataset
from dq_sentinel.generate.incidents import (
    STANDARD_PLAN,
    Planter,
    decoy_events,
    decoy_rows,
    ground_truth_frame,
    stress_plan,
)
from dq_sentinel.generate.simulate import simulate


def build_dataset(out: Path, seed: int = SEED, profile: str = "standard") -> dict[str, int]:
    if profile not in ("standard", "stress"):
        raise ValueError(f"Unknown profile: {profile}")
    world = simulate(seed, START_DATE, DAYS, decoy_events())
    files = split_into_files(world, np.random.default_rng(seed + 1))
    plan = STANDARD_PLAN
    if profile == "stress":
        plan = stress_plan(files, np.random.default_rng(seed + 3))
    incidents = Planter(files, np.random.default_rng(seed + 2)).plant(plan)
    truth = ground_truth_frame(incidents + decoy_rows())
    write_dataset(out, files, truth)
    return {
        "pos_lines": len(world.pos),
        "files": sum(f.landed_at is not None for f in files),
        "incidents": len(incidents),
        "decoys": len(truth) - len(incidents),
    }
