import xml.dom.minidom
from datetime import timedelta

from conftest import START, write_small

from dq_sentinel.replay import replay
from dq_sentinel.scorecard import _level, build_preview


def test_preview_is_valid_standalone_svg(tmp_path, small_files) -> None:
    data = write_small(tmp_path / "d", small_files)
    db = tmp_path / "dq.duckdb"
    replay(data, db, START, START + timedelta(days=2))
    svg = build_preview(db, tmp_path / "p.svg").read_text()
    xml.dom.minidom.parseString(svg)
    assert svg.count("<svg") == 6  # the page, the heatmap and four store charts


def test_heatmap_levels() -> None:
    assert _level(0, 0) == "pass"
    assert _level(0, 2) == "warn"
    assert _level(1, 0) == "fail"
    assert _level(3, 1) == "fails"
