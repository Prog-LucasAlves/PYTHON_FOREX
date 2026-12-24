from __future__ import annotations

import pandas as pd


def pip_size(pair: str) -> float:
    return 0.01 if "JPY" in pair.upper() else 0.0001


def price_decimals(pair: str) -> int:
    return 3 if "JPY" in pair.upper() else 5


def format_fx_price(value: float | int | None, pair: str = "EURUSD") -> str:
    if value is None:
        return "-"
    decimals = price_decimals(pair)
    return f"{float(value):.{decimals}f}"


def format_usd(value: float | int | None) -> str:
    if value is None:
        return "$0.00"
    return f"${float(value):,.2f}"


def format_pips(value: float | int | None) -> str:
    if value is None:
        return "0.0 pips"
    return f"{float(value):.1f} pips"


def fx_column_format(pair: str = "EURUSD") -> str:
    return f"%.{price_decimals(pair)}f"


def safe_pct(value: float | int | None, decimals: int = 2) -> str:
    if value is None or pd.isna(value):
        return "-"
    return f"{float(value):+.{decimals}f}%"
