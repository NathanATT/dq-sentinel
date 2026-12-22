"""Command line interface: `dqs <command>`."""

from __future__ import annotations

import typer

app = typer.Typer(help="dq-sentinel: data quality monitoring with root-cause tracing.")


@app.command()
def version() -> None:
    """Print the version."""
    from dq_sentinel import __version__

    typer.echo(__version__)


if __name__ == "__main__":
    app()
