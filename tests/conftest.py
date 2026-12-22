from datetime import date
from pathlib import Path

import numpy as np
import pytest

from dq_sentinel.generate.files import split_into_files, write_dataset
from dq_sentinel.generate.simulate import simulate

START = date(2026, 1, 5)


@pytest.fixture(scope="session")
def small_files():
    """Three clean days of files, before anything is written."""
    world = simulate(11, START, 3)
    return split_into_files(world, np.random.default_rng(5))


def write_small(out: Path, files) -> Path:
    write_dataset(out, files, None)
    return out
