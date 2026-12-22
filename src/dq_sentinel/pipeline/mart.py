"""Build the daily store KPI mart that the operations manager reads.

- revenue and covers (orders) come from the sales lines;
- food cost % is actual food cost: (yesterday's count + today's deliveries
  - today's count), valued at the latest delivered unit cost, over revenue;
- waste % is the value of logged waste over revenue.
"""

from __future__ import annotations

from datetime import date

import duckdb

KPI_SQL = """
WITH sales AS (
    SELECT store_id,
           sum(qty * unit_price_cents) AS revenue,
           count(DISTINCT order_id) AS covers
    FROM stg_pos_sales WHERE business_date = $day GROUP BY store_id
),
last_delivery AS (
    SELECT ingredient_id, max(business_date) AS last_day
    FROM stg_deliveries
    WHERE business_date <= $day AND unit_cost_cents IS NOT NULL
    GROUP BY ingredient_id
),
unit_cost AS (
    SELECT i.ingredient_id,
           coalesce(avg(d.unit_cost_cents), any_value(i.cost_cents)) AS cost
    FROM ingredients i
    LEFT JOIN last_delivery l USING (ingredient_id)
    LEFT JOIN stg_deliveries d
           ON d.ingredient_id = i.ingredient_id AND d.business_date = l.last_day
    GROUP BY i.ingredient_id
),
counted AS (
    SELECT store_id, ingredient_id, sum(on_hand_qty) AS qty
    FROM stg_stock_counts WHERE business_date = $day GROUP BY ALL
),
counted_before AS (
    SELECT store_id, ingredient_id, sum(on_hand_qty) AS qty
    FROM stg_stock_counts WHERE business_date = $day - INTERVAL 1 DAY GROUP BY ALL
),
delivered AS (
    SELECT store_id, ingredient_id, sum(qty) AS qty
    FROM stg_deliveries WHERE business_date = $day GROUP BY ALL
),
wasted AS (
    SELECT store_id, ingredient_id, sum(qty) AS qty
    FROM stg_waste_log WHERE business_date = $day GROUP BY ALL
),
food_cost AS (
    SELECT c.store_id,
           sum((b.qty + coalesce(d.qty, 0) - c.qty) * u.cost) AS cost
    FROM counted c
    JOIN counted_before b USING (store_id, ingredient_id)
    LEFT JOIN delivered d USING (store_id, ingredient_id)
    JOIN unit_cost u USING (ingredient_id)
    GROUP BY c.store_id
),
waste_cost AS (
    SELECT w.store_id, sum(w.qty * u.cost) AS cost
    FROM wasted w JOIN unit_cost u USING (ingredient_id)
    GROUP BY w.store_id
)
SELECT $day::DATE,
       s.store_id,
       coalesce(sa.revenue, 0),
       coalesce(sa.covers, 0),
       sa.revenue / nullif(sa.covers, 0),
       CASE WHEN sa.revenue > 0 THEN round(f.cost / sa.revenue * 100, 4) END,
       CASE WHEN sa.revenue > 0 THEN round(coalesce(w.cost, 0) / sa.revenue * 100, 4) END
FROM stores s
LEFT JOIN sales sa USING (store_id)
LEFT JOIN food_cost f USING (store_id)
LEFT JOIN waste_cost w USING (store_id)
ORDER BY s.store_id
"""


def build_kpis(con: duckdb.DuckDBPyConnection, day: date) -> None:
    con.execute("DELETE FROM daily_store_kpis WHERE business_date = ?", [day])
    con.execute(f"INSERT INTO daily_store_kpis {KPI_SQL}", {"day": day})
