from conftest import START, write_small

from dq_sentinel.contracts import load_contracts
from dq_sentinel.dictionary import render_dictionary
from dq_sentinel.replay import replay
from dq_sentinel.scorecard import build_scorecard, markdown_to_html


def test_markdown_to_html_handles_the_report_parts() -> None:
    md = "## Title\n\n**Owner:** Ops\n\n- one\n- two\n\n| a | b |\n|---|---|\n| 1 | 2 |\n\n1. `x`"
    out = markdown_to_html(md)
    assert "<h3>Title</h3>" in out
    assert "<strong>Owner:</strong>" in out
    assert out.count("<li>") == 3
    assert "<th>a</th>" in out and "<td>2</td>" in out
    assert "<code>x</code>" in out


def test_markdown_to_html_escapes_text() -> None:
    assert "&lt;script&gt;" in markdown_to_html("<script>")


def test_scorecard_is_one_self_contained_page(tmp_path, small_files) -> None:
    from datetime import timedelta

    data = write_small(tmp_path / "d", small_files)
    db = tmp_path / "dq.duckdb"
    replay(data, db, START, START + timedelta(days=2))
    page = build_scorecard(db, tmp_path / "s.html", "test").read_text()
    assert "<svg" in page
    assert "http://" not in page and "https://" not in page  # works offline
    assert "Fitzroy (S1)" in page


def test_dictionary_lists_every_column_and_owner() -> None:
    contracts = load_contracts()
    text = render_dictionary(contracts)
    for c in contracts.values():
        assert f"## {c.table}" in text
        assert c.owner in text
        for col in c.columns:
            assert f"`{col.name}`" in text
