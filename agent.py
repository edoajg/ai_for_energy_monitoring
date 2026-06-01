#!/usr/bin/env python3
"""
Agente del copiloto: corre el loop de tool-use de Claude contra las herramientas
de tools.py. Es transporte-agnóstico — lo llama el webhook de WhatsApp, pero podrías
llamarlo desde una consola, voz, etc.

Reusa EXACTAMENTE las mismas funciones que expone el MCP server. Acá las surface vía
la Messages API de Anthropic en vez de MCP, porque el copiloto y los datos viven en
el mismo proceso Python (más simple y robusto que un cliente MCP por stdio).
"""
import json
import os

import yaml
from dotenv import load_dotenv

import tools

load_dotenv()  # carga ANTHROPIC_API_KEY y demás del .env al entorno

CONFIG_PATH = os.environ.get("AI_LAYER_CONFIG",
                             os.path.join(os.path.dirname(__file__), "config.yaml"))
with open(CONFIG_PATH, encoding="utf-8") as fp:
    _cfg = yaml.safe_load(fp)

DB = _cfg["store"]["db_path"]
PLANT = _cfg["plant"]["name"]
TH = _cfg["alert"]["i_h3_pct_threshold"]
PF_MIN = _cfg["alert"]["pf_min"]
BUCKET = _cfg["alert"]["bucket_s"]
MODEL = _cfg["anthropic"]["model"]
MAX_TOKENS = _cfg["anthropic"]["max_tokens"]

SYSTEM = (
    "Sos el copiloto energético de la planta. Respondés en español, claro y conciso "
    "(es WhatsApp: 2-5 frases). Usás SIEMPRE las herramientas para fundamentar lo que "
    "decís con datos reales — nunca inventes números. Cuando reportes un peak, una "
    "alarma o un consumo, explicá la CAUSA, no solo el dato. Si la herramienta avisa "
    "que faltan datos, decílo con honestidad."
)

# Esquema de herramientas para la Messages API (espeja tools.py / el MCP server)
TOOLS = [
    {
        "name": "resumen_actual",
        "description": "Estado eléctrico más reciente de cada equipo + demanda total actual de la planta.",
        "input_schema": {"type": "object", "properties": {}},
    },
    {
        "name": "consumo",
        "description": "Energía (kWh) y potencia media/máx en una ventana. equipo vacío = toda la planta.",
        "input_schema": {
            "type": "object",
            "properties": {
                "equipo": {"type": "string", "description": "id del equipo, ej 'chiller_01'. Vacío = toda la planta."},
                "horas": {"type": "number", "description": "ventana hacia atrás en horas (default 24)."},
            },
        },
    },
    {
        "name": "peak_demanda",
        "description": "Peak de demanda total de la planta en la ventana, con desglose por equipo (la causa).",
        "input_schema": {
            "type": "object",
            "properties": {"horas": {"type": "number", "description": "ventana en horas (default 24)."}},
        },
    },
    {
        "name": "alarmas",
        "description": "Alarmas activas: deriva del 3er armónico (degradación) y bajo factor de potencia.",
        "input_schema": {"type": "object", "properties": {}},
    },
    {
        "name": "armonicos",
        "description": "Tendencia del 3er armónico de un equipo: valor, pendiente %/h y proyección a falla.",
        "input_schema": {
            "type": "object",
            "properties": {
                "equipo": {"type": "string", "description": "id del equipo."},
                "horas": {"type": "number", "description": "ventana en horas (default 1)."},
            },
            "required": ["equipo"],
        },
    },
    {
        "name": "pronostico_peak",
        "description": "Proyección de la demanda total de planta a N minutos (naive).",
        "input_schema": {
            "type": "object",
            "properties": {"horizonte_min": {"type": "number", "description": "horizonte en minutos (default 30)."}},
        },
    },
]


def dispatch(name, args):
    """Mapea el nombre de herramienta a la función de tools.py."""
    args = args or {}
    if name == "resumen_actual":
        return tools.resumen_actual(DB, PLANT)
    if name == "consumo":
        return tools.get_consumo(DB, args.get("equipo", ""), args.get("horas", 24.0))
    if name == "peak_demanda":
        return tools.get_peak(DB, args.get("horas", 24.0), BUCKET)
    if name == "alarmas":
        return tools.get_alarmas(DB, TH, PF_MIN)
    if name == "armonicos":
        return tools.get_armonicos(DB, args.get("equipo"), args.get("horas", 1.0))
    if name == "pronostico_peak":
        return tools.pronostico_peak(DB, args.get("horizonte_min", 30.0), BUCKET)
    return {"error": f"herramienta desconocida: {name}"}


def run_agent(user_text, max_turns=6):
    """Corre el loop de tool-use y devuelve la respuesta final en texto."""
    import anthropic  # import perezoso: no se necesita la API key para importar este módulo

    client = anthropic.Anthropic()  # lee ANTHROPIC_API_KEY del entorno
    messages = [{"role": "user", "content": user_text}]

    for _ in range(max_turns):
        resp = client.messages.create(
            model=MODEL, max_tokens=MAX_TOKENS, system=SYSTEM,
            tools=TOOLS, messages=messages,
        )
        if resp.stop_reason == "tool_use":
            messages.append({"role": "assistant", "content": resp.content})
            results = []
            for block in resp.content:
                if block.type == "tool_use":
                    out = dispatch(block.name, block.input)
                    results.append({
                        "type": "tool_result",
                        "tool_use_id": block.id,
                        "content": json.dumps(out, ensure_ascii=False),
                    })
            messages.append({"role": "user", "content": results})
            continue
        # respuesta final
        return "".join(b.text for b in resp.content if b.type == "text").strip()

    return "No pude resolver la consulta en los pasos disponibles. ¿La reformulás?"
