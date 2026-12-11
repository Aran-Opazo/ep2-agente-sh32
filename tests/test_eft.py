"""Pruebas de la EFT que no necesitan el modelo: el cálculo de KPI reproduce los números de la EP3."""
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ / "observabilidad"))
import comparar_ep3_eft as c  # noqa: E402


def test_kpis_ep3_reproducen_el_informe():
    filas, kpis, res, excluidas = c.analizar(c.cargar(RAIZ / "evidencias" / "observabilidad_EP3"))
    k = {x["kpi"]: x["valor"] for x in kpis}
    assert len(filas) == 11 and excluidas == 2
    assert round(k["Precisión de decisiones"], 2) == 0.84
    assert k["Consistencia"] == 0.67
    assert k["Costo por reporte"] == 59469
    assert round(k["Respuestas completas"], 2) == 0.64


def test_v17_normativa_en_la_bateria():
    import json
    es = json.loads((RAIZ / "observabilidad" / "escenarios_variabilidad.json").read_text(encoding="utf-8"))
    v17 = next(e for e in es if e["id"] == "V17")
    assert v17["esperado"]["cita_normativa"] and not v17["esperado"]["crea_ot"]
