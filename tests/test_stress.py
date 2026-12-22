import numpy as np

from dq_sentinel.config import START_DATE
from dq_sentinel.generate.files import split_into_files
from dq_sentinel.generate.incidents import STANDARD_PLAN, Planter, stress_plan
from dq_sentinel.generate.simulate import simulate


def test_stress_plan_adds_overlapping_incidents_and_plants_cleanly() -> None:
    world = simulate(5, START_DATE, 90)
    files = split_into_files(world, np.random.default_rng(1))
    plan = stress_plan(files, np.random.default_rng(2))
    assert len(plan) == len(STANDARD_PLAN) + 24
    store_days = [(p.day, p.target) for p in plan]
    assert len(store_days) > len(set(store_days))  # some share a store-day
    incidents = Planter(files, np.random.default_rng(3)).plant(plan)
    assert len(incidents) == len(plan)
