# Copiloto en WhatsApp

Convierte la capa AI en el "chatea con tu planta" del slide 4: el operador escribe
(o manda una nota de voz) por WhatsApp y el copiloto responde con datos reales y la
causa, usando las mismas 6 herramientas del MCP server.

```
WhatsApp  ──▶  Meta Cloud API  ──▶  whatsapp_webhook.py  ──▶  agent.py  ──▶  tools.py ──▶ planta.db
(texto/voz)                          (Flask)                  (Claude +      (las mismas
                                      voz: STT/TTS            tool-use)       herramientas)
```

## Piezas (todas dentro de `ai-layer/`)

| Archivo | Rol |
|---|---|
| `whatsapp_webhook.py` | Servidor Flask: recibe mensajes de Meta, responde. |
| `agent.py` | El cerebro: corre el loop de tool-use de Claude contra `tools.py`. |
| `wa_client.py` | Llamadas a la WhatsApp Cloud API (enviar, descargar/subir media). |
| `voice.py` | STT de notas de voz entrantes + TTS opcional de la respuesta. |

El agente reusa **exactamente** las herramientas del MCP server — no hay lógica
duplicada. Acá las expone vía la Messages API de Anthropic en vez de MCP.

---

## Requisitos previos

1. El **lab corriendo** (`docker compose up` en `plcnext-mqtt-lab/`) y el **ingestor**
   corriendo (`python ingestor.py`) para que `planta.db` tenga datos.
2. Una **app de WhatsApp en Meta** (Meta for Developers → crear app → producto "WhatsApp").
   De ahí sacás el `phone_number_id` y un token de acceso.
3. Una **API key de Anthropic** (para el agente) y, si querés voz, una de **OpenAI**.

## Instalación

```bash
cd ai-layer
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env        # y completá los valores reales
```

Editá `.env` con tus tokens. El `WHATSAPP_VERIFY_TOKEN` es un secreto que elegís vos
(lo vas a repetir en el panel de Meta).

---

## Probar localmente (con ngrok)

Meta necesita un endpoint HTTPS público. Para desarrollo:

```bash
# terminal 1: el webhook
source .venv/bin/activate
python whatsapp_webhook.py          # escucha en :8000

# terminal 2: túnel público
ngrok http 8000                     # te da una URL https://XXXX.ngrok.app
```

En el panel de Meta (WhatsApp → Configuration → Webhook):

- **Callback URL**: `https://XXXX.ngrok.app/webhook`
- **Verify token**: el mismo valor que pusiste en `WHATSAPP_VERIFY_TOKEN`
- Suscribite al campo **messages**.

Meta hace un GET de verificación; si el token coincide, el webhook responde el
challenge y queda verde. Mandá un WhatsApp al número de prueba y deberías recibir
respuesta del copiloto.

> Probá: *"¿cuál fue mi peak de demanda hoy y qué lo causó?"* o mandá una **nota de voz**
> con la misma pregunta.

---

## A producción

- **No uses ngrok**: poné el webhook detrás de un dominio propio con HTTPS (nginx +
  certificado), o en el mismo VL3 / servidor on-premise expuesto de forma controlada.
- **Serví con gunicorn**, no el server de desarrollo de Flask:
  ```bash
  gunicorn -w 2 -b 0.0.0.0:8000 whatsapp_webhook:app
  ```
- **Token permanente**: usá un System User token (no el temporal de 24 h del panel).
- **Verificá la firma** `X-Hub-Signature-256` de Meta con tu App Secret antes de
  procesar (defensa contra POSTs falsos). No está implementado acá — agregalo para prod.
- El webhook ya **ACKea 200 al instante** y procesa en un hilo aparte, así Meta no
  reintenta mientras Claude/STT trabajan. Para volumen alto, cambiá el hilo por una
  cola (Redis/RQ, Celery).

## Responder con voz (opcional)

Poné `whatsapp.reply_with_voice: true` en `config.yaml` y configurá `OPENAI_API_KEY`.
El copiloto sintetiza la respuesta y la manda como audio. Nota: para que aparezca como
**nota de voz** (con waveform) WhatsApp espera OGG/Opus; el mp3 de OpenAI se reproduce
igual pero como archivo de audio. Para PTT real, convertí a opus (ffmpeg) en `voice.synthesize`.

## Seguridad

- Todos los secretos van por `.env` / variables de entorno. Nunca los comitees.
- El número de prueba de Meta solo responde a números que agregues como destinatarios
  permitidos hasta que verifiques el negocio.
