"""Plant data incidents in the landed files, and define the decoys.

An incident breaks the data: the business did not change, the files did.
A decoy is the opposite: the business really changed (a holiday, a promotion,
a broken coffee machine) and the data is a faithful record of it. The monitor
must catch the first kind and must not blame the second kind on the data.

Every planted incident and decoy is written to `ground_truth.csv`, with the
checks that count as naming the right cause.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta

import numpy as np
import pandas as pd

from dq_sentinel.generate import reference as ref
from dq_sentinel.generate.files import LandingFile, pos_file_name
from dq_sentinel.generate.simulate import DemandEvent

ALL_STORES = [s for s, *_ in ref.STORES]
SHARED_FILES = {"deliveries": "deliveries.csv", "stock_counts": "stock_counts.csv"}
SHARED_FILES["waste_log"] = "waste_log.csv"


@dataclass
class Incident:
    incident_id: str
    type: str
    start: date
    end: date
    stores: list[str]
    source: str
    expected_level: str  # fail, warn or review
    expected_checks: list[str]
    moves_metric: bool
    description: str
    kind: str = "incident"

    def row(self) -> dict[str, object]:
        return {
            "incident_id": self.incident_id,
            "kind": self.kind,
            "type": self.type,
            "start_date": self.start.isoformat(),
            "end_date": self.end.isoformat(),
            "stores": ";".join(self.stores),
            "source": self.source,
            "expected_level": self.expected_level,
            "expected_checks": ";".join(self.expected_checks),
            "moves_metric": self.moves_metric,
            "description": self.description,
        }


@dataclass(frozen=True)
class Plan:
    """One incident to plant: its type, date, target (store, supplier or source) and options."""

    type: str
    day: date
    target: str
    options: dict[str, object] = field(default_factory=dict)


D = date.fromisoformat

STANDARD_PLAN = [
    Plan("duplicate_file", D("2026-02-04"), "S1"),
    Plan("late_file", D("2026-02-05"), "S3", {"minutes_late": 75}),
    Plan("unit_change", D("2026-02-07"), "SUP1"),
    Plan("timezone_shift", D("2026-02-09"), "S2"),
    Plan("stock_miskey", D("2026-02-11"), "S4", {"ingredient": "I08"}),
    Plan("missing_feed", D("2026-02-13"), "S2", {"days": 1}),
    Plan("null_products", D("2026-02-15"), "S1", {"share": 0.06}),
    Plan("price_error", D("2026-02-18"), "S4", {"product": "P01"}),
    Plan("schema_drift", D("2026-02-20"), "S1", {"rename": ("qty", "quantity")}),
    Plan("waste_unit", D("2026-02-24"), "S2", {"ingredient": "I15"}),
    Plan("late_file", D("2026-02-25"), "deliveries", {"minutes_late": 160}),
    Plan("duplicate_file", D("2026-02-27"), "S4"),
    Plan("stock_miskey", D("2026-03-02"), "S1", {"ingredient": "I01"}),
    Plan("missing_feed", D("2026-03-04"), "S3", {"days": 2}),
    Plan("unknown_products", D("2026-03-07"), "S2", {"share": 0.08}),
    Plan("unit_change", D("2026-03-11"), "SUP4"),
    Plan("price_error", D("2026-03-13"), "S3", {"product": "P16"}),
    Plan("schema_drift", D("2026-03-16"), "waste_log", {"rename": ("qty", "quantity")}),
    Plan("timezone_shift", D("2026-03-18"), "S4"),
    Plan("waste_unit", D("2026-03-20"), "S3", {"ingredient": "I17"}),
    Plan("duplicate_file", D("2026-03-23"), "S2"),
    Plan("late_file", D("2026-03-25"), "stock_counts", {"minutes_late": 40}),
    Plan("stock_miskey", D("2026-03-27"), "S3", {"ingredient": "I22"}),
    Plan("missing_feed", D("2026-03-31"), "S1", {"days": 1}),
]

DECOYS = [
    (
        "promo_week",
        DemandEvent("S3", D("2026-02-16"), D("2026-02-22"), orders_factor=1.35),
        "Two-for-one pastry week at Richmond: about 35% more orders all week.",
    ),
    (
        "equipment_failure",
        DemandEvent("S1", D("2026-02-26"), D("2026-02-26"), drop_category="coffee"),
        "Fitzroy's coffee machine broke for the day: no coffee sold.",
    ),
    (
        "holiday_trading",
        DemandEvent("S2", D("2026-03-09"), D("2026-03-09"), orders_factor=0.5),
        "Labour Day: Carlton traded reduced hours, about half the usual orders.",
    ),
    (
        "holiday_closure",
        DemandEvent("S4", D("2026-04-03"), D("2026-04-03"), closed=True),
        "Good Friday: Docklands was closed. Its sales file arrived on time with no rows.",
    ),
]


def decoy_events() -> list[DemandEvent]:
    return [event for _, event, _ in DECOYS]


def decoy_rows() -> list[Incident]:
    rows = []
    for i, (kind, event, text) in enumerate(DECOYS, start=1):
        rows.append(
            Incident(
                incident_id=f"DEC{i:02d}",
                type=kind,
                start=event.start,
                end=event.end,
                stores=[event.store_id],
                source="business",
                expected_level="review",
                expected_checks=[],
                moves_metric=True,
                description=text,
                kind="decoy",
            )
        )
    return rows


class Planter:
    """Applies planned incidents to the list of landed files."""

    def __init__(self, files: list[LandingFile], rng: np.random.Generator) -> None:
        self.files = files
        self.index = {(f.business_date, f.name): f for f in files}
        self.rng = rng

    def file(self, day: date, name: str) -> LandingFile:
        return self.index[(day, name)]

    def plant(self, plan: list[Plan]) -> list[Incident]:
        out = []
        for i, p in enumerate(plan, start=1):
            handler = getattr(self, f"_{p.type}")
            out.append(handler(f"INC{i:02d}", p))
        return out

    # --- sales file incidents -------------------------------------------------

    def _duplicate_file(self, iid: str, p: Plan) -> Incident:
        f = self.file(p.day, pos_file_name(p.target))
        f.frame = pd.concat([f.frame, f.frame], ignore_index=True)
        return Incident(
            iid, p.type, p.day, p.day, [p.target], "pos_sales", "fail",
            ["pos_sales.unique.line_id"], True,
            f"{p.target}'s sales file was sent twice, so every sale appears two times.",
        )  # fmt: skip

    def _missing_feed(self, iid: str, p: Plan) -> Incident:
        days = int(p.options.get("days", 1))
        for k in range(days):
            self.file(p.day + timedelta(days=k), pos_file_name(p.target)).landed_at = None
        end = p.day + timedelta(days=days - 1)
        return Incident(
            iid, p.type, p.day, end, [p.target], "pos_sales", "fail",
            ["pos_sales.freshness"], True,
            f"{p.target}'s sales export never arrived ({days} day{'s' if days > 1 else ''}).",
        )  # fmt: skip

    def _late_file(self, iid: str, p: Plan) -> Incident:
        if p.target in ALL_STORES:
            name, source, stores = pos_file_name(p.target), "pos_sales", [p.target]
        else:
            name, source, stores = SHARED_FILES[p.target], p.target, list(ALL_STORES)
        f = self.file(p.day, name)
        deadline = datetime.combine(p.day + timedelta(days=1), time(6, 0))
        f.landed_at = deadline + timedelta(minutes=int(p.options["minutes_late"]))
        return Incident(
            iid, p.type, p.day, p.day, stores, source, "warn",
            [f"{source}.freshness"], False,
            f"{name} landed {p.options['minutes_late']} minutes after the 06:00 deadline, "
            "but before the daily run.",
        )  # fmt: skip

    def _schema_drift(self, iid: str, p: Plan) -> Incident:
        old, new = p.options["rename"]
        if p.target in ALL_STORES:
            name, source, stores = pos_file_name(p.target), "pos_sales", [p.target]
        else:
            name, source, stores = SHARED_FILES[p.target], p.target, list(ALL_STORES)
        f = self.file(p.day, name)
        f.frame = f.frame.rename(columns={old: new})
        return Incident(
            iid, p.type, p.day, p.day, stores, source, "fail",
            [f"{source}.schema"], True,
            f"Column '{old}' in {name} was renamed to '{new}', so the file could not be loaded.",
        )  # fmt: skip

    def _null_products(self, iid: str, p: Plan) -> Incident:
        f = self.file(p.day, pos_file_name(p.target))
        hit = self.rng.random(len(f.frame)) < float(p.options["share"])
        f.frame.loc[hit, "product_id"] = None
        return Incident(
            iid, p.type, p.day, p.day, [p.target], "pos_sales", "fail",
            ["pos_sales.not_null.product_id"], False,
            f"{hit.sum()} sales lines at {p.target} arrived with no product code.",
        )  # fmt: skip

    def _unknown_products(self, iid: str, p: Plan) -> Incident:
        f = self.file(p.day, pos_file_name(p.target))
        hit = self.rng.random(len(f.frame)) < float(p.options["share"])
        codes = self.rng.choice(["P90", "P91", "P92"], size=int(hit.sum()))
        f.frame.loc[hit, "product_id"] = codes
        return Incident(
            iid, p.type, p.day, p.day, [p.target], "pos_sales", "fail",
            ["pos_sales.referential.product_id"], False,
            f"{hit.sum()} sales lines at {p.target} used product codes missing from the menu "
            "master (new items set up on the till only).",
        )  # fmt: skip

    def _price_error(self, iid: str, p: Plan) -> Incident:
        f = self.file(p.day, pos_file_name(p.target))
        hit = f.frame["product_id"] == p.options["product"]
        f.frame.loc[hit, "unit_price_cents"] = f.frame.loc[hit, "unit_price_cents"] * 10
        name = next(x[1] for x in ref.PRODUCTS if x[0] == p.options["product"])
        return Incident(
            iid, p.type, p.day, p.day, [p.target], "pos_sales", "fail",
            ["pos_sales.range.unit_price_cents"], True,
            f"The till price of '{name}' at {p.target} was keyed at ten times its real price.",
        )  # fmt: skip

    def _timezone_shift(self, iid: str, p: Plan) -> Incident:
        f = self.file(p.day, pos_file_name(p.target))
        ts = pd.to_datetime(f.frame["sale_ts"]) + pd.Timedelta(hours=11)
        f.frame["sale_ts"] = ts.dt.strftime("%Y-%m-%d %H:%M:%S")
        return Incident(
            iid, p.type, p.day, p.day, [p.target], "pos_sales", "fail",
            ["pos_sales.distribution.sale_hour"], False,
            f"{p.target}'s till exported times in UTC instead of local time (11 hours off).",
        )  # fmt: skip

    # --- shared file incidents ------------------------------------------------

    def _unit_change(self, iid: str, p: Plan) -> Incident:
        f = self.file(p.day, "deliveries.csv")
        hit = (f.frame["supplier_id"] == p.target) & (f.frame["unit"] == "kg")
        f.frame.loc[hit, "qty"] = f.frame.loc[hit, "qty"] * 1000
        f.frame.loc[hit, "unit"] = "g"
        stores = sorted(f.frame.loc[hit, "store_id"].unique())
        name = next(x[1] for x in ref.SUPPLIERS if x[0] == p.target)
        return Incident(
            iid, p.type, p.day, p.day, stores, "deliveries", "fail",
            ["deliveries.accepted_values.unit", "deliveries.range.qty"], True,
            f"{name} switched its delivery file from kilograms to grams ({hit.sum()} lines).",
        )  # fmt: skip

    def _stock_miskey(self, iid: str, p: Plan) -> Incident:
        f = self.file(p.day, "stock_counts.csv")
        ing = p.options["ingredient"]
        hit = (f.frame["store_id"] == p.target) & (f.frame["ingredient_id"] == ing)
        f.frame.loc[hit, "on_hand_qty"] = f.frame.loc[hit, "on_hand_qty"] * 10
        name = next(x[1] for x in ref.INGREDIENTS if x[0] == ing)
        # The wrong count is also the next day's opening stock, so the effect lasts two days.
        return Incident(
            iid, p.type, p.day, p.day + timedelta(days=1), [p.target], "stock_counts", "fail",
            ["stock_counts.range.on_hand_qty", "stock_counts.balance"], True,
            f"The end-of-day count of {name.lower()} at {p.target} was keyed with an extra zero.",
        )  # fmt: skip

    def _waste_unit(self, iid: str, p: Plan) -> Incident:
        f = self.file(p.day, "waste_log.csv")
        ing = p.options["ingredient"]
        hit = (f.frame["store_id"] == p.target) & (f.frame["ingredient_id"] == ing)
        if not hit.any():
            raise ValueError(f"No waste row to break for {p.target} {ing} on {p.day}")
        f.frame.loc[hit, "qty"] = f.frame.loc[hit, "qty"] * 1000
        name = next(x[1] for x in ref.INGREDIENTS if x[0] == ing)
        return Incident(
            iid, p.type, p.day, p.day, [p.target], "waste_log", "fail",
            ["waste_log.range.qty"], True,
            f"Staff at {p.target} logged {name.lower()} waste in grams in a kilogram field.",
        )  # fmt: skip


# Types that leave the file loadable, so they can share a store-day with another incident.
OVERLAPPABLE = [
    "duplicate_file",
    "price_error",
    "null_products",
    "unknown_products",
    "timezone_shift",
    "stock_miskey",
    "waste_unit",
]
STANDALONE = ["missing_feed", "schema_drift", "late_file", "unit_change"]
POPULAR_PRODUCTS = ["P01", "P02", "P16", "P11", "P22"]
COUNTED_INGREDIENTS = ["I01", "I08", "I10", "I14", "I20", "I22"]
WASTED_INGREDIENTS = ["I15", "I16", "I17", "I19", "I22", "I21"]


def stress_plan(files: list[LandingFile], rng: np.random.Generator, extra: int = 24) -> list[Plan]:
    """The standard plan plus `extra` random incidents, some on the same store-day as others."""
    index = {(f.business_date, f.name): f for f in files}
    decoy_days = {
        (e.start + timedelta(days=k), e.store_id)
        for _, e, _ in DECOYS
        for k in range((e.end - e.start).days + 1)
    }
    first = min(f.business_date for f in files) + timedelta(days=28)
    last = max(f.business_date for f in files)
    days = [first + timedelta(days=k) for k in range((last - first).days + 1)]
    used: dict[tuple[date, str], list[str]] = {}
    blocked: set[tuple[date, str]] = set()
    for p in STANDARD_PLAN:
        if p.target in ALL_STORES:
            used.setdefault((p.day, p.target), []).append(p.type)
            if p.type in ("missing_feed", "schema_drift"):
                blocked.add((p.day, p.target))
                blocked.add((p.day + timedelta(days=1), p.target))

    plan = list(STANDARD_PLAN)
    while len(plan) < len(STANDARD_PLAN) + extra:
        if used and rng.random() < 0.4:
            day, store = sorted(used)[int(rng.integers(0, len(used)))]
            kind = str(rng.choice(OVERLAPPABLE))
            if kind in used[(day, store)]:
                continue
        else:
            day = days[int(rng.integers(0, len(days)))]
            store = ALL_STORES[int(rng.integers(0, len(ALL_STORES)))]
            kind = str(rng.choice(OVERLAPPABLE + STANDALONE))
        if (day, store) in decoy_days or (day, store) in blocked:
            continue
        if kind in STANDALONE and (day, store) in used:
            continue
        p = _random_plan(kind, day, store, index, rng)
        if p is None:
            continue
        plan.append(p)
        used.setdefault((day, store), []).append(kind)
        if kind in ("missing_feed", "schema_drift"):
            blocked |= {(day, store), (day + timedelta(days=1), store)}
    return plan


def _random_plan(
    kind: str, day: date, store: str, index: dict, rng: np.random.Generator
) -> Plan | None:
    pick = lambda xs: xs[int(rng.integers(0, len(xs)))]  # noqa: E731
    if kind == "duplicate_file":
        return Plan(kind, day, store)
    if kind == "price_error":
        return Plan(kind, day, store, {"product": pick(POPULAR_PRODUCTS)})
    if kind in ("null_products", "unknown_products"):
        return Plan(kind, day, store, {"share": 0.06})
    if kind == "timezone_shift":
        return Plan(kind, day, store)
    if kind == "stock_miskey":
        return Plan(kind, day, store, {"ingredient": pick(COUNTED_INGREDIENTS)})
    if kind == "waste_unit":
        waste = index[(day, "waste_log.csv")].frame
        have = set(waste.loc[waste["store_id"] == store, "ingredient_id"])
        options = [i for i in WASTED_INGREDIENTS if i in have]
        return Plan(kind, day, store, {"ingredient": pick(options)}) if options else None
    if kind == "missing_feed":
        return Plan(kind, day, store, {"days": 1})
    if kind == "schema_drift":
        return Plan(kind, day, store, {"rename": ("unit_price_cents", "price_cents")})
    if kind == "late_file":
        return Plan(kind, day, store, {"minutes_late": int(rng.integers(10, 230))})
    if kind == "unit_change":
        deliveries = index[(day, "deliveries.csv")].frame
        kg = deliveries[deliveries["unit"] == "kg"]
        suppliers = sorted(kg["supplier_id"].unique())
        return Plan(kind, day, pick(suppliers)) if suppliers else None
    raise ValueError(kind)


def ground_truth_frame(incidents: list[Incident]) -> pd.DataFrame:
    return pd.DataFrame([i.row() for i in incidents])
