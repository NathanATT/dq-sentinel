# dq-sentinel

A data quality monitor for a small business's daily data pipeline. It checks every file
against a data contract, watches the dashboard numbers at the end of the pipeline for unusual
days, and when a number moves it walks the lineage back upstream to name the most likely cause,
in a short report a manager can act on.

![Scorecard preview: incident counts, data quality by source and day, and each store's revenue with incidents marked](docs/scorecard-preview.svg)

It runs offline on DuckDB with no API keys. A seeded synthetic dataset plants 24 data incidents
and 4 real business changes (a promotion week, a public holiday, a closure, a broken coffee
machine) that it must **not** blame on the data. On the standard dataset it catches all 24,
names the right cause for all 17 that move a dashboard number, raises no false failures and
sends every real business change to a person for review.

## The problem

A number on the dashboard looks wrong: food cost at one café jumps from 30% to 1,900%, or a
store's revenue drops to zero. The first question is always *is the business different, or is
the data broken?* Without a monitor, someone traces the number back by hand, table by table.

- Problems are found by the person reading the dashboard, not by the pipeline.
- The trace takes hours, and the fix (re-send a file, correct a count) takes minutes.
- A real change, like a holiday closure, looks exactly like a missing file until someone checks.

I did this trace by hand in production at Singkep Putra Perkasa, where a leadership metric came
out wrong after go-live: I followed it back through the pipeline stage by stage, found duplicate
entries at the source and added validation at input. This project turns that trace into a tool.

## As-is and to-be

| | By hand | With dq-sentinel |
|---|---|---|
| Who notices | The manager, when a number looks odd | The daily run, before the manager opens the dashboard |
| Finding the cause | Open each source file and compare | Lineage walk from the metric to the failed check |
| Real change or broken data | Phone the store | Data checks passed? Then **needs review**: ask the store |
| Who fixes it | Whoever is asked | The owner named in the table's contract |
| Evidence | Screenshots in an email | The failing rows, the check and the rule, in one report |

## How it works

```mermaid
flowchart LR
  subgraph Sources["Files landed each night"]
    P[pos_sales x4 stores]
    D[deliveries]
    S[stock_counts]
    W[waste_log]
  end
  Sources --> L[Land and log arrival] --> ST[Staging in DuckDB] --> M[daily_store_kpis]
  C[(contracts/*.yml)] --> K[Checks: schema, freshness, unique, not null,<br/>accepted values, referential, range,<br/>volume, hour profile, stock balance]
  ST --> K
  M --> A[Metric anomalies<br/>weekday robust z-score]
  K --> T[Root-cause trace<br/>lineage.yml]
  A --> T
  T --> I[Incidents + reports<br/>explained / probable / needs review]
```

The dashboard has five numbers per store per day: revenue, orders, average order value, food cost
% (actual: opening stock + deliveries - closing stock, over revenue) and waste %. The lineage says
what each is built from:

```mermaid
flowchart RL
  REV[revenue] --> PQ[pos_sales.qty] & PP[pos_sales.unit_price_cents]
  ORD[orders] --> PO[pos_sales.order_id]
  FC["food cost %"] --> FV[food cost value] & REVD["revenue (denominator)"]
  FV --> SC[stock_counts.on_hand_qty] & DQ[deliveries.qty / unit] & UC[deliveries.unit_cost_cents]
  WP["waste %"] --> WQ[waste_log.qty / unit] & UC & REVD
```

When a metric moves, the tracer:

1. collects the checks that warned or failed for that store (or for a file shared by all stores);
2. drops symptoms: a change in row volume can be real trade, so it never explains anything alone,
   and the stock balance check, which reads four sources, only counts when none of them failed
   its own checks;
3. keeps checks on columns that the moved metric is built from;
4. ranks failures before warnings, then the check nearest the metric that moved most, then the
   most specific kind of check, and assigns a tier:

| Tier | Meaning |
|---|---|
| **Explained** | One source fails and the direction fits. The business probably didn't change. |
| **Probable cause** | Several sources, or only warnings. Causes listed most likely first. |
| **Needs review** | The metric moved but every check behind it passed. The change may be real. |

The key design rule: **a confident wrong explanation is worse than "I don't know, a person should
look".** That is why volume alone never counts as a cause.

## Results

Standard dataset: 4 stores, 90 days, about 190,000 sales lines. Scored after a 28-day warm-up
(248 store-days). Full output in [eval/results-standard.md](eval/results-standard.md).

| Goal | Target | Result | Met |
|---|---|---|---|
| G1 Detect planted incidents | at least 95% raise their expected alert | 24 of 24 (100%) | yes |
| G2 Stay quiet on clean data | fewer than 1 false failure per 30 store-days | 0.00 per 30 store-days (0 of 248) | yes |
| G3 Name the right cause | ranked first for at least 90% of metric-moving incidents | 17 of 17 (100%) | yes |
| G4 Never invent a cause | 0 business changes blamed on the data | 0 of 10 decoy store-days | yes |
| G5 Explain every alert | 100% of alerts with a message, owner and report | 100% of 125 alerts | yes |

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

| Decoy | Store-days | Tiers given | Blamed on data |
|---|---|---|---|
| Two-for-one pastry week at Richmond: about 35% more orders all week. | 7 | 7 review | 0 |
| Fitzroy's coffee machine broke for the day: no coffee sold. | 1 | 1 review | 0 |
| Labour Day: Carlton traded reduced hours, about half the usual orders. | 1 | 1 review | 0 |
| Good Friday: Docklands was closed. Its sales file arrived on time with no rows. | 1 | 1 review | 0 |

The **stress** dataset doubles the incidents to 48 and puts some on the same store-day
([eval/results-stress.md](eval/results-stress.md)). It still detects all 48, raises no false
failures and blames no decoy. The right cause is ranked first for 27 of 32 metric-moving
incidents: each of the five misses shares a store-day with another incident, where only one can
be first. All five are tiered **probable cause** with the planted cause listed second or third.

A full 90-day replay takes about 30 seconds on a laptop.

## An incident report, as the manager reads it

#### Food cost at Carlton (S2) jumped to 1,937.8% (usual 30.1%)

**Carlton (S2) · Sat 07 Feb 2026 · Explained** (incident 20260207-S2)

**What moved**

- Food cost rose to 1,937.8% against a usual 30.1% (robust z +1266.5).

**Most likely cause**

1. 3 of 11 rows have unit outside kg, L, each (found g). (check `deliveries.accepted_values.unit`)

**Owner:** Purchasing (contact: Purchasing officer)

The business itself probably didn't change: the number moved because of the data.

**Rows behind it**

| delivery_line_id | delivery_id | store_id | supplier_id | ingredient_id | qty | unit | unit_cost_cents |
|---|---|---|---|---|---|---|---|
| DL-20260207-S2-I04 | DV-20260207-S2-SUP1 | S2 | SUP1 | I04 | 600 | g | 2310 |
| DL-20260207-S2-I06 | DV-20260207-S2-SUP1 | S2 | SUP1 | I06 | 1700 | g | 2989 |
| DL-20260207-S2-I07 | DV-20260207-S2-SUP1 | S2 | SUP1 | I07 | 1500 | g | 3506 |

**Suggested next step:** Ask Purchasing to confirm the unit and correct the file. Numbers built on it are wrong.

## One SQL excerpt worth reading

The cross-source stock balance check ([checks/balance.py](src/dq_sentinel/checks/balance.py)):
for every ingredient, yesterday's count plus deliveries, minus what today's sales used through
the recipes, minus logged waste, should be close to today's count. The gap is measured in days of
normal usage, so one rule works for milk in litres and croissants by the each.

```sql
SELECT t.store_id, t.ingredient_id,
       t.counted,
       y.counted + coalesce(d.qty, 0) - coalesce(u.qty, 0) - coalesce(w.qty, 0) AS expected,
       abs(t.counted - (y.counted + coalesce(d.qty, 0) - coalesce(u.qty, 0)
           - coalesce(w.qty, 0))) / n.per_day AS gap_days      -- in days of normal usage
FROM today t                                  -- today's stock count
JOIN yesterday y USING (store_id, ingredient_id)
JOIN normal_usage n USING (store_id, ingredient_id)  -- average usage, last 14 days
LEFT JOIN delivered d USING (store_id, ingredient_id)
LEFT JOIN wasted w USING (store_id, ingredient_id)
LEFT JOIN usage_today u USING (store_id, ingredient_id)  -- sales x recipes
WHERE n.per_day > 0
```

A miskeyed count, a doubled sales file and a delivery logged in grams all break the balance. The
tracer then prefers the more specific check on the source that caused it.

## Data contracts and governance

Each source has a YAML contract in [contracts/](contracts/) with its columns and types, owner,
contact, deadline and checks. Contracts are validated with pydantic, so a typo fails with the
file name. The [data dictionary](docs/data-dictionary.md) is generated from them by
`dqs dictionary`, so the two can't disagree. Every report names the owner of the failing source.

## Run it

Needs Python 3.11 or newer. Paste the block as is: it has no comments, so it works in zsh too.

```bash
pip install -c requirements-lock.txt -e ".[dev]"
dqs generate
dqs run
dqs eval --strict
dqs incidents
dqs explain 20260207-S2
dqs report
dqs dictionary
pytest -q
```

What each step does:

- `pip install -c requirements-lock.txt ...` installs the exact library versions CI uses, so
  your numbers match the README.
- `dqs generate` writes the synthetic dataset to `data/standard`.
- `dqs run` replays the 90 days into `out/standard/dq.duckdb`.
- `dqs eval --strict` scores the run against the ground truth and writes
  `eval/results-standard.md`.
- `dqs incidents` lists every incident; `dqs explain 20260207-S2` prints one report with every
  check flagged that day.
- `dqs report` writes `out/standard/scorecard.html`; add `--preview x.svg` for a picture.
- `dqs dictionary` rewrites `docs/data-dictionary.md` from the contracts.

Add `--profile stress` to `generate`, `run` and `eval` for the harder dataset. Every threshold is
in [config.py](src/dq_sentinel/config.py). CI runs lint and tests, checks the generator is
reproducible byte for byte, replays both datasets, enforces the goals, and fails if the committed
results, scorecard, preview or dictionary differ from a fresh run.

## Limitations and trade-offs

- **Warm-up.** Weekday baselines need four weeks of history, so metric alerts and volume checks
  start on day 29.
- **A cause no check covers can only ever be "needs review".** That is deliberate, but it means
  the quality of the explanations depends on the contracts.
- **Two problems on one day** are listed as probable causes; only one can be ranked first.
- **Range checks on stock, deliveries and waste are upper-only.** These can legitimately be near
  zero, so a value too low is not flagged. All planted unit errors push values up.
- **Synthetic data is cleaner than real data.** Decoys and the stress profile are there to make
  the scores harder to inflate, but real feeds will produce more warnings.
- **Weekday seasonality only.** School holidays, weather and long-run trends are not modelled, so
  a few revenue warnings appear on clean days (listed in the results). Warnings stay on the
  scorecard; only failures open incidents.
- **Shared files.** When a shared file (deliveries, stock counts, waste) breaks, every store gets
  an incident, because every store's food cost is affected.

## Privacy

Everything here is synthetic: the stores, suppliers, menu and every transaction are generated
from a seed. No real business or customer data is used or needed.

## What I'd do next

- Read contracts from dbt `schema.yml` and lineage from dbt's manifest instead of YAML.
- Send incidents to Slack or email, with an acknowledge button and an audit trail.
- Learn thresholds from history per store instead of setting them by hand.
- Add seasonality beyond the weekday (school holidays, public holiday calendars).
- Show each incident's lineage path as a small diagram in the report.

## Licence

MIT
