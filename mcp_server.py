#!/usr/bin/env python3
"""
MCP server de la capa AI.

Expone la time-series de la planta como HERRAMIENTAS que un LLM (Claude Desktop,
Claude Code, o tu propio agente) puede llamar en lenguaje natural. No habla MQTT:
lee la SQLite que llena el ingestor. Separar ingesta (continua) de consulta (on-demand)
es lo correcto — el LLM levanta este server cuando lo necesita.

Transporte: stdio (lo lanza el cliente MCP). Ver claude_desktop_config.example.json.
"""
import os

import yaml
from mcp.server.fastmcp import FastMCP

import tools

CONFIG_PATH = os.environ.get("AI_LAYER_CONFIG",
                             os.path.join(os.path.dirname(__file__), "config.yaml"))
with open(CONFIG_PATH, encoding="utf-8") as fp:
    cfg = yaml.safe_load(fp)

DB = cfg["store"]["db_path"]
PLANT = cfg["plant"]["name"]
TH = cfg["alert"]["i_h3_pct_threshold"]
PF_MIN = cfg["alert"]["pf_min"]
BUCKET = cfg["alert"]["bucket_s"]

mcp = FastMCP("planta-energia")


@mcp.tool()
def resumen_actual() -> dict:
    """Estado eléctrico más reciente de cada equipo de la planta: potencia, factor
    de potencia, THD y 3er armónico, más la demanda total actual."""
    return tools.resumen_actual(DB, PLANT)


@mcp.tool()
def consumo(equipo: str = "", horas: float = 24.0) -> dict:
    """Energía consumida (kWh) y potencia media/máxima en una ventana de tiempo.
    Dejá 'equipo' vacío para toda la planta, o pasá el id de un equipo (ej. 'chiller_01')."""
    return tools.get_consumo(DB, equipo, horas)


@mcp.tool()
def peak_demanda(horas: float = 24.0) -> dict:
    """Peak de demanda TOTAL de la planta en la ventana, con el desglose por equipo
    en ese instante (para identificar la causa del peak)."""
    return tools.get_peak(DB, horas, BUCKET)


@mcp.tool()
def alarmas() -> dict:
    """Alarmas activas: deriva del 3er armónico (degradación de equipos) y bajo
    factor de potencia (riesgo de cargo por reactivo)."""
    return tools.get_alarmas(DB, TH, PF_MIN)


@mcp.tool()
def armonicos(equipo: str, horas: float = 1.0) -> dict:
    """Tendencia del 3er armónico de corriente de un equipo: valor actual, pendiente
    (%/hora) y proyección a cuándo cruzaría el umbral de falla."""
    return tools.get_armonicos(DB, equipo, horas)


@mcp.tool()
def pronostico_peak(horizonte_min: float = 30.0) -> dict:
    """Pronóstico de la demanda total de planta a N minutos (extrapolación naive de la
    tendencia reciente — placeholder de un modelo entrenado)."""
    return tools.pronostico_peak(DB, horizonte_min, BUCKET)


if __name__ == "__main__":
    mcp.run()
