#!/usr/bin/env python3
"""
Demo CLI — ejercita las mismas herramientas del MCP server SIN necesitar un LLM.
Sirve para verificar que el ingestor llenó la base y que las tools devuelven datos.

Uso:
    python demo.py
"""
import json
import os

import yaml

import tools

CONFIG_PATH = os.environ.get("AI_LAYER_CONFIG", "config.yaml")
with open(CONFIG_PATH, encoding="utf-8") as fp:
    cfg = yaml.safe_load(fp)

DB = cfg["store"]["db_path"]
PLANT = cfg["plant"]["name"]
TH = cfg["alert"]["i_h3_pct_threshold"]
PF_MIN = cfg["alert"]["pf_min"]
BUCKET = cfg["alert"]["bucket_s"]


def show(title, obj):
    print(f"\n{'='*70}\n  {title}\n{'='*70}")
    print(json.dumps(obj, indent=2, ensure_ascii=False))


show("resumen_actual()", tools.resumen_actual(DB, PLANT))
show("peak_demanda(horas=24)", tools.get_peak(DB, 24.0, BUCKET))
show("consumo(toda la planta, horas=24)", tools.get_consumo(DB, "", 24.0))
show("alarmas()", tools.get_alarmas(DB, TH, PF_MIN))
show("armonicos('camara_congeladora_02', horas=1)",
     tools.get_armonicos(DB, "camara_congeladora_02", 1.0))
show("pronostico_peak(horizonte_min=30)", tools.pronostico_peak(DB, 30.0, BUCKET))
