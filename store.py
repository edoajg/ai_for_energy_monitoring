#!/usr/bin/env python3
"""
Capa de almacenamiento: una time-series simple sobre SQLite.

En el lab hace de stand-in del EMS On-Premises (que en producción tendría su propia
base de datos histórica). SQLite es cero-configuración y soporta lectura/escritura
concurrente entre procesos vía modo WAL: el ingestor escribe, el MCP server lee.
"""
import json
import sqlite3

SCHEMA = """
CREATE TABLE IF NOT EXISTS readings (
    ts         REAL    NOT NULL,   -- epoch (s), para rangos rápidos
    iso        TEXT    NOT NULL,
    equipo     TEXT    NOT NULL,
    sector     TEXT,
    unit_id    INTEGER,
    p_kw       REAL,
    q_kvar     REAL,
    pf         REAL,
    i_thd_pct  REAL,
    i_h3_pct   REAL,
    energy_kwh REAL,
    raw        TEXT                -- JSON completo por si falta alguna variable arriba
);
CREATE INDEX IF NOT EXISTS idx_ts ON readings(ts);
CREATE INDEX IF NOT EXISTS idx_equipo_ts ON readings(equipo, ts);
"""

_COLS = ["ts", "iso", "equipo", "sector", "unit_id",
         "p_kw", "q_kvar", "pf", "i_thd_pct", "i_h3_pct", "energy_kwh", "raw"]


def connect(db_path):
    conn = sqlite3.connect(db_path, timeout=5.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=5000")
    return conn


def init(db_path):
    conn = connect(db_path)
    conn.executescript(SCHEMA)
    conn.commit()
    conn.close()


def insert(conn, ts, payload):
    """payload = dict del JSON publicado por el bridge."""
    row = {
        "ts": ts,
        "iso": payload.get("ts"),
        "equipo": payload.get("equipo"),
        "sector": payload.get("sector"),
        "unit_id": payload.get("unit_id"),
        "p_kw": payload.get("p_kw"),
        "q_kvar": payload.get("q_kvar"),
        "pf": payload.get("pf"),
        "i_thd_pct": payload.get("i_thd_pct"),
        "i_h3_pct": payload.get("i_h3_pct"),
        "energy_kwh": payload.get("energy_kwh"),
        "raw": json.dumps(payload, ensure_ascii=False),
    }
    conn.execute(
        f"INSERT INTO readings ({','.join(_COLS)}) "
        f"VALUES ({','.join('?' for _ in _COLS)})",
        [row[c] for c in _COLS],
    )
    conn.commit()
