"""A one-page HTML scorecard with inline SVG charts. No network, opens from disk."""

from __future__ import annotations

import html
import re
from datetime import timedelta
from pathlib import Path

import duckdb
from jinja2 import Environment, FileSystemLoader

from dq_sentinel.config import START_DATE, THRESHOLDS
from dq_sentinel.metrics import format_metric

TEMPLATES = Path(__file__).parent / "templates"
TIER_COLOR = {"explained": "#2a9d8f", "probable": "#d99a1e", "review": "#7b6cd9"}
SOURCES = ["pos_sales", "deliveries", "stock_counts", "waste_log"]


LEVELS = {
    "pass": ("#cfe8d5", "every check passed"),
    "warn": ("#f3e3a2", "a warning"),
    "fail": ("#f2a36b", "one check failed"),
    "fails": ("#d9534f", "several checks failed"),
}


def _level(fails: int, warns: int) -> str:
    if fails > 1:
        return "fails"
    if fails == 1:
        return "fail"
    return "warn" if warns else "pass"


def heatmap(con: duckdb.DuckDBPyConnection) -> str:
    """Worst result per source per day, counting each kind of check once across stores."""
    rows = con.execute(
        """SELECT run_date, source,
                  count(DISTINCT check_id) FILTER (WHERE status = 'fail'),
                  count(DISTINCT check_id) FILTER (WHERE status = 'warn')
           FROM check_result WHERE status <> 'skip' GROUP BY 1, 2"""
    ).fetchall()
    scores = {(d, s): _level(f, w) for d, s, f, w in rows}
    days = sorted({d for d, _ in scores})
    cell, left, top = 8, 96, 18
    width = left + cell * len(days) + 10
    parts = [f'<svg viewBox="0 0 {width} {top + cell * len(SOURCES) * 2 + 24}" class="heat">']
    for i, src in enumerate(SOURCES):
        y = top + i * cell * 2
        parts.append(f'<text x="{left - 6}" y="{y + cell + 3}" class="lab" '
                     f'text-anchor="end">{src}</text>')  # fmt: skip
        for j, d in enumerate(days):
            level = scores.get((d, src))
            color, text = LEVELS[level] if level else ("#eceff1", "no checks")
            parts.append(
                f'<rect x="{left + j * cell}" y="{y}" width="{cell - 1}" height="{cell * 2 - 2}" '
                f'fill="{color}"><title>{d:%a %d %b} {src}: {text}</title></rect>'
            )
    for j, d in enumerate(days):
        if d.day == 1 or j == 0:
            parts.append(f'<text x="{left + j * cell}" y="{top - 5}" class="lab">{d:%b}</text>')
    warm = START_DATE + timedelta(days=THRESHOLDS.warmup_days)
    if warm in days:
        x = left + days.index(warm) * cell - 1
        y2 = top + cell * len(SOURCES) * 2
        parts.append(f'<line x1="{x}" x2="{x}" y1="{top - 2}" y2="{y2}" class="warm"/>')
        parts.append(f'<text x="{x + 3}" y="{y2 + 14}" class="lab">monitoring starts</text>')
    parts.append("</svg>")
    return "".join(parts)


def line_chart(
    con: duckdb.DuckDBPyConnection,
    store: str,
    metric: str,
    cap: float | None = None,
    w: int = 300,
) -> str:
    rows = con.execute(
        f"SELECT business_date, {metric} FROM daily_store_kpis WHERE store_id = ? "
        "ORDER BY business_date",
        [store],
    ).fetchall()
    incidents = con.execute(
        "SELECT run_date, tier, incident_id, headline FROM incident WHERE store_id = ? "
        "AND metrics_moved > 0",
        [store],
    ).fetchall()
    h, pad = 90, 4
    values = [v for _, v in rows if v is not None]
    hi = max(values) if cap is None else cap
    lo = 0.0
    days = [d for d, _ in rows]

    def xy(i: int, v: float) -> tuple[float, float]:
        x = pad + i * (w - 2 * pad) / max(1, len(days) - 1)
        y = h - pad - (min(v, hi) - lo) / (hi - lo or 1) * (h - 2 * pad)
        return x, y

    pts = " ".join(f"{x:.1f},{y:.1f}" for i, (_, v) in enumerate(rows) if v is not None
                   for x, y in [xy(i, v)])  # fmt: skip
    parts = [f'<svg viewBox="0 0 {w} {h}" class="spark"><polyline points="{pts}"/>']
    for d, tier, iid, headline in incidents:
        if d in days:
            i = days.index(d)
            v = rows[i][1] if rows[i][1] is not None else 0
            x, y = xy(i, v)
            off = " (off the scale)" if cap is not None and v > cap else ""
            parts.append(
                f'<a href="#{iid}"><circle cx="{x:.1f}" cy="{y:.1f}" r="3.5" '
                f'fill="{TIER_COLOR[tier]}"><title>{html.escape(headline)}{off}</title>'
                "</circle></a>"
            )
    parts.append("</svg>")
    return "".join(parts)


def markdown_to_html(md: str) -> str:
    """Just enough Markdown for the incident reports (headings, bold, code, lists, tables)."""
    out, in_list, table = [], None, []

    def inline(text: str) -> str:
        text = html.escape(text)
        text = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", text)
        return re.sub(r"`(.+?)`", r"<code>\1</code>", text)

    def flush_table() -> None:
        if table:
            rows = [r for r in table if not set(r.replace("|", "").strip()) <= {"-"}]
            cells = [[c.strip() for c in r.strip("|").split("|")] for r in rows]
            body = ""
            for i, row in enumerate(cells):
                tag = "th" if i == 0 else "td"
                body += "<tr>" + "".join(f"<{tag}>{inline(c)}</{tag}>" for c in row) + "</tr>"
            out.append(f"<table class='rows'>{body}</table>")
            table.clear()

    for line in md.splitlines():
        if line.startswith("|"):
            table.append(line)
            continue
        flush_table()
        item = re.match(r"^(- |\d+\. )(.*)", line)
        kind = ("ol" if item.group(1)[0].isdigit() else "ul") if item else None
        if in_list and kind != in_list:
            out.append(f"</{in_list}>")
            in_list = None
        if item:
            if not in_list:
                out.append(f"<{kind}>")
                in_list = kind
            out.append(f"<li>{inline(item.group(2))}</li>")
        elif line.startswith("## "):
            out.append(f"<h3>{inline(line[3:])}</h3>")
        elif line.strip():
            out.append(f"<p>{inline(line)}</p>")
    flush_table()
    if in_list:
        out.append(f"</{in_list}>")
    return "\n".join(out)


def build_scorecard(db_path: Path, out: Path, profile: str) -> Path:
    con = duckdb.connect(str(db_path), read_only=True)
    tiers = dict(con.execute("SELECT tier, count(*) FROM incident GROUP BY 1").fetchall())
    checks = con.execute(
        "SELECT count(*), count(*) FILTER (WHERE status = 'fail'), "
        "count(*) FILTER (WHERE status = 'warn') FROM check_result WHERE status <> 'skip'"
    ).fetchone()
    period = con.execute("SELECT min(business_date), max(business_date) FROM run_log").fetchone()
    stores = con.execute("SELECT store_id, store_name FROM stores ORDER BY 1").fetchall()
    incidents = con.execute(
        "SELECT incident_id, run_date, store_id, tier, coalesce(root_cause_check_id, ''), "
        "headline, report_md FROM incident ORDER BY run_date DESC, store_id"
    ).fetchall()
    kpis = con.execute(
        "SELECT store_id, median(revenue_cents), median(food_cost_pct) FROM daily_store_kpis "
        "GROUP BY 1"
    ).fetchall()
    medians = {s: (r, f) for s, r, f in kpis}
    env = Environment(loader=FileSystemLoader(TEMPLATES), autoescape=False)
    page = env.get_template("scorecard.html.j2").render(
        profile=profile,
        period=f"{period[0]:%d %b} to {period[1]:%d %b %Y}",
        warmup=(START_DATE + timedelta(days=THRESHOLDS.warmup_days)).strftime("%d %b"),
        tiers={t: tiers.get(t, 0) for t in TIER_COLOR},
        tier_color=TIER_COLOR,
        checks_run=checks[0],
        checks_failed=checks[1],
        checks_warned=checks[2],
        heatmap=heatmap(con),
        levels=list(LEVELS.values()),
        stores=[
            {
                "id": s,
                "name": n,
                "revenue": line_chart(con, s, "revenue_cents"),
                "food": line_chart(con, s, "food_cost_pct", cap=60),
                "revenue_median": format_metric("revenue_cents", medians[s][0]),
                "food_median": format_metric("food_cost_pct", medians[s][1]),
            }
            for s, n in stores
        ],
        incidents=[
            {
                "id": iid,
                "date": f"{d:%a %d %b}",
                "store": store,
                "tier": tier,
                "cause": cause,
                "headline": html.escape(headline),
                "report": markdown_to_html(report),
            }
            for iid, d, store, tier, cause, headline, report in incidents
        ],
    )
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(page)
    return out


def build_preview(db_path: Path, out: Path) -> Path:
    """A standalone SVG picture of the scorecard's top half, for the README."""
    con = duckdb.connect(str(db_path), read_only=True)
    tiers = dict(con.execute("SELECT tier, count(*) FROM incident GROUP BY 1").fetchall())
    checks, failed = con.execute(
        "SELECT count(*), count(*) FILTER (WHERE status = 'fail') FROM check_result "
        "WHERE status <> 'skip'"
    ).fetchone()
    stores = con.execute("SELECT store_id, store_name FROM stores ORDER BY 1").fetchall()

    def inner(svg: str, x: int, y: int, w: int, h: int) -> str:
        return svg.replace("<svg ", f'<svg x="{x}" y="{y}" width="{w}" height="{h}" ', 1)

    tiles = [
        (tiers.get("explained", 0), "incidents explained", TIER_COLOR["explained"]),
        (tiers.get("probable", 0), "probable cause", TIER_COLOR["probable"]),
        (tiers.get("review", 0), "need review", TIER_COLOR["review"]),
        (f"{checks:,}", "check results", "#52606d"),
        (failed, "failed checks", "#c0392b"),
    ]
    parts = [
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1000 640" width="1000" height="640">',
        "<style>text{font-family:system-ui,-apple-system,'Segoe UI',sans-serif;fill:#1f2933}"
        ".lab{font-size:9px;fill:#616e7c}.warm{stroke:#1f2933;stroke-dasharray:2 2}"
        ".spark polyline{fill:none;stroke:#52606d;stroke-width:1.2}</style>",
        '<rect width="1000" height="640" fill="#f7f9fb"/>',
        '<text x="24" y="38" font-size="20" font-weight="650">Data quality scorecard: '
        "four-store café group</text>",
        '<text x="24" y="60" font-size="12" fill="#616e7c">Standard synthetic dataset, '
        "90 business days. Open docs/scorecard.html for the full page.</text>",
    ]
    for i, (n, label, color) in enumerate(tiles):
        x = 24 + i * 192
        parts.append(
            f'<rect x="{x}" y="78" width="180" height="62" rx="8" fill="#fff" stroke="#d9e2ec"/>'
            f'<rect x="{x}" y="78" width="5" height="62" rx="2" fill="{color}"/>'
            f'<text x="{x + 16}" y="110" font-size="24" font-weight="650">{n}</text>'
            f'<text x="{x + 16}" y="129" font-size="11" fill="#616e7c">{label}</text>'
        )
    parts.append('<text x="24" y="172" font-size="14" font-weight="600">'
                 "Data quality by source and day</text>")  # fmt: skip
    parts.append('<rect x="24" y="182" width="952" height="120" rx="8" fill="#fff" '
                 'stroke="#d9e2ec"/>')  # fmt: skip
    parts.append(inner(heatmap(con), 32, 188, 936, 108))
    parts.append('<text x="24" y="334" font-size="14" font-weight="600">'
                 "Revenue by store, incidents marked by tier</text>")  # fmt: skip
    for i, (s, name) in enumerate(stores):
        x, y = 24 + (i % 2) * 480, 344 + (i // 2) * 140
        parts.append(f'<rect x="{x}" y="{y}" width="472" height="130" rx="8" fill="#fff" '
                     'stroke="#d9e2ec"/>')  # fmt: skip
        parts.append(f'<text x="{x + 12}" y="{y + 22}" font-size="13" '
                     f'font-weight="600">{name} ({s})</text>')  # fmt: skip
        chart = line_chart(con, s, "revenue_cents", w=452).replace(' class="spark"', "")
        chart = chart.replace("<polyline", '<polyline fill="none" stroke="#52606d"')
        parts.append(inner(chart, x + 10, y + 30, 452, 92))
    parts.append("</svg>")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(parts) + "\n")
    return out
