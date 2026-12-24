from __future__ import annotations

import pandas as pd
import streamlit as st

from src.formatters import format_fx_price, format_usd


def render_setups_tab(df: pd.DataFrame) -> None:
    st.subheader("Melhores setups aprovados (com travas anti-ruína)", divider=True)

    approved_df = df[df["approved"] == True].copy()  # noqa: E712
    if approved_df.empty:
        st.info(
            "Nenhum par passou simultaneamente por todos os filtros anti-ruína neste momento "
            "(tendência + gatilho + sessão líquida + spread + sem choque IsolationForest).",
            title="Aguardando cenário limpo",
        )
    else:
        for _, row in approved_df.iterrows():
            pair = str(row["pair"])
            direction = str(row["action"])
            badge = "🟢 COMPRA" if direction == "BUY" else "🔴 VENDA"
            with st.container(border=True):
                cols = st.columns([1.4, 1, 1, 1, 1, 1.2])
                cols[0].markdown(f"### {pair} · {badge}\n**{row['setup_type']}** · Score `{row['score']:.0f}`")
                cols[1].metric("Entrada", format_fx_price(row["entry"], pair))
                cols[2].metric("Stop-Loss", format_fx_price(row["stop_loss"], pair), delta=f"-{row['sl_pips']:.1f} pips", delta_color="off")
                cols[3].metric("Take-Profit", format_fx_price(row["take_profit"], pair), delta=f"+{row['tp_pips']:.1f} pips", delta_color="off")
                cols[4].metric("Risco (USD)", format_usd(row["risk_usd"]), delta=f"R:R 1:{row['rr_ratio']:.1f}", delta_color="off")
                cols[5].metric("Tamanho", f"{row['micro_lots']:.2f} micro", delta=f"{row['units']:.0f} unid.", delta_color="off")

    st.markdown("#### Por que os demais pares foram bloqueados?")
    blocked_df = df[df["approved"] == False].copy()  # noqa: E712
    rows = []
    for _, row in blocked_df.iterrows():
        reasons = row["block_reasons"] if isinstance(row["block_reasons"], list) else []
        rows.append(
            {
                "Par": row["pair"],
                "Score": row["score"],
                "Sinal bruto": row["action"],
                "Regime": row["regime"],
                "Motivo(s) do bloqueio": " · ".join(reasons) if reasons else "Sem gatilho",
            }
        )
    if rows:
        st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")
