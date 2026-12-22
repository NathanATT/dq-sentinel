# Data dictionary

Generated from `contracts/` by `dqs dictionary`. Do not edit by hand.

| Table | Owner | Contact | Files | Due by |
|---|---|---|---|---|
| [deliveries](#deliveries) | Purchasing | Purchasing officer | deliveries.csv, one shared file per day | 06:00 next day |
| [pos_sales](#pos_sales) | Store Operations | Store manager | pos_sales_S1.csv to pos_sales_S4.csv, one per store per day | 06:00 next day |
| [stock_counts](#stock_counts) | Store Operations | Closing shift lead | stock_counts.csv, one shared file per day | 06:00 next day |
| [waste_log](#waste_log) | Store Operations | Head chef | waste_log.csv, one shared file per day | 06:00 next day |

## deliveries

Supplier deliveries to each store, from the suppliers' delivery dockets.

**Grain:** One row per ingredient delivered to a store on a delivery.

| Column | Type | Description | Checks |
|---|---|---|---|
| `delivery_line_id` | text | Unique id of the delivery line. | not null; unique |
| `delivery_id` | text | The delivery docket the line is on. | not null |
| `store_id` | text | Store that received the delivery. | exists in stores |
| `supplier_id` | text | Supplier that delivered. | exists in suppliers |
| `ingredient_id` | text | Ingredient delivered. | not null; exists in ingredients |
| `qty` | double | Quantity delivered, in the ingredient's unit. | not null; range: below the top of its recent band per ingredient_id |
| `unit` | text | Unit of the quantity. | one of kg, L, each |
| `unit_cost_cents` | integer | Price per unit, in cents, excluding GST. | not null; range: within its recent band per ingredient_id |
| `delivery_date` | date | Day the delivery arrived. | - |

Table checks:

- `deliveries.schema`: Every contract column is in the file header.
- `deliveries.freshness`: The file lands by the deadline (late warns, missing fails).

## pos_sales

Every item sold on the tills, exported nightly by each store.

**Grain:** One row per item line on an order.

| Column | Type | Description | Checks |
|---|---|---|---|
| `line_id` | text | Unique id of the item line. | not null; unique |
| `order_id` | text | The order (one customer transaction) the line belongs to. | not null |
| `store_id` | text | Store that made the sale. | not null; exists in stores |
| `business_date` | date | Trading day the sale belongs to. | - |
| `sale_ts` | timestamp | Local time the order was rung up. | not null; hour-of-day profile like the store's usual day |
| `product_id` | text | Menu item sold. Must exist in the menu master. | not null; exists in products |
| `qty` | integer | Number of that item on the line. | not null; range: 1 to 20 |
| `unit_price_cents` | integer | Price charged per item, in cents, including GST. | not null; range: within its recent band per product_id |

Table checks:

- `pos_sales.schema`: Every contract column is in the file header.
- `pos_sales.freshness`: The file lands by the deadline (late warns, missing fails).
- `pos_sales.volume`: Row count is close to the same weekday in recent weeks.

## stock_counts

End-of-day stock count of every ingredient at each store.

**Grain:** One row per store and ingredient per day.

| Column | Type | Description | Checks |
|---|---|---|---|
| `store_id` | text | Store that counted. | not null; exists in stores |
| `count_date` | date | Day of the count. | - |
| `ingredient_id` | text | Ingredient counted. | not null; exists in ingredients |
| `on_hand_qty` | double | Quantity on hand at close, in the ingredient's unit. | not null; range: below the top of its recent band per store_id + ingredient_id |
| `unit` | text | Unit of the count. | one of kg, L, each |

Table checks:

- `stock_counts.schema`: Every contract column is in the file header.
- `stock_counts.freshness`: The file lands by the deadline (late warns, missing fails).
- `stock_counts.unique.store_ingredient`: Unique per store_id + ingredient_id.
- `stock_counts.balance`: Stock adds up: yesterday's count + deliveries - sales usage - waste is close to today's count.

## waste_log

Food thrown away, logged by kitchen staff during the day.

**Grain:** One row per store and ingredient wasted per day.

| Column | Type | Description | Checks |
|---|---|---|---|
| `waste_id` | text | Unique id of the waste entry. | not null; unique |
| `store_id` | text | Store that logged the waste. | exists in stores |
| `waste_date` | date | Day the waste was logged. | - |
| `ingredient_id` | text | Ingredient wasted. | not null; exists in ingredients |
| `qty` | double | Quantity wasted, in the ingredient's unit. | not null; range: below the top of its recent band per ingredient_id |
| `unit` | text | Unit of the quantity. | one of kg, L, each |
| `reason` | text | Why it was thrown away. | one of expired, damaged, overproduction, dropped |

Table checks:

- `waste_log.schema`: Every contract column is in the file header.
- `waste_log.freshness`: The file lands by the deadline (late warns, missing fails).
