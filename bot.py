from __future__ import annotations

import argparse
import os
import time

from dotenv import load_dotenv

from src.bot_engine import BotConfig, run_bot_cycle
from src.bot_store import (
    get_bot_settings,
    get_state,
    get_trading_mode,
    init_db,
    set_bot_enabled,
    trigger_kill_switch,
)

MAX_CONSECUTIVE_ERRORS = 5


def _env_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "sim", "yes", "on"}


def _load_config() -> BotConfig:
    config = BotConfig(
        mode=os.getenv("TRADING_MODE", "DRY_RUN").strip().upper(),
        equity_usd=float(os.getenv("ACCOUNT_EQUITY_USD", "1000.0")),
        risk_per_trade_pct=float(os.getenv("RISK_PER_TRADE_PCT", "0.5")),
        max_open_positions=int(os.getenv("MAX_OPEN_POSITIONS", "1")),
        daily_loss_limit_pct=float(os.getenv("DAILY_LOSS_LIMIT_PCT", "2.0")),
        max_drawdown_pct=float(os.getenv("MAX_DRAWDOWN_PCT", "8.0")),
        max_consecutive_losses=int(os.getenv("MAX_CONSECUTIVE_LOSSES", "3")),
        max_spread_pips=float(os.getenv("MAX_SPREAD_PIPS", "2.5")),
        min_rr_ratio=float(os.getenv("MIN_RR_RATIO", "2.0")),
        require_confirmation=_env_bool("REQUIRE_ENTRY_CONFIRMATION", True),
        require_positive_backtest=_env_bool("REQUIRE_POSITIVE_BACKTEST", True),
        interval_seconds=int(os.getenv("BOT_INTERVAL_SECONDS", "300")),
    )
    init_db(config.db_path)
    if get_state("trading_mode", "", config.db_path):
        config.mode = get_trading_mode(config.db_path)
    saved = get_bot_settings(config.db_path)
    if saved:
        for field in (
            "equity_usd",
            "risk_per_trade_pct",
            "max_open_positions",
            "daily_loss_limit_pct",
            "max_drawdown_pct",
            "max_consecutive_losses",
            "max_spread_pips",
            "min_rr_ratio",
            "require_confirmation",
            "require_positive_backtest",
        ):
            if field in saved:
                setattr(config, field, saved[field])
    return config


def main() -> None:
    load_dotenv()
    parser = argparse.ArgumentParser(description="Bot Quant Forex Capital.com (DRY_RUN e pausado por padrão).")
    parser.add_argument("--once", action="store_true", help="Executa apenas 1 ciclo e encerra.")
    parser.add_argument("--enable", action="store_true", help="Liga a chave mestre antes de executar.")
    args = parser.parse_args()

    config = _load_config()
    if args.enable:
        set_bot_enabled(True, config.db_path)

    print(
        f"Bot Forex | Modo: {config.mode} | Banca: ${config.equity_usd:.2f} | "
        f"Risco/trade: {config.risk_per_trade_pct:.1f}% | "
        f"Limite dia: -{config.daily_loss_limit_pct:.1f}% | Max DD: -{config.max_drawdown_pct:.1f}%"
    )

    if args.once:
        print(run_bot_cycle(config, respect_master_switch=True))
        return

    errors = 0
    try:
        while True:
            try:
                res = run_bot_cycle(config, respect_master_switch=True)
                print(res)
                errors = 0
            except Exception as exc:
                errors += 1
                print(f"[AVISO] Erro ({errors}/{MAX_CONSECUTIVE_ERRORS}): {exc}")
                if errors >= MAX_CONSECUTIVE_ERRORS:
                    trigger_kill_switch(f"{MAX_CONSECUTIVE_ERRORS} erros consecutivos no loop.", config.db_path)
                    break
            time.sleep(max(30, config.interval_seconds))
    except KeyboardInterrupt:
        print("\nBot encerrado pelo usuário.")


if __name__ == "__main__":
    main()
