"""Small hand-built warehouses for testing one check at a time."""

from __future__ import annotations

from datetime import date, datetime

import pandas as pd

from dq_sentinel.checks.base import STORE_IDS, Context
from dq_sentinel.contracts import load_contracts
from dq_sentinel.generate import reference as ref
from dq_sentinel.pipeline.land import STAGING, LandedFile
from dq_sentinel.pipeline.warehouse import connect

DAY = date(2026, 3, 2)


def pos_rows(store: str, day: date, n: int, **overrides) -> pd.DataFrame:
    df = pd.DataFrame(
        {
            "business_date": day,
            "store_id": store,
            "line_id": [f"{store}-{day:%Y%m%d}-{i:05d}" for i in range(n)],
            "order_id": [f"{store}-{day:%Y%m%d}-O{i // 2:04d}" for i in range(n)],
            "sale_ts": [
                datetime(day.year, day.month, day.day, 7 + i % 9, i % 60) for i in range(n)
            ],
            "product_id": "P01",
            "qty": 1,
            "unit_price_cents": 520,
            "file": f"pos_sales_{store}.csv",
        }
    )
    for col, value in overrides.items():
        df[col] = value
    return df


def landed(source: str, day: date = DAY, **kw) -> list[LandedFile]:
    columns = list(STAGING[source])
    if source == "pos_sales":
        return [
            LandedFile(day, f"pos_sales_{s}.csv", source, s, datetime(2026, 1, 1), "on_time",
                       True, columns, 10, **kw)
            for s in STORE_IDS
        ]  # fmt: skip
    return [
        LandedFile(day, f"{source}.csv", source, None, datetime(2026, 1, 1), "on_time", True,
                   columns, 10, **kw)
    ]  # fmt: skip


def make_ctx(day: date = DAY, landed_files=None, day_index: int = 60, **tables) -> Context:
    con = connect()
    reference = {
        "stores": ref.stores_frame(),
        "suppliers": ref.suppliers_frame(),
        "ingredients": ref.ingredients_frame(),
        "products": ref.products_frame(),
        "recipes": ref.recipes_frame(),
    }
    for name, df in [*reference.items(), *tables.items()]:
        con.register("tmp_df", df)
        cols = ", ".join(df.columns)
        con.execute(f"INSERT INTO {name} ({cols}) SELECT {cols} FROM tmp_df")
        con.unregister("tmp_df")
    files = landed_files
    if files is None:
        files = [f for s in STAGING for f in landed(s, day)]
    return Context(con, day, load_contracts(), files, day_index)


def check(table: str, check_id: str):
    return next(c for c in load_contracts()[table].checks() if c.check_id == check_id)


def by_scope(results):
    return {r.scope: r for r in results}
