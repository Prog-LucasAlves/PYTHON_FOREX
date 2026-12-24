from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd

from src.formatters import pip_size
from src.quant_ml import compute_indicators, fit_isolation_forest_fx


@dataclass(slots=True)
class BacktestConfig:
    initial_equity_usd: float = 1000.0
    risk_per_trade_pct: float = 0.5
    spread_pips: float = 1.2
    atr_sl_mult: float = 1.5
    rr_ratio: float = 2.0
    min_er: float = 0.25
    use_session_filter: bool = True
    use_shock_filter: bool = True
    daily_loss_limit_pct: float = 2.0
    max_drawdown_pct: float = 8.0


def run_backtest(df_raw: pd.DataFrame, pair: str, config: BacktestConfig | None = None) -> dict[str, Any]:
    """Backtest causal (sem look-ahead bias) descontando spread e aplicando travas anti-ruína."""
    cfg = config or BacktestConfig()
    if df_raw.empty or len(df_raw) < 120:
        return {
            "pair": pair,
            "trades_df": pd.DataFrame(),
            "equity_df": pd.DataFrame(),
            "metrics": {
                "total_trades": 0,
                "win_rate_pct": 0.0,
                "net_pnl_usd": 0.0,
                "return_pct": 0.0,
                "profit_factor": 0.0,
                "max_drawdown_pct": 0.0,
                "expectancy_r": 0.0,
                "avg_win_usd": 0.0,
                "avg_loss_usd": 0.0,
                "blocked_by_filter": 0,
                "ruin_halted": False,
            },
        }

    df = compute_indicators(df_raw, pair)
    df = fit_isolation_forest_fx(df, contamination=0.08)
    ps = pip_size(pair)
    spread_price = cfg.spread_pips * ps

    equity = float(cfg.initial_equity_usd)
    peak_equity = equity
    max_dd_pct = 0.0
    daily_pnl: dict[str, float] = {}
    blocked_by_filter = 0
    ruin_halted = False

    trades: list[dict[str, Any]] = []
    equity_curve: list[dict[str, Any]] = []
    open_pos: dict[str, Any] | None = None

    start_idx = 60
    for i in range(start_idx, len(df)):
        row = df.iloc[i]
        prev = df.iloc[i - 1]
        ts = row["timestamp"]
        day_key = pd.Timestamp(ts).strftime("%Y-%m-%d")

        # 1. Gerencia posição aberta (avalia SL antes de TP em caso de ambiguidade — conservador)
        if open_pos is not None:
            high = float(row["high"])
            low = float(row["low"])
            direction = open_pos["direction"]
            sl = open_pos["stop_loss"]
            tp = open_pos["take_profit"]
            exit_price = None
            exit_reason = ""

            if direction == "BUY":
                if low <= sl:
                    exit_price = sl
                    exit_reason = "Stop-Loss"
                elif high >= tp:
                    exit_price = tp
                    exit_reason = "Take-Profit"
            else:
                if high >= sl:
                    exit_price = sl
                    exit_reason = "Stop-Loss"
                elif low <= tp:
                    exit_price = tp
                    exit_reason = "Take-Profit"

            if exit_price is not None:
                sl_dist = abs(open_pos["entry"] - sl)
                raw_move = (exit_price - open_pos["entry"]) if direction == "BUY" else (open_pos["entry"] - exit_price)
                r_mult = (raw_move / sl_dist) if sl_dist > 0 else 0.0
                # Desconta spread na saída/execução
                spread_r = (spread_price / sl_dist) if sl_dist > 0 else 0.0
                net_r = r_mult - spread_r
                pnl_usd = open_pos["risk_usd"] * net_r
                equity += pnl_usd
                peak_equity = max(peak_equity, equity)
                dd_pct = ((peak_equity - equity) / peak_equity * 100.0) if peak_equity > 0 else 0.0
                max_dd_pct = max(max_dd_pct, dd_pct)
                daily_pnl[day_key] = daily_pnl.get(day_key, 0.0) + pnl_usd

                trades.append(
                    {
                        "pair": pair,
                        "entry_time": open_pos["entry_time"],
                        "exit_time": ts,
                        "direction": direction,
                        "setup": open_pos["setup"],
                        "entry": round(open_pos["entry"], 5),
                        "exit": round(exit_price, 5),
                        "stop_loss": round(sl, 5),
                        "take_profit": round(tp, 5),
                        "r_multiple": round(net_r, 2),
                        "pnl_usd": round(pnl_usd, 2),
                        "equity_after": round(equity, 2),
                        "exit_reason": exit_reason,
                    }
                )
                open_pos = None

                if dd_pct >= cfg.max_drawdown_pct:
                    ruin_halted = True

        equity_curve.append({"timestamp": ts, "equity": equity})

        if ruin_halted or open_pos is not None:
            continue

        # Trava de perda diária
        day_loss_limit = cfg.initial_equity_usd * (cfg.daily_loss_limit_pct / 100.0)
        if daily_pnl.get(day_key, 0.0) <= -day_loss_limit:
            continue

        # 2. Sinal causal baseado exclusivamente na vela fechada i (sem usar i+1)
        close = float(row["close"])
        ema20 = float(row["ema20"])
        ema50 = float(row["ema50"])
        ema200 = float(row["ema200"])
        atr = float(row["atr14"])
        rsi = float(row["rsi14"])
        er = float(row["kaufman_er"])
        vol_rel = float(row["vol_rel"])
        session_ok = bool(row["session_liquid"])
        is_shock = bool(row["is_shock_anomaly"])

        if atr <= 0:
            continue

        direction = ""
        setup = ""
        bull = close > ema50 > ema200 and ema20 > ema50
        bear = close < ema50 < ema200 and ema20 < ema50

        if bull:
            touched = float(prev["low"]) <= float(prev["ema20"]) * 1.0005 or float(row["low"]) <= ema20 * 1.0005
            if touched and close > ema20 and 42 <= rsi <= 68:
                direction, setup = "BUY", "Pullback Alta"
            elif close > float(row["high_20_prev"]) and er >= cfg.min_er and vol_rel >= 1.1:
                direction, setup = "BUY", "Rompimento Alta"
        elif bear:
            touched = float(prev["high"]) >= float(prev["ema20"]) * 0.9995 or float(row["high"]) >= ema20 * 0.9995
            if touched and close < ema20 and 32 <= rsi <= 58:
                direction, setup = "SELL", "Pullback Baixa"
            elif close < float(row["low_20_prev"]) and er >= cfg.min_er and vol_rel >= 1.1:
                direction, setup = "SELL", "Rompimento Baixa"

        if not direction:
            continue

        if er < cfg.min_er:
            blocked_by_filter += 1
            continue
        if cfg.use_session_filter and not session_ok:
            blocked_by_filter += 1
            continue
        if cfg.use_shock_filter and is_shock:
            blocked_by_filter += 1
            continue
        if (spread_price / atr) > 0.25:
            blocked_by_filter += 1
            continue

        sl_dist = max(atr * cfg.atr_sl_mult, spread_price * 4.0)
        tp_dist = sl_dist * cfg.rr_ratio
        risk_usd = equity * (cfg.risk_per_trade_pct / 100.0)

        open_pos = {
            "entry_time": ts,
            "direction": direction,
            "setup": setup,
            "entry": close,
            "stop_loss": close - sl_dist if direction == "BUY" else close + sl_dist,
            "take_profit": close + tp_dist if direction == "BUY" else close - tp_dist,
            "risk_usd": risk_usd,
        }

    trades_df = pd.DataFrame(trades)
    equity_df = pd.DataFrame(equity_curve)

    total = len(trades_df)
    if total > 0:
        wins = trades_df[trades_df["pnl_usd"] > 0]
        losses = trades_df[trades_df["pnl_usd"] <= 0]
        win_rate = len(wins) / total * 100.0
        gross_win = float(wins["pnl_usd"].sum()) if not wins.empty else 0.0
        gross_loss = abs(float(losses["pnl_usd"].sum())) if not losses.empty else 0.0
        pf = (gross_win / gross_loss) if gross_loss > 0 else (99.0 if gross_win > 0 else 0.0)
        expectancy_r = float(trades_df["r_multiple"].mean())
        avg_win = float(wins["pnl_usd"].mean()) if not wins.empty else 0.0
        avg_loss = float(losses["pnl_usd"].mean()) if not losses.empty else 0.0
    else:
        win_rate = pf = expectancy_r = avg_win = avg_loss = 0.0

    net_pnl = equity - cfg.initial_equity_usd
    return_pct = (net_pnl / cfg.initial_equity_usd * 100.0) if cfg.initial_equity_usd > 0 else 0.0

    return {
        "pair": pair,
        "trades_df": trades_df,
        "equity_df": equity_df,
        "metrics": {
            "total_trades": total,
            "win_rate_pct": round(win_rate, 1),
            "net_pnl_usd": round(net_pnl, 2),
            "return_pct": round(return_pct, 2),
            "profit_factor": round(pf, 2),
            "max_drawdown_pct": round(max_dd_pct, 2),
            "expectancy_r": round(expectancy_r, 3),
            "avg_win_usd": round(avg_win, 2),
            "avg_loss_usd": round(avg_loss, 2),
            "blocked_by_filter": blocked_by_filter,
            "ruin_halted": ruin_halted,
        },
    }
