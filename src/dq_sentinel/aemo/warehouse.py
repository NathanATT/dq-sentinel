"""Load AEMO's monthly files into DuckDB and build the daily mart.

Values are landed as text and cast with TRY_CAST, so a value that won't parse
becomes a blank the not-null checks can see, instead of stopping the load.

A market day runs from the interval ending 00:05 to the interval ending 24:00
(00:00 the next calendar day), because SETTLEMENTDATE is the end of the interval.
"""

from __future__ import annotations

from pathlib import Path

import duckdb

from dq_sentinel.aemo.fetch import FILE_RE

SCHEMA = """
CREATE TABLE IF NOT EXISTS landing_log (
    file TEXT, month TEXT, region TEXT, columns TEXT, row_count INTEGER);

CREATE TABLE IF NOT EXISTS stg_price_and_demand (
    market_day DATE, region TEXT, settlementdate TIMESTAMP, totaldemand DOUBLE, rrp DOUBLE,
    periodtype TEXT, interval_minutes INTEGER, raw_settlementdate TEXT, file TEXT);

CREATE TABLE IF NOT EXISTS daily_region_kpis (
    market_day DATE, region TEXT, intervals INTEGER, interval_minutes INTEGER,
    avg_price DOUBLE, max_price DOUBLE, min_price DOUBLE, energy_gwh DOUBLE,
    peak_demand_mw DOUBLE, peak_at TIMESTAMP, min_demand_mw DOUBLE,
    negative_price_share DOUBLE);

CREATE TABLE IF NOT EXISTS check_result (
    run_date DATE, check_id TEXT, source TEXT, kind TEXT, scope TEXT, status TEXT,
    observed DOUBLE, expected TEXT, failed_rows INTEGER, total_rows INTEGER,
    message TEXT, sample_json TEXT);

CREATE TABLE IF NOT EXISTS flagged_interval (
    market_day DATE, region TEXT, settlementdate TIMESTAMP, check_id TEXT);

CREATE TABLE IF NOT EXISTS metric_alert (
    run_date DATE, store_id TEXT, metric TEXT, value DOUBLE, baseline DOUBLE,
    robust_z DOUBLE, severity TEXT, direction TEXT);

CREATE TABLE IF NOT EXISTS daily_region_kpis_clean (
    market_day DATE, region TEXT, flagged_intervals INTEGER, peak_demand_mw DOUBLE,
    peak_at TIMESTAMP, min_demand_mw DOUBLE);

CREATE TABLE IF NOT EXISTS incident (
    incident_id TEXT, run_date DATE, store_id TEXT, tier TEXT, confidence TEXT,
    root_cause_check_id TEXT, owner TEXT, headline TEXT, metrics_moved INTEGER,
    candidates TEXT, linked_alerts TEXT, report_md TEXT);
"""


def connect() -> duckdb.DuckDBPyConnection:
    con = duckdb.connect(":memory:")
    con.execute("SET threads TO 1")  # identical results on every machine
    con.execute(SCHEMA)
    return con


def land(con: duckdb.DuckDBPyConnection, raw_dir: Path) -> int:
    """Load every PRICE_AND_DEMAND file in `raw_dir`. Returns the number of files."""
    files = sorted(p for p in raw_dir.iterdir() if FILE_RE.fullmatch(p.name))
    for path in files:
        m = FILE_RE.fullmatch(path.name)
        with path.open(newline="") as f:
            header = f.readline().strip().lower()
        con.execute(
            "CREATE OR REPLACE TEMP TABLE raw AS "
            "SELECT * FROM read_csv(?, header=true, all_varchar=true)",
            [str(path)],
        )
        cols = [c.lower() for c in con.execute("SELECT * FROM raw LIMIT 0").df().columns]
        rows = con.execute("SELECT count(*) FROM raw").fetchone()[0]
        con.execute(
            "INSERT INTO landing_log VALUES (?, ?, ?, ?, ?)",
            [path.name, m.group(1), m.group(2).upper(), header, rows],
        )
        get = {c: (f'"{c}"' if c in cols else "NULL") for c in
               ("region", "settlementdate", "totaldemand", "rrp", "periodtype")}  # fmt: skip
        con.execute(
            f"""
            INSERT INTO stg_price_and_demand
            SELECT NULL, {get["region"]},
                   TRY_STRPTIME({get["settlementdate"]}, '%Y/%m/%d %H:%M:%S'),
                   TRY_CAST({get["totaldemand"]} AS DOUBLE), TRY_CAST({get["rrp"]} AS DOUBLE),
                   {get["periodtype"]}, NULL, {get["settlementdate"]}, ?
            FROM raw
            """,
            [path.name],
        )
    _derive(con)
    return len(files)


def _derive(con: duckdb.DuckDBPyConnection) -> None:
    """Market day and interval length for every row."""
    con.execute(
        """
        CREATE OR REPLACE TEMP TABLE derived AS
        SELECT rowid AS rid,
               CAST(settlementdate - INTERVAL 1 SECOND AS DATE) AS market_day,
               coalesce(
                   date_diff('minute', lag(settlementdate) OVER w, settlementdate),
                   date_diff('minute', settlementdate, lead(settlementdate) OVER w)
               ) AS interval_minutes
        FROM stg_price_and_demand
        WHERE settlementdate IS NOT NULL
        WINDOW w AS (PARTITION BY region ORDER BY settlementdate)
        """
    )
    con.execute(
        """
        UPDATE stg_price_and_demand s
        SET market_day = d.market_day, interval_minutes = d.interval_minutes
        FROM derived d WHERE s.rowid = d.rid
        """
    )


KPI_SQL = """
SELECT market_day, region,
       count(*) AS intervals,
       median(interval_minutes) AS interval_minutes,
       sum(rrp * interval_minutes) / sum(interval_minutes) AS avg_price,
       max(rrp) AS max_price,
       min(rrp) AS min_price,
       sum(totaldemand * interval_minutes / 60.0) / 1000.0 AS energy_gwh,
       max(totaldemand) AS peak_demand_mw,
       arg_max(settlementdate, totaldemand) AS peak_at,
       min(totaldemand) AS min_demand_mw,
       avg(CASE WHEN rrp < 0 THEN 1.0 ELSE 0.0 END) AS negative_price_share
FROM stg_price_and_demand
WHERE market_day IS NOT NULL
GROUP BY market_day, region
ORDER BY market_day, region
"""


def build_kpis(con: duckdb.DuckDBPyConnection) -> None:
    con.execute("DELETE FROM daily_region_kpis")
    con.execute(f"INSERT INTO daily_region_kpis {KPI_SQL}")


def build_clean_kpis(con: duckdb.DuckDBPyConnection) -> None:
    """The demand figures again, leaving out intervals a check flagged as bad data."""
    con.execute("DELETE FROM daily_region_kpis_clean")
    con.execute(
        """
        INSERT INTO daily_region_kpis_clean
        SELECT s.market_day, s.region,
               count(*) FILTER (WHERE f.settlementdate IS NOT NULL),
               max(totaldemand) FILTER (WHERE f.settlementdate IS NULL),
               arg_max(s.settlementdate, totaldemand) FILTER (WHERE f.settlementdate IS NULL),
               min(totaldemand) FILTER (WHERE f.settlementdate IS NULL)
        FROM stg_price_and_demand s
        LEFT JOIN (SELECT DISTINCT region, settlementdate FROM flagged_interval) f
          USING (region, settlementdate)
        WHERE s.market_day IN (SELECT market_day FROM flagged_interval)
        GROUP BY s.market_day, s.region
        """
    )


def save_copy(con: duckdb.DuckDBPyConnection, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    for p in (path, path.with_suffix(path.suffix + ".wal")):
        if p.exists():
            p.unlink()
    con.execute(f"ATTACH '{path}' AS saved")
    con.execute("COPY FROM DATABASE memory TO saved")
    con.execute("DETACH saved")
