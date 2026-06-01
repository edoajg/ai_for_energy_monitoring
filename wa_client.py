#!/usr/bin/env python3
"""
Helpers de la WhatsApp Cloud API (Meta).
Tokens y phone_number_id vienen por variables de entorno — NUNCA hardcodeados.
"""
import os

import requests

API_VERSION = os.environ.get("WHATSAPP_API_VERSION", "v21.0")
TOKEN = os.environ.get("WHATSAPP_TOKEN", "")
PHONE_ID = os.environ.get("WHATSAPP_PHONE_NUMBER_ID", "")
GRAPH = f"https://graph.facebook.com/{API_VERSION}"


def _auth():
    return {"Authorization": f"Bearer {TOKEN}"}


def send_text(to, body):
    """Envía un mensaje de texto al número `to`."""
    r = requests.post(
        f"{GRAPH}/{PHONE_ID}/messages",
        headers={**_auth(), "Content-Type": "application/json"},
        json={"messaging_product": "whatsapp", "to": to,
              "type": "text", "text": {"body": body[:4096]}},
        timeout=30,
    )
    r.raise_for_status()
    return r.json()


def download_media(media_id):
    """Descarga un media (ej. nota de voz). Devuelve (bytes, mime_type)."""
    # 1) resolver la URL temporal del media
    r = requests.get(f"{GRAPH}/{media_id}", headers=_auth(), timeout=30)
    r.raise_for_status()
    meta = r.json()
    url, mime = meta["url"], meta.get("mime_type", "audio/ogg")
    # 2) descargar el contenido (también requiere el header de auth)
    r2 = requests.get(url, headers=_auth(), timeout=60)
    r2.raise_for_status()
    return r2.content, mime


def upload_media(content, mime, filename):
    """Sube un media y devuelve su id (para responder con audio)."""
    r = requests.post(
        f"{GRAPH}/{PHONE_ID}/media",
        headers=_auth(),
        files={"file": (filename, content, mime)},
        data={"messaging_product": "whatsapp", "type": mime},
        timeout=60,
    )
    r.raise_for_status()
    return r.json()["id"]


def send_audio(to, media_id):
    """Envía un audio previamente subido."""
    r = requests.post(
        f"{GRAPH}/{PHONE_ID}/messages",
        headers={**_auth(), "Content-Type": "application/json"},
        json={"messaging_product": "whatsapp", "to": to,
              "type": "audio", "audio": {"id": media_id}},
        timeout=30,
    )
    r.raise_for_status()
    return r.json()
