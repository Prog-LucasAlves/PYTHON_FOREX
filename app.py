from __future__ import annotations

import hashlib
import hmac

from dotenv import load_dotenv
import streamlit as st

from src.views.alerts_view import render_alerts_tab
from src.views.backtest_view import render_backtest_tab
from src.views.bot_view import render_bot_tab
from src.views.common import load_forex_radar
from src.views.deep_view import render_deep_tab
from src.views.radar_view import render_radar_tab
from src.views.setups_view import render_setups_tab

load_dotenv()

st.set_page_config(
    page_title="Radar Quant Forex · Capital.com",
    page_icon=":material/currency_exchange:",
    layout="wide",
)


def _get_login_config() -> dict[str, str] | None:
    try:
        section = st.secrets["login"]
    except Exception:
        return None
    username = str(section.get("username", "")).strip()
    has_password = bool(str(section.get("password", "")))
    has_hash = bool(str(section.get("password_hash", "")).strip())
    if not username or (not has_password and not has_hash):
        return None
    return {
        "username": username,
        "password": str(section.get("password", "")),
        "password_hash": str(section.get("password_hash", "")).strip().lower(),
    }


def _verify_credentials(username: str, password: str, config: dict[str, str]) -> bool:
    user_ok = hmac.compare_digest(username.strip(), config["username"])
    if config.get("password_hash"):
        candidate_hash = hashlib.sha256(password.encode("utf-8")).hexdigest()
        pass_ok = hmac.compare_digest(candidate_hash, config["password_hash"])
    else:
        pass_ok = hmac.compare_digest(password, config["password"])
    return user_ok and pass_ok


def _render_auth_gate() -> None:
    config = _get_login_config()
    if config is None:
        return
    if not st.session_state.get("authenticated", False):
        _, center_col, _ = st.columns([1, 1.4, 1])
        with center_col:
            st.space("large")
            with st.card(
                "Radar Quant Forex",
                icon=":material/lock:",
                caption="Acesso restrito — informe seu usuário e senha",
            ):
                with st.form("login_form"):
                    username_input = st.text_input("Usuário", key="login_username", autocomplete="username")
                    password_input = st.text_input("Senha", type="password", key="login_password", autocomplete="current-password")
                    submitted = st.form_submit_button("Entrar", type="primary", icon=":material/login:", width="stretch")
                if submitted:
                    if _verify_credentials(username_input, password_input, config):
                        st.session_state["authenticated"] = True
                        st.session_state["auth_user"] = username_input.strip()
                        st.rerun()
                    else:
                        st.error("Usuário ou senha inválidos.", title="Falha no login")
        st.stop()


_render_auth_gate()

with st.sidebar:
    st.header("Configurações", divider=True)
    if _get_login_config() is not None and st.session_state.get("authenticated", False):
        st.caption(f"Conectado como **{st.session_state.get('auth_user', '')}**")
        if st.button("Sair", icon=":material/logout:", width="stretch", key="logout_btn"):
            st.session_state["authenticated"] = False
            st.session_state.pop("auth_user", None)
            st.rerun()
    else:
        st.caption("Login inativo neste ambiente (configure [login] em Secrets para ativar).")

    if st.button("Atualizar dados agora", icon=":material/refresh:", width="stretch", key="refresh_btn"):
        st.cache_data.clear()
        st.rerun()

    st.subheader("Ambiente & Timeframe")
    env = st.selectbox("Ambiente Capital.com", ["demo", "live"], index=0, key="fx_env")
    interval = st.selectbox("Timeframe de análise", ["1h", "4h", "15m"], index=0, key="fx_interval")

    st.subheader("Gestão Anti-Ruína")
    equity_usd = st.number_input("Capital base (USD)", min_value=50.0, value=1000.0, step=100.0, key="fx_equity")
    risk_pct = st.number_input("Risco por trade (%)", min_value=0.1, max_value=2.0, value=0.5, step=0.1, key="fx_risk")
    max_spread_pips = st.number_input("Spread máximo (pips)", min_value=0.5, max_value=10.0, value=2.5, step=0.1, key="fx_spread")
    min_er = st.number_input("Kaufman ER mínimo", min_value=0.1, max_value=0.6, value=0.25, step=0.05, key="fx_er")

    with st.expander("Como ler os indicadores"):
        st.markdown(
            "- **IsolationForest (IA local)**: treinado com *features* relativas "
            "(retorno/ATR, range/ATR, distância da EMA20 e atividade relativa). "
            "Bloqueia os **3% extremos (choque/notícia)** e pontua anomalias saudáveis.\n"
            "- **Sessão líquida (UTC)**: opera apenas em Londres e Nova York, evitando "
            "rollover e baixa liquidez.\n"
            "- **Kaufman ER**: filtra mercado lateral ('serrote').\n"
            "- **Risco fixo (0.5%)**: calcula o tamanho do lote automaticamente a partir do Stop-Loss."
        )

st.title("Radar Quant Forex", icon=":material/currency_exchange:", anchor=False)

with st.spinner("Escaneando pares Forex e rodando IsolationForest..."):
    radar_df, updated_at, source_label = load_forex_radar(
        env=env,
        interval=interval,
        equity_usd=equity_usd,
        risk_pct=risk_pct,
        max_spread_pips=max_spread_pips,
        min_er=min_er,
    )

st.caption(f"Fonte: {source_label} · Timeframe: {interval} · Atualizado em {updated_at} · Cache de 120s")

if radar_df.empty:
    st.error("Não foi possível carregar dados Forex no momento. Verifique sua conexão e tente atualizar.")
    st.stop()

approved_count = int((radar_df["approved"] == True).sum())  # noqa: E712
anomaly_count = int((radar_df["is_anomaly"] == True).sum())  # noqa: E712
shock_count = int((radar_df["is_shock_anomaly"] == True).sum())  # noqa: E712
session_liquid = bool(radar_df.iloc[0]["session_liquid"])
session_name = str(radar_df.iloc[0]["session_name"])

k1, k2, k3, k4 = st.columns(4)
k1.metric("Pares monitorados", f"{len(radar_df)}", delta=f"{approved_count} setup(s) aprovado(s)", delta_color="off", border=True)
k2.metric("Janela Forex (UTC)", "Líquida" if session_liquid else "Pausada", delta=session_name, delta_color="normal" if session_liquid else "off", border=True)
k3.metric("Anomalias (IA)", f"{anomaly_count}", delta=f"{shock_count} choque(s) bloqueado(s)", delta_color="inverse" if shock_count > 0 else "off", border=True)
k4.metric("Risco/trade padrão", f"{risk_pct:.1f}%", delta=f"${equity_usd * risk_pct / 100.0:.2f} máx./stop", delta_color="off", border=True)

tab_radar, tab_setups, tab_deep, tab_alerts, tab_bot, tab_backtest = st.tabs(
    [
        ":material/table_chart: Radar de oportunidades",
        ":material/verified: Melhores setups",
        ":material/monitoring: Análise profunda & regime (IA)",
        ":material/shield: Alertas & anti-ruína",
        ":material/smart_toy: Bot & operações",
        ":material/science: Backtest (60d)",
    ],
    key="fx_main_tabs",
)

with tab_radar:
    render_radar_tab(radar_df)

with tab_setups:
    render_setups_tab(radar_df)

with tab_deep:
    render_deep_tab(radar_df, env=env, interval=interval, equity_usd=equity_usd, risk_pct=risk_pct)

with tab_alerts:
    render_alerts_tab(radar_df)

with tab_bot:
    render_bot_tab(equity_usd=equity_usd, risk_pct=risk_pct, max_spread_pips=max_spread_pips)

with tab_backtest:
    render_backtest_tab(radar_df, env=env, equity_usd=equity_usd, risk_pct=risk_pct)
