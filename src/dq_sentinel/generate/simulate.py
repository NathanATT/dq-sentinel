"""Simulate clean trading days for every store.

Sales come first (orders by hour, items by category), then theoretical ingredient
usage from the recipes, real usage with a little portioning noise, logged waste,
supplier deliveries that top stock back up, and an end-of-day stock count with a
little counting noise. Nothing here is broken on purpose: incidents are planted
afterwards by `incidents.py`.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

import numpy as np
import pandas as pd

from dq_sentinel.generate import reference as ref

PRICE_RISE_DAY = 49  # menu prices go up 3% from this day on (a real change)
PRICE_RISE = 1.03


@dataclass(frozen=True)
class DemandEvent:
    """A real change in trade at one store (used for the decoys)."""

    store_id: str
    start: date
    end: date
    orders_factor: float = 1.0
    drop_category: str | None = None
    closed: bool = False

    def covers(self, store_id: str, day: date) -> bool:
        return store_id == self.store_id and self.start <= day <= self.end


@dataclass
class World:
    """Everything that happened, as long tables with one row per event."""

    pos: pd.DataFrame
    deliveries: pd.DataFrame
    stock: pd.DataFrame
    waste: pd.DataFrame
    dates: list[date] = field(default_factory=list)


def _ymd(day: date) -> str:
    return day.strftime("%Y%m%d")


def simulate(seed: int, start: date, days: int, events: list[DemandEvent] | None = None) -> World:
    events = events or []
    rng = np.random.default_rng(seed)
    dates = [start + timedelta(days=i) for i in range(days)]

    products = ref.PRODUCTS
    ingredients = ref.INGREDIENTS
    ing_index = {ing[0]: i for i, ing in enumerate(ingredients)}
    n_ing = len(ingredients)

    recipe = np.zeros((len(products), n_ing))
    for p, (*_, rec) in enumerate(products):
        for ing, qty in rec.items():
            recipe[p, ing_index[ing]] = qty

    cat_products = {
        c: (
            np.array([i for i, p in enumerate(products) if p[2] == c]),
            np.array([p[4] for p in products if p[2] == c], dtype=float),
        )
        for c in ref.CATEGORIES
    }
    cat_cum = np.cumsum(np.array(ref.CATEGORY_BY_HOUR), axis=1)
    cat_cum[:, -1] = 1.0
    hour_p = np.array(ref.HOUR_WEIGHTS) / sum(ref.HOUR_WEIGHTS)
    base_price = np.array([p[3] for p in products], dtype=float)

    n_store = len(ref.STORES)
    theo = np.zeros((n_store, days, n_ing))
    actual = np.zeros((n_store, days, n_ing))
    waste = np.zeros((n_store, days, n_ing))
    closed = np.zeros((n_store, days), dtype=bool)
    pos_parts: list[pd.DataFrame] = []

    waste_rate = np.array([ing[5] for ing in ingredients])

    for di, day in enumerate(dates):
        price_factor = PRICE_RISE if di >= PRICE_RISE_DAY else 1.0
        price = np.round(base_price * price_factor / 10) * 10
        for si, (store_id, _, size) in enumerate(ref.STORES):
            ev = next((e for e in events if e.covers(store_id, day)), None)
            trend = 1 + 0.0008 * di
            noise = np.exp(rng.normal(0, 0.04))
            n = int(
                round(ref.BASE_ORDERS * size * ref.WEEKDAY_FACTOR[day.weekday()] * trend * noise)
            )
            if ev is not None:
                n = 0 if ev.closed else int(round(n * ev.orders_factor))
                closed[si, di] = ev.closed

            hour_i = rng.choice(len(ref.HOURS), size=n, p=hour_p)
            minute = rng.integers(0, 60, size=n)
            second = rng.integers(0, 60, size=n)
            order_rank = np.lexsort((second, minute, hour_i))
            hour_i, minute, second = hour_i[order_rank], minute[order_rank], second[order_rank]

            n_lines = rng.choice([1, 2, 3], size=n, p=[0.55, 0.33, 0.12])
            order_of_line = np.repeat(np.arange(n), n_lines)
            line_hour = hour_i[order_of_line]
            u = rng.random(len(order_of_line))
            cat = (u[:, None] > cat_cum[line_hour]).sum(axis=1)

            prod = np.empty(len(order_of_line), dtype=int)
            for ci, c in enumerate(ref.CATEGORIES):
                mask = cat == ci
                ids, pop = cat_products[c]
                prod[mask] = rng.choice(ids, size=int(mask.sum()), p=pop / pop.sum())
            qty = np.where(rng.random(len(order_of_line)) < 0.08, 2, 1)

            keep = np.ones(len(order_of_line), dtype=bool)
            if ev is not None and ev.drop_category is not None:
                keep = cat != ref.CATEGORIES.index(ev.drop_category)
            order_of_line, prod, qty = order_of_line[keep], prod[keep], qty[keep]

            counts = np.bincount(prod, weights=qty, minlength=len(products))
            theo[si, di] = counts @ recipe
            actual[si, di] = np.clip(theo[si, di] * (1 + rng.normal(0, 0.02, n_ing)), 0, None)
            w = theo[si, di] * waste_rate * np.exp(rng.normal(0, 0.35, n_ing))
            waste[si, di] = np.where(w >= 0.01, np.round(w, 2), 0.0)

            ymd = _ymd(day)
            ts = [
                datetime(day.year, day.month, day.day, ref.HOURS[h], m, s).isoformat(sep=" ")
                for h, m, s in zip(
                    hour_i[order_of_line], minute[order_of_line], second[order_of_line], strict=True
                )
            ]
            pos_parts.append(
                pd.DataFrame(
                    {
                        "line_id": [f"{store_id}-{ymd}-{k:05d}" for k in range(len(prod))],
                        "order_id": [f"{store_id}-{ymd}-O{o:04d}" for o in order_of_line],
                        "store_id": store_id,
                        "business_date": day.isoformat(),
                        "sale_ts": ts,
                        "product_id": [products[p][0] for p in prod],
                        "qty": qty,
                        "unit_price_cents": price[prod].astype(int),
                    }
                )
            )

    deliveries, stock, waste_rows = _stock_flow(rng, dates, theo, actual, waste, closed)
    pos = pd.concat(pos_parts, ignore_index=True)
    return World(pos=pos, deliveries=deliveries, stock=stock, waste=waste_rows, dates=dates)


def _days_to_next_delivery(weekday: int, delivery_days: tuple[int, ...]) -> int:
    for gap in range(1, 8):
        if (weekday + gap) % 7 in delivery_days:
            return gap
    return 7


def _stock_flow(
    rng: np.random.Generator,
    dates: list[date],
    theo: np.ndarray,
    actual: np.ndarray,
    waste: np.ndarray,
    closed: np.ndarray,
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    ingredients = ref.INGREDIENTS
    supplier_days = {s: days for s, _, days in ref.SUPPLIERS}
    avg = actual.mean(axis=1)  # [store, ingredient]
    n_store, n_days, n_ing = actual.shape
    on_hand = avg * 3

    deliveries, stock, waste_rows = [], [], []
    for di, day in enumerate(dates):
        ymd = _ymd(day)
        drift = 1 + 0.0005 * di
        for si, (store_id, *_) in enumerate(ref.STORES):
            if closed[si, di]:
                waste[si, di] = 0.0
            for ii, (ing_id, _, unit, cost, supplier, _) in enumerate(ingredients):
                delivered = 0.0
                if not closed[si, di] and day.weekday() in supplier_days[supplier]:
                    gap = _days_to_next_delivery(day.weekday(), supplier_days[supplier])
                    target = avg[si, ii] * (gap + 2)
                    need = target - on_hand[si, ii]
                    if need > 0.05 * avg[si, ii]:
                        delivered = float(np.ceil(need) if unit == "each" else np.round(need, 1))
                if delivered > 0:
                    unit_cost = int(round(cost * drift * (1 + rng.normal(0, 0.015))))
                    deliveries.append(
                        (
                            f"DL-{ymd}-{store_id}-{ing_id}",
                            f"DV-{ymd}-{store_id}-{supplier}",
                            store_id,
                            supplier,
                            ing_id,
                            delivered,
                            unit,
                            unit_cost,
                            day.isoformat(),
                        )
                    )
                used = 0.0 if closed[si, di] else actual[si, di, ii]
                wasted = waste[si, di, ii]
                close_true = max(0.0, on_hand[si, ii] + delivered - used - wasted)
                counted = max(0.0, close_true + rng.normal(0, 0.03 * avg[si, ii]))
                stock.append((store_id, day.isoformat(), ing_id, round(float(counted), 2), unit))
                if wasted > 0:
                    reason = ref.WASTE_REASONS[int(rng.integers(0, len(ref.WASTE_REASONS)))]
                    waste_rows.append(
                        (
                            f"W-{ymd}-{store_id}-{ing_id}",
                            store_id,
                            day.isoformat(),
                            ing_id,
                            float(wasted),
                            unit,
                            reason,
                        )
                    )
                on_hand[si, ii] = close_true

    deliveries_df = pd.DataFrame(
        deliveries,
        columns=[
            "delivery_line_id",
            "delivery_id",
            "store_id",
            "supplier_id",
            "ingredient_id",
            "qty",
            "unit",
            "unit_cost_cents",
            "delivery_date",
        ],
    )
    stock_df = pd.DataFrame(
        stock, columns=["store_id", "count_date", "ingredient_id", "on_hand_qty", "unit"]
    )
    waste_df = pd.DataFrame(
        waste_rows,
        columns=["waste_id", "store_id", "waste_date", "ingredient_id", "qty", "unit", "reason"],
    )
    return deliveries_df, stock_df, waste_df
