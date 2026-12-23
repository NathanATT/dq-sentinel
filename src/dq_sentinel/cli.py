"""Command line interface: `dqs <command>`."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import typer

app = typer.Typer(
    help="dq-sentinel: data quality monitoring with root-cause tracing.",
    no_args_is_help=True,
)

DEFAULT_DATA = Path("data")
DEFAULT_OUT = Path("out")


def _db(profile: str, db: Path | None) -> Path:
    return db or DEFAULT_OUT / profile / "dq.duckdb"


@app.command()
def version() -> None:
    """Print the version."""
    from dq_sentinel import __version__

    typer.echo(__version__)


@app.command()
def generate(
    out: Path = typer.Option(None, help="Output folder (default data/<profile>)."),
    profile: str = typer.Option("standard", help="standard or stress"),
) -> None:
    """Write the synthetic dataset: reference tables, daily files and the ground truth."""
    from dq_sentinel.generate.build import build_dataset

    out = out or DEFAULT_DATA / profile
    counts = build_dataset(out, profile=profile)
    summary = ", ".join(f"{k} {v:,}" for k, v in counts.items())
    typer.echo(f"Wrote {out}: {summary}")


@app.command()
def run(
    profile: str = typer.Option("standard", help="Dataset profile to replay."),
    data: Path = typer.Option(None, help="Dataset folder (default data/<profile>)."),
    db: Path = typer.Option(None, help="DuckDB file to write (default out/<profile>/dq.duckdb)."),
    start: str = typer.Option(None, "--from", help="First business date, YYYY-MM-DD."),
    end: str = typer.Option(None, "--to", help="Last business date, YYYY-MM-DD."),
) -> None:
    """Replay the daily pipeline and the monitor, one business day at a time."""
    from dq_sentinel.config import START_DATE
    from dq_sentinel.replay import replay

    data = data or DEFAULT_DATA / profile
    if not (data / "landing_manifest.csv").exists():
        raise typer.BadParameter(f"No dataset in {data}. Run `dqs generate` first.")
    s = replay(
        data,
        _db(profile, db),
        date.fromisoformat(start) if start else START_DATE,
        date.fromisoformat(end) if end else None,
    )
    tiers = ", ".join(f"{s.incidents.get(t, 0)} {t}" for t in ("explained", "probable", "review"))
    typer.echo(
        f"Replayed {s.days} days: {s.files_landed} files loaded, {s.files_missing} missing, "
        f"{s.checks_run:,} check results ({s.checks_failed} failed), "
        f"{s.metric_alerts} metric alerts.\n"
        f"Incidents: {tiers}.\n"
        f"Took {s.seconds:.1f} s. Results in {_db(profile, db)}"
    )


@app.command()
def incidents(
    profile: str = typer.Option("standard"),
    db: Path = typer.Option(None),
    tier: str = typer.Option(None, help="Only this tier: explained, probable or review."),
) -> None:
    """List incidents."""
    import duckdb

    con = duckdb.connect(str(_db(profile, db)), read_only=True)
    sql = "SELECT incident_id, tier, coalesce(root_cause_check_id, '-'), headline FROM incident"
    rows = con.execute(
        sql + (" WHERE tier = ?" if tier else "") + " ORDER BY incident_id",
        [tier] if tier else [],
    ).fetchall()
    for iid, t, cause, headline in rows:
        typer.echo(f"{iid:<14} {t:<10} {cause:<34} {headline}")


@app.command()
def explain(
    incident_id: str = typer.Argument(..., help="For example 20260204-S1."),
    profile: str = typer.Option("standard"),
    db: Path = typer.Option(None),
) -> None:
    """Print an incident's report and the evidence behind it."""
    import duckdb

    con = duckdb.connect(str(_db(profile, db)), read_only=True)
    row = con.execute(
        "SELECT report_md, candidates, run_date, store_id FROM incident WHERE incident_id = ?",
        [incident_id],
    ).fetchone()
    if row is None:
        raise typer.BadParameter(f"No incident {incident_id}. Try `dqs incidents`.")
    report, candidates, run_date, store = row
    typer.echo(report)
    flagged = con.execute(
        """SELECT check_id, status, message FROM check_result
           WHERE run_date = ? AND scope IN (?, 'ALL') AND status IN ('warn', 'fail')
           ORDER BY check_id""",
        [run_date, store],
    ).fetchall()
    typer.echo("Checks flagged that day:")
    for check_id, status, message in flagged:
        mark = "*" if check_id in json.loads(candidates) else " "
        typer.echo(f" {mark} {status:<4} {check_id}: {message}")
    typer.echo("(* = counted as a possible cause)")


@app.command(name="eval")
def eval_(
    profile: str = typer.Option("standard"),
    data: Path = typer.Option(None, help="Dataset folder (default data/<profile>)."),
    db: Path = typer.Option(None),
    out: Path = typer.Option(None, help="Markdown file (default eval/results-<profile>.md)."),
    strict: bool = typer.Option(False, help="Exit with an error if any goal is missed."),
    require: str = typer.Option(
        "", help="Comma-separated goals that must be met, for example G1,G2,G4."
    ),
) -> None:
    """Score the incidents against the ground truth and write the results table."""
    from dq_sentinel.evaluate import GOALS, evaluate, to_markdown

    data = data or DEFAULT_DATA / profile
    result = evaluate(data / "ground_truth.csv", _db(profile, db), profile)
    out = out or Path("eval") / f"results-{profile}.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(to_markdown(result))
    for key, (text, ok) in result.goals().items():
        typer.echo(f"{'PASS' if ok else 'MISS'}  {key} {GOALS[key][0]}: {text}")
    typer.echo(f"Wrote {out}")
    goals = result.goals()
    needed = list(goals) if strict else [g.strip() for g in require.split(",") if g.strip()]
    missed = [g for g in needed if not goals[g][1]]
    if missed:
        typer.echo(f"Required goals missed: {', '.join(missed)}", err=True)
        raise typer.Exit(1)


@app.command()
def report(
    profile: str = typer.Option("standard"),
    db: Path = typer.Option(None),
    out: Path = typer.Option(None, help="HTML file (default out/<profile>/scorecard.html)."),
    preview: Path = typer.Option(None, help="Also write an SVG preview of the scorecard here."),
) -> None:
    """Write the one-page HTML scorecard."""
    from dq_sentinel.scorecard import build_preview, build_scorecard

    out = out or DEFAULT_OUT / profile / "scorecard.html"
    typer.echo(f"Wrote {build_scorecard(_db(profile, db), out, profile)}")
    if preview:
        typer.echo(f"Wrote {build_preview(_db(profile, db), preview)}")


@app.command()
def dictionary(
    out: Path = typer.Option(Path("docs/data-dictionary.md"), help="Markdown file to write."),
) -> None:
    """Write the data dictionary from the contracts."""
    from dq_sentinel.contracts import load_contracts
    from dq_sentinel.dictionary import render_dictionary

    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(render_dictionary(load_contracts()))
    typer.echo(f"Wrote {out}")


aemo_app = typer.Typer(
    help="Real-data mode: AEMO's Victorian electricity prices and demand.",
    no_args_is_help=True,
)
app.add_typer(aemo_app, name="aemo")


@aemo_app.command("fetch")
def aemo_fetch(
    first: str = typer.Option("202109", "--from", help="First month, YYYYMM."),
    last: str = typer.Option("202611", "--to", help="Last month, YYYYMM."),
    region: str = typer.Option("VIC1", help="NEM region, for example VIC1."),
    out: Path = typer.Option(None, help="Folder for the files (default real/aemo/raw)."),
    manifest: bool = typer.Option(False, help="Rewrite real/aemo/manifest.csv from this download."),
) -> None:
    """Download the monthly price and demand files from AEMO's NEMweb (no key needed)."""
    from dq_sentinel.aemo import fetch

    rows = fetch.fetch(first, last, region, out or fetch.RAW_DIR)
    if manifest:
        fetch.write_manifest(rows)
    typer.echo(f"Fetched {len(rows)} files, {sum(r.rows for r in rows):,} intervals.")


AEMO_DB = DEFAULT_OUT / "aemo" / "dq.duckdb"


@aemo_app.command("run")
def aemo_run(db: Path = typer.Option(AEMO_DB, help="DuckDB file to write.")) -> None:
    """Check every market day in the committed AEMO files and trace what moved."""
    from dq_sentinel.aemo.monitor import run

    s = run(db)
    tiers = ", ".join(f"{s.incidents.get(t, 0)} {t}" for t in ("explained", "probable", "review"))
    typer.echo(
        f"Checked {s.days:,} market days from {s.files} files ({s.intervals:,} intervals): "
        f"{s.checks_run:,} check results, {s.checks_warned} warned, {s.checks_failed} failed, "
        f"{s.flagged_intervals} intervals flagged as bad data, {s.metric_alerts} metric alerts.\n"
        f"Incidents: {tiers}.\nTook {s.seconds:.1f} s. Results in {db}"
    )


@aemo_app.command("incidents")
def aemo_incidents(
    db: Path = typer.Option(AEMO_DB),
    tier: str = typer.Option(None, help="Only this tier: explained, probable or review."),
) -> None:
    """List the incidents found in the real feed."""
    incidents(profile="aemo", db=db, tier=tier)


@aemo_app.command("explain")
def aemo_explain(
    incident_id: str = typer.Argument(..., help="For example 20241209-VIC1."),
    db: Path = typer.Option(AEMO_DB),
) -> None:
    """Print one incident's report."""
    import duckdb

    con = duckdb.connect(str(db), read_only=True)
    row = con.execute(
        "SELECT report_md FROM incident WHERE incident_id = ?", [incident_id]
    ).fetchone()
    if row is None:
        raise typer.BadParameter(f"No incident {incident_id}. Try `dqs aemo incidents`.")
    typer.echo(row[0])


@aemo_app.command("eval")
def aemo_eval(
    db: Path = typer.Option(AEMO_DB),
    out: Path = typer.Option(Path("eval/results-aemo.md"), help="Markdown file to write."),
    strict: bool = typer.Option(False, help="Exit with an error if a known day is got wrong."),
) -> None:
    """Score the real-feed run against days with a public record."""
    from dq_sentinel.aemo.evaluate import evaluate, to_markdown

    r = evaluate(db)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(to_markdown(r))
    for kind in ("data_issue", "format_change", "market_event"):
        ok, n = r.goal(kind)
        typer.echo(f"{'PASS' if ok == n else 'MISS'}  {kind.replace('_', ' ')}: {ok} of {n}")
    typer.echo(f"Wrote {out}")
    if strict and any(not s.ok for s in r.scored):
        raise typer.Exit(1)


@aemo_app.command("chart")
def aemo_chart(
    day: str = typer.Option("2024-12-09", help="Market day, YYYY-MM-DD."),
    db: Path = typer.Option(AEMO_DB),
    out: Path = typer.Option(None, help="SVG file (default docs/aemo-demand-<day>.svg)."),
) -> None:
    """Draw one market day's demand with the flagged intervals marked."""
    from dq_sentinel.aemo.chart import day_chart

    out = out or Path("docs") / f"aemo-demand-{day}.svg"
    typer.echo(f"Wrote {day_chart(db, date.fromisoformat(day), out)}")


@aemo_app.command("verify")
def aemo_verify() -> None:
    """Check the committed AEMO files against the manifest's checksums."""
    from dq_sentinel.aemo import fetch

    problems = fetch.verify()
    for p in problems:
        typer.echo(p, err=True)
    if problems:
        raise typer.Exit(1)
    typer.echo(f"All {len(fetch.read_manifest())} files match the manifest.")


if __name__ == "__main__":
    app()
