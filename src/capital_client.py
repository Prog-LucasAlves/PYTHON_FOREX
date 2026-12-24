from __future__ import annotations

import os
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

import httpx
import pandas as pd

from src.formatters import pip_size

CAPITAL_DEMO_URL = "https://demo-api-capital.backend-capital.com"
CAPITAL_LIVE_URL = "https://api-capital.backend-capital.com"

FOREX_UNIVERSE: list[dict[str, Any]] = [
    {"pair": "EURUSD", "epic": "EURUSD", "yahoo": "EURUSD=X", "group": "Major", "typical_spread_pips": 0.9},
    {"pair": "GBPUSD", "epic": "GBPUSD", "yahoo": "GBPUSD=X", "group": "Major", "typical_spread_pips": 1.2},
    {"pair": "USDJPY", "epic": "USDJPY", "yahoo": "USDJPY=X", "group": "Major", "typical_spread_pips": 1.0},
    {"pair": "USDCHF", "epic": "USDCHF", "yahoo": "USDCHF=X", "group": "Major", "typical_spread_pips": 1.3},
    {"pair": "AUDUSD", "epic": "AUDUSD", "yahoo": "AUDUSD=X", "group": "Major", "typical_spread_pips": 1.2},
    {"pair": "USDCAD", "epic": "USDCAD", "yahoo": "USDCAD=X", "group": "Major", "typical_spread_pips": 1.4},
    {"pair": "NZDUSD", "epic": "NZDUSD", "yahoo": "NZDUSD=X", "group": "Major", "typical_spread_pips": 1.6},
    {"pair": "EURJPY", "epic": "EURJPY", "yahoo": "EURJPY=X", "group": "Cross", "typical_spread_pips": 1.6},
    {"pair": "GBPJPY", "epic": "GBPJPY", "yahoo": "GBPJPY=X", "group": "Cross", "typical_spread_pips": 2.2},
    {"pair": "EURGBP", "epic": "EURGBP", "yahoo": "EURGBP=X", "group": "Cross", "typical_spread_pips": 1.4},
]

PAIR_META: dict[str, dict[str, Any]] = {item["pair"]: item for item in FOREX_UNIVERSE}

INTERVAL_MAP_CAPITAL: dict[str, str] = {
    "15m": "MINUTE_15",
    "1h": "HOUR",
    "4h": "HOUR_4",
    "1d": "DAY",
}

INTERVAL_MAP_YAHOO: dict[str, str] = {
    "15m": "15m",
    "1h": "60m",
    "4h": "60m",
    "1d": "1d",
}


@dataclass(slots=True)
class CapitalCredentials:
    api_key: str
    identifier: str
    password: str
    env: str = "demo"

    @property
    def is_configured(self) -> bool:
        return bool(self.api_key and self.identifier and self.password)

    @property
    def base_url(self) -> str:
        return CAPITAL_LIVE_URL if self.env.lower() == "live" else CAPITAL_DEMO_URL


def load_capital_credentials(env_override: str | None = None) -> CapitalCredentials:
    api_key = os.getenv("CAPITAL_API_KEY", "").strip()
    identifier = os.getenv("CAPITAL_IDENTIFIER", "").strip()
    password = os.getenv("CAPITAL_PASSWORD", "").strip()
    env_val = (env_override or os.getenv("CAPITAL_ENV", "")).strip().lower()

    if not (api_key and identifier and password):
        try:
            import streamlit as st

            sec = st.secrets["capital"]
            api_key = api_key or str(sec.get("api_key", "")).strip()
            identifier = identifier or str(sec.get("identifier", "")).strip()
            password = password or str(sec.get("password", "")).strip()
            if not env_val:
                env_val = str(sec.get("env", "demo")).strip().lower()
        except Exception:
            pass

    if env_val not in {"demo", "live"}:
        env_val = "demo"
    return CapitalCredentials(
        api_key=api_key,
        identifier=identifier,
        password=password,
        env=env_val,
    )


class CapitalClient:
    """Cliente REST para Capital.com (Demo/Live) com fallback público para análise."""

    def __init__(self, creds: CapitalCredentials | None = None, timeout: float = 15.0) -> None:
        self.creds = creds or load_capital_credentials()
        self.timeout = timeout
        self._cst: str | None = None
        self._security_token: str | None = None
        self._session_ts: float = 0.0

    def _auth_headers(self) -> dict[str, str]:
        return {
            "X-CAP-API-KEY": self.creds.api_key,
            "CST": self._cst or "",
            "X-SECURITY-TOKEN": self._security_token or "",
            "Content-Type": "application/json",
        }

    def authenticate(self, force: bool = False) -> bool:
        if not self.creds.is_configured:
            return False
        if not force and self._cst and self._security_token and (time.time() - self._session_ts < 480):
            return True

        url = f"{self.creds.base_url}/api/v1/session"
        headers = {
            "X-CAP-API-KEY": self.creds.api_key,
            "Content-Type": "application/json",
        }
        payload = {
            "identifier": self.creds.identifier,
            "password": self.creds.password,
            "encryptedPassword": False,
        }
        try:
            with httpx.Client(timeout=self.timeout) as client:
                resp = client.post(url, headers=headers, json=payload)
            if resp.status_code != 200:
                raise RuntimeError(
                    f"Falha ao autenticar na Capital.com ({resp.status_code}): {resp.text[:200]}"
                )
            self._cst = resp.headers.get("CST")
            self._security_token = resp.headers.get("X-SECURITY-TOKEN")
            self._session_ts = time.time()
            return bool(self._cst and self._security_token)
        except httpx.HTTPError as exc:
            raise RuntimeError(f"Erro de conexão com a Capital.com: {exc}") from exc

    def get_account_summary(self) -> dict[str, Any]:
        if not self.authenticate():
            return {"connected": False, "env": self.creds.env, "balance": None, "available": None}
        url = f"{self.creds.base_url}/api/v1/accounts"
        try:
            with httpx.Client(timeout=self.timeout) as client:
                resp = client.get(url, headers=self._auth_headers())
            resp.raise_for_status()
            accounts = resp.json().get("accounts", [])
            if not accounts:
                return {"connected": True, "env": self.creds.env, "balance": 0.0, "available": 0.0}
            acc = next((a for a in accounts if a.get("preferred")), accounts[0])
            bal = acc.get("balance", {})
            return {
                "connected": True,
                "env": self.creds.env,
                "account_id": acc.get("accountId", ""),
                "currency": acc.get("currency", "USD"),
                "balance": float(bal.get("balance", 0.0)),
                "available": float(bal.get("available", 0.0)),
                "pnl": float(bal.get("profitLoss", 0.0)),
            }
        except Exception as exc:
            return {"connected": False, "env": self.creds.env, "error": str(exc)}

    def fetch_market_snapshot(self, pair: str) -> dict[str, Any] | None:
        if not self.creds.is_configured:
            return None
        try:
            self.authenticate()
            epic = PAIR_META.get(pair, {}).get("epic", pair)
            url = f"{self.creds.base_url}/api/v1/markets/{epic}"
            with httpx.Client(timeout=self.timeout) as client:
                resp = client.get(url, headers=self._auth_headers())
            if resp.status_code != 200:
                return None
            data = resp.json()
            snap = data.get("snapshot", {})
            bid = float(snap.get("bid", 0.0) or 0.0)
            offer = float(snap.get("offer", 0.0) or 0.0)
            ps = pip_size(pair)
            spread_pips = (offer - bid) / ps if bid > 0 and offer >= bid else 0.0
            return {
                "pair": pair,
                "bid": bid,
                "offer": offer,
                "mid": (bid + offer) / 2.0 if bid > 0 and offer > 0 else 0.0,
                "spread_pips": spread_pips,
                "market_status": snap.get("marketStatus", "UNKNOWN"),
                "pct_change_24h": float(snap.get("percentageChange", 0.0) or 0.0),
                "source": f"Capital.com ({self.creds.env.upper()})",
            }
        except Exception:
            return None

    def fetch_candles_capital(self, pair: str, interval: str = "1h", max_bars: int = 500) -> pd.DataFrame:
        if not self.authenticate():
            return pd.DataFrame()
        epic = PAIR_META.get(pair, {}).get("epic", pair)
        resolution = INTERVAL_MAP_CAPITAL.get(interval, "HOUR")
        url = f"{self.creds.base_url}/api/v1/prices/{epic}"
        params = {"resolution": resolution, "max": min(max(max_bars, 10), 1000)}
        with httpx.Client(timeout=self.timeout) as client:
            resp = client.get(url, headers=self._auth_headers(), params=params)
        if resp.status_code != 200:
            raise RuntimeError(f"Erro ao buscar candles de {pair} na Capital.com ({resp.status_code})")
        prices = resp.json().get("prices", [])
        if not prices:
            return pd.DataFrame()

        rows = []
        for bar in prices:
            open_p = bar.get("openPrice", {})
            high_p = bar.get("highPrice", {})
            low_p = bar.get("lowPrice", {})
            close_p = bar.get("closePrice", {})
            ts_raw = bar.get("snapshotTimeUTC") or bar.get("snapshotTime")
            rows.append(
                {
                    "timestamp": pd.to_datetime(ts_raw, utc=True),
                    "open": (float(open_p.get("bid", 0)) + float(open_p.get("ask", 0))) / 2.0,
                    "high": (float(high_p.get("bid", 0)) + float(high_p.get("ask", 0))) / 2.0,
                    "low": (float(low_p.get("bid", 0)) + float(low_p.get("ask", 0))) / 2.0,
                    "close": (float(close_p.get("bid", 0)) + float(close_p.get("ask", 0))) / 2.0,
                    "volume": float(bar.get("lastTradedVolume", 0.0) or 0.0),
                }
            )
        df = pd.DataFrame(rows).dropna().sort_values("timestamp").reset_index(drop=True)
        return df

    def open_position(
        self,
        pair: str,
        direction: str,
        size: float,
        stop_level: float,
        profit_level: float,
    ) -> dict[str, Any]:
        if not self.authenticate():
            raise RuntimeError("Credenciais da Capital.com não configuradas.")
        epic = PAIR_META.get(pair, {}).get("epic", pair)
        url = f"{self.creds.base_url}/api/v1/positions"
        payload = {
            "epic": epic,
            "direction": direction.upper(),  # BUY ou SELL
            "size": round(float(size), 2),
            "guaranteedStop": False,
            "stopLevel": round(float(stop_level), 5 if "JPY" not in pair.upper() else 3),
            "profitLevel": round(float(profit_level), 5 if "JPY" not in pair.upper() else 3),
        }
        with httpx.Client(timeout=self.timeout) as client:
            resp = client.post(url, headers=self._auth_headers(), json=payload)
        if resp.status_code not in (200, 201):
            raise RuntimeError(f"Capital.com recusou ordem ({resp.status_code}): {resp.text[:300]}")
        return resp.json()

    def close_position(self, deal_id: str) -> dict[str, Any]:
        if not self.authenticate():
            raise RuntimeError("Credenciais da Capital.com não configuradas.")
        url = f"{self.creds.base_url}/api/v1/positions/{deal_id}"
        with httpx.Client(timeout=self.timeout) as client:
            resp = client.delete(url, headers=self._auth_headers())
        if resp.status_code not in (200, 201):
            raise RuntimeError(f"Erro ao fechar posição {deal_id} ({resp.status_code}): {resp.text[:300]}")
        return resp.json()

    def list_open_positions(self) -> list[dict[str, Any]]:
        if not self.authenticate():
            return []
        url = f"{self.creds.base_url}/api/v1/positions"
        with httpx.Client(timeout=self.timeout) as client:
            resp = client.get(url, headers=self._auth_headers())
        resp.raise_for_status()
        return list(resp.json().get("positions", []))


def fetch_candles_public(pair: str, interval: str = "1h", days: int = 60) -> pd.DataFrame:
    """Busca candles Forex públicos (Yahoo Finance) quando sem chave Capital.com."""
    meta = PAIR_META.get(pair.upper())
    symbol = meta["yahoo"] if meta else f"{pair.upper()}=X"
    yf_interval = INTERVAL_MAP_YAHOO.get(interval, "60m")

    if yf_interval == "15m":
        range_str = f"{min(days, 30)}d"
    elif yf_interval == "60m":
        range_str = f"{min(days, 720)}d"
    else:
        range_str = f"{min(max(days, 30), 1825)}d"

    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}"
    params = {"interval": yf_interval, "range": range_str}
    headers = {"User-Agent": "Mozilla/5.0 (compatible; RadarQuantForex/1.0)"}

    with httpx.Client(timeout=15.0, headers=headers) as client:
        resp = client.get(url, params=params)
    if resp.status_code != 200:
        raise RuntimeError(f"Falha ao obter dados públicos de {pair} ({resp.status_code}).")

    payload = resp.json()
    chart = payload.get("chart", {})
    results = chart.get("result") or []
    if not results:
        raise RuntimeError(f"Nenhum candle retornado para {pair}.")

    data = results[0]
    timestamps = data.get("timestamp") or []
    quote = (data.get("indicators", {}).get("quote") or [{}])[0]
    opens = quote.get("open") or []
    highs = quote.get("high") or []
    lows = quote.get("low") or []
    closes = quote.get("close") or []
    volumes = quote.get("volume") or [0.0] * len(timestamps)

    df = pd.DataFrame(
        {
            "timestamp": pd.to_datetime(timestamps, unit="s", utc=True),
            "open": opens,
            "high": highs,
            "low": lows,
            "close": closes,
            "volume": volumes,
        }
    )
    df = df.dropna(subset=["open", "high", "low", "close"]).reset_index(drop=True)
    # Como Yahoo Finance muitas vezes retorna volume=0 para Forex, estimamos proxy de atividade por range
    if (df["volume"].fillna(0) == 0).all():
        df["volume"] = ((df["high"] - df["low"]) / pip_size(pair)).clip(lower=0.1)

    if interval == "4h" and not df.empty:
        df = (
            df.set_index("timestamp")
            .resample("4h")
            .agg(
                {
                    "open": "first",
                    "high": "max",
                    "low": "min",
                    "close": "last",
                    "volume": "sum",
                }
            )
            .dropna()
            .reset_index()
        )
    return df


def fetch_pair_candles(
    pair: str,
    interval: str = "1h",
    days: int = 60,
    env: str = "demo",
) -> tuple[pd.DataFrame, str]:
    """Tenta Capital.com primeiro (se configurado); caso contrário usa dados públicos."""
    creds = load_capital_credentials(env)
    if creds.is_configured:
        try:
            client = CapitalClient(creds)
            max_bars = min(max(days * (24 if interval == "1h" else 6), 120), 1000)
            df = client.fetch_candles_capital(pair, interval=interval, max_bars=max_bars)
            if not df.empty:
                return df, f"Capital.com ({creds.env.upper()})"
        except Exception:
            pass
    df = fetch_candles_public(pair, interval=interval, days=days)
    return df, "Dados públicos (Yahoo Finance · sem chave)"


def utc_now_str() -> str:
    return datetime.now(timezone.utc).strftime("%d/%m/%Y %H:%M:%S UTC")
