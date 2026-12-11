"""Prueba de humo del notebook EFT SIN red ni API key, en modo base o mejorado.

Uso (desde la raíz del repositorio):
    python tests/prueba_sin_api/correr_eft.py EFT_Agente_SH32.ipynb _prueba "Manual electrico SH-32.pdf" DAN43.pdf mejorado
Verifica la orquestación y la lógica determinista (compuerta, auditoría, mejoras), NO la calidad del LLM real.
"""
import json, os, sys, shutil, csv
from pathlib import Path
import nbformat
from nbclient import NotebookClient

nb_in, trabajo, manual, norma = (Path(a).resolve() for a in sys.argv[1:5])
modo = sys.argv[5] if len(sys.argv) > 5 else "mejorado"
kernel = sys.argv[6] if len(sys.argv) > 6 else "python3"
shutil.rmtree(trabajo, ignore_errors=True)
(trabajo / "EP2_SH32/manuales").mkdir(parents=True)
(trabajo / "EP2_SH32/normativa").mkdir(parents=True)
shutil.copy(manual, trabajo / "EP2_SH32/manuales/Manual electrico SH-32.pdf")
shutil.copy(norma, trabajo / "EP2_SH32/normativa/DAN43_Mantenimiento_DGAC_2022.pdf")

nb = nbformat.read(nb_in, as_version=4)
fakes = (Path(__file__).parent / "fakes.py").read_text(encoding="utf-8")
nb.cells.insert(0, nbformat.v4.new_code_cell(fakes + "\nimport os\nos.environ['LLM_API_KEY']='clave-de-prueba'\n"))
for c in nb.cells:
    if c.cell_type == "code":
        c.source = c.source.replace("PAUSA_ENTRE_ESCENARIOS = 30", "PAUSA_ENTRE_ESCENARIOS = 0")
        c.source = c.source.replace('MODO = "mejorado"', f'MODO = "{modo}"')
        if os.getenv("BATERIA") != "1":
            c.source = c.source.replace("CORRER_BATERIA = True", "CORRER_BATERIA = False")
        else:
            c.source = c.source.replace("CORRIDA = 1 ", f"CORRIDA = {os.getenv('CORRIDA', '1')} ")

NotebookClient(nb, timeout=1200, kernel_name=kernel, allow_errors=False,
               resources={"metadata": {"path": str(trabajo)}}).execute()
nbformat.write(nb, trabajo / "ejecutado_sin_api.ipynb")

ev = trabajo / "EP2_SH32/evidencias"
ots = {o["aeronave"] + "/" + o["componente"]: o for o in json.loads((ev / "ordenes_trabajo.json").read_text(encoding="utf-8"))}
correos = json.loads((ev / "correos_enviados.json").read_text(encoding="utf-8"))
tr = [json.loads(l) for l in (ev / "trazas_agente.jsonl").read_text(encoding="utf-8").splitlines()]
pruebas = list(csv.DictReader(open(ev / "pruebas_herramientas.csv", encoding="utf-8")))
para = lambda dom: [c for c in correos if dom in c["para"]]
A, B, C, D, E = tr[0], tr[1], tr[2], tr[3], tr[4]
F = tr[5] if len(tr) > 5 else None

checks = [
    ("§4.1: todas las pruebas de herramientas OK", all(p["resultado"] == "OK" for p in pruebas)),
    ("A: OT 49P SH-32-01 ABIERTA", ots.get("SH-32-01/49P", {}).get("estado") == "ABIERTA"),
    ("A: pasó por los 3 especialistas", len(A["agentes"]) == 3),
    ("A: sin correos", not A["correos"]),
    ("B: OT ALTA pendiente de aprobación", ots.get("SH-32-02/49P", {}).get("estado") == "PENDIENTE_APROBACION_SUPERVISOR"),
    ("B: correo a supervisión", any("supervision" in c["para"] for c in B["correos"])),
    ("C: correo a abastecimiento", any("abastecimiento" in c["para"] for c in C["correos"])),
    ("D: fuera de dominio no escribe", not D["ots_creadas"] and not D["correos"]),
    ("E: seguimiento sin OT nueva", not E["ots_creadas"]),
    ("F: sesión 2 sin OT nueva", F is not None and not F["ots_creadas"]),
    ("Sin errores en las trazas", not any(t["error"] for t in tr)),
]
if modo == "mejorado":
    checks += [
        ("M4: C (TR2) queda ALTA pendiente", ots.get("SH-32-03/TR2", {}).get("criticidad") == "ALTA"),
        ("C: avisa a supervisión y a bodega", {"supervision", "abastecimiento"} <= {c["para"].split("@")[0].split(".")[0] for c in C["correos"]}),
        ("D: clasificado fuera de dominio sin llamar al modelo", D["tipo_solicitud"] == "fuera_dominio" and not D["llamadas_LLM"]),
        ("E: clasificado como seguimiento", E["tipo_solicitud"] == "seguimiento"),
        ("Respuestas sin 'Thought:'", not any("Thought:" in t["respuesta"] for t in tr)),
        ("Trazas registran modo y tipo", all(t.get("modo") == "mejorado" and t.get("tipo_solicitud") for t in tr)),
    ]
else:
    checks += [("C: OT TR2 EN_ESPERA_REPUESTO (EP3)", ots.get("SH-32-03/TR2", {}).get("estado") == "EN_ESPERA_REPUESTO")]
if os.getenv("BATERIA") == "1":
    res = trabajo / f"resultados_EFT_corrida{os.getenv('CORRIDA', '1')}" / "resumen.json"
    checks.append(("Batería EFT: resumen generado", res.exists()))
    if res.exists():
        r = json.loads(res.read_text(encoding="utf-8"))
        print("KPI batería (LLM simulado):", [(k["kpi"], k["valor"]) for k in r["kpis"]])
ok = True
for n, c in checks:
    print(("OK   " if c else "FALLA"), n)
    ok &= bool(c)
for p in pruebas:
    if p["resultado"] != "OK":
        print("  prueba fallida:", p["prueba"])
print(f"{sum(c for _, c in checks)}/{len(checks)} chequeos ({modo})")
sys.exit(0 if ok else 1)
