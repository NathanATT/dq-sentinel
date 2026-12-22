# Evaluation results: standard dataset

Seed 20261222. 90 days of data from 05 Jan 2026; scored from 02 Feb to 04 Apr 2026 after a 28-day warm-up. 4 stores, 248 store-days scored. 24 planted incidents, 4 decoys.

| Goal | Target | Result | Met |
|---|---|---|---|
| G1 Detect planted incidents | at least 95% raise their expected alert | 24 of 24 (100%) | yes |
| G2 Stay quiet on clean data | fewer than 1 false failure per 30 store-days | 0.00 per 30 store-days (0 of 248) | yes |
| G3 Name the right cause | ranked first for at least 90% of metric-moving incidents | 17 of 17 (100%) | yes |
| G4 Never invent a cause | 0 business changes blamed on the data | 0 of 10 decoy store-days | yes |
| G5 Explain every alert | 100% of alerts with a message, owner and report | 100% of 125 alerts | yes |

## By incident type

| Incident type | Planted | Detected | Moves a metric | Cause ranked first | Tiers (per store-day) |
|---|---|---|---|---|---|
| duplicate file | 3 | 3 | 3 | 3 of 3 | 3 explained |
| late file | 3 | 3 | 0 | - | 3 explained |
| missing feed | 3 | 3 | 3 | 3 of 3 | 4 explained |
| null products | 1 | 1 | 0 | - | 1 explained |
| price error | 2 | 2 | 2 | 2 of 2 | 2 explained |
| schema drift | 2 | 2 | 2 | 2 of 2 | 5 explained |
| stock miskey | 3 | 3 | 3 | 3 of 3 | 6 explained |
| timezone shift | 2 | 2 | 0 | - | 2 explained |
| unit change | 2 | 2 | 2 | 2 of 2 | 8 explained |
| unknown products | 1 | 1 | 0 | - | 1 explained |
| waste unit | 2 | 2 | 2 | 2 of 2 | 2 explained |

## Decoys (real business changes)

| Decoy | Store-days | Tiers given | Blamed on data |
|---|---|---|---|
| Two-for-one pastry week at Richmond: about 35% more orders all week. | 7 | 7 review | 0 |
| Fitzroy's coffee machine broke for the day: no coffee sold. | 1 | 1 review | 0 |
| Labour Day: Carlton traded reduced hours, about half the usual orders. | 1 | 1 review | 0 |
| Good Friday: Docklands was closed. Its sales file arrived on time with no rows. | 1 | 1 review | 0 |

## Alerts on store-days with nothing planted

- warning Mon 09 Feb S4: stock_counts.balance
- warning Thu 26 Feb S4: metric:revenue_cents
- warning Sun 01 Mar S1: metric:revenue_cents
- warning Sat 07 Mar S1: metric:revenue_cents
- warning Mon 09 Mar S3: metric:revenue_cents
- warning Mon 09 Mar S4: metric:revenue_cents
- warning Thu 12 Mar S4: metric:avg_ticket_cents
- warning Thu 19 Mar S4: metric:avg_ticket_cents
- warning Fri 20 Mar S2: metric:revenue_cents
- warning Sat 21 Mar S2: metric:revenue_cents
- warning Mon 23 Mar S3: metric:revenue_cents
- warning Fri 27 Mar S2: metric:revenue_cents
- warning Sun 29 Mar S4: metric:waste_pct
- warning Mon 30 Mar S2: metric:revenue_cents
