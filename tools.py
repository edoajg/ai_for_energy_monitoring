#!/usr/bin/env python3
"""
Lógica de las herramientas que consume el MCP server (y el demo CLI).

Cada función abre su propia conexión de lectura a SQLite, consulta y devuelve un
dict JSON-serializable. Mantener la lógica acá (separada del MCP server) la hace
testeable sin levantar un LLM.
"""
import time
from datetime import datetime, timezone

import store


# ---------------------------------------------------------------- helpers ----
def _window(horas):
    """Devuelve (ts_desde, ts_hasta) en epoch para una ventana de N horas hasta ahora."""
    hasta = time.time()
    return hasta - horas * 3600.0, hasta


def _linfit(xs, ys):
    """Mínimos cuadrados simple. Devuelve (pendiente, intercepto)."""
    n = len(xs)
    if n < 2:
        return 0.0, (ys[0] if ys else 0.0)
    sx, sy = sum(xs), sum(ys)
    sxx = sum(x * x for x in xs)
    sxy = sum(x * y for x, y in zip(xs, ys))
    denom = n * sxx - sx * sx
    if denom == 0:
        return 0.0, sy / n
    slope = (n * sxy - sx * sy) / denom
    intercept = (sy - slope * sx) / n
    return slope, intercept


def _iso(ts):
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# ------------------------------------------------------------------ tools ----
def resumen_actual(db_path, plant):
    """Última lectura de cada equipo."""
    conn = store.connect(db_path)
    rows = conn.execute(
        """
        SELECT r.* FROM readings r
        JOIN (SELECT equipo, MAX(ts) AS mts FROM readings GROUP BY equipo) m
          ON r.equipo = m.equipo AND r.ts = m.mts
        ORDER BY r.p_kw DESC
        """
    ).fetchall()
    conn.close()
    if not rows:
        return {"planta": plant, "aviso": "sin datos todavía — ¿está corriendo el ingestor?"}
    equipos = [
        {
            "equipo": r["equipo"], "sector": r["sector"],
            "p_kw": round(r["p_kw"], 1), "pf": round(r["pf"], 3),
            "i_thd_pct": round(r["i_thd_pct"], 1), "i_h3_pct": round(r["i_h3_pct"], 1),
            "ts": r["iso"],
        }
        for r in rows
    ]
    total = round(sum(e["p_kw"] for e in equipos), 1)
    return {"planta": plant, "demanda_total_kw": total, "equipos": equipos}


def get_consumo(db_path, equipo="", horas=24.0):
    """Energía (kWh) y potencia media en la ventana. equipo vacío = toda la planta."""
    desde, hasta = _window(horas)
    conn = store.connect(db_path)
    where = "ts BETWEEN ? AND ?"
    params = [desde, hasta]
    if equipo:
        where += " AND equipo = ?"
        params.append(equipo)
    rows = conn.execute(
        f"SELECT equipo, ts, p_kw, energy_kwh FROM readings WHERE {where} ORDER BY ts",
        params,
    ).fetchall()
    conn.close()
    if not rows:
        return {"aviso": "sin datos en la ventana solicitada"}

    # energía = delta del acumulador por equipo (energy_kwh es acumulativo)
    por_equipo = {}
    for r in rows:
        e = por_equipo.setdefault(r["equipo"], {"first": None, "last": None, "ps": []})
        if e["first"] is None:
            e["first"] = r["energy_kwh"]
        e["last"] = r["energy_kwh"]
        e["ps"].append(r["p_kw"])

    detalle, energia_total = [], 0.0
    for eq, e in por_equipo.items():
        kwh = max((e["last"] or 0) - (e["first"] or 0), 0.0)
        energia_total += kwh
        detalle.append({
            "equipo": eq,
            "energia_kwh": round(kwh, 2),
            "p_media_kw": round(sum(e["ps"]) / len(e["ps"]), 1),
            "p_max_kw": round(max(e["ps"]), 1),
        })
    detalle.sort(key=lambda d: d["energia_kwh"], reverse=True)
    return {
        "ventana_horas": horas,
        "equipo": equipo or "TODA_LA_PLANTA",
        "energia_total_kwh": round(energia_total, 2),
        "detalle": detalle,
    }


def get_peak(db_path, horas=24.0, bucket_s=2):
    """Peak de demanda TOTAL de la planta en la ventana, con desglose por equipo."""
    desde, hasta = _window(horas)
    conn = store.connect(db_path)
    rows = conn.execute(
        "SELECT ts, equipo, p_kw FROM readings WHERE ts BETWEEN ? AND ? ORDER BY ts",
        [desde, hasta],
    ).fetchall()
    conn.close()
    if not rows:
        return {"aviso": "sin datos en la ventana solicitada"}

    # bucketizamos por tiempo y sumamos la potencia de todos los equipos por bucket
    buckets = {}
    for r in rows:
        b = int(r["ts"] // bucket_s)
        slot = buckets.setdefault(b, {"total": 0.0, "equipos": {}})
        slot["total"] += r["p_kw"]
        slot["equipos"][r["equipo"]] = r["p_kw"]

    peak_b = max(buckets, key=lambda b: buckets[b]["total"])
    slot = buckets[peak_b]
    desglose = sorted(
        ({"equipo": k, "p_kw": round(v, 1)} for k, v in slot["equipos"].items()),
        key=lambda d: d["p_kw"], reverse=True,
    )
    return {
        "ventana_horas": horas,
        "peak_kw": round(slot["total"], 1),
        "cuando": _iso(peak_b * bucket_s),
        "desglose_en_el_peak": desglose,
        "nota": "AT4.3 mide demanda en ventanas de 15 min; acá el bucket es de "
                f"{bucket_s} s (lab). El equipo de mayor aporte suele ser la causa.",
    }


def get_alarmas(db_path, i_h3_threshold=8.0, pf_min=0.92):
    """Alarmas activas evaluadas sobre la última lectura de cada equipo."""
    conn = store.connect(db_path)
    rows = conn.execute(
        """
        SELECT r.* FROM readings r
        JOIN (SELECT equipo, MAX(ts) AS mts FROM readings GROUP BY equipo) m
          ON r.equipo = m.equipo AND r.ts = m.mts
        """
    ).fetchall()
    conn.close()
    alarmas = []
    for r in rows:
        if r["i_h3_pct"] is not None and r["i_h3_pct"] >= i_h3_threshold:
            arm = get_armonicos(db_path, r["equipo"], horas=1.0)
            alarmas.append({
                "tipo": "deriva_armonica",
                "severidad": "alta",
                "equipo": r["equipo"],
                "i_h3_pct": round(r["i_h3_pct"], 1),
                "umbral": i_h3_threshold,
                "tendencia": arm.get("pendiente_pct_por_hora"),
                "diagnostico": "Patrón compatible con degradación temprana del compresor.",
            })
        if r["pf"] is not None and r["pf"] < pf_min:
            alarmas.append({
                "tipo": "bajo_factor_potencia",
                "severidad": "media",
                "equipo": r["equipo"],
                "pf": round(r["pf"], 3),
                "umbral": pf_min,
                "diagnostico": "Riesgo de cargo por reactivo. Revisar compensación.",
            })
    return {"alarmas_activas": len(alarmas), "alarmas": alarmas}


def get_armonicos(db_path, equipo, horas=1.0):
    """Tendencia del 3er armónico de un equipo: valor actual, pendiente y proyección."""
    desde, hasta = _window(horas)
    conn = store.connect(db_path)
    rows = conn.execute(
        "SELECT ts, i_h3_pct FROM readings WHERE equipo = ? AND ts BETWEEN ? AND ? ORDER BY ts",
        [equipo, desde, hasta],
    ).fetchall()
    conn.close()
    if not rows:
        return {"equipo": equipo, "aviso": "sin datos para ese equipo en la ventana"}

    t0 = rows[0]["ts"]
    xs = [(r["ts"] - t0) / 3600.0 for r in rows]   # horas relativas
    ys = [r["i_h3_pct"] for r in rows]
    slope, _ = _linfit(xs, ys)                      # %/hora
    actual = ys[-1]
    out = {
        "equipo": equipo,
        "ventana_horas": horas,
        "i_h3_actual_pct": round(actual, 2),
        "pendiente_pct_por_hora": round(slope, 2),
        "muestras": len(rows),
    }
    # proyección naive a umbral 8% si está subiendo
    if slope > 0.05:
        horas_a_umbral = max((8.0 - actual) / slope, 0.0)
        out["proyeccion"] = (
            f"Al ritmo actual cruza 8% en ~{horas_a_umbral:.1f} h."
            if actual < 8.0 else "Ya sobre el umbral de 8%."
        )
    else:
        out["proyeccion"] = "Estable, sin deriva relevante."
    return out


def pronostico_peak(db_path, horizonte_min=30.0, bucket_s=2):
    """Pronóstico NAIVE de la demanda total de planta (extrapolación lineal de la tendencia
    reciente). Es un placeholder honesto — en producción esto lo reemplaza un modelo
    entrenado con histórico + clima + producción."""
    desde, hasta = _window(0.5)  # usa los últimos 30 min de tendencia
    conn = store.connect(db_path)
    rows = conn.execute(
        "SELECT ts, equipo, p_kw FROM readings WHERE ts BETWEEN ? AND ? ORDER BY ts",
        [desde, hasta],
    ).fetchall()
    conn.close()
    if len(rows) < 4:
        return {"aviso": "datos insuficientes para pronosticar (dejá correr el ingestor unos minutos)"}

    buckets = {}
    for r in rows:
        b = int(r["ts"] // bucket_s)
        buckets[b] = buckets.get(b, 0.0) + r["p_kw"]
    items = sorted(buckets.items())
    t0 = items[0][0] * bucket_s
    xs = [(b * bucket_s - t0) / 60.0 for b, _ in items]   # minutos
    ys = [v for _, v in items]
    slope, intercept = _linfit(xs, ys)
    ahora_min = xs[-1]
    span_min = xs[-1] - xs[0]
    actual = ys[-1]

    proy_raw = intercept + slope * (ahora_min + horizonte_min)
    # clamp de sensatez: no dejar que el ruido proyecte valores absurdos
    proy = min(max(proy_raw, 0.5 * actual), 1.5 * actual)

    nota = "extrapolación lineal (naive) — placeholder de un modelo entrenado"
    if span_min < 5:
        proy = actual   # ventana muy corta: el valor actual es mejor estimador que la tendencia
        nota += (f" | ventana de solo {span_min:.1f} min: proyección poco confiable, "
                 "se reporta el valor actual. Dejá correr el ingestor unos minutos.")
    return {
        "horizonte_min": horizonte_min,
        "demanda_actual_kw": round(actual, 1),
        "demanda_proyectada_kw": round(proy, 1),
        "tendencia_kw_por_min": round(slope, 2),
        "metodo": nota,
    }
