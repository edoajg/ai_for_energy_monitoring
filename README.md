# Capa AI — subscriber + MCP server

La pieza que conecta el lab Modbus→MQTT con el "chatea con tu planta". Consume los
topics MQTT que publica el bridge, los guarda en una time-series, y los expone como
**herramientas** que un LLM (Claude) puede consultar en lenguaje natural.

```
[lab: mosquitto]  ──MQTT──▶  ingestor.py  ──▶  planta.db (SQLite)  ──▶  mcp_server.py  ──▶  Claude
   (el broker)               (subscriber)      (time-series)           (6 herramientas)    (copiloto)
```

Son **dos procesos** con roles distintos, a propósito:

- **`ingestor.py`** — el SUBSCRIBER. Corre continuo, escucha MQTT y llena la base.
  Es el que arma el histórico.
- **`mcp_server.py`** — el MCP server. No habla MQTT: lee la base y responde consultas.
  Lo levanta el cliente MCP (Claude Desktop) cuando lo necesita.

Separar ingesta continua de consulta on-demand es la arquitectura correcta — refleja
la separación EMS (datos) vs capa AI (consulta) del diagrama.

---

## Requisitos

- Python 3.10+
- El **lab Modbus→MQTT corriendo** (el broker tiene que estar en `localhost:1883`).
  Arrancá primero `docker compose up` en `plcnext-mqtt-lab/`.

## Instalar

```bash
cd ai-layer
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

---

## 1) Arrancar el subscriber (ingestor)

En una terminal, con el venv activo:

```bash
python ingestor.py
```

Vas a ver `conectado ... suscrito a novofarma/+/+/datos` y cada 20 lecturas un aviso.
Dejalo corriendo — está llenando `planta.db`.

## 2) Probar las herramientas SIN LLM (demo)

En otra terminal (venv activo), después de dejar el ingestor un rato:

```bash
python demo.py
```

Ejercita las 6 herramientas e imprime los resultados en JSON. Sirve para verificar
que la base se está llenando y que las consultas devuelven datos coherentes.

## 3) Conectar Claude (el copiloto real)

El `mcp_server.py` se registra en un cliente MCP. Para **Claude Desktop**, editá su
config (`claude_desktop_config.json`) tomando como base el ejemplo incluido:

```jsonc
{
  "mcpServers": {
    "planta-energia": {
      "command": "/RUTA/ABSOLUTA/ai-layer/.venv/bin/python",
      "args": ["/RUTA/ABSOLUTA/ai-layer/mcp_server.py"],
      "env": { "AI_LAYER_CONFIG": "/RUTA/ABSOLUTA/ai-layer/config.yaml" }
    }
  }
}
```

Reemplazá las rutas absolutas, reiniciá Claude Desktop, y ya podés preguntar cosas como:

- *¿Cuál fue mi peak de demanda hoy y qué lo causó?*
- *¿Hay algo raro en las cámaras frías?*
- *¿Cuánta energía consumió el chiller_01 en las últimas 24 horas?*
- *Proyectá la demanda de planta a 30 minutos.*

Claude elige la herramienta, la llama, y responde con el porqué — exactamente el
copiloto del slide 4 del deck.

> El ingestor tiene que seguir corriendo aparte: es el que mantiene la base al día.
> El MCP server solo lee.

---

## Copiloto en WhatsApp

Además del MCP server (para Claude Desktop), este paquete incluye el **copiloto en
WhatsApp**: el operador escribe o manda una nota de voz y recibe respuesta con datos
reales. Reusa las mismas herramientas vía la Messages API de Anthropic.

Piezas: `whatsapp_webhook.py` (Flask), `agent.py` (loop de tool-use), `wa_client.py`
(WhatsApp Cloud API), `voice.py` (STT/TTS). **Setup completo en [`WHATSAPP.md`](WHATSAPP.md).**

## Cambiar el LLM: Anthropic / OpenRouter / OpenCode Zen / Ollama / cualquiera

Hay dos implementaciones del agente, intercambiables (mismo `run_agent`):

- **`agent.py`** — backend nativo Anthropic (Messages API). Default.
- **`agent_openrouter.py`** — backend **OpenAI-compatible genérico**. Cualquier gateway
  (OpenRouter, OpenCode Zen, Ollama local, Vercel AI Gateway…) se agrega como un bloque
  en `llm.backends` del `config.yaml`, sin tocar código:

  ```yaml
  llm:
    backend: openrouter          # cuál usar (o por entorno: LLM_BACKEND=opencode_zen)
    backends:
      openrouter:
        base_url: https://openrouter.ai/api/v1
        model: anthropic/claude-sonnet-4.5
        api_key_env: OPENROUTER_API_KEY
      opencode_zen:
        base_url: https://opencode.ai/zen/v1
        model: opencode/claude-sonnet-4-5
        api_key_env: OPENCODE_API_KEY
      ollama:
        base_url: http://localhost:11434/v1
        model: qwen2.5:7b          # sin api_key_env -> key dummy (Ollama la ignora)
  ```

  Para sumar otro gateway, copiás un bloque, ponés su `base_url`, `model` y el nombre
  de la variable de entorno con su key (`api_key_env`). Nada más.

Para que el webhook use el OpenAI-compatible, cambiá en `whatsapp_webhook.py`:

```python
import agent                      # ->  import agent_openrouter as agent
```

Smoke test directo de cualquier backend (con el ingestor habiendo llenado la base):

```bash
LLM_BACKEND=openrouter   python agent_openrouter.py "¿cuál fue mi peak hoy y qué lo causó?"
LLM_BACKEND=opencode_zen python agent_openrouter.py "¿hay alguna alarma activa?"
LLM_BACKEND=ollama       python agent_openrouter.py "¿cuál es el estado de la planta?"
```

**El camino dev→producción**: gateways cloud (OpenRouter / Zen) para evaluar barato cuál
modelo maneja bien el tool-use (Llama 3.1, Qwen 2.5, Mistral) sin instalar nada; después
Ollama en el VL3/servidor para producción con cero datos afuera. Mismo código.
**Ojo**: el modelo debe soportar function calling (qwen2.5, llama3.1, mistral-nemo y los
modelos de Zen curados para coding lo hacen; verificá con el smoke test que realmente
*llama* a la herramienta y no inventa la respuesta).

## Las 6 herramientas

| Herramienta | Qué responde |
|---|---|
| `resumen_actual()` | Estado eléctrico más reciente de cada equipo + demanda total. |
| `consumo(equipo, horas)` | Energía (kWh) y potencia media/máx en una ventana. Equipo vacío = toda la planta. |
| `peak_demanda(horas)` | Peak de demanda total + desglose por equipo en ese instante (la causa). |
| `alarmas()` | Deriva del 3er armónico (degradación) y bajo factor de potencia. |
| `armonicos(equipo, horas)` | Tendencia del 3er armónico: valor, pendiente %/h y proyección a falla. |
| `pronostico_peak(horizonte_min)` | Proyección naive de la demanda (placeholder de un modelo entrenado). |

La lógica vive en `tools.py` (funciones Python puras, testeables). `mcp_server.py`
solo las envuelve como tools MCP, y `store.py` es la capa SQLite.

---

## De lab a producción

- **La time-series**: SQLite acá hace de stand-in del EMS. En producción, las mismas
  herramientas consultan la REST API del EMS On-Premises (o InfluxDB/TimescaleDB).
  Cambia `tools.py`, no el resto.
- **El `pronostico_peak`** es deliberadamente naive (extrapolación lineal). Es el
  placeholder del modelo entrenado con histórico + clima + producción de la Fase 1.
- **El copiloto en WhatsApp/voz**: el MCP server no cambia. Le agregás adelante el
  loop de STT→agente→TTS (Pipecat/LiveKit) o el webhook de WhatsApp; las herramientas
  son las mismas.
- **Control (peak shaving)**: ojo, `pronostico_peak` y `alarmas` informan, pero la
  actuación que conmuta cargas vive en IEC 61131-3 dentro de PLCnext, no acá.
