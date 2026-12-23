# Real data: AEMO price and demand, Victoria

`raw/` holds AEMO's monthly **price and demand** files for the Victorian region (`VIC1`),
September 2021 to November 2026: 63 files, 544,896 intervals, exactly as published.

| | |
|---|---|
| Publisher | Australian Energy Market Operator (AEMO) |
| Where | NEMweb, `https://www.nemweb.com.au/Reports/CURRENT/WebData/NEM/PRICEANDDEMAND/` |
| Downloaded | 23 December 2026 |
| Columns | `REGION, SETTLEMENTDATE, TOTALDEMAND, RRP, PERIODTYPE` |
| Grain | One row per dispatch interval. 30-minute intervals until 30 September 2021, 5-minute from 1 October 2021 (five-minute settlement). |
| Time | `SETTLEMENTDATE` is the **end** of the interval, in market time (AEST, UTC+10, no daylight saving). |
| `TOTALDEMAND` | Regional demand in MW, as used in dispatch. |
| `RRP` | Regional reference price in $/MWh. Bounded by the market floor price (-$1,000) and the market price cap, which the AEMC resets each financial year. |

AEMO reviews prices by the end of the next business day and treats them as final from the second
business day of the following month, so December 2026 (still open on the download date) is left
out.

## Licence and attribution

Source: AEMO, *Aggregated price and demand data*, NEMweb. AEMO gives general permission for anyone
to use AEMO material for any purpose, with accurate attribution of the material and of AEMO as its
author (AEMO Copyright Permissions notice). The files are unchanged; dq-sentinel only reads them.

## Refresh or check the files

```
dqs aemo verify
dqs aemo fetch --from 202109 --to 202611 --region VIC1
```

`verify` compares every file with the SHA-256 checksums in `manifest.csv`. `fetch` downloads the
files again from NEMweb (no account or key) and needs network access to `www.nemweb.com.au`.
`.gitattributes` keeps the files' Windows line endings, so the checksums match AEMO's bytes.
