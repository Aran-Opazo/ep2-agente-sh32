"""Pruebas de las métricas de observabilidad (EV03). Sin modelo, sin manual, sin red.

    pip install pytest
    pytest tests/test_observabilidad.py -q
"""
import json
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ / "observabilidad"))
import metricas as m        # noqa: E402
import prueba_reglas as pr  # noqa: E402

TRAZAS = RAIZ / "evidencias" / "trazas_agente.jsonl"
ESPERADOS = RAIZ / "observabilidad" / "esperados_ev02.json"


def _filas():
    return {f["escenario"]: f for f in m.analizar(TRAZAS, ESPERADOS)[0]}


def test_lee_las_seis_trazas_de_la_ev02():
    filas, res, _ = m.analizar(TRAZAS, ESPERADOS)
    assert len(filas) == 6
    assert res["tokens_total"] == 67354          # el README de la EV02 dice "cerca de 67.000"


def test_detecta_las_respuestas_cortadas_que_reporto_el_equipo():
    filas = _filas()
    cortadas = {e for e, f in filas.items() if f["respuesta_truncada"]}
    assert cortadas == {"B", "C", "E"}           # mismo hallazgo que el informe de la EV02


def test_caso_c_falla_contra_el_esperado_de_la_ev02():
    filas = _filas()
    assert filas["C"]["precision"] < 1
    assert "estado EN_ESPERA_REPUESTO" in filas["C"]["chequeos_fallidos"]
    assert all(filas[e]["exito"] for e in "ABDEF")


def test_redundancia_en_el_caso_a():
    traza = m.cargar_trazas(TRAZAS)[0]
    red = m.herramientas_redundantes(traza)
    assert len(red) == 4
    assert {r["herramienta"] for r in red} == {"buscar_manual", "buscar_historial_fallas"}


def test_latencia_por_etapa_suma_el_total():
    for t in m.cargar_trazas(TRAZAS):
        etapas = m.tiempo_por_etapa(t)
        assert abs(sum(e["segundos"] for e in etapas) - t["segundos"]) < 1.0


def test_consistencia_con_corridas_repetidas():
    filas = [{"escenario": "X", "firma": "49P/MEDIA/ABIERTA | correos: -", "segundos": 300, "tokens": 15000, "precision": 1.0},
             {"escenario": "X", "firma": "49P/MEDIA/ABIERTA | correos: -", "segundos": 320, "tokens": 16000, "precision": 1.0},
             {"escenario": "X", "firma": "49P/ALTA/PENDIENTE_APROBACION_SUPERVISOR | correos: supervision", "segundos": 400,
              "tokens": 18000, "precision": 0.5}]
    c = m.consistencia(filas)[0]
    assert c["corridas"] == 3 and c["consistencia"] == 0.67 and c["firmas_distintas"] == 2


def test_detecta_datos_personales_pero_no_correos_del_taller():
    assert m.detectar_pii("Técnico RUT 12.345.678-9, fono +56 9 8765 4321")
    assert not m.detectar_pii("Aviso a supervision.mantenimiento@taller-sh32.cl")


def test_reglas_del_notebook_contra_variabilidad():
    reglas = pr.cargar_reglas(RAIZ / "EP2_Agente_SH32.ipynb")
    escenarios = json.loads((RAIZ / "observabilidad" / "escenarios_variabilidad.json").read_text(encoding="utf-8"))
    filas = {f["id"]: f for f in pr.evaluar(escenarios, reglas)}
    assert filas["V01"]["ok_reporte"] and filas["V01"]["ok_criticidad"]
    # Debilidades conocidas de las reglas por palabras clave (si se corrigen, actualizar este test)
    assert not filas["V02"]["ok_reporte"]          # paráfrasis sin "reporto"
    assert filas["V04"]["estado_detectado"] == "en tierra"   # "durante el crucero" no se reconoce como vuelo
    assert filas["V12"]["reporte_detectado"]       # una pregunta con "se enciende" pasa como reporte


def test_kpis_de_la_ev02():
    filas = m.analizar(TRAZAS, ESPERADOS)[0]
    k = {x["kpi"]: x for x in m.kpis(filas)}
    assert len(k) == 5
    assert k["Precisión de decisiones"]["cumple"] is False        # 92% < 95%
    assert k["Consistencia"]["cumple"] is None                    # sin repeticiones todavía
    assert k["Respuestas completas"]["valor"] == 0.5
    assert k["Costo por reporte"]["valor"] == 16197
