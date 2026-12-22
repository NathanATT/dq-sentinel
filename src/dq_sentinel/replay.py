"""Replay the pipeline one business day at a time, the way a daily job would run it.

For each day: land the files that arrived by the run, build staging and the
mart, run the contract checks, look for unusual metrics, trace each alert to a
cause and write the incidents.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

from dq_sentinel.checks import run_checks, save_results
from dq_sentinel.checks.base import Context
from dq_sentinel.config import DAYS, START_DATE
from dq_sentinel.contracts import load_contracts
from dq_sentinel.incidents import build_incidents, save_incidents
from dq_sentinel.lineage import Lineage
from dq_sentinel.metrics import detect, save_alerts
from dq_sentinel.pipeline.land import land_day, read_manifest
from dq_sentinel.pipeline.mart import build_kpis
from dq_sentinel.pipeline.warehouse import connect, load_reference, save_copy


@dataclass
class ReplaySummary:
    days: int
    files_landed: int
    files_missing: int
    checks_run: int
    checks_failed: int
    metric_alerts: int
    incidents: dict[str, int]
    seconds: float


def replay(
    data_dir: Path,
    db_path: Path,
    start: date = START_DATE,
    end: date | None = None,
) -> ReplaySummary:
    end = end or START_DATE + timedelta(days=DAYS - 1)
    t0 = time.perf_counter()
    con = connect()
    load_reference(con, data_dir)
    manifest = read_manifest(data_dir)
    contracts = load_contracts()
    lineage = Lineage.load()

    day = start
    while day <= end:
        landed = land_day(con, data_dir, day, manifest)
        build_kpis(con, day)
        ctx = Context(con, day, contracts, landed, (day - START_DATE).days)
        results = run_checks(ctx)
        save_results(ctx, results)
        alerts = detect(con, day, ctx.day_index)
        save_alerts(con, alerts)
        incidents = build_incidents(con, day, results, alerts, lineage, contracts)
        save_incidents(con, incidents)
        con.execute(
            "INSERT INTO run_log VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            [
                day,
                sum(f.loaded for f in landed),
                sum(f.status == "missing" for f in landed),
                len(results),
                sum(r.status == "warn" for r in results),
                sum(r.status == "fail" for r in results),
                len(alerts),
                len(incidents),
            ],
        )
        day += timedelta(days=1)

    log = con.execute(
        "SELECT count(*), sum(files_landed), sum(files_missing), sum(checks_run), "
        "sum(checks_failed), sum(metric_alerts) FROM run_log"
    ).fetchone()
    tiers = dict(con.execute("SELECT tier, count(*) FROM incident GROUP BY 1").fetchall())
    save_copy(con, db_path)
    con.close()
    return ReplaySummary(*[int(x or 0) for x in log], tiers, time.perf_counter() - t0)
