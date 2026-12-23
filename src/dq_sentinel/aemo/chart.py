"""An SVG chart of one market day's demand, with the flagged intervals marked."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import duckdb


def day_chart(db_path: Path, day: date, out: Path, region: str = "VIC1") -> Path:
    con = duckdb.connect(str(db_path), read_only=True)
    rows = con.execute(
        """SELECT s.settlementdate, s.totaldemand, f.settlementdate IS NOT NULL AS bad
           FROM stg_price_and_demand s
           LEFT JOIN (SELECT DISTINCT region, settlementdate FROM flagged_interval) f
             USING (region, settlementdate)
           WHERE s.market_day = ? AND s.region = ? ORDER BY 1""",
        [day, region],
    ).fetchall()
    pub = con.execute(
        "SELECT peak_demand_mw, peak_at FROM daily_region_kpis WHERE market_day = ? AND region = ?",
        [day, region],
    ).fetchone()
    clean = con.execute(
        "SELECT peak_demand_mw, peak_at FROM daily_region_kpis_clean "
        "WHERE market_day = ? AND region = ?",
        [day, region],
    ).fetchone()
    con.close()

    w, h, left, right, top, bottom = 900, 360, 56, 16, 56, 40
    lo, hi = 0.0, max(v for _, v, _ in rows) * 1.12
    n = len(rows)

    def x(i: int) -> float:
        return left + (w - left - right) * i / (n - 1)

    def y(v: float) -> float:
        return top + (h - top - bottom) * (1 - (v - lo) / (hi - lo))

    line = " ".join(f"{x(i):.1f},{y(v):.1f}" for i, (_, v, _) in enumerate(rows))
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}">',
        "<style>text{font-family:system-ui,-apple-system,'Segoe UI',sans-serif;fill:#1f2933}"
        ".lab{font-size:11px;fill:#616e7c}</style>",
        f'<rect width="{w}" height="{h}" fill="#f7f9fb"/>',
        f'<text x="{left}" y="24" font-size="15" font-weight="650">Victorian demand, '
        f"{day:%a %d %b %Y}, every 5 minutes (AEMO)</text>",
        f'<text x="{left}" y="42" class="lab">Red: intervals dq-sentinel flagged as bad data. '
        "Dashed: the day's peak as published and without the flagged intervals.</text>",
    ]
    for mw in range(0, int(hi), 1000):
        parts.append(
            f'<line x1="{left}" x2="{w - right}" y1="{y(mw):.1f}" y2="{y(mw):.1f}" '
            'stroke="#e4e7eb"/>'
        )
        parts.append(
            f'<text x="{left - 6}" y="{y(mw) + 4:.1f}" class="lab" text-anchor="end">{mw:,}</text>'
        )
    for i, (ts, _, _) in enumerate(rows):
        if ts.minute == 0 and ts.hour % 3 == 0:
            label = "24:00" if ts.hour == 0 else f"{ts:%H:%M}"
            parts.append(
                f'<text x="{x(i):.1f}" y="{h - bottom + 18}" class="lab" '
                f'text-anchor="middle">{label}</text>'
            )
    parts.append(f'<polyline fill="none" stroke="#52606d" stroke-width="1.6" points="{line}"/>')
    for i, (_, v, bad) in enumerate(rows):
        if bad:
            parts.append(f'<circle cx="{x(i):.1f}" cy="{y(v):.1f}" r="3.2" fill="#d64545"/>')
    for (peak, at), colour, text, dy in (
        (pub, "#d64545", "published peak", -6),
        (clean, "#2a9d8f", "peak without flagged intervals", 14),
    ):
        if peak is None:
            continue
        parts.append(
            f'<line x1="{left}" x2="{w - right}" y1="{y(peak):.1f}" y2="{y(peak):.1f}" '
            f'stroke="{colour}" stroke-dasharray="4 3"/>'
        )
        parts.append(
            f'<text x="{left + 8}" y="{y(peak) + dy:.1f}" class="lab" '
            f'style="fill:{colour}">{text}: {peak:,.0f} MW at {at:%H:%M}</text>'
        )
    parts.append("</svg>")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(parts) + "\n")
    return out
