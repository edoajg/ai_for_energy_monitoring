#!/usr/bin/env python3
"""
Ingestor de la capa AI — el SUBSCRIBER.

Se suscribe al broker MQTT del lab, recibe el JSON consolidado que publica el
bridge y lo persiste en la time-series SQLite. Corre de forma CONTINUA (es el que
arma el histórico que después consultan las herramientas del MCP server).

Uso:
    python ingestor.py
Variables de entorno opcionales: AI_LAYER_CONFIG, MQTT_HOST, MQTT_PORT
"""
import json
import os
import time

import paho.mqtt.client as mqtt
import yaml

import store

CONFIG_PATH = os.environ.get("AI_LAYER_CONFIG", "config.yaml")

with open(CONFIG_PATH, encoding="utf-8") as fp:
    cfg = yaml.safe_load(fp)

MQTT_HOST = os.environ.get("MQTT_HOST", cfg["mqtt"]["host"])
MQTT_PORT = int(os.environ.get("MQTT_PORT", cfg["mqtt"]["port"]))
TOPIC = cfg["mqtt"]["topic"]
DB = cfg["store"]["db_path"]

store.init(DB)
conn = store.connect(DB)
_count = 0


def on_connect(client, userdata, flags, reason_code, properties):
    client.subscribe(TOPIC)
    print(f"[ingestor] conectado a {MQTT_HOST}:{MQTT_PORT}, suscrito a {TOPIC}", flush=True)


def on_message(client, userdata, msg):
    global _count
    try:
        payload = json.loads(msg.payload.decode())
    except Exception:
        return
    store.insert(conn, time.time(), payload)
    _count += 1
    if _count % 20 == 0:
        print(f"[ingestor] {_count} lecturas almacenadas en {DB}", flush=True)


c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="ai-ingestor")
c.on_connect = on_connect
c.on_message = on_message
c.connect(MQTT_HOST, MQTT_PORT, keepalive=60)
c.loop_forever()
