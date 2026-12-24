from __future__ import annotations

import json
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

DEFAULT_DB_PATH = "data/forex_bot.db"
PG_CONNECT_TIMEOUT_SECONDS = 15


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _get_database_url(db_path: str = DEFAULT_DB_PATH) -> str:
    if db_path != DEFAULT_DB_PATH:
        return ""
    env_url = os.getenv("DATABASE_URL", "").strip()
    if env_url.startswith(("postgres://", "postgresql://")):
        return env_url
    try:
        import streamlit as st

        secret_url = str(st.secrets["database"]["url"]).strip()
        if secret_url.startswith(("postgres://", "postgresql://")):
            return secret_url
    except Exception:
        pass
    return ""


def _is_postgres(db_path: str = DEFAULT_DB_PATH) -> bool:
    return bool(_get_database_url(db_path))


def get_storage_backend(db_path: str = DEFAULT_DB_PATH) -> str:
    return "Supabase (PostgreSQL)" if _is_postgres(db_path) else "SQLite local"


def _connect_sqlite(db_path: str = DEFAULT_DB_PATH) -> sqlite3.Connection:
    path = Path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA busy_timeout=15000;")
    return conn


def _connect_pg(db_url: str) -> Any:
    import psycopg
    from psycopg.rows import dict_row

    return psycopg.connect(
        db_url,
        row_factory=dict_row,
        connect_timeout=PG_CONNECT_TIMEOUT_SECONDS,
    )


def _adapt_sql(sql: str, is_pg: bool) -> str:
    return sql.replace("?", "%s") if is_pg else sql


def _execute(sql: str, params: tuple[Any, ...] = (), db_path: str = DEFAULT_DB_PATH) -> None:
    db_url = _get_database_url(db_path)
    if db_url:
        with _connect_pg(db_url) as conn:
            with conn.cursor() as cur:
                cur.execute(_adapt_sql(sql, True), params)
        return
    with _connect_sqlite(db_path) as conn:
        conn.execute(sql, params)


def _execute_returning_id(sql: str, params: tuple[Any, ...] = (), db_path: str = DEFAULT_DB_PATH) -> int:
    db_url = _get_database_url(db_path)
    if db_url:
        pg_sql = _adapt_sql(sql, True).rstrip().rstrip(";") + " RETURNING id"
        with _connect_pg(db_url) as conn:
            with conn.cursor() as cur:
                cur.execute(pg_sql, params)
                row = cur.fetchone()
        return int(row["id"]) if row else 0
    with _connect_sqlite(db_path) as conn:
        cur = conn.execute(sql, params)
        return int(cur.lastrowid)


def _fetch_one(sql: str, params: tuple[Any, ...] = (), db_path: str = DEFAULT_DB_PATH) -> dict[str, Any] | None:
    db_url = _get_database_url(db_path)
    if db_url:
        with _connect_pg(db_url) as conn:
            with conn.cursor() as cur:
                cur.execute(_adapt_sql(sql, True), params)
                row = cur.fetchone()
        return dict(row) if row else None
    with _connect_sqlite(db_path) as conn:
        row = conn.execute(sql, params).fetchone()
    return dict(row) if row else None


def _fetch_all(sql: str, params: tuple[Any, ...] = (), db_path: str = DEFAULT_DB_PATH) -> list[dict[str, Any]]:
    db_url = _get_database_url(db_path)
    if db_url:
        with _connect_pg(db_url) as conn:
            with conn.cursor() as cur:
                cur.execute(_adapt_sql(sql, True), params)
                rows = cur.fetchall()
        return [dict(r) for r in rows]
    with _connect_sqlite(db_path) as conn:
        rows = conn.execute(sql, params).fetchall()
    return [dict(r) for r in rows]


def init_db(db_path: str = DEFAULT_DB_PATH) -> None:
    db_url = _get_database_url(db_path)
    if db_url:
        schema_pg = """
            CREATE TABLE IF NOT EXISTS bot_state (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS positions (
                id BIGSERIAL PRIMARY KEY,
                pair TEXT NOT NULL,
                direction TEXT NOT NULL,
                mode TEXT NOT NULL,
                deal_id TEXT DEFAULT '',
                setup_type TEXT DEFAULT '',
                entry_price DOUBLE PRECISION NOT NULL,
                exit_price DOUBLE PRECISION,
                stop_loss DOUBLE PRECISION NOT NULL,
                take_profit DOUBLE PRECISION NOT NULL,
                size_units DOUBLE PRECISION NOT NULL,
                micro_lots DOUBLE PRECISION NOT NULL,
                risk_usd DOUBLE PRECISION NOT NULL,
                spread_pips DOUBLE PRECISION DEFAULT 0.0,
                pnl_usd DOUBLE PRECISION DEFAULT 0.0,
                status TEXT NOT NULL DEFAULT 'OPEN',
                close_reason TEXT DEFAULT '',
                opened_at TEXT NOT NULL,
                closed_at TEXT
            );
            CREATE TABLE IF NOT EXISTS pending_entries (
                id BIGSERIAL PRIMARY KEY,
                pair TEXT NOT NULL,
                direction TEXT NOT NULL,
                setup_type TEXT DEFAULT '',
                entry_price DOUBLE PRECISION NOT NULL,
                stop_loss DOUBLE PRECISION NOT NULL,
                take_profit DOUBLE PRECISION NOT NULL,
                sl_pips DOUBLE PRECISION NOT NULL,
                tp_pips DOUBLE PRECISION NOT NULL,
                size_units DOUBLE PRECISION NOT NULL,
                micro_lots DOUBLE PRECISION NOT NULL,
                risk_usd DOUBLE PRECISION NOT NULL,
                spread_pips DOUBLE PRECISION DEFAULT 0.0,
                score DOUBLE PRECISION DEFAULT 0.0,
                reason TEXT DEFAULT '',
                status TEXT NOT NULL DEFAULT 'PENDING',
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS bot_logs (
                id BIGSERIAL PRIMARY KEY,
                level TEXT NOT NULL,
                message TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
        """
        with _connect_pg(db_url) as conn:
            with conn.cursor() as cur:
                cur.execute(schema_pg)
    else:
        with _connect_sqlite(db_path) as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS bot_state (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS positions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    pair TEXT NOT NULL,
                    direction TEXT NOT NULL,
                    mode TEXT NOT NULL,
                    deal_id TEXT DEFAULT '',
                    setup_type TEXT DEFAULT '',
                    entry_price REAL NOT NULL,
                    exit_price REAL,
                    stop_loss REAL NOT NULL,
                    take_profit REAL NOT NULL,
                    size_units REAL NOT NULL,
                    micro_lots REAL NOT NULL,
                    risk_usd REAL NOT NULL,
                    spread_pips REAL DEFAULT 0.0,
                    pnl_usd REAL DEFAULT 0.0,
                    status TEXT NOT NULL DEFAULT 'OPEN',
                    close_reason TEXT DEFAULT '',
                    opened_at TEXT NOT NULL,
                    closed_at TEXT
                );
                CREATE TABLE IF NOT EXISTS pending_entries (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    pair TEXT NOT NULL,
                    direction TEXT NOT NULL,
                    setup_type TEXT DEFAULT '',
                    entry_price REAL NOT NULL,
                    stop_loss REAL NOT NULL,
                    take_profit REAL NOT NULL,
                    sl_pips REAL NOT NULL,
                    tp_pips REAL NOT NULL,
                    size_units REAL NOT NULL,
                    micro_lots REAL NOT NULL,
                    risk_usd REAL NOT NULL,
                    spread_pips REAL DEFAULT 0.0,
                    score REAL DEFAULT 0.0,
                    reason TEXT DEFAULT '',
                    status TEXT NOT NULL DEFAULT 'PENDING',
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS bot_logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    level TEXT NOT NULL,
                    message TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                """
            )

    defaults = {
        "bot_enabled": "0",
        "trading_mode": "DRY_RUN",
        "kill_switch": "0",
        "kill_switch_reason": "",
        "peak_equity_usd": "1000.0",
        "consecutive_losses": "0",
    }
    now = _utc_now()
    for key, value in defaults.items():
        if _is_postgres(db_path):
            _execute(
                "INSERT INTO bot_state (key, value, updated_at) VALUES (?, ?, ?) ON CONFLICT (key) DO NOTHING",
                (key, value, now),
                db_path,
            )
        else:
            _execute(
                "INSERT OR IGNORE INTO bot_state (key, value, updated_at) VALUES (?, ?, ?)",
                (key, value, now),
                db_path,
            )


def get_state(key: str, default: str = "", db_path: str = DEFAULT_DB_PATH) -> str:
    init_db(db_path)
    row = _fetch_one("SELECT value FROM bot_state WHERE key = ?", (key,), db_path)
    return str(row["value"]) if row else default


def set_state(key: str, value: str, db_path: str = DEFAULT_DB_PATH) -> None:
    init_db(db_path)
    _execute(
        """
        INSERT INTO bot_state (key, value, updated_at)
        VALUES (?, ?, ?)
        ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at
        """,
        (key, str(value), _utc_now()),
        db_path,
    )


def log_event(level: str, message: str, db_path: str = DEFAULT_DB_PATH) -> None:
    init_db(db_path)
    _execute(
        "INSERT INTO bot_logs (level, message, created_at) VALUES (?, ?, ?)",
        (level.upper(), message, _utc_now()),
        db_path,
    )


def is_bot_enabled(db_path: str = DEFAULT_DB_PATH) -> bool:
    return get_state("bot_enabled", "0", db_path) == "1"


def set_bot_enabled(enabled: bool, db_path: str = DEFAULT_DB_PATH) -> None:
    set_state("bot_enabled", "1" if enabled else "0", db_path)
    log_event("INFO", f"Chave mestre {'LIGADA' if enabled else 'DESLIGADA'}.", db_path)


def get_trading_mode(db_path: str = DEFAULT_DB_PATH) -> str:
    mode = get_state("trading_mode", "DRY_RUN", db_path).upper()
    return mode if mode in {"DRY_RUN", "DEMO", "LIVE"} else "DRY_RUN"


def set_trading_mode(mode: str, db_path: str = DEFAULT_DB_PATH) -> None:
    clean = mode.upper()
    if clean not in {"DRY_RUN", "DEMO", "LIVE"}:
        raise ValueError(f"Modo inválido: {mode}")
    set_state("trading_mode", clean, db_path)
    log_event("INFO", f"Modo de operação alterado para {clean}.", db_path)


def is_kill_switch_active(db_path: str = DEFAULT_DB_PATH) -> tuple[bool, str]:
    active = get_state("kill_switch", "0", db_path) == "1"
    reason = get_state("kill_switch_reason", "", db_path)
    return active, reason


def trigger_kill_switch(reason: str, db_path: str = DEFAULT_DB_PATH) -> None:
    set_state("kill_switch", "1", db_path)
    set_state("kill_switch_reason", reason, db_path)
    set_state("bot_enabled", "0", db_path)
    log_event("ERROR", f"KILL SWITCH acionado: {reason}", db_path)


def reset_kill_switch(db_path: str = DEFAULT_DB_PATH) -> None:
    set_state("kill_switch", "0", db_path)
    set_state("kill_switch_reason", "", db_path)
    set_state("consecutive_losses", "0", db_path)
    log_event("INFO", "Kill switch resetado manualmente pelo operador.", db_path)


def get_bot_settings(db_path: str = DEFAULT_DB_PATH) -> dict[str, Any]:
    raw = get_state("bot_settings_json", "{}", db_path)
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return {}


def save_bot_settings(settings: dict[str, Any], db_path: str = DEFAULT_DB_PATH) -> None:
    set_state("bot_settings_json", json.dumps(settings), db_path)
    log_event("INFO", "Parâmetros de risco atualizados.", db_path)


def insert_position(data: dict[str, Any], db_path: str = DEFAULT_DB_PATH) -> int:
    init_db(db_path)
    return _execute_returning_id(
        """
        INSERT INTO positions (
            pair, direction, mode, deal_id, setup_type,
            entry_price, stop_loss, take_profit,
            size_units, micro_lots, risk_usd, spread_pips,
            status, opened_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'OPEN', ?)
        """,
        (
            data["pair"],
            data["direction"],
            data["mode"],
            data.get("deal_id", ""),
            data.get("setup_type", ""),
            float(data["entry_price"]),
            float(data["stop_loss"]),
            float(data["take_profit"]),
            float(data["size_units"]),
            float(data["micro_lots"]),
            float(data["risk_usd"]),
            float(data.get("spread_pips", 0.0)),
            _utc_now(),
        ),
        db_path,
    )


def close_position_record(
    pos_id: int,
    exit_price: float,
    pnl_usd: float,
    reason: str,
    db_path: str = DEFAULT_DB_PATH,
) -> None:
    init_db(db_path)
    _execute(
        """
        UPDATE positions
        SET exit_price = ?, pnl_usd = ?, status = 'CLOSED', close_reason = ?, closed_at = ?
        WHERE id = ?
        """,
        (float(exit_price), float(pnl_usd), reason, _utc_now(), int(pos_id)),
        db_path,
    )
    if pnl_usd < 0:
        losses = int(get_state("consecutive_losses", "0", db_path)) + 1
        set_state("consecutive_losses", str(losses), db_path)
    else:
        set_state("consecutive_losses", "0", db_path)


def list_positions(status: str | None = None, limit: int = 100, db_path: str = DEFAULT_DB_PATH) -> list[dict[str, Any]]:
    init_db(db_path)
    if status:
        return _fetch_all(
            "SELECT * FROM positions WHERE status = ? ORDER BY id DESC LIMIT ?",
            (status.upper(), int(limit)),
            db_path,
        )
    return _fetch_all(
        "SELECT * FROM positions ORDER BY id DESC LIMIT ?",
        (int(limit),),
        db_path,
    )


def get_daily_pnl_usd(db_path: str = DEFAULT_DB_PATH) -> float:
    init_db(db_path)
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    row = _fetch_one(
        "SELECT COALESCE(SUM(pnl_usd), 0.0) AS total FROM positions WHERE status = 'CLOSED' AND closed_at LIKE ?",
        (f"{today}%",),
        db_path,
    )
    return float(row["total"]) if row else 0.0


def get_total_realized_pnl_usd(db_path: str = DEFAULT_DB_PATH) -> float:
    init_db(db_path)
    row = _fetch_one(
        "SELECT COALESCE(SUM(pnl_usd), 0.0) AS total FROM positions WHERE status = 'CLOSED'",
        (),
        db_path,
    )
    return float(row["total"]) if row else 0.0


def enqueue_pending_entry(signal: dict[str, Any], db_path: str = DEFAULT_DB_PATH) -> int | None:
    init_db(db_path)
    exists = _fetch_one(
        "SELECT id FROM pending_entries WHERE pair = ? AND status = 'PENDING'",
        (signal["pair"],),
        db_path,
    )
    if exists:
        return None
    return _execute_returning_id(
        """
        INSERT INTO pending_entries (
            pair, direction, setup_type, entry_price, stop_loss, take_profit,
            sl_pips, tp_pips, size_units, micro_lots, risk_usd, spread_pips,
            score, reason, status, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'PENDING', ?)
        """,
        (
            signal["pair"],
            signal["action"],
            signal.get("setup_type", ""),
            float(signal["entry"]),
            float(signal["stop_loss"]),
            float(signal["take_profit"]),
            float(signal["sl_pips"]),
            float(signal["tp_pips"]),
            float(signal["units"]),
            float(signal["micro_lots"]),
            float(signal["risk_usd"]),
            float(signal["spread_pips"]),
            float(signal["score"]),
            signal.get("setup_type", ""),
            _utc_now(),
        ),
        db_path,
    )


def list_pending_entries(db_path: str = DEFAULT_DB_PATH) -> list[dict[str, Any]]:
    init_db(db_path)
    return _fetch_all(
        "SELECT * FROM pending_entries WHERE status = 'PENDING' ORDER BY id DESC",
        (),
        db_path,
    )


def update_pending_status(entry_id: int, status: str, db_path: str = DEFAULT_DB_PATH) -> None:
    init_db(db_path)
    _execute(
        "UPDATE pending_entries SET status = ? WHERE id = ?",
        (status.upper(), int(entry_id)),
        db_path,
    )


def list_logs(limit: int = 80, db_path: str = DEFAULT_DB_PATH) -> list[dict[str, Any]]:
    init_db(db_path)
    return _fetch_all(
        "SELECT * FROM bot_logs ORDER BY id DESC LIMIT ?",
        (int(limit),),
        db_path,
    )
