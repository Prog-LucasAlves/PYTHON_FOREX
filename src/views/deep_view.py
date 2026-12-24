from __future__ import annotations

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from src.formatters import format_fx_price, format_usd
from src.quant_ml import calculate_position_size
from src.views.common import load_pair_history


def render_deep_tab(df: pd.DataFrame, env: str = "demo", interval: str = "1h", equity_usd: float = 1000.0, risk_pct: float = 0.5) -> None:
    st.subheader("Análise profunda, regime & IsolationForest (IA)", divider=True)

    pairs = df["pair"].tolist()
    selected = st.selectbox("Selecione o par", pairs, index=0, key="deep_pair_select")
    row = df[df["pair"] == selected].iloc[0]

    with st.spinner(f"Carregando histórico de {selected}..."):
        hist, source = load_pair_history(selected, interval=interval, days=60, env=env)

    if hist.empty:
        st.warning("Sem histórico disponível para este par.")
        return

    st.caption(f"Fonte: {source} · Candles carregados: {len(hist)} ({interval})")

    k1, k2, k3, k4 = st.columns(4)
    k1.metric("Regime atual", str(row["regime"]))
    k2.metric("Kaufman ER", f"{float(row['kaufman_er']):.2f}", delta="≥ 0.25 = tendência limpa", delta_color="off")
    k3.metric("ATR (14)", f"{float(row['atr_pips']):.1f} pips", delta=f"Spread {float(row['spread_pips']):.1f} pips", delta_color="off")
    k4.metric("Score anomalia IA", f"{float(row['anomaly_score']):.1f}/100", delta="Choque!" if bool(row["is_shock_anomaly"]) else ("Anomalia" if bool(row["is_anomaly"]) else "Normal"), delta_color="off")

    plot_df = hist.tail(180).copy()
    fig = go.Figure()
    fig.add_trace(
        go.Candlestick(
            x=plot_df["timestamp"],
            open=plot_df["open"],
            high=plot_df["high"],
            low=plot_df["low"],
            close=plot_df["close"],
            name=selected,
            increasing_line_color="#34D399",
            decreasing_line_color="#F87171",
        )
    )
    fig.add_trace(go.Scatter(x=plot_df["timestamp"], y=plot_df["ema20"], name="EMA 20", line=dict(color="#2DD4BF", width=1.5)))
    fig.add_trace(go.Scatter(x=plot_df["timestamp"], y=plot_df["ema50"], name="EMA 50", line=dict(color="#60A5FA", width=1.5)))
    fig.add_trace(go.Scatter(x=plot_df["timestamp"], y=plot_df["ema200"], name="EMA 200", line=dict(color="#FBBF24", width=1.8)))

    shocks = plot_df[plot_df["is_shock_anomaly"] == True]  # noqa: E712
    if not shocks.empty:
        fig.add_trace(
            go.Scatter(
                x=shocks["timestamp"],
                y=shocks["high"],
                mode="markers",
                name="Choque IsolationForest",
                marker=dict(color="#FB923C", size=9, symbol="triangle-down"),
            )
        )

    fig.update_layout(
        template="plotly_dark",
        height=440,
        margin=dict(l=10, r=10, t=25, b=10),
        xaxis_rangeslider_visible=False,
        paper_bgcolor="#0B1120",
        plot_bgcolor="#111827",
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
    )
    st.plotly_chart(fig, use_container_width=True)

    st.markdown("#### Score de Anomalia (`IsolationForest`) — últimos 180 candles")
    anom_fig = go.Figure()
    anom_fig.add_trace(
        go.Bar(
            x=plot_df["timestamp"],
            y=plot_df["anomaly_score_0_100"],
            marker_color=["#F87171" if s else ("#FBBF24" if a else "#2DD4BF") for s, a in zip(plot_df["is_shock_anomaly"], plot_df["is_anomaly"])],
            name="Score anomalia",
        )
    )
    anom_fig.update_layout(
        template="plotly_dark",
        height=210,
        margin=dict(l=10, r=10, t=10, b=10),
        paper_bgcolor="#0B1120",
        plot_bgcolor="#111827",
        yaxis_title="0–100",
    )
    st.plotly_chart(anom_fig, use_container_width=True)

    st.divider()
    st.markdown("#### Calculadora Anti-Ruína (Tamanho de Posição)")
    cc1, cc2, cc3 = st.columns(3)
    calc_equity = cc1.number_input("Banca (USD)", min_value=50.0, value=float(equity_usd), step=100.0, key="calc_eq")
    calc_risk = cc2.number_input("Risco por trade (%)", min_value=0.1, max_value=3.0, value=float(risk_pct), step=0.1, key="calc_risk")
    calc_sl = cc3.number_input("Stop-Loss (pips)", min_value=2.0, value=max(5.0, round(float(row["sl_pips"]), 1)), step=1.0, key="calc_sl")

    sizing = calculate_position_size(calc_equity, calc_risk, calc_sl, selected, float(row["price"]))
    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Risco máximo em USD", format_usd(sizing["risk_usd"]))
    m2.metric("Tamanho em unidades", f"{sizing['units']:,.0f}")
    m3.metric("Micro-lotes (0.01)", f"{sizing['micro_lots']:.2f}")
    m4.metric("Preço atual", format_fx_price(row["price"], selected))
