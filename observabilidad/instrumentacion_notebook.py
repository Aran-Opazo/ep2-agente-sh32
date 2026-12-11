"""
Instrumentación de observabilidad para el notebook del Agente SH-32 (EP3 y EFT).

NO modifica el notebook: se ejecuta en una celda nueva DESPUÉS de la sección 5
("Equipo de agentes"), cuando ya existen `SistemaJerarquico`, las herramientas y la memoria:

    exec(open("observabilidad/instrumentacion_notebook.py", encoding="utf-8").read())

Agrega a cada traza:
- duracion_ms y caracteres de salida de cada herramienta (+ si el manual respondió SIN_RESULTADOS)
- detalle de cada llamada al LLM: agente, segundos, tokens de entrada/salida, finish_reason
  (finish_reason = "length" significa que la respuesta se cortó por el límite de max_tokens)
- llamadas fallidas al LLM (por ejemplo 429 por límite de tokens por minuto)
- tiempo en LLM, tiempo en herramientas y tiempo restante (esperas/overhead)
- memoria RAM del proceso (rss_mb)
- escenario_id y corrida, para medir consistencia

Las trazas enriquecidas se guardan en evidencias/trazas_observabilidad.jsonl y se pueden
analizar con observabilidad/metricas.py o ver en observabilidad/dashboard.py.

Después de ejecutarlo:
    correr_escenarios("observabilidad/escenarios_variabilidad.json", ids=["V01", "V04"], repeticiones=3)
"""
import copy
import json
import re
import threading
import time
from pathlib import Path

import litellm

try:
    import psutil
except ImportError:          # Colab lo trae instalado; en local es opcional
    psutil = None

ARCH_TRAZAS_OBS = DIR_EVIDENCIA / "trazas_observabilidad.jsonl"
LLAMADAS_LLM = []
_LOCK_LLM = threading.Lock()
_ROL = re.compile(r"You are (.+?)\.", re.S)


# ---------------------------------------------------------------- 1. Llamadas al LLM (LiteLLM)
# "openai/qwen/..." y "openai/mistral-..." no son modelos nativos de OpenAI, así que CrewAI
# los envía por LiteLLM. Sus callbacks entregan tiempos y tokens exactos de cada llamada.
def _agente_desde_mensajes(kwargs):
    for m in kwargs.get("messages") or []:
        if m.get("role") == "system":
            hallado = _ROL.search(str(m.get("content", "")))
            if hallado:
                return hallado.group(1).strip()[:60]
    return "?"


def _registrar_llm_ok(kwargs, respuesta, inicio, fin):
    try:
        uso = getattr(respuesta, "usage", None)
        eleccion = (getattr(respuesta, "choices", None) or [None])[0]
        with _LOCK_LLM:
            LLAMADAS_LLM.append({
                "inicio": inicio.timestamp(), "segundos": round((fin - inicio).total_seconds(), 2),
                "agente": _agente_desde_mensajes(kwargs),
                "tokens_entrada": getattr(uso, "prompt_tokens", None),
                "tokens_salida": getattr(uso, "completion_tokens", None),
                "finish_reason": getattr(eleccion, "finish_reason", None),
                "error": None})
    except Exception:
        pass


def _registrar_llm_error(kwargs, respuesta, inicio, fin):
    try:
        exc = kwargs.get("exception")
        with _LOCK_LLM:
            LLAMADAS_LLM.append({
                "inicio": inicio.timestamp(), "segundos": round((fin - inicio).total_seconds(), 2),
                "agente": _agente_desde_mensajes(kwargs), "tokens_entrada": None, "tokens_salida": None,
                "finish_reason": None, "error": f"{type(exc).__name__}: {str(exc)[:160]}" if exc else "error"})
    except Exception:
        pass


for _lista, _fn in ((litellm.success_callback, _registrar_llm_ok), (litellm.failure_callback, _registrar_llm_error)):
    if not any(getattr(f, "__name__", "") == _fn.__name__ for f in _lista):
        _lista.append(_fn)


# ---------------------------------------------------------------- 2. Duración de las herramientas
def _medir(clase):
    if getattr(clase, "_medida", False):
        return
    original = clase._run

    def _run_medido(self, *args, **kwargs):
        t = time.perf_counter()
        error = None
        try:
            salida = original(self, *args, **kwargs)
            return salida
        except Exception as e:
            error = f"{type(e).__name__}: {str(e)[:120]}"
            salida = ""
            raise
        finally:
            # _registrar() agregó la entrada al empezar; es la última de la lista
            if TRAZA_ACTUAL and TRAZA_ACTUAL[-1].get("herramienta") == self.name:
                TRAZA_ACTUAL[-1]["duracion_ms"] = round((time.perf_counter() - t) * 1000, 1)
                TRAZA_ACTUAL[-1]["chars_salida"] = len(str(salida))
                TRAZA_ACTUAL[-1]["sin_resultados"] = "SIN_RESULTADOS_RELEVANTES" in str(salida)
                TRAZA_ACTUAL[-1]["rechazado"] = str(salida).startswith("RECHAZADO")
                if error:
                    TRAZA_ACTUAL[-1]["error"] = error

    clase._run = _run_medido
    clase._medida = True


for _c in (ToolManual, ToolHistorial, ToolStock, ToolCriticidad, ToolOT, ToolCorreo):
    _medir(_c)
if "ToolNormativa" in globals():          # EFT: fuente externa (DAN 43)
    _medir(ToolNormativa)


# ---------------------------------------------------------------- 3. Traza enriquecida
if not hasattr(SistemaJerarquico, "_atender_original"):
    SistemaJerarquico._atender_original = SistemaJerarquico.atender


def _atender_observado(self, solicitud, mostrar=True, escenario_id=None, corrida=1):
    with _LOCK_LLM:
        LLAMADAS_LLM.clear()
    inicio = time.time()
    traza = SistemaJerarquico._atender_original(self, solicitud, mostrar=mostrar)
    time.sleep(1)                       # los callbacks de LiteLLM corren en otro hilo
    with _LOCK_LLM:
        llamadas = [c for c in LLAMADAS_LLM if c["inicio"] >= inicio - 1]
    s_llm = sum(c["segundos"] for c in llamadas)
    s_herr = sum((u.get("duracion_ms") or 0) for u in traza["herramientas"]) / 1000
    traza.update({
        "escenario_id": escenario_id, "corrida": corrida,
        "llamadas_llm_detalle": llamadas,
        "s_llm": round(s_llm, 1), "s_herramientas": round(s_herr, 2),
        "s_espera_overhead": round(max(traza["segundos"] - s_llm - s_herr, 0), 1),
        "llm_cortadas_por_limite": sum(c.get("finish_reason") == "length" for c in llamadas),
        "llm_fallidas": sum(bool(c.get("error")) for c in llamadas),
        # El contador de CrewAI (traza["tokens"]) deja fuera parte de las llamadas (hallazgo de la EP3):
        # el costo real es la suma de los tokens que informa el proveedor en cada llamada.
        "tokens_reales": sum((c.get("tokens_entrada") or 0) + (c.get("tokens_salida") or 0) for c in llamadas),
        "rss_mb": round(psutil.Process().memory_info().rss / 2**20, 1) if psutil else None,
    })
    with ARCH_TRAZAS_OBS.open("a", encoding="utf-8") as f:
        f.write(json.dumps(traza, ensure_ascii=False, default=str) + "\n")
    if mostrar:
        print(f"[observabilidad] LLM {traza['s_llm']} s · herramientas {traza['s_herramientas']} s · "
              f"espera/overhead {traza['s_espera_overhead']} s · llamadas {len(llamadas)} "
              f"(cortadas {traza['llm_cortadas_por_limite']}, fallidas {traza['llm_fallidas']})")
    return traza


SistemaJerarquico.atender = _atender_observado


# ---------------------------------------------------------------- 4. Corridas aisladas y repetidas
def _foto_estado():
    """Guarda OT, correos, memoria de largo plazo e inventario para restaurarlos después."""
    return {
        "ot": ARCH_OT.read_text(encoding="utf-8") if ARCH_OT.exists() else None,
        "correos": ARCH_CORREOS.read_text(encoding="utf-8") if ARCH_CORREOS.exists() else None,
        "mem_registro": memoria_lp.registro.read_text(encoding="utf-8") if memoria_lp.registro.exists() else None,
        "mem_vs": memoria_lp.vs.serialize_to_bytes() if memoria_lp.vs is not None else None,
        "inventario": copy.deepcopy(ENTORNO["inventario"]),
    }


def _restaurar(foto):
    for arch, txt in ((ARCH_OT, foto["ot"]), (ARCH_CORREOS, foto["correos"]),
                      (memoria_lp.registro, foto["mem_registro"])):
        if txt is None:
            arch.unlink(missing_ok=True)
        else:
            arch.write_text(txt, encoding="utf-8")
    if foto["mem_vs"] is not None:
        memoria_lp.vs = FAISS.deserialize_from_bytes(foto["mem_vs"], embeddings,
                                                     allow_dangerous_deserialization=True)
        memoria_lp.vs.save_local(str(memoria_lp.carpeta))
    ENTORNO["inventario"].clear()
    ENTORNO["inventario"].update(copy.deepcopy(foto["inventario"]))


# Tokens REALES estimados por solicitud (EP3: ~59.000 por reporte en modo base). En modo mejorado se
# usa una estimación conservadora; el presupuesto se descuenta con los tokens reales medidos.
TOKENS_ESTIMADOS = ({"reporte": 30_000, "consulta": 8_000} if globals().get("MEJORADO")
                    else {"reporte": 59_000, "consulta": 15_000})


def correr_escenarios(ruta="observabilidad/escenarios_variabilidad.json", ids=None, repeticiones=1,
                      presupuesto_tokens=150_000, mostrar=False, estado_limpio=True):
    """Corre cada escenario `repeticiones` veces, cada corrida desde el mismo estado inicial.

    - ids: lista de escenarios a correr (None = todos).
    - presupuesto_tokens: se detiene antes de pasarse (la cuenta gratuita de Groq da 200.000/día).
    - estado_limpio: cada corrida parte sin OT ni correos previos (si no, la idempotencia devolvería
      la OT de una corrida anterior y no se mediría lo mismo). El historial simulado se mantiene.
    Devuelve la lista de trazas. Todas quedan en evidencias/trazas_observabilidad.jsonl.
    """
    escenarios = json.loads(Path(ruta).read_text(encoding="utf-8"))
    if ids:
        escenarios = [e for e in escenarios if e["id"] in ids]
    estimado = sum(TOKENS_ESTIMADOS["reporte" if e["esperado"].get("es_reporte") else "consulta"]
                   for e in escenarios) * repeticiones
    print(f"{len(escenarios)} escenarios x {repeticiones} corrida(s). Estimado: ~{estimado:,} tokens "
          f"(presupuesto {presupuesto_tokens:,}).")
    trazas, usados = [], 0
    for rep in range(1, repeticiones + 1):
        for e in escenarios:
            costo = TOKENS_ESTIMADOS["reporte" if e["esperado"].get("es_reporte") else "consulta"]
            if usados + costo > presupuesto_tokens:
                print(f"Se detiene para no pasar el presupuesto ({usados:,} tokens usados).")
                return trazas
            foto = _foto_estado()
            try:
                if estado_limpio:
                    ARCH_OT.unlink(missing_ok=True)
                    ARCH_CORREOS.unlink(missing_ok=True)
                for codigo, stock in e.get("preparacion", {}).get("stock", {}).items():
                    ENTORNO["inventario"][codigo]["stock"] = stock
                sesion = SistemaJerarquico(f"obs-{e['id']}-r{rep}")   # sesión limpia: sin memoria de corto plazo
                t = sesion.atender(e["texto"], mostrar=mostrar, escenario_id=e["id"], corrida=rep)
            finally:
                _restaurar(foto)
            usados += t.get("tokens_reales") or t.get("tokens") or 0
            trazas.append(t)
            ots = ", ".join(f"{o['criticidad']}/{o['estado']}" for o in t["ots_creadas"]) or "sin OT"
            print(f"  {e['id']} r{rep}: {t['segundos']} s, {t.get('tokens')} tok, {ots}"
                  + (f"  ERROR: {t['error'][:80]}" if t.get("error") else ""))
            if t.get("error") and ("per day" in t["error"].lower() or "tpd" in t["error"].lower()):
                print("Se agotó la cuota diaria: se detienen las corridas.")
                return trazas
            pausa()
    print(f"Listo: {len(trazas)} corridas, {usados:,} tokens. Trazas en {ARCH_TRAZAS_OBS}")
    return trazas


print("Observabilidad activa: herramientas con duración, llamadas al LLM con tokens y finish_reason.")
print(f"Trazas enriquecidas -> {ARCH_TRAZAS_OBS}")
print('Para correr escenarios: correr_escenarios(ids=["V01", "V04"], repeticiones=3)')
