from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

import numpy as np
import pandas as pd
from sklearn.ensemble import IsolationForest
from sklearn.preprocessing import RobustScaler

from src.formatters import pip_size


@dataclass(slots=True)
class ForexRiskParams:
    equity_usd: float = 1000.0
    risk_per_trade_pct: float = 0.5
    max_spread_pips: float = 2.5
    atr_sl_mult: float = 1.5
    min_rr_ratio: float = 2.0
    min_er: float = 0.25
    allow_outside_session: bool = False
    block_shock_anomalies: bool = True


def classify_fx_session(ts: pd.Timestamp | datetime) -> tuple[str, bool]:
    """Classifica sessão Forex em UTC e informa se é janela líquida para operar."""
    dt = pd.Timestamp(ts)
    if dt.tzinfo is None:
        dt = dt.tz_localize("UTC")
    else:
        dt = dt.tz_convert("UTC")

    weekday = dt.weekday()  # 0=Seg .. 6=Dom
    hour = dt.hour

    # Fim de semana ou sexta tarde após 19:00 UTC (risco de gap/spread aberto)
    if weekday == 5 or (weekday == 6 and hour < 22) or (weekday == 4 and hour >= 19):
        return "Fechado / Pré-Gap Fim de Semana", False
    if 12 <= hour < 16:
        return "Londres + Nova York (Peak)", True
    if 7 <= hour < 12:
        return "Londres", True
    if 16 <= hour < 20:
        return "Nova York", True
    if 20 <= hour < 22:
        return "Rollover / Spread Alto", False
    return "Ásia (Baixa Liquidez)", False


def compute_indicators(df: pd.DataFrame, pair: str) -> pd.DataFrame:
    """Calcula indicadores técnicos causais adaptados ao Forex."""
    if df.empty:
        return df.copy()

    out = df.copy().sort_values("timestamp").reset_index(drop=True)
    ps = pip_size(pair)

    out["ema20"] = out["close"].ewm(span=20, adjust=False).mean()
    out["ema50"] = out["close"].ewm(span=50, adjust=False).mean()
    out["ema200"] = out["close"].ewm(span=200, adjust=False).mean()

    prev_close = out["close"].shift(1)
    tr = pd.concat(
        [
            out["high"] - out["low"],
            (out["high"] - prev_close).abs(),
            (out["low"] - prev_close).abs(),
        ],
        axis=1,
    ).max(axis=1)
    out["atr14"] = tr.rolling(14, min_periods=5).mean()
    out["atr_pips"] = out["atr14"] / ps

    delta = out["close"].diff()
    gain = delta.clip(lower=0).ewm(alpha=1 / 14, adjust=False).mean()
    loss = (-delta.clip(upper=0)).ewm(alpha=1 / 14, adjust=False).mean()
    rs = gain / loss.replace(0, np.nan)
    out["rsi14"] = (100 - (100 / (1 + rs))).fillna(50.0)

    # Kaufman Efficiency Ratio (ER) — mede se há tendência limpa ou "serrote"
    er_window = 20
    net_change = (out["close"] - out["close"].shift(er_window)).abs()
    volatility_sum = out["close"].diff().abs().rolling(er_window).sum()
    out["kaufman_er"] = (net_change / volatility_sum.replace(0, np.nan)).fillna(0.0)

    # Features relativas (essenciais para o IsolationForest em Forex)
    safe_atr = out["atr14"].replace(0, np.nan)
    out["ret_atr"] = ((out["close"] - prev_close) / safe_atr).fillna(0.0)
    out["range_atr"] = ((out["high"] - out["low"]) / safe_atr).fillna(1.0)
    out["ema20_dist_atr"] = ((out["close"] - out["ema20"]) / safe_atr).fillna(0.0)
    vol_ma = out["volume"].rolling(24, min_periods=5).mean().replace(0, np.nan)
    out["vol_rel"] = (out["volume"] / vol_ma).fillna(1.0).clip(0.1, 10.0)

    # Máxima/mínima recente (para rompimento)
    out["high_20_prev"] = out["high"].shift(1).rolling(20, min_periods=5).max()
    out["low_20_prev"] = out["low"].shift(1).rolling(20, min_periods=5).min()

    # Sessão UTC
    sessions = [classify_fx_session(ts) for ts in out["timestamp"]]
    out["session_name"] = [s[0] for s in sessions]
    out["session_liquid"] = [s[1] for s in sessions]
    return out


def fit_isolation_forest_fx(df: pd.DataFrame, contamination: float = 0.08) -> pd.DataFrame:
    """Aplica IsolationForest com features relativas adaptadas para Forex."""
    out = df.copy()
    feature_cols = ["ret_atr", "range_atr", "ema20_dist_atr", "vol_rel"]
    if len(out) < 40 or not all(col in out.columns for col in feature_cols):
        out["anomaly_raw"] = 0.0
        out["anomaly_score_0_100"] = 0.0
        out["is_anomaly"] = False
        out["is_shock_anomaly"] = False
        return out

    features = out[feature_cols].replace([np.inf, -np.inf], np.nan).fillna(0.0)
    scaler = RobustScaler()
    scaled = scaler.fit_transform(features)

    model = IsolationForest(
        n_estimators=150,
        contamination=contamination,
        random_state=42,
    )
    preds = model.fit_predict(scaled)
    decision = model.decision_function(scaled)  # mais negativo = mais anômalo

    # Normaliza para 0..100 (100 = mais anômalo)
    min_d, max_d = float(decision.min()), float(decision.max())
    if max_d > min_d:
        norm = 100.0 * (max_d - decision) / (max_d - min_d)
    else:
        norm = np.zeros(len(decision))

    shock_threshold = float(np.percentile(decision, 3))  # 3% mais extremos = choque/notícia
    out["anomaly_raw"] = decision
    out["anomaly_score_0_100"] = norm
    out["is_anomaly"] = preds == -1
    out["is_shock_anomaly"] = decision <= shock_threshold
    return out


def classify_regime(row: pd.Series) -> str:
    if bool(row.get("is_shock_anomaly", False)):
        return "Choque / Notícia (Risco)"
    er = float(row.get("kaufman_er", 0.0))
    ema20 = float(row.get("ema20", 0.0))
    ema50 = float(row.get("ema50", 0.0))
    ema200 = float(row.get("ema200", 0.0))
    close = float(row.get("close", 0.0))

    if er >= 0.30 and close > ema50 > ema200 and ema20 >= ema50:
        return "Tendência de Alta"
    if er >= 0.30 and close < ema50 < ema200 and ema20 <= ema50:
        return "Tendência de Baixa"
    if er < 0.22:
        return "Lateral / Ruído"
    return "Transição"


def calculate_position_size(
    equity_usd: float,
    risk_pct: float,
    sl_pips: float,
    pair: str,
    current_price: float,
) -> dict[str, float]:
    """Calcula risco em USD e tamanho aproximado da posição (unidades/micro-lotes)."""
    risk_usd = max(0.0, float(equity_usd) * (float(risk_pct) / 100.0))
    if sl_pips <= 0 or current_price <= 0:
        return {"risk_usd": risk_usd, "units": 0.0, "micro_lots": 0.0, "pip_value_per_micro": 0.0}

    ps = pip_size(pair)
    # Valor aproximado de 1 pip para 1 unidade:
    # - XXX/USD: pip_size * 1 USD
    # - USD/XXX: pip_size / price
    # - Cross JPY: pip_size / ~150 (aproximação segura caso não haja USDJPY)
    pair_u = pair.upper()
    if pair_u.endswith("USD"):
        pip_val_per_unit = ps
    elif pair_u.startswith("USD"):
        pip_val_per_unit = ps / current_price
    elif pair_u.endswith("JPY"):
        pip_val_per_unit = ps / 150.0
    else:
        pip_val_per_unit = ps

    units = risk_usd / (sl_pips * pip_val_per_unit) if pip_val_per_unit > 0 else 0.0
    micro_lots = units / 1000.0  # 1 micro-lote = 1.000 unidades
    return {
        "risk_usd": round(risk_usd, 2),
        "units": round(units, 0),
        "micro_lots": round(micro_lots, 2),
        "pip_value_per_micro": round(pip_val_per_unit * 1000.0, 4),
    }


def check_currency_overlap(pair: str, open_pairs: list[str]) -> str | None:
    """Impede empilhar risco na mesma moeda (ex: EURUSD + GBPUSD ambos expostos a USD)."""
    base, quote = pair[:3].upper(), pair[3:6].upper()
    for op in open_pairs:
        if len(op) < 6:
            continue
        ob, oq = op[:3].upper(), op[3:6].upper()
        shared = {base, quote}.intersection({ob, oq})
        if shared:
            return f"Correlação: {pair} compartilha {', '.join(sorted(shared))} com posição aberta {op}"
    return None


def evaluate_pair_signal(
    df: pd.DataFrame,
    pair: str,
    spread_pips: float,
    params: ForexRiskParams | None = None,
    open_pairs: list[str] | None = None,
) -> dict[str, Any]:
    """Avalia a última vela fechada e gera diagnóstico completo com travas anti-ruína."""
    cfg = params or ForexRiskParams()
    open_pairs = open_pairs or []

    if len(df) < 60:
        return {
            "pair": pair,
            "action": "WAIT",
            "score": 0.0,
            "approved": False,
            "block_reasons": ["Histórico insuficiente (< 60 candles)"],
        }

    last = df.iloc[-1]
    prev = df.iloc[-2]
    ps = pip_size(pair)

    close = float(last["close"])
    ema20 = float(last["ema20"])
    ema50 = float(last["ema50"])
    ema200 = float(last["ema200"])
    atr = float(last["atr14"])
    atr_pips = float(last["atr_pips"])
    rsi = float(last["rsi14"])
    er = float(last["kaufman_er"])
    vol_rel = float(last["vol_rel"])
    session_name = str(last["session_name"])
    session_liquid = bool(last["session_liquid"])
    is_anomaly = bool(last.get("is_anomaly", False))
    is_shock = bool(last.get("is_shock_anomaly", False))
    anom_score = float(last.get("anomaly_score_0_100", 0.0))
    regime = classify_regime(last)

    # Direção candidata baseada na tendência EMA + pullback/rompimento
    direction = "WAIT"
    setup_type = "Nenhum"

    bull_trend = close > ema50 > ema200 and ema20 > ema50
    bear_trend = close < ema50 < ema200 and ema20 < ema50

    if bull_trend:
        # Pullback na EMA20 retomando alta
        touched_ema = float(prev["low"]) <= float(prev["ema20"]) * 1.0005 or float(last["low"]) <= ema20 * 1.0005
        if touched_ema and close > ema20 and 42 <= rsi <= 68:
            direction = "BUY"
            setup_type = "Pullback na Tendência (Alta)"
        elif close > float(last["high_20_prev"]) and er >= cfg.min_er and vol_rel >= 1.1:
            direction = "BUY"
            setup_type = "Rompimento c/ Confirmação (Alta)"
    elif bear_trend:
        touched_ema = float(prev["high"]) >= float(prev["ema20"]) * 0.9995 or float(last["high"]) >= ema20 * 0.9995
        if touched_ema and close < ema20 and 32 <= rsi <= 58:
            direction = "SELL"
            setup_type = "Pullback na Tendência (Baixa)"
        elif close < float(last["low_20_prev"]) and er >= cfg.min_er and vol_rel >= 1.1:
            direction = "SELL"
            setup_type = "Rompimento c/ Confirmação (Baixa)"

    # Cálculo de SL / TP por ATR
    sl_dist = max(atr * cfg.atr_sl_mult, spread_pips * ps * 4.0)
    sl_pips = sl_dist / ps
    tp_dist = sl_dist * cfg.min_rr_ratio
    tp_pips = tp_dist / ps

    if direction == "BUY":
        stop_loss = close - sl_dist
        take_profit = close + tp_dist
    elif direction == "SELL":
        stop_loss = close + sl_dist
        take_profit = close - tp_dist
    else:
        stop_loss = 0.0
        take_profit = 0.0

    # Score quantitativo (0-100)
    trend_pts = 30.0 if (bull_trend or bear_trend) else 10.0
    er_pts = min(er / 0.5, 1.0) * 25.0
    spread_ratio = (spread_pips / atr_pips) if atr_pips > 0 else 1.0
    spread_pts = max(0.0, (1.0 - min(spread_ratio / 0.35, 1.0)) * 20.0)
    session_pts = 15.0 if session_liquid else 0.0
    ia_pts = 0.0
    if is_shock:
        ia_pts = -20.0
    elif is_anomaly and direction != "WAIT":
        ia_pts = 10.0
    elif is_anomaly:
        ia_pts = 4.0
    else:
        ia_pts = min(anom_score / 100.0, 1.0) * 8.0

    score = float(np.clip(trend_pts + er_pts + spread_pts + session_pts + ia_pts, 0.0, 100.0))

    # Travas anti-ruína
    block_reasons: list[str] = []
    if direction == "WAIT":
        block_reasons.append("Sem gatilho claro de pullback ou rompimento")
    if not session_liquid and not cfg.allow_outside_session:
        block_reasons.append(f"Fora de janela líquida ({session_name})")
    if spread_pips > cfg.max_spread_pips:
        block_reasons.append(f"Spread alto ({spread_pips:.1f} > {cfg.max_spread_pips:.1f} pips)")
    if atr_pips > 0 and (spread_pips / atr_pips) > 0.25:
        block_reasons.append(f"Spread come >25% do ATR ({spread_pips:.1f}/{atr_pips:.1f} pips)")
    if er < cfg.min_er:
        block_reasons.append(f"Mercado lateral/ruído (ER={er:.2f} < {cfg.min_er:.2f})")
    if is_shock and cfg.block_shock_anomalies:
        block_reasons.append("Choque extremo detectado pelo IsolationForest (possível notícia)")
    corr_msg = check_currency_overlap(pair, open_pairs)
    if corr_msg:
        block_reasons.append(corr_msg)

    sizing = calculate_position_size(
        equity_usd=cfg.equity_usd,
        risk_pct=cfg.risk_per_trade_pct,
        sl_pips=sl_pips,
        pair=pair,
        current_price=close,
    )

    pct_24h = 0.0
    if len(df) >= 25:
        ref = float(df.iloc[-25]["close"])
        pct_24h = ((close / ref) - 1.0) * 100.0 if ref > 0 else 0.0

    approved = (direction in {"BUY", "SELL"}) and len(block_reasons) == 0

    return {
        "pair": pair,
        "price": close,
        "pct_24h": pct_24h,
        "spread_pips": spread_pips,
        "atr_pips": atr_pips,
        "spread_atr_pct": (spread_pips / atr_pips * 100.0) if atr_pips > 0 else 0.0,
        "rsi14": rsi,
        "kaufman_er": er,
        "vol_rel": vol_rel,
        "regime": regime,
        "session_name": session_name,
        "session_liquid": session_liquid,
        "is_anomaly": is_anomaly,
        "is_shock_anomaly": is_shock,
        "anomaly_score": anom_score,
        "action": direction,
        "setup_type": setup_type,
        "score": round(score, 1),
        "entry": close,
        "stop_loss": stop_loss,
        "take_profit": take_profit,
        "sl_pips": round(sl_pips, 1),
        "tp_pips": round(tp_pips, 1),
        "rr_ratio": cfg.min_rr_ratio,
        "risk_usd": sizing["risk_usd"],
        "units": sizing["units"],
        "micro_lots": sizing["micro_lots"],
        "approved": approved,
        "block_reasons": block_reasons,
        "timestamp": str(last["timestamp"]),
    }
