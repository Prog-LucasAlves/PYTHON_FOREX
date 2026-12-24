from __future__ import annotations

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from src.backtester import BacktestConfig, run_backtest
from src.capital_client import PAIR_META, fetch_pair_candles
from src.formatters import format_usd


def render_backtest_tab(df: pd.DataFrame, env: str = "demo", equity_usd: float = 1000.0, risk_pct: float = 0.5) -> None:
    st.subheader("Backtest causal (sem look-ahead bias · com spread)", divider=True)
    st.caption(
        "Compara a estratégia COM travas anti-ruína (sessão líquida + bloqueio de choque IsolationForest) "
        "vs SEM travas, descontando o spread real em cada operação."
    )

    pairs = df["pair"].tolist()
    c1, c2, c3, c4 = st.columns(4)
    pair = c1.selectbox("Par", pairs, index=0, key="bt_pair")
    days = c2.selectbox("Período", [30, 60, 90, 180], index=1, key="bt_days")
    interval = c3.selectbox("Timeframe", ["1h", "4h", "15m"], index=0, key="bt_tf")
    default_spread = float(PAIR_META.get(pair, {}).get("typical_spread_pips", 1.2))
    spread_pips = c4.number_input("Spread (pips)", min_value=0.1, max_value=10.0, value=default_spread, step=0.1, key="bt_spread")

    c5, c6, c7 = st.columns(3)
    bt_equity = c5.number_input("Capital inicial (USD)", min_value=100.0, value=float(equity_usd), step=100.0, key="bt_eq")
    bt_risk = c6.number_input("Risco por trade (%)", min_value=0.1, max_value=2.0, value=float(risk_pct), step=0.1, key="bt_risk")
    bt_rr = c7.number_input("Alvo R:R", min_value=1.2, max_value=4.0, value=2.0, step=0.1, key="bt_rr")

    if not st.button("Executar backtest comparativo", type="primary", icon=":material/science:", key="bt_run_btn"):
        return

    with st.spinner(f"Simulando {pair} ({days}d · {interval}) com spread de {spread_pips:.1f} pips..."):
        df_raw, source = fetch_pair_candles(pair, interval=interval, days=int(days), env=env)
        if df_raw.empty or len(df_raw) < 120:
            st.warning("Histórico insuficiente para o período selecionado.")
            return

        res_with = run_backtest(
            df_raw,
            pair,
            BacktestConfig(
                initial_equity_usd=bt_equity,
                risk_per_trade_pct=bt_risk,
                spread_pips=spread_pips,
                rr_ratio=bt_rr,
                use_session_filter=True,
                use_shock_filter=True,
            ),
        )
        res_without = run_backtest(
            df_raw,
            pair,
            BacktestConfig(
                initial_equity_usd=bt_equity,
                risk_per_trade_pct=bt_risk,
                spread_pips=spread_pips,
                rr_ratio=bt_rr,
                use_session_filter=False,
                use_shock_filter=False,
            ),
        )

    m = res_with["metrics"]
    m0 = res_without["metrics"]
    st.caption(f"Fonte: {source} · Candles analisados: {len(df_raw)}")

    k1, k2, k3, k4, k5 = st.columns(5)
    k1.metric("Retorno líquido", f"{m['return_pct']:+.2f}%", delta=format_usd(m["net_pnl_usd"]), delta_color="normal")
    k2.metric("Trades", f"{m['total_trades']}", delta=f"Acerto: {m['win_rate_pct']:.1f}%", delta_color="off")
    k3.metric("Profit Factor", f"{m['profit_factor']:.2f}", delta=f"Expectativa: {m['expectancy_r']:+.2f}R", delta_color="off")
    k4.metric("Max Drawdown", f"{m['max_drawdown_pct']:.2f}%", delta="PARADO!" if m["ruin_halted"] else "Controlado", delta_color="inverse" if m["ruin_halted"] else "off")
    k5.metric("Bloqueios (filtros)", f"{m['blocked_by_filter']}", delta="Sem filtros: " + f"{m0['return_pct']:+.2f}%", delta_color="off")

    eq_with = res_with["equity_df"]
    eq_without = res_without["equity_df"]
    fig = go.Figure()
    if not eq_with.empty:
        fig.add_trace(go.Scatter(x=eq_with["timestamp"], y=eq_with["equity"], name="Com filtros (Sessão + IA)", line=dict(color="#2DD4BF", width=2.2)))
    if not eq_without.empty:
        fig.add_trace(go.Scatter(x=eq_without["timestamp"], y=eq_without["equity"], name="Sem filtros", line=dict(color="#94A3B8", width=1.5, dash="dash")))
    fig.update_layout(
        template="plotly_dark",
        height=360,
        margin=dict(l=10, r=10, t=20, b=10),
        paper_bgcolor="#0B1120",
        plot_bgcolor="#111827",
        yaxis_title="Capital (USD)",
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
    )
    st.plotly_chart(fig, use_container_width=True)

    st.markdown("#### Comparação direta")
    comp = pd.DataFrame(
        [
            {"Cenário": "Com travas (Sessão + Choque IA)", "Trades": m["total_trades"], "Acerto (%)": m["win_rate_pct"], "Profit Factor": m["profit_factor"], "Retorno (%)": m["return_pct"], "Max DD (%)": m["max_drawdown_pct"], "Expectativa (R)": m["expectancy_r"]},
            {"Cenário": "Sem travas", "Trades": m0["total_trades"], "Acerto (%)": m0["win_rate_pct"], "Profit Factor": m0["profit_factor"], "Retorno (%)": m0["return_pct"], "Max DD (%)": m0["max_drawdown_pct"], "Expectativa (R)": m0["expectancy_r"]},
        ]
    )
    st.dataframe(comp, hide_index=True, width="stretch")

    if not res_with["trades_df"].empty:
        st.markdown("#### Operações simuladas (com filtros)")
        st.dataframe(res_with["trades_df"], hide_index=True, width="stretch")
