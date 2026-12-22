# Evaluation results: stress dataset

Seed 20261222. 90 days of data from 05 Jan 2026; scored from 02 Feb to 04 Apr 2026 after a 28-day warm-up. 4 stores, 248 store-days scored. 48 planted incidents, 4 decoys.

| Goal | Target | Result | Met |
|---|---|---|---|
| G1 Detect planted incidents | at least 95% raise their expected alert | 48 of 48 (100%) | yes |
| G2 Stay quiet on clean data | fewer than 1 false failure per 30 store-days | 0.00 per 30 store-days (0 of 248) | yes |
| G3 Name the right cause | ranked first for at least 90% of metric-moving incidents | 27 of 32 (84%) | **no** |
| G4 Never invent a cause | 0 business changes blamed on the data | 0 of 10 decoy store-days | yes |
| G5 Explain every alert | 100% of alerts with a message, owner and report | 100% of 177 alerts | yes |

## By incident type

| Incident type | Planted | Detected | Moves a metric | Cause ranked first | Tiers (per store-day) |
|---|---|---|---|---|---|
| duplicate file | 5 | 5 | 5 | 3 of 5 | 3 explained, 2 probable |
| late file | 4 | 4 | 0 | - | 4 explained, 1 probable |
| missing feed | 6 | 6 | 6 | 6 of 6 | 7 explained |
| null products | 5 | 5 | 0 | - | 5 explained |
| price error | 7 | 7 | 7 | 4 of 7 | 3 explained, 4 probable |
| schema drift | 3 | 3 | 3 | 3 of 3 | 6 explained |
| stock miskey | 4 | 4 | 4 | 4 of 4 | 7 explained, 1 probable |
| timezone shift | 5 | 5 | 0 | - | 4 explained, 1 probable |
| unit change | 2 | 2 | 2 | 2 of 2 | 7 explained, 1 probable |
| unknown products | 2 | 2 | 0 | - | 2 explained |
| waste unit | 5 | 5 | 5 | 5 of 5 | 3 explained, 2 probable |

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
- warning Thu 19 Mar S4: metric:avg_ticket_cents, metric:revenue_cents
- warning Fri 20 Mar S2: metric:revenue_cents
- warning Sat 21 Mar S2: metric:revenue_cents
- warning Mon 23 Mar S3: metric:revenue_cents
- warning Fri 27 Mar S2: metric:revenue_cents
- warning Sun 29 Mar S4: metric:waste_pct
- warning Mon 30 Mar S2: metric:revenue_cents

## Misses

- Cause not ranked first: INC01 duplicate file (S1, 2026-02-04): shares the store-day with INC28, INC30; tier probable, listed as cause 2.
- Cause not ranked first: INC31 price error (S3, 2026-03-20): shares the store-day with INC20, INC39; tier probable, listed as cause 3.
- Cause not ranked first: INC37 price error (S4, 2026-02-07): shares the store-day with INC03; tier probable, listed as cause 3.
- Cause not ranked first: INC39 duplicate file (S3, 2026-03-20): shares the store-day with INC20, INC31; tier probable, listed as cause 2.
- Cause not ranked first: INC48 price error (S3, 2026-03-27): shares the store-day with INC23; tier probable, listed as cause 2.
