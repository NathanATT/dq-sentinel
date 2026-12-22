"""Build a full dataset: simulate, split into files, plant incidents, write."""

from __future__ import annotations

from pathlib import Path

import numpy as np

from dq_sentinel.config import DAYS, SEED, START_DATE
from dq_sentinel.generate.files import split_into_files, write_dataset
from dq_sentinel.generate.simulate import simulate


def build_dataset(out: Path, seed: int = SEED, profile: str = "standard") -> dict[str, int]:
    world = simulate(seed, START_DATE, DAYS)
    files = split_into_files(world, np.random.default_rng(seed + 1))
    write_dataset(out, files, None)
    return {
        "pos_lines": len(world.pos),
        "deliveries": len(world.deliveries),
        "stock_counts": len(world.stock),
        "waste": len(world.waste),
        "files": sum(f.landed_at is not None for f in files),
    }
