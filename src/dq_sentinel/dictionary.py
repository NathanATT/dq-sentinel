"""Generate the data dictionary from the contracts, so the two can never disagree."""

from __future__ import annotations

from dq_sentinel.contracts import Check, Contract


def _describe(check: Check) -> str:
    p = check.params
    if check.kind == "referential":
        return f"exists in {p['table']}"
    if check.kind == "accepted_values":
        return "one of " + ", ".join(map(str, p["values"]))
    if check.kind == "range":
        if "key" in p:
            key = p["key"] if isinstance(p["key"], str) else " + ".join(p["key"])
            side = "below the top of" if p.get("side") == "upper" else "within"
            return f"range: {side} its recent band per {key}"
        return f"range: {p.get('min')} to {p.get('max')}"
    if check.kind == "distribution":
        return "hour-of-day profile like the store's usual day"
    if check.kind == "unique" and "columns" in p:
        return "unique per " + " + ".join(p["columns"])
    return check.kind.replace("_", " ")


TABLE_CHECK_TEXT = {
    "schema": "Every contract column is in the file header.",
    "freshness": "The file lands by the deadline (late warns, missing fails).",
    "volume": "Row count is close to the same weekday in recent weeks.",
    "balance": (
        "Stock adds up: yesterday's count + deliveries - sales usage - waste is close to "
        "today's count."
    ),
}


def render_dictionary(contracts: dict[str, Contract]) -> str:
    lines = [
        "# Data dictionary",
        "",
        "Generated from `contracts/` by `dqs dictionary`. Do not edit by hand.",
        "",
        "| Table | Owner | Contact | Files | Due by |",
        "|---|---|---|---|---|",
    ]
    for c in contracts.values():
        lines.append(f"| [{c.table}](#{c.table}) | {c.owner} | {c.steward} | {c.files} | "
                     f"{c.deadline:%H:%M} next day |")  # fmt: skip
    for c in contracts.values():
        lines += ["", f"## {c.table}", "", c.description, "", f"**Grain:** {c.grain}", ""]
        lines += ["| Column | Type | Description | Checks |", "|---|---|---|---|"]
        for col in c.columns:
            checks = [_describe(ch) for ch in c.checks() if ch.column == col.name]
            lines.append(
                f"| `{col.name}` | {col.type} | {col.description} | {'; '.join(checks) or '-'} |"
            )
        table_checks = [ch for ch in c.checks() if ch.column is None]
        if table_checks:
            lines += ["", "Table checks:", ""]
            for ch in table_checks:
                text = TABLE_CHECK_TEXT.get(ch.kind, _describe(ch).capitalize() + ".")
                lines.append(f"- `{ch.check_id}`: {text}")
    return "\n".join(lines) + "\n"
