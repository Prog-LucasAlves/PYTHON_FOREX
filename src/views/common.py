from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from typing import Any

import pandas as pd
import streamlit as st

from src.capital_client import (
    FOREX_UNIVERSE,
    CapitalClient,
    fetch_pair_candles,
    load_capital_credentials,
    utc_now_str,
)
from src.quant_ml import ForexRiskParams, compute_indicators, evaluate_pair_signal, fit_isolation_forest_fx


def _scan_single_pair(
    meta: dict[str, Any],
    env: str,
    interval: str,
    equity_usd: float,
    risk_pct: float,
    max_spread_pips: float,
    min_er: float,
) -> tuple[dict[str, Any], str]:
    pair = meta["pair"]
    df_raw, source = fetch_pair_candles(pair, interval=interval, days=60, env=env)
    df = fit_isolation_forest_fx(compute_indicators(df_raw, pair), contamination=0.08)

    spread_pips = float(meta["typical_spread_pips"])
    creds = load_capital_credentials(env)
    if creds.is_configured:
        snap = CapitalClient(creds).fetch_market_snapshot(pair)
        if snap and snap.get("spread_pips", 0.0) > 0:
            spread_pips = float(snap["spread_pips"])

    params = ForexRiskParams(
        equity_usd=equity_usd,
        risk_per_trade_pct=risk_pct,
        max_spread_pips=max_spread_pips,
        min_er=min_er,
    )
    sig = evaluate_pair_signal(df, pair, spread_pips=spread_pips, params=params)
    sig["group"] = meta["group"]
    sig["source"] = source
    sig["candles_count"] = len(df)
    return sig, source


@st.cache_data(ttl=120, show_spinner=False)
def load_forex_radar(
    env: str = "demo",
    interval: str = "1h",
    equity_usd: float = 1000.0,
    risk_pct: float = 0.5,
    max_spread_pips: float = 2.5,
    min_er: float = 0.25,
) -> tuple[pd.DataFrame, str, str]:
    rows: list[dict[str, Any]] = []
    source_label = "Dados públicos"

    with ThreadPoolExecutor(max_workers=5) as pool:
        futures = [
            pool.submit(
                _scan_single_pair,
                meta,
                env,
                interval,
                equity_usd,
                risk_pct,
                max_spread_pips,
                min_er,
            )
            for meta in FOREX_UNIVERSE
        ]
        for fut in futures:
            try:
                sig, src = fut.result()
                source_label = src
                rows.append(sig)
            except Exception:
                continue

    if not rows:
        return pd.DataFrame(), utc_now_str(), source_label

    df = pd.DataFrame(rows).sort_values("score", ascending=False).reset_index(drop=True)
    return df, utc_now_str(), source_label


@st.cache_data(ttl=120, show_spinner=False)
def load_pair_history(pair: str, interval: str = "1h", days: int = 60, env: str = "demo") -> tuple[pd.DataFrame, str]:
    df_raw, source = fetch_pair_candles(pair, interval=interval, days=days, env=env)
    if df_raw.empty:
        return df_raw, source
    df = fit_isolation_forest_fx(compute_indicators(df_raw, pair), contamination=0.08)
    return df, source
