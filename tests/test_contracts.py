import pytest

from dq_sentinel.contracts import DUCKDB_TYPES, ContractError, load_contract, load_contracts
from dq_sentinel.pipeline.land import STAGING


def test_every_source_has_a_contract() -> None:
    assert set(load_contracts()) == set(STAGING)


def test_contract_columns_match_what_staging_loads() -> None:
    for table, contract in load_contracts().items():
        declared = {c.name: DUCKDB_TYPES[c.type] for c in contract.columns}
        assert declared == STAGING[table], table


def test_check_ids_are_unique_and_readable() -> None:
    ids = [c.check_id for contract in load_contracts().values() for c in contract.checks()]
    assert len(ids) == len(set(ids))
    assert "pos_sales.unique.line_id" in ids
    assert "pos_sales.distribution.sale_hour" in ids
    assert "stock_counts.unique.store_ingredient" in ids
    assert "deliveries.accepted_values.unit" in ids


def test_a_typo_fails_with_the_file_name(tmp_path) -> None:
    bad = tmp_path / "broken.yml"
    bad.write_text(
        "table: t\ndescription: d\ngrain: g\nowner: o\nsteward: s\nfiles: f\n"
        "deadline: '06:00'\ncolumns:\n  - name: a\n    type: txt\n    description: x\n"
    )
    with pytest.raises(ContractError, match="broken.yml"):
        load_contract(bad)


def test_unknown_check_is_rejected(tmp_path) -> None:
    bad = tmp_path / "t.yml"
    bad.write_text(
        "table: t\ndescription: d\ngrain: g\nowner: o\nsteward: s\nfiles: f\n"
        "deadline: '06:00'\ncolumns:\n  - name: a\n    type: text\n    description: x\n"
        "    checks: [not_nul]\n"
    )
    with pytest.raises(ContractError, match="not_nul"):
        load_contract(bad)
