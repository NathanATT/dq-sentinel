"""Split the simulated world into the daily files a pipeline would receive, and write them."""

from __future__ import annotations

import shutil
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

from dq_sentinel.generate import reference as ref
from dq_sentinel.generate.simulate import World

FLOAT_FORMAT = "%.2f"


@dataclass
class LandingFile:
    """One file for one business date, and when it landed (None means it never did)."""

    business_date: date
    name: str
    frame: pd.DataFrame
    landed_at: datetime | None

    @property
    def source(self) -> str:
        return "pos_sales" if self.name.startswith("pos_sales") else self.name.removesuffix(".csv")


def pos_file_name(store_id: str) -> str:
    return f"pos_sales_{store_id}.csv"


def expected_file_names() -> list[str]:
    stores = [pos_file_name(s) for s, *_ in ref.STORES]
    return [*stores, "deliveries.csv", "stock_counts.csv", "waste_log.csv"]


def split_into_files(world: World, rng: np.random.Generator) -> list[LandingFile]:
    """One file per store per day for sales; one shared file per day for the rest."""
    by_day = {
        "pos": dict(tuple(world.pos.groupby("business_date", sort=True))),
        "deliveries.csv": dict(tuple(world.deliveries.groupby("delivery_date", sort=True))),
        "stock_counts.csv": dict(tuple(world.stock.groupby("count_date", sort=True))),
        "waste_log.csv": dict(tuple(world.waste.groupby("waste_date", sort=True))),
    }
    columns = {
        "deliveries.csv": world.deliveries.columns,
        "stock_counts.csv": world.stock.columns,
        "waste_log.csv": world.waste.columns,
    }
    files: list[LandingFile] = []
    for day in world.dates:
        key = day.isoformat()
        pos_day = by_day["pos"].get(key, pd.DataFrame(columns=world.pos.columns))
        for store_id, *_ in ref.STORES:
            frame = pos_day[pos_day["store_id"] == store_id].reset_index(drop=True)
            if frame.empty:
                frame = pd.DataFrame(columns=world.pos.columns)
            files.append(LandingFile(day, pos_file_name(store_id), frame, None))
        for name in ("deliveries.csv", "stock_counts.csv", "waste_log.csv"):
            frame = by_day[name].get(key, pd.DataFrame(columns=columns[name]))
            files.append(LandingFile(day, name, frame.reset_index(drop=True), None))

    # Files for business date D land between 01:30 and 04:45 on D+1.
    minutes = rng.integers(0, 196, size=len(files))
    for f, m in zip(files, minutes, strict=True):
        next_day = f.business_date + timedelta(days=1)
        f.landed_at = datetime.combine(next_day, time(1, 30)) + timedelta(minutes=int(m))
    return files


def write_dataset(out: Path, files: list[LandingFile], ground_truth: pd.DataFrame | None) -> None:
    """Write reference tables, landed files, the landing manifest and the ground truth."""
    if out.exists():
        shutil.rmtree(out)
    (out / "reference").mkdir(parents=True)
    ref.stores_frame().to_csv(out / "reference" / "stores.csv", index=False)
    ref.suppliers_frame().to_csv(out / "reference" / "suppliers.csv", index=False)
    ref.ingredients_frame().to_csv(out / "reference" / "ingredients.csv", index=False)
    ref.products_frame().to_csv(out / "reference" / "products.csv", index=False)
    ref.recipes_frame().to_csv(out / "reference" / "recipes.csv", index=False, float_format="%.3f")

    manifest = []
    for f in files:
        if f.landed_at is None:
            continue
        folder = out / "landing" / f.business_date.isoformat()
        folder.mkdir(parents=True, exist_ok=True)
        f.frame.to_csv(folder / f.name, index=False, float_format=FLOAT_FORMAT)
        manifest.append((f.business_date.isoformat(), f.name, f.landed_at.isoformat(sep=" ")))
    pd.DataFrame(manifest, columns=["business_date", "file", "landed_at"]).to_csv(
        out / "landing_manifest.csv", index=False
    )
    if ground_truth is not None:
        ground_truth.to_csv(out / "ground_truth.csv", index=False)
