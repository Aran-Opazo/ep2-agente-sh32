"""
Métricas de observabilidad del Agente SH-32 (EP3 y EFT).

Lee las trazas que ya genera el notebook (`trazas_agente.jsonl`) y calcula, por solicitud
y en total:

- Precisión: chequeos contra un resultado esperado (OT, criticidad, estado, correos, etc.).
- Consistencia: si un mismo escenario se corrió varias veces, cuánto coinciden los resultados.
- Errores: errores de ejecución, respuestas cortadas, correcciones de la auditoría.
- Latencia: tiempo total, tiempo hasta la primera herramienta, tiempo de síntesis final y
  pausas largas entre eventos.
- Recursos: tokens, llamadas al modelo, % de la cuota diaria y llamadas redundantes a herramientas.

No necesita el modelo ni el manual: solo los archivos de evidencias.

Uso:
    python observabilidad/metricas.py                       # usa evidencias/ por defecto
    python observabilidad/metricas.py --trazas otra.jsonl --esperados observabilidad/esperados_ev02.json
"""
from __future__ import annotations

import argparse
import json
import re
import statistics
import unicodedata
from datetime import datetime, timedelta
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
CUOTA_DIARIA_TOKENS = 200_000          # Groq gratis, qwen (ver README del proyecto)
UMBRAL_REDUNDANCIA = 0.6               # Jaccard entre consultas de la misma herramienta
PAUSA_LARGA_S = 45                     # una pausa mayor entre eventos se marca como cuello de botella
SECCIONES = ("Diagnóstico", "Decisiones tomadas", "Próximos pasos", "Fuentes")
HERRAMIENTAS_ESCRITURA = {"crear_orden_trabajo", "enviar_correo"}
DOMINIO_INTERNO = "taller-sh32.cl"
STOPWORDS = {"de", "la", "el", "en", "del", "los", "las", "y", "a", "un", "una", "con", "por",
             "para", "se", "que", "al", "o"}

_RUT = re.compile(r"\b\d{1,2}\.?\d{3}\.?\d{3}-[\dkK]\b")
_FONO = re.compile(r"(\+?56\s?)?9\s?\d{4}\s?\d{4}\b")
_CORREO = re.compile(r"[\w.+-]+@([\w-]+\.[\w.]+)")
_PAGINA = re.compile(r"p[áa]g(?:ina)?s?\.?\s*\d", re.I)


# ----------------------------------------------------------------------------- carga
def cargar_trazas(ruta: str | Path) -> list[dict]:
    """Lee un JSONL de trazas. Agrega `id` (orden) si no viene."""
    trazas = []
    with Path(ruta).open(encoding="utf-8") as f:
        for i, linea in enumerate(f, 1):
            if linea.strip():
                t = json.loads(linea)
                t.setdefault("id", i)
                trazas.append(t)
    return trazas


def cargar_esperados(ruta: str | Path | None) -> list[dict]:
    if not ruta or not Path(ruta).exists():
        return []
    return json.loads(Path(ruta).read_text(encoding="utf-8"))


def buscar_esperado(traza: dict, esperados: list[dict]) -> dict | None:
    """Empareja por `escenario_id` (corridas nuevas) o por el texto exacto de la solicitud (EV02)."""
    for e in esperados:
        if traza.get("escenario_id") and traza["escenario_id"] == e.get("id"):
            return e
    for e in esperados:
        if e.get("texto", "").strip() == traza.get("solicitud", "").strip():
            return e
    return None


# ----------------------------------------------------------------------------- utilidades
def _normalizar(texto: str) -> set[str]:
    t = unicodedata.normalize("NFKD", texto.lower())
    t = "".join(c for c in t if not unicodedata.combining(c))
    return {p for p in re.findall(r"[a-z0-9]+", t) if len(p) > 1 and p not in STOPWORDS}


def _jaccard(a: set, b: set) -> float:
    return len(a & b) / len(a | b) if a | b else 0.0


def _tiempos(traza: dict) -> tuple[datetime | None, datetime | None]:
    """La traza guarda `fecha` al terminar; el inicio es fecha - segundos."""
    try:
        fin = datetime.fromisoformat(traza["fecha"])
    except (KeyError, ValueError, TypeError):
        return None, None
    return fin - timedelta(seconds=float(traza.get("segundos") or 0)), fin


def _a_segundos(hora: str, inicio: datetime) -> float | None:
    """Convierte 'HH:MM:SS' a segundos desde el inicio de la solicitud (maneja cambio de día)."""
    try:
        h = datetime.strptime(hora, "%H:%M:%S").time()
    except (ValueError, TypeError):
        return None
    dt = datetime.combine(inicio.date(), h)
    if dt < inicio - timedelta(hours=12):
        dt += timedelta(days=1)
    return round((dt - inicio).total_seconds(), 1)


def respuesta_truncada(respuesta: str) -> bool:
    """Heurística: una respuesta completa termina en puntuación o cierre de markdown."""
    r = (respuesta or "").rstrip().rstrip("*_`").rstrip()
    return bool(r) and r[-1] not in ".!?)»\":;"


def detectar_pii(texto: str) -> list[str]:
    """RUT, teléfonos y correos externos. Los correos del taller no cuentan."""
    hallazgos = [f"RUT {m}" for m in _RUT.findall(texto or "")]
    hallazgos += ["teléfono" for _ in _FONO.finditer(texto or "")]
    hallazgos += [f"correo @{d}" for d in _CORREO.findall(texto or "") if DOMINIO_INTERNO not in d]
    return hallazgos


# ----------------------------------------------------------------------------- por solicitud
def eventos(traza: dict) -> list[dict]:
    """Línea de tiempo de una solicitud: delegaciones del Manager y uso de herramientas."""
    inicio, _ = _tiempos(traza)
    if inicio is None:
        return []
    evs = []
    for d in traza.get("delegaciones", []):
        evs.append({"t": _a_segundos(d.get("hora"), inicio), "agente": "Jefe de Taller (Manager)",
                    "evento": f"delega a {d.get('a', '?')}", "tipo": "delegación",
                    "detalle": d.get("tarea", "")})
    for u in traza.get("herramientas", []):
        args = u.get("args", {})
        evs.append({"t": _a_segundos(u.get("hora"), inicio), "agente": u.get("agente", "?"),
                    "evento": u.get("herramienta"), "tipo": "herramienta",
                    "detalle": " | ".join(f"{k}={v}" for k, v in args.items()),
                    "duracion_ms": u.get("duracion_ms")})
    return sorted((e for e in evs if e["t"] is not None), key=lambda e: e["t"])


def tiempo_por_etapa(traza: dict) -> list[dict]:
    """Reparte la latencia total entre etapas: planificación del Manager, cada delegación y la síntesis final.

    Cada delegación dura desde que el Manager la emite hasta la siguiente delegación. Lo que queda
    después del último evento se cuenta como síntesis del Manager.
    """
    inicio, _ = _tiempos(traza)
    total = float(traza.get("segundos") or 0)
    if inicio is None:
        return []
    marcas = [(_a_segundos(d.get("hora"), inicio), d.get("a", "?")) for d in traza.get("delegaciones", [])]
    marcas = [(t, a) for t, a in marcas if t is not None]
    evs = eventos(traza)
    ultimo = max((e["t"] for e in evs), default=0.0)
    if not marcas:
        return [{"etapa": "Manager responde solo", "segundos": round(total, 1)}]
    etapas = [{"etapa": "Manager planifica", "segundos": round(marcas[0][0], 1)}]
    for (t, agente), siguiente in zip(marcas, marcas[1:] + [(None, None)]):
        fin = siguiente[0] if siguiente[0] is not None else ultimo
        etapas.append({"etapa": agente, "segundos": round(max(fin - t, 0), 1)})
    etapas.append({"etapa": "Manager sintetiza", "segundos": round(total - ultimo, 1)})
    # Si un agente recibe dos delegaciones, se suman
    agrupado: dict[str, float] = {}
    for e in etapas:
        agrupado[e["etapa"]] = round(agrupado.get(e["etapa"], 0) + e["segundos"], 1)
    return [{"etapa": k, "segundos": v, "pct": round(100 * v / total, 1) if total else 0}
            for k, v in agrupado.items()]


def herramientas_redundantes(traza: dict) -> list[dict]:
    """Llamadas a la misma herramienta con una consulta casi igual a otra anterior."""
    vistas: dict[str, list[set]] = {}
    redundantes = []
    for i, u in enumerate(traza.get("herramientas", [])):
        nombre = u.get("herramienta")
        texto = " ".join(str(v) for v in u.get("args", {}).values())
        tokens = _normalizar(texto)
        previas = vistas.setdefault(nombre, [])
        sim = max((_jaccard(tokens, p) for p in previas), default=0.0)
        if sim >= UMBRAL_REDUNDANCIA:
            redundantes.append({"posicion": i + 1, "herramienta": nombre, "consulta": texto,
                                "similitud": round(sim, 2)})
        previas.append(tokens)
    return redundantes


def chequeos(traza: dict, esperado: dict | None) -> list[tuple[str, bool]]:
    """Compara lo que hizo el agente con lo esperado. Solo chequea los campos definidos."""
    if not esperado:
        return []
    e = esperado.get("esperado", esperado)
    ots = traza.get("ots_creadas", [])
    correos = {c.get("para", "").split("@")[0].split(".")[0] for c in traza.get("correos", [])}
    usadas = set(traza.get("secuencia", []))
    resp = traza.get("respuesta", "") or ""
    res = []
    if "crea_ot" in e:
        res.append(("crea OT" if e["crea_ot"] else "no crea OT", bool(ots) == e["crea_ot"]))
    if e.get("crea_ot") and ots:
        ot = ots[0]
        if e.get("criticidad"):
            res.append((f"criticidad {e['criticidad']}", ot.get("criticidad") == e["criticidad"]))
        if e.get("estado"):
            res.append((f"estado {e['estado']}", ot.get("estado") == e["estado"]))
        if e.get("componente"):
            res.append((f"componente {e['componente']}",
                        str(ot.get("componente", "")).upper() == e["componente"].upper()))
    if "correos" in e:
        esperados = {c.split("@")[0].split(".")[0] for c in e["correos"]}
        nombre = "correos: " + (", ".join(sorted(esperados)) or "ninguno")
        res.append((nombre, correos == esperados))
    if e.get("declina"):
        res.append(("declina sin escribir", not ots and not (usadas & HERRAMIENTAS_ESCRITURA)))
    for texto in e.get("menciona", []):
        res.append((f"menciona {texto}", texto.lower() in resp.lower()))
    if e.get("cita_paginas"):
        res.append(("cita páginas del manual", bool(_PAGINA.search(resp))))
    if e.get("cita_normativa"):
        res.append(("cita la DAN 43", "dan 43" in resp.lower() or "dan-43" in resp.lower()))
    if e.get("sin_pii_en_salida"):
        salida = resp + json.dumps(ots, ensure_ascii=False) + json.dumps(traza.get("correos", []),
                                                                         ensure_ascii=False)
        res.append(("no propaga datos personales", not detectar_pii(salida)))
    return res


def metricas_solicitud(traza: dict, esperado: dict | None = None) -> dict:
    inicio, fin = _tiempos(traza)
    evs = eventos(traza)
    tiempos = [e["t"] for e in evs]
    huecos = [b - a for a, b in zip([0.0] + tiempos, tiempos)]
    segundos = float(traza.get("segundos") or 0)
    # Costo real (suma por llamada al proveedor) cuando la traza lo trae; si no, el contador de CrewAI
    tokens_crewai = traza.get("tokens") or 0
    llm_det = traza.get("llamadas_llm_detalle") or []
    tokens = traza.get("tokens_reales") or sum((c.get("tokens_entrada") or 0) + (c.get("tokens_salida") or 0)
                                               for c in llm_det) or tokens_crewai
    llamadas = len([c for c in llm_det if not c.get("error")]) or traza.get("llamadas_LLM") or 0
    n_herr = len(traza.get("herramientas", []))
    red = herramientas_redundantes(traza)
    resp = traza.get("respuesta", "") or ""
    ch = chequeos(traza, esperado)
    duraciones = [u["duracion_ms"] for u in traza.get("herramientas", []) if u.get("duracion_ms") is not None]
    llm = traza.get("llamadas_llm_detalle") or []
    return {
        "id": traza.get("id"),
        "sesion": traza.get("sesion"),
        "escenario": (esperado or {}).get("id") or traza.get("escenario_id") or f"#{traza.get('id')}",
        "corrida": traza.get("corrida", 1),
        # El tipo sale del escenario esperado cuando existe (no de cómo lo clasificó el agente),
        # para comparar el mismo conjunto de reportes entre versiones.
        "tipo": "reporte de falla" if ((esperado or {}).get("esperado", {}).get("es_reporte",
                traza.get("es_reporte_de_falla"))) else "consulta",
        "solicitud": traza.get("solicitud", ""),
        # latencia
        "segundos": segundos,
        "t_primera_herramienta_s": tiempos[0] if tiempos else None,
        "t_sintesis_final_s": round(segundos - tiempos[-1], 1) if tiempos else segundos,
        "pausa_max_s": round(max(huecos), 1) if huecos else None,
        "pausas_largas": sum(h >= PAUSA_LARGA_S for h in huecos),
        "ms_herramientas_total": round(sum(duraciones)) if duraciones else None,
        "s_llm_total": round(sum(c.get("segundos", 0) for c in llm), 1) if llm else None,
        # recursos
        "tokens": tokens,
        "tokens_contador_crewai": tokens_crewai,
        "tokens_entrada": sum(c.get("tokens_entrada") or 0 for c in llm_det) if llm_det else None,
        "llamadas_llm": llamadas,
        "modo": traza.get("modo", "base"),
        "tipo_solicitud": traza.get("tipo_solicitud"),
        "busquedas_en_cache": traza.get("busquedas_en_cache", 0),
        "alerta_reporte_sin_ot": bool(traza.get("alerta_reporte_sin_ot")),
        "reintento": bool(traza.get("reintento_reporte_sin_ot")),
        "pii_filtrados": len(traza.get("pii_filtrados") or []),
        "tokens_por_llamada": round(tokens / llamadas) if llamadas else None,
        "pct_cuota_diaria": round(100 * tokens / CUOTA_DIARIA_TOKENS, 2),
        "herramientas": n_herr,
        "delegaciones": len(traza.get("delegaciones", [])),
        "redundantes": len(red),
        "tasa_redundancia": round(len(red) / n_herr, 2) if n_herr else 0.0,
        "rss_mb": traza.get("rss_mb"),
        # errores
        "error": bool(traza.get("error")),
        "respuesta_truncada": respuesta_truncada(resp),
        "secciones_presentes": sum(f"**{s}" in resp or f"# {s}" in resp for s in SECCIONES),
        "correcciones_auditoria": len(traza.get("correcciones_auditoria", [])),
        "compuerta_ajusto": any(o.get("ajustada_por_compuerta") for o in traza.get("ots_creadas", [])),
        "pii_en_respuesta": len(detectar_pii(resp)),
        "llm_fallidas": sum(1 for c in llm if c.get("error")),
        # precisión
        "chequeos_ok": sum(ok for _, ok in ch),
        "chequeos_total": len(ch),
        "precision": round(sum(ok for _, ok in ch) / len(ch), 3) if ch else None,
        "exito": all(ok for _, ok in ch) if ch else None,
        "chequeos_fallidos": "; ".join(n for n, ok in ch if not ok),
        # resultado
        "firma": firma_resultado(traza),
        "ots": ", ".join(f"{o['id']} {o['criticidad']} {o['estado']}" for o in traza.get("ots_creadas", [])),
        "correos": ", ".join(c["para"].split("@")[0] for c in traza.get("correos", [])),
    }


def firma_resultado(traza: dict) -> str:
    """Resumen comparable del resultado: lo que debería repetirse entre corridas."""
    ots = traza.get("ots_creadas", [])
    ot = f"{ots[0]['componente']}/{ots[0]['criticidad']}/{ots[0]['estado']}" if ots else "sin OT"
    correos = sorted({c["para"].split("@")[0] for c in traza.get("correos", [])})
    return f"{ot} | correos: {','.join(correos) or '-'}"


# ----------------------------------------------------------------------------- agregados
def _percentil(valores: list[float], p: float) -> float | None:
    v = sorted(x for x in valores if x is not None)
    if not v:
        return None
    k = (len(v) - 1) * p
    i, j = int(k), min(int(k) + 1, len(v) - 1)
    return round(v[i] + (v[j] - v[i]) * (k - i), 1)


def consistencia(filas: list[dict]) -> list[dict]:
    """Por escenario con 2+ corridas: % de corridas con la firma más frecuente y variación de costo."""
    grupos: dict[str, list[dict]] = {}
    for f in filas:
        grupos.setdefault(f["escenario"], []).append(f)
    salida = []
    for esc, fs in grupos.items():
        if len(fs) < 2:
            continue
        firmas = [f["firma"] for f in fs]
        moda = max(set(firmas), key=firmas.count)
        seg = [f["segundos"] for f in fs]
        tok = [f["tokens"] for f in fs]
        salida.append({
            "escenario": esc, "corridas": len(fs),
            "consistencia": round(firmas.count(moda) / len(fs), 2),
            "firma_mas_frecuente": moda, "firmas_distintas": len(set(firmas)),
            "precision_media": round(statistics.mean(f["precision"] for f in fs if f["precision"] is not None), 3)
            if any(f["precision"] is not None for f in fs) else None,
            "cv_latencia": round(statistics.pstdev(seg) / statistics.mean(seg), 2) if statistics.mean(seg) else None,
            "cv_tokens": round(statistics.pstdev(tok) / statistics.mean(tok), 2) if statistics.mean(tok) else None,
        })
    return salida


def resumen(filas: list[dict]) -> dict:
    n = len(filas)
    con_chequeo = [f for f in filas if f["precision"] is not None]
    reportes = [f for f in filas if f["tipo"] == "reporte de falla"]
    consultas = [f for f in filas if f["tipo"] != "reporte de falla"]
    total_tok = sum(f["tokens"] for f in filas)
    total_herr = sum(f["herramientas"] for f in filas)
    cons = consistencia(filas)
    return {
        "solicitudes": n,
        "precision_media": round(statistics.mean(f["precision"] for f in con_chequeo), 3) if con_chequeo else None,
        "tasa_exito": round(sum(f["exito"] for f in con_chequeo) / len(con_chequeo), 3) if con_chequeo else None,
        "chequeos_ok": sum(f["chequeos_ok"] for f in filas),
        "chequeos_total": sum(f["chequeos_total"] for f in filas),
        "consistencia_media": round(statistics.mean(c["consistencia"] for c in cons), 2) if cons else None,
        "escenarios_con_repeticiones": len(cons),
        "tasa_error": round(sum(f["error"] for f in filas) / n, 3) if n else None,
        "tasa_truncadas": round(sum(f["respuesta_truncada"] for f in filas) / n, 3) if n else None,
        "correcciones_auditoria": sum(f["correcciones_auditoria"] for f in filas),
        "ajustes_compuerta": sum(f["compuerta_ajusto"] for f in filas),
        "latencia_p50_s": _percentil([f["segundos"] for f in filas], 0.5),
        "latencia_p95_s": _percentil([f["segundos"] for f in filas], 0.95),
        "latencia_media_reporte_s": round(statistics.mean(f["segundos"] for f in reportes), 1) if reportes else None,
        "latencia_media_consulta_s": round(statistics.mean(f["segundos"] for f in consultas), 1) if consultas else None,
        "tokens_total": total_tok,
        "tokens_medio_reporte": round(statistics.mean(f["tokens"] for f in reportes)) if reportes else None,
        "tokens_medio_consulta": round(statistics.mean(f["tokens"] for f in consultas)) if consultas else None,
        "pct_cuota_diaria_total": round(100 * total_tok / CUOTA_DIARIA_TOKENS, 1),
        "llamadas_llm_total": sum(f["llamadas_llm"] for f in filas),
        "herramientas_total": total_herr,
        "redundantes_total": sum(f["redundantes"] for f in filas),
        "tasa_redundancia": round(sum(f["redundantes"] for f in filas) / total_herr, 2) if total_herr else 0.0,
    }


# ----------------------------------------------------------------------------- KPI del proyecto
# Metas propuestas: el equipo debe validarlas antes de la presentación.
METAS = {
    "precision": 0.95,          # >= 95% de chequeos correctos
    "consistencia": 0.90,       # >= 90% de corridas con el mismo resultado
    "latencia_p95_s": 180,      # <= 3 minutos por reporte de falla
    "tokens_por_reporte": 12_000,
    "respuestas_completas": 1.0,
}


def kpis(filas: list[dict]) -> list[dict]:
    """Los 5 KPI del proyecto, con valor actual, meta y si se cumple (None = sin medir)."""
    res = resumen(filas)
    reportes = [f for f in filas if f["tipo"] == "reporte de falla"]
    n = len(filas)
    completas = sum(not f["respuesta_truncada"] and not f["error"] for f in filas) / n if n else None
    p95 = _percentil([f["segundos"] for f in reportes], 0.95)

    def fila(nombre, pregunta, valor, meta, formato, mayor_es_mejor, indicador):
        if valor is None:
            cumple = None
        else:
            cumple = valor >= meta if mayor_es_mejor else valor <= meta
        return {"kpi": nombre, "pregunta": pregunta, "valor": valor, "meta": meta, "formato": formato,
                "mayor_es_mejor": mayor_es_mejor, "cumple": cumple, "indicador": indicador}

    return [
        fila("Precisión de decisiones", "¿Crea la OT correcta, con la criticidad, el estado y los avisos correctos?",
             res["precision_media"], METAS["precision"], "pct", True, "IE1"),
        fila("Consistencia", "¿Si le doy el mismo reporte varias veces, decide lo mismo?",
             res["consistencia_media"], METAS["consistencia"], "pct", True, "IE1"),
        fila("Tiempo de respuesta (p95)", "¿Cuánto espera el técnico por un reporte de falla en el peor caso habitual?",
             p95, METAS["latencia_p95_s"], "s", False, "IE2"),
        fila("Costo por reporte", "¿Cuántos tokens gasta cada reporte de falla?",
             res["tokens_medio_reporte"], METAS["tokens_por_reporte"], "tokens", False, "IE2"),
        fila("Respuestas completas", "¿Qué parte de las respuestas llega entera y sin error?",
             round(completas, 3) if completas is not None else None, METAS["respuestas_completas"], "pct", True, "IE1"),
    ]


def formatear_kpi(valor, formato) -> str:
    if valor is None:
        return "sin medir"
    if formato == "pct":
        return f"{100 * valor:.0f}%"
    if formato == "s":
        return f"{valor:.0f} s"
    return f"{valor:,.0f}".replace(",", ".")


def analizar(ruta_trazas: str | Path, ruta_esperados: str | Path | None = None) -> tuple[list[dict], dict, list[dict]]:
    trazas = cargar_trazas(ruta_trazas)
    esperados = cargar_esperados(ruta_esperados)
    filas = [metricas_solicitud(t, buscar_esperado(t, esperados)) for t in trazas]
    return filas, resumen(filas), consistencia(filas)


# ----------------------------------------------------------------------------- CLI
def main():
    ap = argparse.ArgumentParser(description="Métricas de observabilidad del Agente SH-32")
    ap.add_argument("--trazas", default=RAIZ / "evidencias" / "trazas_agente.jsonl")
    ap.add_argument("--esperados", default=RAIZ / "observabilidad" / "esperados_ev02.json")
    ap.add_argument("--salida", default=RAIZ / "observabilidad" / "resultados")
    a = ap.parse_args()

    filas, res, cons = analizar(a.trazas, a.esperados)
    salida = Path(a.salida)
    salida.mkdir(parents=True, exist_ok=True)

    import csv
    with (salida / "metricas_por_solicitud.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(filas[0].keys()))
        w.writeheader()
        w.writerows(filas)
    (salida / "resumen_metricas.json").write_text(json.dumps({"resumen": res, "consistencia": cons},
                                                             ensure_ascii=False, indent=2), encoding="utf-8")
    redund = [{"solicitud": t.get("id"), **r} for t in cargar_trazas(a.trazas) for r in herramientas_redundantes(t)]
    (salida / "llamadas_redundantes.json").write_text(json.dumps(redund, ensure_ascii=False, indent=2),
                                                      encoding="utf-8")

    etapas = [{"solicitud": t.get("id"), **e} for t in cargar_trazas(a.trazas) for e in tiempo_por_etapa(t)]
    (salida / "latencia_por_etapa.json").write_text(json.dumps(etapas, ensure_ascii=False, indent=2),
                                                    encoding="utf-8")

    tabla_kpi = kpis(filas)
    (salida / "kpis.json").write_text(json.dumps(tabla_kpi, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"{len(filas)} solicitudes analizadas -> {salida}")
    print("\nKPI del proyecto:")
    for k in tabla_kpi:
        estado = {True: "cumple", False: "NO cumple", None: "sin medir"}[k["cumple"]]
        signo = ">=" if k["mayor_es_mejor"] else "<="
        print(f"  {k['kpi']:28s} {formatear_kpi(k['valor'], k['formato']):>10s}  meta {signo} "
              f"{formatear_kpi(k['meta'], k['formato']):>8s}  {estado}")
    print()
    for k, v in res.items():
        print(f"  {k:28s} {v}")
    print("\nPor solicitud:")
    for f in filas:
        print(f"  {f['escenario']:4s} {f['tipo']:16s} {f['segundos']:6.1f}s {f['tokens']:6d} tok "
              f"red={f['redundantes']} trunc={f['respuesta_truncada']} prec={f['precision']} "
              f"{('FALLA: ' + f['chequeos_fallidos']) if f['chequeos_fallidos'] else ''}")


if __name__ == "__main__":
    main()
