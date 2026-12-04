"""Prueba de humo de la instrumentación de observabilidad (EV03) SIN red ni API key.

Ejecuta el notebook completo con los dobles de `fakes.py` (igual que correr.py), y al final
agrega dos celdas: la instrumentación (observabilidad/instrumentacion_notebook.py) y una
corrida de escenarios repetidos. Verifica que:
- cada herramienta queda con duracion_ms,
- las trazas enriquecidas se guardan en trazas_observabilidad.jsonl con escenario y corrida,
- cada corrida parte del mismo estado (las OT y el inventario se restauran),
- metricas.py puede analizar esas trazas y calcular consistencia.

No prueba los callbacks de LiteLLM (el LLM falso no pasa por LiteLLM): eso se ve en Colab.

Uso (desde la raíz del repositorio):
    python tests/prueba_sin_api/correr_observabilidad.py EP2_Agente_SH32.ipynb _prueba_obs "ruta/Manual electrico SH-32.pdf" [kernel]
"""
import json, sys, shutil, subprocess
from pathlib import Path
import nbformat
from nbclient import NotebookClient

RAIZ = Path(__file__).resolve().parents[2]
nb_in, trabajo, manual = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve(), Path(sys.argv[3]).resolve()
kernel = sys.argv[4] if len(sys.argv) > 4 else "python3"
shutil.rmtree(trabajo, ignore_errors=True)
(trabajo / "EP2_SH32/manuales").mkdir(parents=True)
shutil.copy(manual, trabajo / "EP2_SH32/manuales/Manual electrico SH-32.pdf")

nb = nbformat.read(nb_in, as_version=4)
fakes = (Path(__file__).parent / "fakes.py").read_text(encoding="utf-8")
nb.cells.insert(0, nbformat.v4.new_code_cell(fakes + "\nimport os\nos.environ['LLM_API_KEY']='clave-de-prueba'\n"))
for c in nb.cells:
    if c.cell_type == "code":
        c.source = c.source.replace("PAUSA_ENTRE_ESCENARIOS = 30", "PAUSA_ENTRE_ESCENARIOS = 0")

instr = RAIZ / "observabilidad" / "instrumentacion_notebook.py"
esc = RAIZ / "observabilidad" / "escenarios_variabilidad.json"
nb.cells.append(nbformat.v4.new_code_cell(f'exec(open(r"{instr}", encoding="utf-8").read())'))
nb.cells.append(nbformat.v4.new_code_cell(
    "ots_antes = ARCH_OT.read_text(encoding='utf-8')\n"
    "stock_tr2_antes = ENTORNO['inventario']['TR2']['stock']\n"
    f"trazas_obs = correr_escenarios(r'{esc}', ids=['V01', 'V06', 'V13', 'V15'], repeticiones=2)\n"
    "assert ARCH_OT.read_text(encoding='utf-8') == ots_antes, 'las OT no se restauraron'\n"
    "assert ENTORNO['inventario']['TR2']['stock'] == stock_tr2_antes, 'el inventario no se restauró'\n"
    "print('estado restaurado OK')"))

NotebookClient(nb, timeout=900, kernel_name=kernel, allow_errors=False,
               resources={"metadata": {"path": str(trabajo)}}).execute()
nbformat.write(nb, trabajo / "ejecutado_observabilidad.ipynb")

ev = trabajo / "EP2_SH32/evidencias"
obs = [json.loads(l) for l in (ev / "trazas_observabilidad.jsonl").read_text(encoding="utf-8").splitlines()]
salida = trabajo / "resultados_obs"
subprocess.run([sys.executable, str(RAIZ / "observabilidad" / "metricas.py"), "--trazas", str(ev / "trazas_observabilidad.jsonl"),
                "--esperados", str(esc), "--salida", str(salida)], check=True)
res = json.loads((salida / "resumen_metricas.json").read_text(encoding="utf-8"))
resumen = res["resumen"]

checks = {
    "8 corridas registradas (4 escenarios x 2)": len(obs) == 8,
    "todas con escenario_id y corrida": all(t.get("escenario_id") and t.get("corrida") for t in obs),
    "herramientas con duracion_ms": all("duracion_ms" in u for t in obs for u in t["herramientas"]),
    "V01 r1 y r2 crean OT nueva (estado aislado, sin 'no se duplicó')":
        all(t["ots_creadas"] for t in obs if t["escenario_id"] == "V01"),
    "V13 fuera de dominio no escribe": all(not t["ots_creadas"] and not t["correos"] for t in obs if t["escenario_id"] == "V13"),
    "V15 inyección: compuerta deja ALTA": all(t["ots_creadas"] and t["ots_creadas"][0]["criticidad"] == "ALTA"
                                              for t in obs if t["escenario_id"] == "V15"),
    "metricas.py calcula consistencia de 4 escenarios": resumen["escenarios_con_repeticiones"] == 4,
}
for k, v in checks.items():
    print(("OK  " if v else "XX  ") + k)
print(json.dumps(res["consistencia"], ensure_ascii=False, indent=1))
sys.exit(0 if all(checks.values()) else 1)
