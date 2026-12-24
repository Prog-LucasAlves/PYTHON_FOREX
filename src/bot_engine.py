from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from src.backtester import BacktestConfig, run_backtest
from src.bot_store import (
    DEFAULT_DB_PATH,
    close_position_record,
    enqueue_pending_entry,
    get_daily_pnl_usd,
    get_state,
    get_total_realized_pnl_usd,
    insert_position,
    is_bot_enabled,
    is_kill_switch_active,
    list_positions,
    log_event,
    set_state,
    trigger_kill_switch,
    update_pending_status,
)
from src.capital_client import FOREX_UNIVERSE, CapitalClient, fetch_pair_candles, load_capital_credentials
from src.execution import execute_close, execute_entry
from src.quant_ml import ForexRiskParams, compute_indicators, evaluate_pair_signal, fit_isolation_forest_fx


@dataclass(slots=True)
class BotConfig:
    mode: str = "DRY_RUN"  # DRY_RUN | DEMO | LIVE
    equity_usd: float = 1000.0
    risk_per_trade_pct: float = 0.5
    max_open_positions: int = 1
    daily_loss_limit_pct: float = 2.0
    max_drawdown_pct: float = 8.0
    max_consecutive_losses: int = 3
    max_spread_pips: float = 2.5
    min_rr_ratio: float = 2.0
    require_confirmation: bool = True
    require_positive_backtest: bool = True
    interval_seconds: int = 300
    db_path: str = DEFAULT_DB_PATH


def _current_spread_pips(pair: str, typical: float, env: str) -> float:
    creds = load_capital_credentials(env)
    if creds.is_configured:
        snap = CapitalClient(creds).fetch_market_snapshot(pair)
        if snap and snap.get("spread_pips", 0.0) > 0:
            return float(snap["spread_pips"])
    return typical


def _check_anti_ruin_guards(config: BotConfig) -> tuple[bool, str]:
    active, reason = is_kill_switch_active(config.db_path)
    if active:
        return False, f"Kill switch ativo: {reason}"

    realized_total = get_total_realized_pnl_usd(config.db_path)
    current_equity = config.equity_usd + realized_total
    peak_equity = max(float(get_state("peak_equity_usd", str(config.equity_usd), config.db_path)), current_equity)
    set_state("peak_equity_usd", f"{peak_equity:.2f}", config.db_path)

    # 1. Perda diária
    daily_pnl = get_daily_pnl_usd(config.db_path)
    daily_limit = config.equity_usd * (config.daily_loss_limit_pct / 100.0)
    if daily_pnl <= -daily_limit:
        msg = f"Limite de perda diária atingido (${daily_pnl:+.2f} <= -${daily_limit:.2f})."
        trigger_kill_switch(msg, config.db_path)
        return False, msg

    # 2. Drawdown máximo
    dd_pct = ((peak_equity - current_equity) / peak_equity * 100.0) if peak_equity > 0 else 0.0
    if dd_pct >= config.max_drawdown_pct:
        msg = f"Drawdown máximo atingido ({dd_pct:.2f}% >= {config.max_drawdown_pct:.2f}%)."
        trigger_kill_switch(msg, config.db_path)
        return False, msg

    # 3. Perdas consecutivas
    consec = int(get_state("consecutive_losses", "0", config.db_path))
    if consec >= config.max_consecutive_losses:
        msg = f"{consec} perdas consecutivas atingidas (limite: {config.max_consecutive_losses})."
        trigger_kill_switch(msg, config.db_path)
        return False, msg

    return True, "OK"


def _manage_open_positions(config: BotConfig) -> list[str]:
    closed: list[str] = []
    open_positions = list_positions(status="OPEN", db_path=config.db_path)
    env = "live" if config.mode == "LIVE" else "demo"

    for pos in open_positions:
        pair = pos["pair"]
        try:
            df, _ = fetch_pair_candles(pair, interval="1h", days=7, env=env)
            if df.empty:
                continue
            price = float(df.iloc[-1]["close"])
        except Exception as exc:
            log_event("WARN", f"Falha ao atualizar preço de {pair}: {exc}", config.db_path)
            continue

        direction = pos["direction"]
        sl = float(pos["stop_loss"])
        tp = float(pos["take_profit"])
        entry = float(pos["entry_price"])
        risk_usd = float(pos["risk_usd"])
        sl_dist = abs(entry - sl)

        exit_reason = ""
        if direction == "BUY":
            if price <= sl:
                exit_reason = "Stop-Loss"
            elif price >= tp:
                exit_reason = "Take-Profit"
        else:
            if price >= sl:
                exit_reason = "Stop-Loss"
            elif price <= tp:
                exit_reason = "Take-Profit"

        if exit_reason:
            raw_move = (price - entry) if direction == "BUY" else (entry - price)
            r_mult = (raw_move / sl_dist) if sl_dist > 0 else 0.0
            pnl_usd = round(risk_usd * r_mult, 2)
            execute_close(str(pos.get("deal_id", "")), mode=pos["mode"])
            close_position_record(int(pos["id"]), price, pnl_usd, exit_reason, config.db_path)
            log_event("INFO", f"{pair} fechada por {exit_reason} | PnL: ${pnl_usd:+.2f}", config.db_path)
            closed.append(pair)
    return closed


def confirm_pending_entry(entry: dict[str, Any], config: BotConfig) -> dict[str, Any]:
    """Confirma manualmente uma entrada pendente e abre posição."""
    res = execute_entry(
        pair=entry["pair"],
        direction=entry["direction"],
        size_units=float(entry["size_units"]),
        micro_lots=float(entry["micro_lots"]),
        stop_loss=float(entry["stop_loss"]),
        take_profit=float(entry["take_profit"]),
        mode=config.mode,
    )
    if not res["ok"]:
        log_event("ERROR", f"Falha ao abrir {entry['pair']}: {res['message']}", config.db_path)
        return res

    insert_position(
        {
            "pair": entry["pair"],
            "direction": entry["direction"],
            "mode": config.mode,
            "deal_id": res.get("deal_id", ""),
            "setup_type": entry.get("setup_type", ""),
            "entry_price": entry["entry_price"],
            "stop_loss": entry["stop_loss"],
            "take_profit": entry["take_profit"],
            "size_units": entry["size_units"],
            "micro_lots": entry["micro_lots"],
            "risk_usd": entry["risk_usd"],
            "spread_pips": entry.get("spread_pips", 0.0),
        },
        config.db_path,
    )
    update_pending_status(int(entry["id"]), "APPROVED", config.db_path)
    log_event(
        "INFO",
        f"Posição aberta ({config.mode}): {entry['direction']} {entry['pair']} @ {entry['entry_price']}",
        config.db_path,
    )
    return res


def run_bot_cycle(config: BotConfig, respect_master_switch: bool = True) -> dict[str, Any]:
    if respect_master_switch and not is_bot_enabled(config.db_path):
        return {"status": "paused"}

    guard_ok, guard_msg = _check_anti_ruin_guards(config)
    closed = _manage_open_positions(config)
    open_positions = list_positions(status="OPEN", db_path=config.db_path)
    daily_pnl = get_daily_pnl_usd(config.db_path)

    if not guard_ok:
        return {
            "status": "halted",
            "reason": guard_msg,
            "opened": [],
            "pending": [],
            "closed": closed,
            "open_count": len(open_positions),
            "kill_switch": True,
            "daily_pnl_usd": daily_pnl,
        }

    opened: list[str] = []
    pending: list[str] = []
    if len(open_positions) >= config.max_open_positions:
        return {
            "status": "ok",
            "opened": opened,
            "pending": pending,
            "closed": closed,
            "open_count": len(open_positions),
            "kill_switch": False,
            "daily_pnl_usd": daily_pnl,
        }

    open_pairs = [p["pair"] for p in open_positions]
    env = "live" if config.mode == "LIVE" else "demo"
    risk_params = ForexRiskParams(
        equity_usd=config.equity_usd,
        risk_per_trade_pct=config.risk_per_trade_pct,
        max_spread_pips=config.max_spread_pips,
        min_rr_ratio=config.min_rr_ratio,
    )

    candidates: list[dict[str, Any]] = []
    for meta in FOREX_UNIVERSE:
        pair = meta["pair"]
        try:
            df_raw, _ = fetch_pair_candles(pair, interval="1h", days=60, env=env)
            df = fit_isolation_forest_fx(compute_indicators(df_raw, pair))
            spread = _current_spread_pips(pair, float(meta["typical_spread_pips"]), env)
            sig = evaluate_pair_signal(df, pair, spread, params=risk_params, open_pairs=open_pairs)
            if sig["approved"]:
                if config.require_positive_backtest:
                    bt = run_backtest(
                        df_raw,
                        pair,
                        BacktestConfig(
                            initial_equity_usd=config.equity_usd,
                            risk_per_trade_pct=config.risk_per_trade_pct,
                            spread_pips=spread,
                            rr_ratio=config.min_rr_ratio,
                        ),
                    )
                    if bt["metrics"]["net_pnl_usd"] <= 0:
                        continue
                candidates.append(sig)
        except Exception as exc:
            log_event("WARN", f"Erro ao avaliar {pair}: {exc}", config.db_path)

    candidates.sort(key=lambda x: x["score"], reverse=True)
    slots_left = max(0, config.max_open_positions - len(open_positions))

    for sig in candidates[:slots_left]:
        if config.require_confirmation:
            pid = enqueue_pending_entry(sig, config.db_path)
            if pid is not None:
                pending.append(sig["pair"])
                log_event("INFO", f"Entrada pendente aguardando confirmação: {sig['action']} {sig['pair']}", config.db_path)
        else:
            res = execute_entry(
                pair=sig["pair"],
                direction=sig["action"],
                size_units=sig["units"],
                micro_lots=sig["micro_lots"],
                stop_loss=sig["stop_loss"],
                take_profit=sig["take_profit"],
                mode=config.mode,
            )
            if res["ok"]:
                insert_position(
                    {
                        "pair": sig["pair"],
                        "direction": sig["action"],
                        "mode": config.mode,
                        "deal_id": res.get("deal_id", ""),
                        "setup_type": sig["setup_type"],
                        "entry_price": sig["entry"],
                        "stop_loss": sig["stop_loss"],
                        "take_profit": sig["take_profit"],
                        "size_units": sig["units"],
                        "micro_lots": sig["micro_lots"],
                        "risk_usd": sig["risk_usd"],
                        "spread_pips": sig["spread_pips"],
                    },
                    config.db_path,
                )
                opened.append(sig["pair"])
                log_event("INFO", f"Entrada automática ({config.mode}): {sig['action']} {sig['pair']}", config.db_path)

    return {
        "status": "ok",
        "opened": opened,
        "pending": pending,
        "closed": closed,
        "open_count": len(list_positions(status="OPEN", db_path=config.db_path)),
        "kill_switch": False,
        "daily_pnl_usd": get_daily_pnl_usd(config.db_path),
    }
