"""The NEM's price limits, which bound every real price.

The market price cap is reset by the AEMC for each financial year (1 July to
30 June). Figures from the AEMC's schedules of reliability settings and its
media releases announcing each year's cap. The market floor price is -$1,000/MWh.
A price outside these limits cannot be a real dispatch price.
"""

from __future__ import annotations

from datetime import datetime

MARKET_FLOOR = -1000.0

# Financial year (by the year it starts in) -> market price cap, $/MWh.
MARKET_PRICE_CAP = {
    2020: 15_000.0,
    2021: 15_100.0,
    2022: 15_500.0,
    2023: 16_600.0,
    2024: 17_500.0,
    2025: 20_300.0,
    2026: 23_200.0,
}


def financial_year(ts: datetime) -> int:
    return ts.year if ts.month >= 7 else ts.year - 1


def price_cap(ts: datetime) -> float:
    return MARKET_PRICE_CAP[financial_year(ts)]
