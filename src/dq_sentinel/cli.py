"""Command line interface: `dqs <command>`."""

from __future__ import annotations

from pathlib import Path

import typer

app = typer.Typer(help="dq-sentinel: data quality monitoring with root-cause tracing.")

DEFAULT_DATA = Path("data")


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


if __name__ == "__main__":
    app()
