from __future__ import annotations

from typing import Any

from src.capital_client import CapitalClient, load_capital_credentials


def execute_entry(
    pair: str,
    direction: str,
    size_units: float,
    micro_lots: float,
    stop_loss: float,
    take_profit: float,
    mode: str = "DRY_RUN",
) -> dict[str, Any]:
    """Executa ordem em DRY_RUN (simulação local), DEMO ou LIVE (Capital.com)."""
    clean_mode = mode.upper()
    if clean_mode == "DRY_RUN":
        return {
            "ok": True,
            "mode": "DRY_RUN",
            "deal_id": f"SIM-{pair}-{direction}",
            "message": "Ordem simulada localmente (DRY_RUN).",
        }

    env = "live" if clean_mode == "LIVE" else "demo"
    creds = load_capital_credentials(env_override=env)
    if not creds.is_configured:
        return {
            "ok": False,
            "mode": clean_mode,
            "deal_id": "",
            "message": (
                f"Credenciais Capital.com ({env.upper()}) não configuradas no .env "
                "(CAPITAL_API_KEY, CAPITAL_IDENTIFIER, CAPITAL_PASSWORD)."
            ),
        }

    client = CapitalClient(creds)
    # Na Capital.com o tamanho mínimo varia por ativo; usamos micro_lots (mínimo 0.1 ou 1.0 conforme conta)
    capital_size = max(0.1, round(float(size_units), 0))
    resp = client.open_position(
        pair=pair,
        direction=direction,
        size=capital_size,
        stop_level=stop_loss,
        profit_level=take_profit,
    )
    deal_ref = str(resp.get("dealReference", ""))
    return {
        "ok": True,
        "mode": clean_mode,
        "deal_id": deal_ref,
        "message": f"Ordem enviada para Capital.com {env.upper()} (ref: {deal_ref}).",
    }


def execute_close(deal_id: str, mode: str = "DRY_RUN") -> dict[str, Any]:
    clean_mode = mode.upper()
    if clean_mode == "DRY_RUN" or not deal_id or deal_id.startswith("SIM-"):
        return {"ok": True, "mode": "DRY_RUN", "message": "Posição simulada encerrada."}

    env = "live" if clean_mode == "LIVE" else "demo"
    creds = load_capital_credentials(env_override=env)
    if not creds.is_configured:
        return {"ok": False, "mode": clean_mode, "message": "Credenciais Capital.com não configuradas."}

    client = CapitalClient(creds)
    client.close_position(deal_id)
    return {"ok": True, "mode": clean_mode, "message": f"Posição {deal_id} fechada na Capital.com ({env.upper()})."}
