# Radar Quant Forex (Capital.com)

Dashboard quantitativo, simulador de backtest causal e **bot automatizado** em Python + Streamlit para o mercado **Forex**, inspirado na arquitetura do `PYTHON_HYPERLIQUID`, com integração à **API REST da Capital.com** (Demo e Real) e **proteções anti-ruína**.

## Principais recursos

- **Radar de oportunidades:** monitora 10 pares líquidos (`EURUSD`, `GBPUSD`, `USDJPY`, `USDCHF`, `AUDUSD`, `USDCAD`, `NZDUSD`, `EURJPY`, `GBPJPY`, `EURGBP`) com score 0–100.
- **IsolationForest adaptado para Forex:** usa *features* relativas (`retorno/ATR`, `range/ATR`, distância até `EMA20` e atividade relativa), bloqueando **choques extremos (3% piores, ex.: NFP/FOMC/CPI)** e pontuando anomalias saudáveis.
- **Travas Anti-Ruína:**
  - Risco fixo por operação (`0.5%` do capital por padrão) com cálculo automático de tamanho de lote.
  - Stop-Loss obrigatório (`1.5 × ATR`) e Take-Profit mínimo `1:2`.
  - Filtro de **sessão líquida UTC** (Londres / Nova York) e proteção contra gap de fim de semana.
  - Filtro de **spread** (máximo em pips e máximo `25%` do ATR).
  - Filtro de **correlação cambial** (evita duplicar risco na mesma moeda).
  - **Kill Switch automático** por perda diária (`-2%`), *max drawdown* (`-8%`) ou sequência de perdas (`3` seguidas).
- **Três modos de execução:**
  - `DRY_RUN`: simulação local em SQLite (`data/forex_bot.db`), sem risco.
  - `DEMO`: execução real na conta **Capital.com Demo**.
  - `LIVE`: execução na conta **Capital.com Real** (somente após validar em `DEMO`).
- **Backtest causal (60d+):** descontando *spread* real em cada trade e comparando desempenho com/sem filtros.

## Como executar

No PowerShell (Windows):

```powershell
.venv\Scripts\Activate.ps1
streamlit run app.py
```

Para executar o bot via terminal (pausado e em `DRY_RUN` por padrão):

```powershell
# Um único ciclo
python bot.py --once

# Loop contínuo ligando a chave mestre
python bot.py --enable
```

## Conectar sua conta Capital.com

1. Copie `.env.example` para `.env`.
2. No painel da Capital.com, vá em **Configurações → API integrations** e gere sua **API Key**.
3. Preencha `CAPITAL_API_KEY`, `CAPITAL_IDENTIFIER` e `CAPITAL_PASSWORD` no `.env`.
4. Comece sempre com `CAPITAL_ENV=demo` e `TRADING_MODE=DEMO`.

*(Sem credenciais no `.env`, o web app funciona automaticamente com dados públicos do Yahoo Finance e simulação `DRY_RUN`.)*

## Deploy na nuvem (Streamlit Cloud + Supabase + GitHub Actions)

1. **Supabase (PostgreSQL):**
   - Crie um projeto gratuito em https://supabase.com e copie a string **Session pooler** (`postgresql://...`).
   - As tabelas (`bot_state`, `positions`, `pending_entries`, `bot_logs`) são criadas automaticamente na primeira execução.
   - Sem `DATABASE_URL`, o sistema usa SQLite local (`data/forex_bot.db`).
2. **Streamlit Community Cloud:**
   - Conecte o repositório `Prog-LucasAlves/PYTHON_FOREX`, branch `main`, arquivo principal `app.py` (Python 3.13).
   - Em **Settings → Secrets**, cole o conteúdo baseado em [.streamlit/secrets.toml.example](.streamlit/secrets.toml.example) (`[login]`, `[database]` e opcionalmente `[capital]`).
3. **GitHub Actions (bot 24/7 a cada 5 min):**
   - Em **Settings → Secrets and variables → Actions** do repositório, adicione `DATABASE_URL` (e opcionalmente `CAPITAL_API_KEY`, `CAPITAL_IDENTIFIER`, `CAPITAL_PASSWORD`, `CAPITAL_ENV`, `TRADING_MODE`).
   - O workflow [.github/workflows/bot.yml](.github/workflows/bot.yml) executa `python bot.py --once` a cada 5 minutos.

## Aviso de risco

Nenhuma estratégia em Forex garante lucro. Este projeto tem finalidade educacional e analítica e não constitui recomendação financeira. Nunca opere dinheiro real antes de validar com consistência em simulação e na conta Demo.
