from __future__ import annotations

import pandas as pd
import streamlit as st

from src.formatters import format_fx_price


def render_radar_tab(df: pd.DataFrame) -> None:
    st.subheader("Radar de oportunidades Forex", divider=True)
    st.caption(
        "Ranking quantitativo (0–100) combinando alinhamento de EMAs, Efficiency Ratio de Kaufman, "
        "custo de spread vs ATR, janela de sessão líquida e IsolationForest (anomalias relativas)."
    )

    display_rows = []
    for _, row in df.iterrows():
        pair = str(row["pair"])
        status = "APROVADO" if bool(row["approved"]) else ("CHOQUE IA" if bool(row["is_shock_anomaly"]) else "BLOQUEADO")
        display_rows.append(
            {
                "Par": pair,
                "Grupo": row["group"],
                "Score": float(row["score"]),
                "Sinal": row["action"],
                "Status": status,
                "Preço": format_fx_price(row["price"], pair),
                "Var. 24h (%)": round(float(row["pct_24h"]), 2),
                "Spread (pips)": round(float(row["spread_pips"]), 1),
                "ATR (pips)": round(float(row["atr_pips"]), 1),
                "Spread/ATR (%)": round(float(row["spread_atr_pct"]), 1),
                "RSI 14": round(float(row["rsi14"]), 1),
                "Kaufman ER": round(float(row["kaufman_er"]), 2),
                "Regime": row["regime"],
                "Sessão": row["session_name"],
                "Anomalia IA": "Choque!" if bool(row["is_shock_anomaly"]) else ("Sim" if bool(row["is_anomaly"]) else "Não"),
            }
        )

    table_df = pd.DataFrame(display_rows)
    st.dataframe(
        table_df,
        hide_index=True,
        width="stretch",
        column_config={
            "Score": st.column_config.ProgressColumn("Score quant", min_value=0, max_value=100, format="%.0f"),
            "Var. 24h (%)": st.column_config.NumberColumn("Var. 24h (%)", format="%+.2f%%"),
            "Spread (pips)": st.column_config.NumberColumn("Spread", format="%.1f pips"),
            "ATR (pips)": st.column_config.NumberColumn("ATR 14", format="%.1f pips"),
            "Spread/ATR (%)": st.column_config.NumberColumn("Spread/ATR", format="%.1f%%"),
        },
    )
