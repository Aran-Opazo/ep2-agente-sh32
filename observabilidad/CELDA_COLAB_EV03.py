# =====================================================================================
#  EV03 · OBSERVABILIDAD DEL AGENTE SH-32  —  CELDA ÚNICA PARA COLAB
#
#  CÓMO USARLA:
#   1. En Colab: Secrets (ícono de llave) -> LLM_API_KEY = tu key de Groq, con acceso al notebook activado.
#   2. Ejecuta las secciones 0 a 5 del notebook (hasta "5. Equipo de agentes", incluida).
#      NO ejecutes la sección 6: gasta tokens que necesitamos aquí.
#   3. Pega esta celda al final del notebook y dale play. Demora ~1 h 30 min: deja la pestaña abierta.
#   4. Al terminar se descarga solo "resultados_EV03.zip". Mándaselo al grupo.
#
#  Si se corta a la mitad (cuota, desconexión, etc.): ejecuta en una celda nueva
#      cerrar_y_descargar()
#  y se descarga lo que alcanzó a correr.
# =====================================================================================

# ---- Plan de corridas (cabe en una cuenta gratis de Groq: ~165.000 de 200.000 tokens) ----
# Orden por prioridad: si se acaba la cuota, lo más importante ya quedó corrido.
CONSISTENCIA = {"V01": 3}                       # escenario: veces que se repite (mide consistencia)
VARIABILIDAD = ["V04", "V06", "V15", "V14", "V16", "V12", "V13", "V02", "V09"]
# Si tienes una SEGUNDA key (otra cuenta), puedes correr en otro Colab el resto:
#   CONSISTENCIA = {"V04": 2, "V06": 2};  VARIABILIDAD = ["V03", "V05", "V07", "V08", "V10", "V11"]
PRESUPUESTO_TOKENS = 190_000

# ---- 1. Archivos de observabilidad (los mismos de la carpeta observabilidad/ del repo) ----
import base64, gzip, json, os, sys, time, zipfile
from pathlib import Path

_ARCHIVOS = {
    "observabilidad/metricas.py": (
        "H4sIAIHiEGsC/7Vc3XPbyJF/518xgWsjwKZoSY63ssxyHZ2tzSprSz7JTqqOZsEQCEqwSIDBB21Z4R+zj/uQp7zdPVxV9I/dr3s+"
        "MPigJO9lXbsiMJjp6enp7unu6RnHcXqvbn4usjgMcjGNRHqWR9kqOIvn8TSYomQu9s+jpIjE6Q/bT/aEe/CXnSfeoNd7GUVijjZF"
        "FnzGz9/KSFwFAlWjLBBolaRFdJaml8J9L6v4AcMZfMjTZP7eE1ciDOZhOQ/6YplmIk/ncRgX5bR3JaJEFGkRzIe93rZ4nUVhnMc3"
        "/0yGIryI0FGaizBNAFWUiciivJwXwTQVUb5E33hwj9/0RZjFBQBiEH18oQooS7MMrVFQhAMMYls8T5M8zosoCeNgKPKYIC7ifEHQ"
        "wigJsjgVecQNgYFYoQCDXUVhBChhefNTUqT4GqP9FFjPgZpBKKcODrIsRclQRPKBaBx9iMIypBH1qfayJPxoTBmaBbnCMwzjNJEN"
        "5oEIymlcpNnNPwKC+jLQKBdxtFimklx9/XYRACC1WmbxgubjAr0Hixj0D0wlwM1v/oEZAQHELE6CubjqCbEMyhzIzIPsHD9okQHh"
        "FX7leE6AepanGFCRXkYJkJ3PgwWhLQBgkYJhQOivFNZhCbzENCayYcJN1Syalsk0oM5FDTv00TtKRUIEjgtmJAlTJDG/BEkJviBu"
        "SZnaQRZexKtU0nVFkwCyEJS3eTrEcDCgq+IiTRqM/XgRSZ4fLK9E978HAoSwYD5mNp1Gsygs0ntC3t5W4pHiV3I+yjSj5s2m5oMf"
        "rXb2uH7PgYTOsnQhfH9WFmUW+b6IMX9ZIYIEQhYUYJO819Nl2fkyyPJIvzMM9ZyZ0pya5ZCPXJeUSRyC0NOgCGR3eIoKcI/uTL8T"
        "/ywiTImuuAyKi3l8puu9xmuvd7J/+F9ixC8uEI/nQNsbgNnT+SpyvQFwxHSrn97zt8dv9v0Xh/snh/v+m+MfD45O0XhvZ8ff2dmx"
        "Z+RPWfo3cZ4R8n3xt4+QOHcVZeLkYP/FqwNWVsssvaIJ8npvX/3Hyf5L/+TgxdujF/tHzw/3AXNn8HVrmv8chGGQTRWvQ7Ow/GrB"
        "I21QY9He6/23p/v+y/2TP+37hOfvnm7inySQ4gS2vQLv1ISJ1MoC3AshSaFuwjKaz1koz6A4ISi904Pnzw+Pjw6oC9d5EQfnyc0/"
        "ac5Spy+cF6wUWUEUKQsVlb7Obv75KV4A+jKAkFLR9yVp3dzxej8cnJzsvzo8OHqzf+ofnD4/OXzz9oSIcu2EWRRkfpqB1X1w6lnw"
        "gTuJkhVE15dq01n3Xhy/Ojw6PPYPj94cnBwdo6kDtTOPsu384sneIJw7vdM3x6//enzy4pThTiMCMw8Y2FyCpL9T+TKXKM4l8lf0"
        "h6uWifzLL5gQ+gFzOf1ejcIO2Ier5NwNVgaGwKAJ3Z5/8vYN8MiiAWi8BBO6mfPu7N30ere/t343eIanJ+Z3e/xuevnj5N0ZSOV/"
        "f8zDq7V03z169vTrd/kz79k3+ItGv1ubX271/Pjk5KDVbvzu4+DR9uTRH1084ffdgEomjzxq8nr/T4dH+80my/HNT8Hk3H02hF72"
        "nqETIJk/fDd1aMUYHHq9Xu8BNMm/8R9WY2j8HvSbfMp8qbrcrCxoaSwy8XeWZ09sfyfm0B7jaRwWE6lkoaXIIMDq+efT46OXxMey"
        "+QDmQxadB+J9PH0vXGYxjxbaJBUryFM0IAVHIJSmHInxhN8/xsWFVCCEgTdIl1HiQhWn0zg5HzllMdv+veMJNJkNDV/MIGYx1qQ4"
        "iQIRJxC5khbAInJnfbHrDWsMFM9kxQEGFy/dxlfGCeiQBh3M02Cau1zba9ca5FEBwgXQG64T0yTFHbUkPYIlxjF1C1khi6DSE/UN"
        "k2qR3ywGrRnAzxEkv3MiMCYsCoKaCNCCni0aRp9QPbdHqhBQNFdv1pCtxtARU7+IPhXtWfAU6mdlHlqouzyuoSD8+sY+g+1QYc2D"
        "oCc1KMNOBwtaHD4EvOq+N9aYz2zE9hgZEkkZrYLcEylXg/4n/GC8fQqwBigNbixLNl73PMNxxCwRc4nBrGfxBiM/OI8wp3b3xHPJ"
        "VH4d179MxGgkItmEKtYZShE3uk/fCgiPhtSZ42kmpS4szMzg6rVu6Vm9ELF/BS1SFtKWiXJmCD9Js0Uwjz8HmcuDYT7mSYfMjPGs"
        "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"
    ),
    "observabilidad/instrumentacion_notebook.py": (
        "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"
    ),
    "observabilidad/escenarios_variabilidad.json": (
        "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"
    ),
    "observabilidad/esperados_ev02.json": (
        "H4sIAIHiEGsC/8VWzW7bRhC+5ykGOiWAJMh0UaS+BLLNoAJcSZFkX4JAGJEjadPlLr27NGIHeZgec84tlwDRi2VmSdlOYiWu26IH"
        "09LMcjjz/Qz18hHAW/4DaKm8dQCtfqtdfw30JliJTKi0LlhYotYIZICvSM4avCCY/t7ZTzq9vbYkgiLn8ADyyqEJJAdLV9Ei3lVq"
        "DLi0rkDwxIFMkcnjGV1dAX8KfJNfkpMUQp1ylMNeF6bWl5StsbCeE5rDevMefvlt3N12m5PPnCozZY30/Hzba91SGzJrwAeb/bm9"
        "gbiiw1wmrOfnWOYI5zZwKHDb7ZuwCipTOUaA/kiPB1uQYp1QV2n1DwfpZHYrldmitIYYCUlzt7dTzpH1HH/56iaoAs5LXCmDvukh"
        "pt7x9V37W6IOH0RUcnAfxBuGmCC1+QDpEM5O05MRXMqBwDBXGjPOGFBGGOUz5ea9yxmiWJaMl+wDeDtBKJRniVzPcFGRtv+YtP7J"
        "7E7OxunweJAOZ+m8P56MDvtHg9FwPj0dp5OzwXQ0+btcNiEO+oo7vVBe5mqiDyX66EFE73/lSMa+Jlv8l1vXcZQFtVSZfIHZJAFj"
        "+XxwtEJInsJZU9WRzCBMM69rNCt0bYkvkMvCeUXMuFhrSzknXuMucrntiqG38XleNYaEx458pYUR2PLLT1sqoyQS20jPesmT/865"
        "6XCeTpnz/nySjk/T6Wy0i3ju/CfE4wJ9oEwVvN6Yrftz30xnbMDY0/XgQh6uKC5UC75aiCcRRNLAOmAS5IRgiloVfA5vGCIfva1h"
        "PE66kGqg80qVgu+C+MLQKMdUSIFr7ONYWRA24kO6rTtlefydLD9/Oqo2f/HUHriU438sP4ZOqpek8TXBQqPJ7LMdAhmz/CrpX8TB"
        "u6JZMiIwLlGgqVDfTwXsDE8/3rY8vWYSfu6/9I5BX1S8x8zmY8GuE2uMZoALp5h5KFFw15Cht3HpCTOXIuRzualWXbTO5sMuIKaM"
        "Q6OgxgH1VvQUXfavYVCIOmwE4ZaER7NO0kt+3esl+51eb/9awz/A6Pl3GE3tZZw+VM5EiIzN1tSFz5/SGpJ1s+QZDPmx4JtBl5oN"
        "8AwaiPk9tFZXlvFb4yXrm+WBAnYpryaxxG4E631kKrpAeFxQYd32HedWVn6NXNkn/zuQj159AcVjYQqBCQAA"
    ),
}
for _ruta, _b64 in _ARCHIVOS.items():
    Path(_ruta).parent.mkdir(parents=True, exist_ok=True)
    Path(_ruta).write_bytes(gzip.decompress(base64.b64decode(_b64)))
sys.path.insert(0, "observabilidad")

# ---- 2. Revisiones antes de gastar tokens ----
for _n in ("SistemaJerarquico", "ToolManual", "memoria_lp", "ENTORNO", "ARCH_OT", "embeddings"):
    if _n not in globals():
        raise RuntimeError(f"Falta '{_n}': ejecuta primero las secciones 0 a 5 del notebook.")
if not os.getenv("LLM_API_KEY"):
    raise RuntimeError("Falta LLM_API_KEY en los Secrets de Colab (y activar su acceso a este notebook).")
if "pausa" not in globals():
    def pausa():
        if PAUSA_ENTRE_ESCENARIOS:
            print(f"Pausa de {PAUSA_ENTRE_ESCENARIOS} segundos (límite de tokens por minuto).")
            time.sleep(PAUSA_ENTRE_ESCENARIOS)

# ---- 3. Instrumentación (duración de herramientas, llamadas al LLM, finish_reason, RAM) ----
exec(open("observabilidad/instrumentacion_notebook.py", encoding="utf-8").read())


# ---- 4. Métricas, KPI y descarga ----
def cerrar_y_descargar():
    import importlib
    import pandas as pd
    import metricas
    importlib.reload(metricas)
    if not ARCH_TRAZAS_OBS.exists():
        print("No hay corridas registradas todavía.")
        return
    filas, res, cons = metricas.analizar(ARCH_TRAZAS_OBS, "observabilidad/escenarios_variabilidad.json")
    tabla_kpi = metricas.kpis(filas)
    salida = Path("resultados_EV03")
    salida.mkdir(exist_ok=True)
    pd.DataFrame(filas).to_csv(salida / "metricas_por_solicitud.csv", index=False)
    (salida / "resumen.json").write_text(json.dumps({"resumen": res, "consistencia": cons, "kpis": tabla_kpi},
                                                    ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    shutil.copy(ARCH_TRAZAS_OBS, salida / "trazas_observabilidad.jsonl")

    print("\n================ KPI DEL PROYECTO (copiar al informe) ================")
    for k in tabla_kpi:
        signo = ">=" if k["mayor_es_mejor"] else "<="
        estado = {True: "cumple", False: "NO cumple", None: "sin medir"}[k["cumple"]]
        print(f"  {k['kpi']:28s} {metricas.formatear_kpi(k['valor'], k['formato']):>10s}   meta {signo} "
              f"{metricas.formatear_kpi(k['meta'], k['formato']):>7s}   {estado}")
    print("\n================ RESULTADO POR ESCENARIO ================")
    cols = ["escenario", "corrida", "segundos", "tokens", "ots", "correos", "precision", "chequeos_fallidos",
            "respuesta_truncada", "redundantes"]
    display(pd.DataFrame(filas)[cols])
    if cons:
        print("\n================ CONSISTENCIA ================")
        display(pd.DataFrame(cons))
    print(f"\nTokens usados: {res['tokens_total']:,} · solicitudes: {res['solicitudes']}")

    zip_path = Path("resultados_EV03.zip")
    with zipfile.ZipFile(zip_path, "w") as z:
        for f in salida.iterdir():
            z.write(f, f"resultados_EV03/{f.name}")
    try:
        from google.colab import files
        files.download(str(zip_path))
        print("Descargando resultados_EV03.zip -> mándaselo al grupo.")
    except ImportError:
        print("Resultados en", zip_path.resolve())


# ---- 5. Corridas ----
_ruta_esc = "observabilidad/escenarios_variabilidad.json"
_usados = 0
try:
    for _id, _veces in CONSISTENCIA.items():
        _t = correr_escenarios(_ruta_esc, ids=[_id], repeticiones=_veces,
                               presupuesto_tokens=PRESUPUESTO_TOKENS - _usados)
        _usados += sum(x.get("tokens") or 0 for x in _t)
        if _t and _t[-1].get("error") and "per day" in _t[-1]["error"].lower():
            raise RuntimeError("cuota diaria agotada")
    for _id in VARIABILIDAD:
        _t = correr_escenarios(_ruta_esc, ids=[_id], repeticiones=1,
                               presupuesto_tokens=PRESUPUESTO_TOKENS - _usados)
        if not _t:
            break
        _usados += sum(x.get("tokens") or 0 for x in _t)
        if _t[-1].get("error") and ("per day" in _t[-1]["error"].lower() or "tpd" in _t[-1]["error"].lower()):
            print("Se agotó la cuota diaria: se detienen las corridas.")
            break
except Exception as _e:
    print("Las corridas se detuvieron:", _e)
finally:
    cerrar_y_descargar()
