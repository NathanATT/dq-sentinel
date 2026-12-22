from datetime import timedelta

import duckdb
from conftest import START, write_small
from typer.testing import CliRunner

from dq_sentinel.cli import app
from dq_sentinel.replay import replay


def test_replay_writes_every_day_to_the_database(tmp_path, small_files) -> None:
    data = write_small(tmp_path / "d", small_files)
    db = tmp_path / "out" / "dq.duckdb"
    summary = replay(data, db, START, START + timedelta(days=2))
    assert summary.days == 3
    assert summary.files_landed == 21
    assert summary.files_missing == 0
    con = duckdb.connect(str(db), read_only=True)
    assert con.execute("SELECT count(*) FROM daily_store_kpis").fetchone()[0] == 12
    assert con.execute("SELECT count(DISTINCT run_date) FROM check_result").fetchone()[0] == 3


def test_cli_run_and_explain(tmp_path, small_files) -> None:
    data = write_small(tmp_path / "d", small_files)
    db = tmp_path / "dq.duckdb"
    runner = CliRunner()
    result = runner.invoke(app, ["run", "--data", str(data), "--db", str(db), "--to", "2026-01-06"])
    assert result.exit_code == 0, result.output
    assert "Replayed 2 days" in result.output
    missing = runner.invoke(app, ["explain", "20990101-S1", "--db", str(db)])
    assert missing.exit_code != 0
