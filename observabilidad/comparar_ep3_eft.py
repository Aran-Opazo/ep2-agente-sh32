"""Compara los KPI de la EP3 (modo base, 3 corridas) con los de la EFT (modo mejorado).

Uso (desde la raíz del repositorio):
    python observabilidad/comparar_ep3_eft.py                      # solo EP3 si aún no hay corridas EFT
    python observabilidad/comparar_ep3_eft.py --eft evidencias/observabilidad_EFT

Criterio EP3 (el mismo del informe): se excluyen las corridas cortadas por la cuota DIARIA de Groq,
porque no reflejan el comportamiento del agente sino el límite de la cuenta.
"""
from __future__ import annotations
import argparse, json, sys, statistics
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ / "observabilidad"))
import metricas  # noqa: E402

ESPERADOS = RAIZ / "observabilidad" / "escenarios_variabilidad.json"


def cuota_diaria(t: dict) -> bool:
    e = (t.get("error") or "").lower()
    return "per day" in e or "tpd" in e


def cargar(carpeta: Path) -> list[dict]:
    trazas = []
    for arch in sorted(carpeta.glob("**/trazas_observabilidad.jsonl")):
        for t in metricas.cargar_trazas(arch):
            t["_origen"] = arch.parent.name
            trazas.append(t)
    return trazas


def analizar(trazas: list[dict]):
    esperados = metricas.cargar_esperados(ESPERADOS)
    validas = [t for t in trazas if not cuota_diaria(t)]
    filas = [metricas.metricas_solicitud(t, metricas.buscar_esperado(t, esperados)) for t in validas]
    return filas, metricas.kpis(filas), metricas.resumen(filas), len(trazas) - len(validas)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ep3", default=RAIZ / "evidencias" / "observabilidad_EP3")
    ap.add_argument("--eft", default=RAIZ / "evidencias" / "observabilidad_EFT")
    ap.add_argument("--salida", default=RAIZ / "observabilidad" / "resultados" / "comparacion_ep3_eft.json")
    a = ap.parse_args()

    bloques = {}
    for nombre, carpeta in (("EP3 (base)", Path(a.ep3)), ("EFT (mejorado)", Path(a.eft))):
        trazas = cargar(carpeta) if carpeta.exists() else []
        if not trazas:
            print(f"{nombre}: sin trazas en {carpeta}")
            continue
        filas, kpi, res, excluidas = analizar(trazas)
        bloques[nombre] = {"filas": filas, "kpis": kpi, "resumen": res, "excluidas_por_cuota": excluidas}
        print(f"\n{nombre}: {len(filas)} solicitudes válidas ({excluidas} excluidas por cuota diaria)")
        for k in kpi:
            estado = {True: "cumple", False: "NO cumple", None: "sin medir"}[k["cumple"]]
            print(f"  {k['kpi']:28s} {metricas.formatear_kpi(k['valor'], k['formato']):>10s}  {estado}")
        rep = [f for f in filas if f["tipo"] == "reporte de falla"]
        if rep:
            print(f"  mediana tokens por reporte     {statistics.median(f['tokens'] for f in rep):>10,.0f}")
        print("  " + ", ".join(f"{f['escenario']}:{f['precision']}" for f in filas))

    Path(a.salida).parent.mkdir(parents=True, exist_ok=True)
    Path(a.salida).write_text(json.dumps({k: {"kpis": v["kpis"], "resumen": v["resumen"],
                                              "excluidas_por_cuota": v["excluidas_por_cuota"],
                                              "por_escenario": [{c: f[c] for c in ("escenario", "corrida", "tipo",
                                                  "segundos", "tokens", "precision", "chequeos_fallidos",
                                                  "respuesta_truncada", "ots", "correos")} for f in v["filas"]]}
                                          for k, v in bloques.items()}, ensure_ascii=False, indent=2,
                                         default=str), encoding="utf-8")
    print("\nGuardado en", a.salida)


if __name__ == "__main__":
    main()
