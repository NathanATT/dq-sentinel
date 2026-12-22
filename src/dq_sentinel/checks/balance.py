"""Cross-source check: does each store's stock add up?

For every ingredient:

    expected closing stock = yesterday's count + today's deliveries
                             - usage implied by today's sales (via recipes)
                             - today's logged waste

The gap between the counted and the expected closing stock is measured in days
of the ingredient's normal usage. Portioning and counting noise keep it small; a
miskeyed count, a doubled sales file or a delivery logged in the wrong unit
makes it large. Because it reads four sources at once, the root-cause tracer
treats a balance failure as a symptom when one of those sources fails its own
checks on the same day.
"""

from __future__ import annotations

from dq_sentinel.checks.base import CheckResult, Context
from dq_sentinel.config import THRESHOLDS
from dq_sentinel.contracts import Check

BALANCE_SQL = """
WITH usage AS (
    SELECT s.store_id, s.business_date, r.ingredient_id, sum(s.qty * r.qty_per_item) AS qty
    FROM stg_pos_sales s JOIN recipes r USING (product_id)
    WHERE s.business_date BETWEEN $day - INTERVAL 14 DAY AND $day
    GROUP BY ALL
),
normal_usage AS (
    SELECT store_id, ingredient_id, avg(qty) AS per_day
    FROM usage WHERE business_date < $day GROUP BY ALL
),
today AS (
    SELECT store_id, ingredient_id, sum(on_hand_qty) AS counted
    FROM stg_stock_counts WHERE business_date = $day GROUP BY ALL
),
yesterday AS (
    SELECT store_id, ingredient_id, sum(on_hand_qty) AS counted
    FROM stg_stock_counts WHERE business_date = $day - INTERVAL 1 DAY GROUP BY ALL
),
delivered AS (
    SELECT store_id, ingredient_id, sum(qty) AS qty
    FROM stg_deliveries WHERE business_date = $day GROUP BY ALL
),
wasted AS (
    SELECT store_id, ingredient_id, sum(qty) AS qty
    FROM stg_waste_log WHERE business_date = $day GROUP BY ALL
)
SELECT t.store_id, t.ingredient_id, i.ingredient_name, i.unit,
       round(t.counted, 2) AS counted,
       round(y.counted + coalesce(d.qty, 0) - coalesce(u.qty, 0) - coalesce(w.qty, 0), 2)
           AS expected,
       round(abs(t.counted - (y.counted + coalesce(d.qty, 0) - coalesce(u.qty, 0)
                 - coalesce(w.qty, 0))) / n.per_day, 3) AS gap_days
FROM today t
JOIN yesterday y USING (store_id, ingredient_id)
JOIN normal_usage n USING (store_id, ingredient_id)
JOIN ingredients i USING (ingredient_id)
LEFT JOIN delivered d USING (store_id, ingredient_id)
LEFT JOIN wasted w USING (store_id, ingredient_id)
LEFT JOIN (SELECT * FROM usage WHERE business_date = $day) u USING (store_id, ingredient_id)
WHERE n.per_day > 0
ORDER BY t.store_id, gap_days DESC, t.ingredient_id
"""


def balance(ctx: Context, check: Check) -> list[CheckResult]:
    stores = ctx.loaded_stores(check.table)
    if ctx.day_index < 7:
        return [ctx.result(check, s, "skip", message="Not enough history yet.") for s in stores]
    df = ctx.con.execute(BALANCE_SQL, {"day": ctx.day}).df()
    out = []
    for store in stores:
        rows = df[df["store_id"] == store]
        if rows.empty:
            out.append(ctx.result(check, store, "skip", message="No counts to compare."))
            continue
        off = rows[rows["gap_days"] >= THRESHOLDS.balance_warn]
        worst = float(rows["gap_days"].max())
        status = (
            "fail"
            if worst >= THRESHOLDS.balance_fail
            else "warn"
            if worst >= THRESHOLDS.balance_warn
            else "pass"
        )
        message = ""
        if status != "pass":
            w = off.iloc[0]
            message = (
                f"{len(off)} {'ingredients' if len(off) > 1 else 'ingredient'} at {store} "
                f"{'don' if len(off) > 1 else 'doesn'}'t add up: "
                "counted stock differs from yesterday's count plus deliveries, minus sales "
                f"usage and waste. Worst is {w['ingredient_name'].lower()}: counted "
                f"{w['counted']:g} {w['unit']}, expected about {w['expected']:g} "
                f"({w['gap_days']:.1f} days of usage out)."
            )
        sample = off.head(5).drop(columns="store_id").to_dict(orient="records")
        out.append(
            ctx.result(
                check,
                store,
                status,
                observed=worst,
                expected=f"gap below {THRESHOLDS.balance_warn} days of usage",
                failed_rows=len(off),
                total_rows=len(rows),
                message=message,
                sample=sample,
            )
        )
    return out
