from __future__ import annotations

import pandas as pd
import streamlit as st


def render_alerts_tab(df: pd.DataFrame) -> None:
    st.subheader("Alertas & proteção anti-ruína", divider=True)

    shocks = df[df["is_shock_anomaly"] == True].copy()  # noqa: E712
    anomalies = df[df["is_anomaly"] == True].copy()  # noqa: E712
    high_spread = df[df["spread_atr_pct"] > 20.0].copy()
    illiquid = df[df["session_liquid"] == False].copy()  # noqa: E712

    c1, c2 = st.columns(2)
    with c1:
        st.markdown("#### Choques extremos (IsolationForest · Bloqueio)")
        if shocks.empty:
            st.success("Nenhum choque extremo (notícia/spike anormal) detectado agora.")
        else:
            st.error(f"{len(shocks)} par(es) em choque extremo — entradas bloqueadas automaticamente.")
            st.dataframe(
                shocks[["pair", "anomaly_score", "atr_pips", "regime", "session_name"]],
                hide_index=True,
                width="stretch",
            )

        st.markdown("#### Anomalias estatísticas moderadas (IA)")
        if anomalies.empty:
            st.info("Nenhuma anomalia ativa na última vela.")
        else:
            st.dataframe(
                anomalies[["pair", "action", "anomaly_score", "vol_rel", "regime"]],
                hide_index=True,
                width="stretch",
            )

    with c2:
        st.markdown("#### Spread pesado (> 20% do ATR)")
        if high_spread.empty:
            st.success("Todos os pares com spread saudável em relação à volatilidade.")
        else:
            st.dataframe(
                high_spread[["pair", "spread_pips", "atr_pips", "spread_atr_pct"]],
                hide_index=True,
                width="stretch",
            )

        st.markdown("#### Pares fora de janela líquida (UTC)")
        if illiquid.empty:
            st.success("Janela de sessão líquida ativa (Londres / Nova York).")
        else:
            st.warning("Fora da janela ideal (Ásia/Rollover/Pré-gap). Novas entradas são pausadas por padrão.")
            st.caption(f"Sessão atual detectada: **{illiquid.iloc[0]['session_name']}**")

    st.divider()
    st.markdown("#### Regras de ouro para evitar a ruína no Forex")
    rules = pd.DataFrame(
        [
            {"Proteção": "Risco fixo por trade", "Padrão do sistema": "0.5% do capital (máx. 1%)", "O que evita": "Quebrar conta em sequência de 5–10 stops"},
            {"Proteção": "Stop-Loss obrigatório", "Padrão do sistema": "1.5 × ATR(14) em toda ordem", "O que evita": "Segurar perda infinita esperando voltar"},
            {"Proteção": "Relação Risco/Retorno", "Padrão do sistema": "Mínimo 1:2 (TP = 3.0 × ATR)", "O que evita": "Precisar acertar >70% só para empatar"},
            {"Proteção": "Kill Switch diário", "Padrão do sistema": "-2.0% no dia trava o bot", "O que evita": "Dia de fúria / overtrading em mercado ruim"},
            {"Proteção": "Max Drawdown Guard", "Padrão do sistema": "-8.0% do topo pausa tudo", "O que evita": "Espirais de perda em mudança de regime"},
            {"Proteção": "Correlação cambial", "Padrão do sistema": "Não repete moeda base/cotada", "O que evita": "Dobrar risco no USD (ex.: EURUSD + GBPUSD)"},
            {"Proteção": "Filtro de sessão + spread", "Padrão do sistema": "Só Londres/NY e spread ≤ 25% ATR", "O que evita": "Ser estopado por alargamento de rollover"},
            {"Proteção": "Choque IsolationForest", "Padrão do sistema": "Bloqueia 3% extremos", "O que evita": "Entrar no meio de NFP/FOMC/CPI"},
        ]
    )
    st.dataframe(rules, hide_index=True, width="stretch")
