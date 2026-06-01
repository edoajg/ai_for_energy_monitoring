#!/usr/bin/env python3
"""
Webhook de WhatsApp (Meta Cloud API) para el copiloto energético.

- GET  /webhook : verificación (handshake de Meta).
- POST /webhook : recibe mensajes (texto y notas de voz), los procesa con el agente
                  y responde. Devuelve 200 rápido y procesa en segundo plano para que
                  Meta no reintente.

Secretos por entorno (.env): WHATSAPP_TOKEN, WHATSAPP_PHONE_NUMBER_ID,
WHATSAPP_VERIFY_TOKEN, ANTHROPIC_API_KEY, OPENAI_API_KEY (si usás voz).
"""
import os
import threading

import yaml
from dotenv import load_dotenv
from flask import Flask, request

load_dotenv()  # carga .env si existe

import agent
import voice
import wa_client

CONFIG_PATH = os.environ.get("AI_LAYER_CONFIG",
                             os.path.join(os.path.dirname(__file__), "config.yaml"))
with open(CONFIG_PATH, encoding="utf-8") as fp:
    CFG = yaml.safe_load(fp)

VERIFY_TOKEN = os.environ.get("WHATSAPP_VERIFY_TOKEN", "")
REPLY_VOICE = CFG.get("whatsapp", {}).get("reply_with_voice", False)

app = Flask(__name__)


@app.get("/webhook")
def verify():
    """Handshake de verificación de Meta."""
    args = request.args
    if args.get("hub.mode") == "subscribe" and args.get("hub.verify_token") == VERIFY_TOKEN:
        return args.get("hub.challenge", ""), 200
    return "forbidden", 403


@app.post("/webhook")
def receive():
    data = request.get_json(silent=True) or {}
    for entry in data.get("entry", []):
        for change in entry.get("changes", []):
            for msg in change.get("value", {}).get("messages", []):
                # procesar en hilo aparte: ACK inmediato a Meta
                threading.Thread(target=handle_message, args=(msg,), daemon=True).start()
    return "ok", 200


def handle_message(msg):
    """Procesa un mensaje entrante y responde."""
    to = msg.get("from")
    mtype = msg.get("type")
    try:
        if mtype == "text":
            text = msg["text"]["body"]
        elif mtype == "audio":
            content, mime = wa_client.download_media(msg["audio"]["id"])
            text = voice.transcribe(content, mime, CFG)
            if not text:
                wa_client.send_text(to, "No pude transcribir el audio. ¿Me lo escribís?")
                return
        else:
            wa_client.send_text(to, "Por ahora entiendo texto y notas de voz.")
            return

        answer = agent.run_agent(text)
        wa_client.send_text(to, answer)

        if REPLY_VOICE:
            audio = voice.synthesize(answer, CFG)
            if audio:
                mid = wa_client.upload_media(audio, "audio/mpeg", "respuesta.mp3")
                wa_client.send_audio(to, mid)

    except Exception as exc:  # nunca dejar al usuario sin respuesta
        try:
            wa_client.send_text(to, f"Tuve un problema procesando eso ({type(exc).__name__}). Probá de nuevo.")
        except Exception:
            pass
        print(f"[webhook] error procesando mensaje: {exc}", flush=True)


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "8000"))
    print(f"[webhook] escuchando en :{port}/webhook", flush=True)
    app.run(host="0.0.0.0", port=port)
