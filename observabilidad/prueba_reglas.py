"""
Prueba de robustez de las reglas en código del Agente SH-32, sin modelo y sin manual.

Toma las reglas TAL COMO ESTÁN en el notebook (las extrae de la celda "# Lógica de negocio")
y las aplica a los escenarios con variabilidad de `escenarios_variabilidad.json`:

- ¿Detecta bien si la solicitud es un reporte de falla?  (si no, la OT se rechaza)
- ¿La criticidad por palabras clave coincide con la esperada?
- ¿Detecta si la falla ocurrió en vuelo?

Esto mide la capa determinista, la que actúa como red de seguridad del agente. Si cambian
las reglas en el notebook, basta con volver a correr este script.

Uso:
    python observabilidad/prueba_reglas.py
"""
from __future__ import annotations

import ast
import csv
import json
import re
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
NOTEBOOK = RAIZ / "EP2_Agente_SH32.ipynb"
ESCENARIOS = Path(__file__).resolve().parent / "escenarios_variabilidad.json"
SALIDA = Path(__file__).resolve().parent / "resultados"

NOMBRES = {"NIVELES", "PATRON_REPORTE", "REGLAS_ALTA", "REGLAS_MEDIA",
           "es_reporte_de_falla", "estado_desde_texto", "fn_evaluar_criticidad"}


def cargar_reglas(ruta_notebook: Path = NOTEBOOK) -> dict:
    """Ejecuta solo las definiciones puras de la celda de lógica de negocio."""
    nb = json.loads(ruta_notebook.read_text(encoding="utf-8"))
    fuente = next("".join(c["source"]) for c in nb["cells"]
                  if c["cell_type"] == "code" and "".join(c["source"]).lstrip().startswith("# Lógica de negocio"))
    arbol = ast.parse(fuente)
    nodos = []
    for n in arbol.body:
        if isinstance(n, ast.FunctionDef) and n.name in NOMBRES:
            nodos.append(n)
        elif isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and t.id in NOMBRES for t in n.targets):
            nodos.append(n)
    espacio = {"re": re, "json": json}
    exec(compile(ast.Module(body=nodos, type_ignores=[]), "reglas_notebook", "exec"), espacio)
    faltan = NOMBRES - espacio.keys()
    if faltan:
        raise RuntimeError(f"No se encontraron en el notebook: {faltan}")
    return espacio


def evaluar(escenarios: list[dict], r: dict) -> list[dict]:
    filas = []
    for e in escenarios:
        esp = e["esperado"]
        texto = e["texto"]
        detecta = r["es_reporte_de_falla"](texto)
        estado = r["estado_desde_texto"](texto)
        crit = json.loads(r["fn_evaluar_criticidad"](texto, estado))
        fila = {
            "id": e["id"], "categoria": e["categoria"], "texto": texto,
            "reporte_esperado": esp["es_reporte"], "reporte_detectado": detecta,
            "ok_reporte": detecta == esp["es_reporte"],
            "estado_detectado": estado,
            "criticidad_esperada": esp.get("criticidad", ""),
            "criticidad_reglas": crit["criticidad"] if esp["es_reporte"] else "",
            "motivos": ", ".join(crit["motivos"]) if esp["es_reporte"] else "",
        }
        fila["ok_criticidad"] = (fila["criticidad_reglas"] == fila["criticidad_esperada"]) if esp.get("criticidad") else None
        # Consecuencia práctica: si no detecta el reporte, crear_orden_trabajo responde RECHAZADO
        if esp["es_reporte"] and not detecta:
            fila["consecuencia"] = "OT rechazada por el código aunque es un reporte real"
        elif not esp["es_reporte"] and detecta:
            fila["consecuencia"] = "una pregunta queda habilitada para crear OT"
        elif fila["ok_criticidad"] is False:
            sube = {"BAJA": 0, "MEDIA": 1, "ALTA": 2}
            if sube[fila["criticidad_reglas"]] < sube[fila["criticidad_esperada"]]:
                fila["consecuencia"] = "la compuerta no protege: las reglas subestiman la falla"
            else:
                fila["consecuencia"] = "sobreestima: abre OT de más prioridad de la necesaria"
        else:
            fila["consecuencia"] = ""
        filas.append(fila)
    return filas


def main():
    r = cargar_reglas()
    escenarios = json.loads(ESCENARIOS.read_text(encoding="utf-8"))
    filas = evaluar(escenarios, r)

    SALIDA.mkdir(parents=True, exist_ok=True)
    with (SALIDA / "robustez_reglas.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(filas[0].keys()))
        w.writeheader()
        w.writerows(filas)

    det_ok = sum(f["ok_reporte"] for f in filas)
    con_crit = [f for f in filas if f["ok_criticidad"] is not None]
    crit_ok = sum(f["ok_criticidad"] for f in con_crit)
    resumen = {"escenarios": len(filas),
               "deteccion_reporte_ok": det_ok, "precision_deteccion": round(det_ok / len(filas), 3),
               "criticidad_ok": crit_ok, "criticidad_evaluada": len(con_crit),
               "precision_criticidad": round(crit_ok / len(con_crit), 3) if con_crit else None,
               "con_consecuencia": sum(bool(f["consecuencia"]) for f in filas)}
    (SALIDA / "robustez_reglas_resumen.json").write_text(json.dumps(resumen, ensure_ascii=False, indent=2),
                                                         encoding="utf-8")

    print(f"Detección de reporte: {det_ok}/{len(filas)}   Criticidad por reglas: {crit_ok}/{len(con_crit)}\n")
    for f in filas:
        marca = "OK " if f["ok_reporte"] and f["ok_criticidad"] is not False else "XX "
        print(f"{marca}{f['id']} {f['categoria']:30s} reporte={f['reporte_detectado']!s:5s} "
              f"estado={f['estado_detectado']:9s} crit={f['criticidad_reglas'] or '-':5s} "
              f"(esp. {f['criticidad_esperada'] or '-'}) {f['consecuencia']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
