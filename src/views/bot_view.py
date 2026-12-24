from __future__ import annotations

import pandas as pd
import streamlit as st

from src.bot_engine import BotConfig, confirm_pending_entry, run_bot_cycle
from src.bot_store import (
    DEFAULT_DB_PATH,
    close_position_record,
    get_bot_settings,
    get_daily_pnl_usd,
    get_state,
    get_storage_backend,
    get_total_realized_pnl_usd,
    get_trading_mode,
    is_bot_enabled,
    is_kill_switch_active,
    list_logs,
    list_pending_entries,
    list_positions,
    log_event,
    reset_kill_switch,
    save_bot_settings,
    set_bot_enabled,
    set_trading_mode,
    trigger_kill_switch,
    update_pending_status,
)
from src.capital_client import CapitalClient, load_capital_credentials
from src.execution import execute_close
from src.formatters import format_fx_price, format_usd


def render_bot_tab(equity_usd: float = 1000.0, risk_pct: float = 0.5, max_spread_pips: float = 2.5) -> None:
    st.subheader("Bot & operações (Simulação · Capital.com Demo · Real)", divider=True)
    st.caption(f"Banco de dados ativo: **{get_storage_backend(DEFAULT_DB_PATH)}**")

    current_mode = get_trading_mode(DEFAULT_DB_PATH)
    enabled = is_bot_enabled(DEFAULT_DB_PATH)
    kill_active, kill_reason = is_kill_switch_active(DEFAULT_DB_PATH)
    daily_pnl = get_daily_pnl_usd(DEFAULT_DB_PATH)
    total_pnl = get_total_realized_pnl_usd(DEFAULT_DB_PATH)
    consec_losses = int(get_state("consecutive_losses", "0", DEFAULT_DB_PATH))

    env = "live" if current_mode == "LIVE" else "demo"
    creds = load_capital_credentials(env)
    cred_status = f"Configurada ({env.upper()})" if creds.is_configured else "Não configurada (usando simulação/dados públicos)"

    k1, k2, k3, k4 = st.columns(4)
    k1.metric("Modo atual", current_mode, delta="DRY_RUN = local", delta_color="off")
    k2.metric("Chave mestre", "LIGADA" if enabled else "PAUSADA", delta="Kill switch ATIVO" if kill_active else "Proteções OK", delta_color="inverse" if kill_active else "normal")
    k3.metric("PnL hoje", format_usd(daily_pnl), delta=f"Total: {format_usd(total_pnl)}", delta_color="off")
    k4.metric("Perdas seguidas", f"{consec_losses}", delta=f"API: {cred_status}", delta_color="off")

    if kill_active:
        st.error(f"**KILL SWITCH ATIVO:** {kill_reason}")
        if st.button("Resetar Kill Switch (manual)", icon=":material/restart_alt:", key="btn_reset_ks"):
            reset_kill_switch(DEFAULT_DB_PATH)
            st.rerun()

    st.markdown("#### Controles e modo de execução")
    c_mode, c_sw, c_run, c_stop = st.columns([1.4, 1, 1, 1])

    new_mode = c_mode.selectbox(
        "Modo",
        ["DRY_RUN", "DEMO", "LIVE"],
        index=["DRY_RUN", "DEMO", "LIVE"].index(current_mode),
        help="DRY_RUN = simulação local sem corretora · DEMO = Capital.com Demo · LIVE = Capital.com Real",
        key="bot_mode_select",
    )
    if new_mode != current_mode:
        if new_mode == "LIVE":
            st.warning("Para ativar LIVE (dinheiro real), confirme suas credenciais de produção no `.env` e valide antes em DEMO.")
        set_trading_mode(new_mode, DEFAULT_DB_PATH)
        st.rerun()

    if c_sw.button("Desligar bot" if enabled else "Ligar bot", type="secondary" if enabled else "primary", width="stretch", key="btn_toggle_bot"):
        set_bot_enabled(not enabled, DEFAULT_DB_PATH)
        st.rerun()

    saved = get_bot_settings(DEFAULT_DB_PATH)
    cfg = BotConfig(
        mode=current_mode,
        equity_usd=float(saved.get("equity_usd", equity_usd)),
        risk_per_trade_pct=float(saved.get("risk_per_trade_pct", risk_pct)),
        max_open_positions=int(saved.get("max_open_positions", 1)),
        daily_loss_limit_pct=float(saved.get("daily_loss_limit_pct", 2.0)),
        max_drawdown_pct=float(saved.get("max_drawdown_pct", 8.0)),
        max_consecutive_losses=int(saved.get("max_consecutive_losses", 3)),
        max_spread_pips=float(saved.get("max_spread_pips", max_spread_pips)),
        min_rr_ratio=float(saved.get("min_rr_ratio", 2.0)),
        require_confirmation=bool(saved.get("require_confirmation", True)),
        require_positive_backtest=bool(saved.get("require_positive_backtest", True)),
    )

    if c_run.button("Executar 1 ciclo agora", icon=":material/play_arrow:", width="stretch", key="btn_run_cycle"):
        with st.spinner("Avaliando pares e travas anti-ruína..."):
            result = run_bot_cycle(cfg, respect_master_switch=False)
        st.success(f"Ciclo finalizado: {result}")
        st.rerun()

    if c_stop.button("PARAR TUDO (Kill)", icon=":material/emergency:", width="stretch", key="btn_kill"):
        trigger_kill_switch("Acionamento manual de emergência pela interface.", DEFAULT_DB_PATH)
        st.rerun()

    with st.expander("Parâmetros de risco anti-ruína e conexão Capital.com"):
        if creds.is_configured and st.button("Testar conexão Capital.com", key="btn_test_cap"):
            acc = CapitalClient(creds).get_account_summary()
            st.json(acc)

        with st.form("bot_settings_form"):
            sc1, sc2, sc3, sc4 = st.columns(4)
            f_eq = sc1.number_input("Banca (USD)", min_value=50.0, value=cfg.equity_usd, step=100.0)
            f_risk = sc2.number_input("Risco/trade (%)", min_value=0.1, max_value=2.0, value=cfg.risk_per_trade_pct, step=0.1)
            f_max_pos = sc3.number_input("Máx. posições", min_value=1, max_value=3, value=cfg.max_open_positions, step=1)
            f_daily = sc4.number_input("Limite perda/dia (%)", min_value=0.5, max_value=10.0, value=cfg.daily_loss_limit_pct, step=0.5)

            sc5, sc6, sc7, sc8 = st.columns(4)
            f_dd = sc5.number_input("Max drawdown (%)", min_value=2.0, max_value=30.0, value=cfg.max_drawdown_pct, step=1.0)
            f_consec = sc6.number_input("Máx. perdas seguidas", min_value=1, max_value=10, value=cfg.max_consecutive_losses, step=1)
            f_spread = sc7.number_input("Spread máx. (pips)", min_value=0.5, max_value=10.0, value=cfg.max_spread_pips, step=0.5)
            f_rr = sc8.number_input("R:R mínimo", min_value=1.2, max_value=5.0, value=cfg.min_rr_ratio, step=0.1)

            chk1, chk2 = st.columns(2)
            f_conf = chk1.checkbox("Exigir confirmação manual antes de abrir", value=cfg.require_confirmation)
            f_bt = chk2.checkbox("Exigir backtest 60d positivo para liberar entrada", value=cfg.require_positive_backtest)

            if st.form_submit_button("Salvar parâmetros", type="primary"):
                save_bot_settings(
                    {
                        "equity_usd": f_eq,
                        "risk_per_trade_pct": f_risk,
                        "max_open_positions": int(f_max_pos),
                        "daily_loss_limit_pct": f_daily,
                        "max_drawdown_pct": f_dd,
                        "max_consecutive_losses": int(f_consec),
                        "max_spread_pips": f_spread,
                        "min_rr_ratio": f_rr,
                        "require_confirmation": f_conf,
                        "require_positive_backtest": f_bt,
                    },
                    DEFAULT_DB_PATH,
                )
                st.success("Parâmetros salvos com sucesso!")
                st.rerun()

    st.markdown("#### Fila de confirmação manual")
    pendings = list_pending_entries(DEFAULT_DB_PATH)
    if not pendings:
        st.caption("Nenhuma entrada pendente de confirmação.")
    else:
        for entry in pendings:
            pair = entry["pair"]
            with st.container(border=True):
                pc1, pc2, pc3 = st.columns([3, 1, 1])
                pc1.markdown(
                    f"**{entry['direction']} {pair}** ({entry['setup_type']}) · "
                    f"Entrada: `{format_fx_price(entry['entry_price'], pair)}` | "
                    f"SL: `{format_fx_price(entry['stop_loss'], pair)}` | "
                    f"TP: `{format_fx_price(entry['take_profit'], pair)}` | "
                    f"Risco: `{format_usd(entry['risk_usd'])}`"
                )
                if pc2.button("Confirmar", type="primary", key=f"ok_p_{entry['id']}", width="stretch"):
                    res = confirm_pending_entry(entry, cfg)
                    if res["ok"]:
                        st.success(res["message"])
                    else:
                        st.error(res["message"])
                    st.rerun()
                if pc3.button("Rejeitar", key=f"rej_p_{entry['id']}", width="stretch"):
                    update_pending_status(int(entry["id"]), "REJECTED", DEFAULT_DB_PATH)
                    log_event("INFO", f"Entrada pendente rejeitada: {pair}", DEFAULT_DB_PATH)
                    st.rerun()

    st.markdown("#### Posições abertas")
    open_pos = list_positions(status="OPEN", db_path=DEFAULT_DB_PATH)
    if not open_pos:
        st.caption("Nenhuma posição aberta no momento.")
    else:
        for pos in open_pos:
            pair = pos["pair"]
            with st.container(border=True):
                oc1, oc2 = st.columns([4, 1])
                oc1.markdown(
                    f"**[{pos['mode']}] {pos['direction']} {pair}** · "
                    f"Entrada: `{format_fx_price(pos['entry_price'], pair)}` | "
                    f"SL: `{format_fx_price(pos['stop_loss'], pair)}` | "
                    f"TP: `{format_fx_price(pos['take_profit'], pair)}` | "
                    f"Risco: `{format_usd(pos['risk_usd'])}`"
                )
                if oc2.button("Fechar agora", key=f"close_{pos['id']}", width="stretch"):
                    execute_close(str(pos.get("deal_id", "")), mode=pos["mode"])
                    close_position_record(int(pos["id"]), float(pos["entry_price"]), 0.0, "Fechamento manual", DEFAULT_DB_PATH)
                    log_event("INFO", f"Posição {pair} encerrada manualmente.", DEFAULT_DB_PATH)
                    st.rerun()

    st.markdown("#### Histórico de operações fechadas")
    closed_pos = list_positions(status="CLOSED", limit=50, db_path=DEFAULT_DB_PATH)
    if closed_pos:
        st.dataframe(pd.DataFrame(closed_pos), hide_index=True, width="stretch")
    else:
        st.caption("Nenhuma operação fechada registrada ainda.")

    with st.expander("Logs recentes do bot"):
        logs = list_logs(limit=40, db_path=DEFAULT_DB_PATH)
        if logs:
            st.dataframe(pd.DataFrame(logs), hide_index=True, width="stretch")
        else:
            st.caption("Sem logs registrados.")
