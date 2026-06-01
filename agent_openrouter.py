#!/usr/bin/env python3
"""
Agente con backend OpenAI-compatible GENÉRICO: OpenRouter, OpenCode Zen, Ollama
(local) o cualquier otro gateway compatible con la API de OpenAI.

Drop-in de agent.py — expone el mismo run_agent(user_text). Para usarlo en el webhook,
cambiá en whatsapp_webhook.py:
    import agent
por:
    import agent_openrouter as agent

Reusa el dispatch y el system prompt de agent.py (una sola fuente de verdad para la
lógica de las herramientas). Acá solo cambia la envoltura de las tools al formato OpenAI
y el loop de tool-calls.

Agregar un gateway nuevo = agregar un bloque en llm.backends del config.yaml
(base_url + model + api_key_env). No se toca código. Elegís cuál con llm.backend
(o LLM_BACKEND=... por entorno). El mismo código sirve para evaluar modelos en la nube
y para correr local con soberanía de datos.
"""
import json
import os
import sys

import yaml
from dotenv import load_dotenv
from openai import OpenAI

import agent  # reusa agent.dispatch y agent.SYSTEM (no dispara el import de anthropic)

load_dotenv()  # carga las API keys del .env al entorno (api_key_env del backend)

CONFIG_PATH = os.environ.get("AI_LAYER_CONFIG",
                             os.path.join(os.path.dirname(__file__), "config.yaml"))
with open(CONFIG_PATH, encoding="utf-8") as fp:
    _cfg = yaml.safe_load(fp)

LLM = _cfg["llm"]
BACKEND = os.environ.get("LLM_BACKEND", LLM.get("backend", "openrouter"))
MAX_TOKENS = LLM.get("max_tokens", 1024)

# Las 6 herramientas en formato OpenAI (function calling).
# Misma semántica que el MCP server; cambia la envoltura: {"type":"function","function":{...}}
TOOLS = [
    {"type": "function", "function": {
        "name": "resumen_actual",
        "description": "Estado eléctrico más reciente de cada equipo + demanda total actual.",
        "parameters": {"type": "object", "properties": {}},
    }},
    {"type": "function", "function": {
        "name": "consumo",
        "description": "Energía (kWh) y potencia media/máx en una ventana. equipo vacío = toda la planta.",
        "parameters": {"type": "object", "properties": {
            "equipo": {"type": "string", "description": "id del equipo, ej 'chiller_01'. Vacío = toda la planta."},
            "horas": {"type": "number", "description": "ventana hacia atrás en horas (default 24)."},
        }},
    }},
    {"type": "function", "function": {
        "name": "peak_demanda",
        "description": "Peak de demanda total de la planta en la ventana, con desglose por equipo (la causa).",
        "parameters": {"type": "object", "properties": {
            "horas": {"type": "number", "description": "ventana en horas (default 24)."},
        }},
    }},
    {"type": "function", "function": {
        "name": "alarmas",
        "description": "Alarmas activas: deriva del 3er armónico (degradación) y bajo factor de potencia.",
        "parameters": {"type": "object", "properties": {}},
    }},
    {"type": "function", "function": {
        "name": "armonicos",
        "description": "Tendencia del 3er armónico de un equipo: valor, pendiente %/h y proyección a falla.",
        "parameters": {"type": "object", "properties": {
            "equipo": {"type": "string", "description": "id del equipo."},
            "horas": {"type": "number", "description": "ventana en horas (default 1)."},
        }, "required": ["equipo"]},
    }},
    {"type": "function", "function": {
        "name": "pronostico_peak",
        "description": "Proyección de la demanda total de planta a N minutos (naive).",
        "parameters": {"type": "object", "properties": {
            "horizonte_min": {"type": "number", "description": "horizonte en minutos (default 30)."},
        }},
    }},
]


def _make_client():
    """Devuelve (client OpenAI-compatible, model) según el backend elegido.

    Genérico: cualquier endpoint OpenAI-compatible se agrega como un bloque en
    llm.backends del config (base_url + model + api_key_env). No se toca código.
    """
    backends = LLM.get("backends", {})
    if BACKEND not in backends:
        disponibles = ", ".join(backends) or "(ninguno definido)"
        raise RuntimeError(
            f"Backend {BACKEND!r} no está en llm.backends del config. Disponibles: {disponibles}."
        )
    b = backends[BACKEND]

    # API key: desde la variable de entorno indicada en api_key_env.
    # Si no se especifica (ej. Ollama local sin auth), se usa una key dummy.
    key_env = b.get("api_key_env")
    if key_env:
        key = os.environ.get(key_env)
        if not key:
            raise RuntimeError(
                f"Falta la variable de entorno {key_env} (la key del backend '{BACKEND}')."
            )
    else:
        key = b.get("api_key", "not-needed")

    headers = b.get("headers") or None   # ej. OpenRouter: {X-Title, HTTP-Referer}
    return OpenAI(base_url=b["base_url"], api_key=key, default_headers=headers), b["model"]


def run_agent(user_text, max_turns=6):
    """Corre el loop de tool-use (formato OpenAI) y devuelve la respuesta final en texto."""
    client, model = _make_client()
    messages = [
        {"role": "system", "content": agent.SYSTEM},
        {"role": "user", "content": user_text},
    ]

    for _ in range(max_turns):
        resp = client.chat.completions.create(
            model=model, messages=messages,
            tools=TOOLS, tool_choice="auto", max_tokens=MAX_TOKENS,
        )
        msg = resp.choices[0].message

        if msg.tool_calls:
            # reinsertamos el mensaje del assistant (con sus tool_calls) como dict explícito
            messages.append({
                "role": "assistant",
                "content": msg.content or "",
                "tool_calls": [
                    {"id": tc.id, "type": "function",
                     "function": {"name": tc.function.name, "arguments": tc.function.arguments}}
                    for tc in msg.tool_calls
                ],
            })
            # ejecutamos cada herramienta y devolvemos el resultado
            for tc in msg.tool_calls:
                try:
                    args = json.loads(tc.function.arguments or "{}")
                except json.JSONDecodeError:
                    args = {}
                out = agent.dispatch(tc.function.name, args)   # el dispatch de agent.py
                messages.append({
                    "role": "tool",
                    "tool_call_id": tc.id,
                    "content": json.dumps(out, ensure_ascii=False),
                })
            continue

        return (msg.content or "").strip()

    return "No pude resolver la consulta en los pasos disponibles. ¿La reformulás?"


if __name__ == "__main__":
    # smoke test manual:  python agent_openrouter.py "¿cuál fue mi peak hoy y qué lo causó?"
    pregunta = " ".join(sys.argv[1:]) or "¿cuál es el estado actual de la planta?"
    print(f"[backend={BACKEND}]\n")
    print(run_agent(pregunta))
