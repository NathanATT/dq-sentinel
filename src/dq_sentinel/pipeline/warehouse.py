"""The DuckDB file that holds the pipeline's tables and the monitor's results."""

from __future__ import annotations

from pathlib import Path

import duckdb

SCHEMA = """
CREATE TABLE IF NOT EXISTS stores (store_id TEXT PRIMARY KEY, store_name TEXT, size DOUBLE);
CREATE TABLE IF NOT EXISTS suppliers (
    supplier_id TEXT PRIMARY KEY, supplier_name TEXT, delivery_weekdays TEXT);
CREATE TABLE IF NOT EXISTS ingredients (
    ingredient_id TEXT PRIMARY KEY, ingredient_name TEXT, unit TEXT,
    cost_cents INTEGER, supplier_id TEXT);
CREATE TABLE IF NOT EXISTS products (
    product_id TEXT PRIMARY KEY, product_name TEXT, category TEXT, price_cents INTEGER);
CREATE TABLE IF NOT EXISTS recipes (product_id TEXT, ingredient_id TEXT, qty_per_item DOUBLE);

CREATE TABLE IF NOT EXISTS landing_log (
    business_date DATE, file TEXT, source TEXT, store_id TEXT,
    landed_at TIMESTAMP, status TEXT, loaded BOOLEAN, columns TEXT, row_count INTEGER,
    note TEXT);

CREATE TABLE IF NOT EXISTS stg_pos_sales (
    business_date DATE, store_id TEXT, line_id TEXT, order_id TEXT, sale_ts TIMESTAMP,
    product_id TEXT, qty INTEGER, unit_price_cents INTEGER, file TEXT);
CREATE TABLE IF NOT EXISTS stg_deliveries (
    business_date DATE, delivery_line_id TEXT, delivery_id TEXT, store_id TEXT,
    supplier_id TEXT, ingredient_id TEXT, qty DOUBLE, unit TEXT, unit_cost_cents INTEGER,
    file TEXT);
CREATE TABLE IF NOT EXISTS stg_stock_counts (
    business_date DATE, store_id TEXT, ingredient_id TEXT, on_hand_qty DOUBLE, unit TEXT,
    file TEXT);
CREATE TABLE IF NOT EXISTS stg_waste_log (
    business_date DATE, waste_id TEXT, store_id TEXT, ingredient_id TEXT, qty DOUBLE,
    unit TEXT, reason TEXT, file TEXT);

CREATE TABLE IF NOT EXISTS daily_store_kpis (
    business_date DATE, store_id TEXT, revenue_cents BIGINT, covers INTEGER,
    avg_ticket_cents DOUBLE, food_cost_pct DOUBLE, waste_pct DOUBLE);

CREATE TABLE IF NOT EXISTS check_result (
    run_date DATE, check_id TEXT, source TEXT, kind TEXT, scope TEXT, status TEXT,
    observed DOUBLE, expected TEXT, failed_rows INTEGER, total_rows INTEGER,
    message TEXT, sample_json TEXT);

CREATE TABLE IF NOT EXISTS metric_alert (
    run_date DATE, store_id TEXT, metric TEXT, value DOUBLE, baseline DOUBLE,
    robust_z DOUBLE, severity TEXT, direction TEXT);

CREATE TABLE IF NOT EXISTS incident (
    incident_id TEXT, run_date DATE, store_id TEXT, tier TEXT, confidence TEXT,
    root_cause_check_id TEXT, owner TEXT, headline TEXT, metrics_moved INTEGER,
    candidates TEXT, linked_alerts TEXT, report_md TEXT);

CREATE TABLE IF NOT EXISTS run_log (
    business_date DATE, files_landed INTEGER, files_missing INTEGER, checks_run INTEGER,
    checks_warned INTEGER, checks_failed INTEGER, metric_alerts INTEGER, incidents INTEGER);
"""

REFERENCE_TABLES = ("stores", "suppliers", "ingredients", "products", "recipes")


def connect(path: Path | str = ":memory:") -> duckdb.DuckDBPyConnection:
    if path != ":memory:":
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        if Path(path).exists():
            Path(path).unlink()
    con = duckdb.connect(str(path))
    con.execute("SET threads TO 1")  # identical results on every machine
    con.execute(SCHEMA)
    return con


def save_copy(con: duckdb.DuckDBPyConnection, path: Path) -> None:
    """Write an in-memory warehouse to a DuckDB file, replacing any old one."""
    path.parent.mkdir(parents=True, exist_ok=True)
    for p in (path, path.with_suffix(path.suffix + ".wal")):
        if p.exists():
            p.unlink()
    con.execute(f"ATTACH '{path}' AS saved")
    con.execute("COPY FROM DATABASE memory TO saved")
    con.execute("DETACH saved")


def load_reference(con: duckdb.DuckDBPyConnection, data_dir: Path) -> None:
    for table in REFERENCE_TABLES:
        path = data_dir / "reference" / f"{table}.csv"
        con.execute(f"DELETE FROM {table}")
        con.execute(f"INSERT INTO {table} SELECT * FROM read_csv(?, header=true)", [str(path)])
