#!/usr/bin/env python3
"""
Voz: transcripción (STT) de notas de voz entrantes y síntesis (TTS) opcional de la
respuesta. Backend por defecto: OpenAI (Whisper / TTS). Aislado acá para que puedas
cambiarlo por faster-whisper local / Piper / ElevenLabs sin tocar el webhook.
"""
import io


def transcribe(content, mime, cfg):
    """Audio (bytes) -> texto. Devuelve None si no hay backend STT configurado."""
    backend = cfg.get("stt", {}).get("backend", "none")
    if backend == "openai":
        from openai import OpenAI  # import perezoso
        client = OpenAI()  # lee OPENAI_API_KEY
        f = io.BytesIO(content)
        # WhatsApp manda OGG/Opus; Whisper lo acepta. El nombre define la extensión.
        f.name = "nota.ogg" if "ogg" in mime else "nota.m4a"
        tr = client.audio.transcriptions.create(
            model=cfg["stt"].get("model", "whisper-1"), file=f,
        )
        return tr.text
    # backend "none" / local: implementá faster-whisper acá si querés todo on-prem
    return None


def synthesize(text, cfg):
    """Texto -> audio (bytes mp3). Devuelve None si no hay backend TTS configurado.
    Nota: para que aparezca como NOTA DE VOZ (waveform) WhatsApp espera OGG/Opus;
    el mp3 se reproduce igual pero como archivo de audio."""
    backend = cfg.get("tts", {}).get("backend", "none")
    if backend == "openai":
        from openai import OpenAI
        client = OpenAI()
        resp = client.audio.speech.create(
            model=cfg["tts"].get("model", "tts-1"),
            voice=cfg["tts"].get("voice", "alloy"),
            input=text[:4000],
        )
        return resp.read()
    return None
