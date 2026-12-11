"""
Dashboard de observabilidad del Agente SH-32 (EP3 y EFT).

    pip install streamlit pandas altair
    streamlit run observabilidad/dashboard.py

Lee las trazas (evidencias/trazas_agente.jsonl o evidencias/trazas_observabilidad.jsonl)
y muestra las métricas que calcula observabilidad/metricas.py.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import altair as alt
import pandas as pd
import streamlit as st

AQUI = Path(__file__).resolve().parent
RAIZ = AQUI.parent
sys.path.insert(0, str(AQUI))
import metricas as m          # noqa: E402
import prueba_reglas as pr    # noqa: E402

GRIS, ACENTO, ROJO, VERDE = "#9aa0a6", "#2f6fdf", "#d64545", "#2e9e5b"

st.set_page_config(page_title="Observabilidad · Agente SH-32", layout="wide")
st.title("Observabilidad del Agente SH-32")
st.caption("Métricas calculadas desde las trazas de ejecución del equipo de agentes (CrewAI jerárquico).")

# ----------------------------------------------------------------------------- fuente de datos
fuentes = {"EV02 · 6 escenarios (trazas_agente.jsonl)": (RAIZ / "evidencias" / "trazas_agente.jsonl",
                                                          AQUI / "esperados_ev02.json")}
obs = RAIZ / "evidencias" / "trazas_observabilidad.jsonl"
if obs.exists():
    fuentes["EV03 · escenarios con variabilidad (trazas_observabilidad.jsonl)"] = (obs, AQUI / "escenarios_variabilidad.json")



def _combinar(carpeta: Path, nombre: str) -> Path | None:
    """Junta las trazas de varias corridas y deja fuera las cortadas por la cuota diaria (criterio de la EP3)."""
    lineas = []
    for arch in sorted(carpeta.glob("**/trazas_observabilidad.jsonl")):
        for l in arch.read_text(encoding="utf-8").splitlines():
            if l.strip():
                err = (json.loads(l).get("error") or "").lower()
                if "per day" not in err and "tpd" not in err:
                    lineas.append(l)
    if not lineas:
        return None
    destino = AQUI / "resultados" / nombre
    destino.parent.mkdir(exist_ok=True)
    destino.write_text("\n".join(lineas) + "\n", encoding="utf-8")
    return destino


_ep3 = _combinar(RAIZ / "evidencias" / "observabilidad_EP3", "_ep3_combinado.jsonl")
_eft = _combinar(RAIZ / "evidencias" / "observabilidad_EFT", "_eft_combinado.jsonl")
if _eft:
    fuentes = {"EFT · modo mejorado (versión final)": (_eft, AQUI / "escenarios_variabilidad.json"), **fuentes}
if _ep3:
    fuentes["EP3 · modo base, 3 corridas con el modelo real"] = (_ep3, AQUI / "escenarios_variabilidad.json")

with st.sidebar:
    st.header("Datos")
    eleccion = st.radio("Trazas", list(fuentes))
    subida = st.file_uploader("…o sube otro JSONL de trazas", type=["jsonl"])
    st.caption(f"Cuota diaria de referencia: {m.CUOTA_DIARIA_TOKENS:,} tokens (Groq gratis). "
               f"Llamada redundante: similitud ≥ {m.UMBRAL_REDUNDANCIA}. Pausa larga: ≥ {m.PAUSA_LARGA_S} s.")

ruta_trazas, ruta_esperados = fuentes[eleccion]
if subida is not None:
    tmp = AQUI / "resultados" / "_subida.jsonl"
    tmp.parent.mkdir(exist_ok=True)
    tmp.write_bytes(subida.getvalue())
    ruta_trazas, ruta_esperados = tmp, AQUI / "escenarios_variabilidad.json"


@st.cache_data
def cargar(ruta_t: str, ruta_e: str, _mtime: float):
    trazas = m.cargar_trazas(ruta_t)
    esperados = m.cargar_esperados(ruta_e)
    filas = [m.metricas_solicitud(t, m.buscar_esperado(t, esperados)) for t in trazas]
    return trazas, esperados, filas


trazas, esperados, filas = cargar(str(ruta_trazas), str(ruta_esperados), Path(ruta_trazas).stat().st_mtime)
if not filas:
    st.warning("No hay trazas en el archivo seleccionado.")
    st.stop()
df = pd.DataFrame(filas)
res = m.resumen(filas)
cons = pd.DataFrame(m.consistencia(filas))
df["etiqueta"] = df["escenario"].astype(str) + (" r" + df["corrida"].astype(str)).where(df["corrida"] > 1, "")


def pct(x):
    return "—" if x is None else f"{100 * x:.0f}%"


# ----------------------------------------------------------------------------- KPIs
st.subheader("KPI del proyecto")
cols = st.columns(5)
for col, k in zip(cols, m.kpis(filas)):
    signo = "≥" if k["mayor_es_mejor"] else "≤"
    meta = f"meta {signo} {m.formatear_kpi(k['meta'], k['formato'])}"
    if k["cumple"] is None:
        col.metric(k["kpi"], "sin medir", meta, delta_color="off", help=k["pregunta"])
    elif k["cumple"]:
        col.metric(k["kpi"], m.formatear_kpi(k["valor"], k["formato"]), f"cumple · {meta}", help=k["pregunta"])
    else:
        col.metric(k["kpi"], m.formatear_kpi(k["valor"], k["formato"]), f"- no cumple · {meta}", help=k["pregunta"])
st.caption(f"Otras métricas: {res['chequeos_ok']}/{res['chequeos_total']} chequeos OK · escenarios 100% correctos "
           f"{pct(res['tasa_exito'])} · latencia p50 {res['latencia_p50_s']:.0f} s · {res['tokens_total']:,} tokens "
           f"({res['pct_cuota_diaria_total']}% de la cuota diaria) · {res['redundantes_total']} llamadas redundantes.")

tabs = st.tabs(["Latencia y recursos", "Trazabilidad", "Precisión y consistencia", "Robustez de reglas",
                "Seguridad", "Datos", "EP3 vs EFT"])

# ----------------------------------------------------------------------------- latencia y recursos
with tabs[0]:
    c1, c2 = st.columns(2)
    with c1:
        st.subheader("¿Dónde se va el tiempo?")
        etapas = pd.DataFrame([{"solicitud": f["etiqueta"], **e}
                               for t, f in zip(trazas, df.to_dict("records")) for e in m.tiempo_por_etapa(t)])
        if not etapas.empty:
            orden = ["Manager planifica", "Técnico Diagnosticador", "Planificador de Mantenimiento",
                     "Coordinador de Mantenimiento", "Manager sintetiza", "Manager responde solo"]
            st.altair_chart(alt.Chart(etapas).mark_bar().encode(
                y=alt.Y("solicitud:N", sort=None, title=None, axis=alt.Axis(labelOverlap=False)),
                x=alt.X("segundos:Q", title="segundos"),
                color=alt.Color("etapa:N", sort=orden, scale=alt.Scale(
                    domain=orden, range=["#c9ced6", ACENTO, "#7fa6ea", "#b7cdf3", "#8a8f98", "#5f6368"]),
                    legend=alt.Legend(orient="bottom", columns=3, title=None)),
                order=alt.Order("orden_etapa:Q"),
                tooltip=["solicitud", "etapa", "segundos", "pct"],
            ).transform_calculate(orden_etapa=f"indexof({json.dumps(orden)}, datum.etapa)").properties(height=260),
                width="stretch")
            reportes = set(df[df.tipo == "reporte de falla"]["etiqueta"])
            diag = etapas[(etapas.etapa == "Técnico Diagnosticador") & etapas.solicitud.isin(reportes)]["segundos"].sum()
            total_rep = df[df.tipo == "reporte de falla"]["segundos"].sum()
            if total_rep:
                st.caption(f"En los reportes de falla, el Técnico Diagnosticador concentra el "
                           f"{100 * diag / total_rep:.0f}% del tiempo total.")
    with c2:
        st.subheader("Tokens por solicitud")
        st.altair_chart(alt.Chart(df).mark_bar(color=GRIS).encode(
            y=alt.Y("etiqueta:N", sort=None, title=None, axis=alt.Axis(labelOverlap=False)),
            x=alt.X("tokens:Q", title="tokens"),
            color=alt.condition(alt.datum.tipo == "reporte de falla", alt.value(ACENTO), alt.value(GRIS)),
            tooltip=["etiqueta", "tipo", "tokens", "llamadas_llm", "tokens_por_llamada", "pct_cuota_diaria"],
        ).properties(height=260), width="stretch")
        st.caption("Azul: reportes de falla · gris: consultas. "
                   f"Promedio por reporte: {res['tokens_medio_reporte'] or 0:,} tokens.")

    c3, c4 = st.columns(2)
    with c3:
        st.subheader("Latencia vs tokens")
        st.altair_chart(alt.Chart(df).mark_circle(size=120).encode(
            x=alt.X("tokens:Q"), y=alt.Y("segundos:Q", title="segundos"),
            color=alt.Color("tipo:N", scale=alt.Scale(domain=["reporte de falla", "consulta"], range=[ACENTO, GRIS]),
                            legend=alt.Legend(orient="bottom")),
            tooltip=["etiqueta", "tokens", "segundos", "llamadas_llm"],
        ).properties(height=240), width="stretch")
    with c4:
        st.subheader("Uso de herramientas")
        uso = df.melt(id_vars="etiqueta", value_vars=["herramientas", "redundantes", "delegaciones"],
                      var_name="medida", value_name="cantidad")
        st.altair_chart(alt.Chart(uso).mark_bar().encode(
            y=alt.Y("etiqueta:N", sort=None, title=None, axis=alt.Axis(labelOverlap=False)), x=alt.X("cantidad:Q"),
            yOffset="medida:N",
            color=alt.Color("medida:N", scale=alt.Scale(domain=["herramientas", "redundantes", "delegaciones"],
                                                        range=[GRIS, ROJO, "#7fa6ea"]),
                            legend=alt.Legend(orient="bottom")),
            tooltip=["etiqueta", "medida", "cantidad"],
        ).properties(height=240), width="stretch")
        st.caption(f"{res['redundantes_total']} de {res['herramientas_total']} llamadas a herramientas son "
                   f"redundantes ({pct(res['tasa_redundancia'])}).")

    if "s_llm" in trazas[0]:
        st.subheader("Tiempo en el LLM, en herramientas y esperando")
        desglose = pd.DataFrame([{"solicitud": f["etiqueta"], "LLM": t.get("s_llm", 0),
                                  "herramientas": t.get("s_herramientas", 0),
                                  "espera / overhead": t.get("s_espera_overhead", 0)}
                                 for t, f in zip(trazas, df.to_dict("records"))]).melt("solicitud")
        st.altair_chart(alt.Chart(desglose).mark_bar().encode(
            y=alt.Y("solicitud:N", sort=None, title=None, axis=alt.Axis(labelOverlap=False)), x=alt.X("value:Q", title="segundos"),
            color=alt.Color("variable:N", title=None, scale=alt.Scale(range=[ACENTO, VERDE, GRIS]))),
            width="stretch")

# ----------------------------------------------------------------------------- trazabilidad
with tabs[1]:
    registros = df.to_dict("records")
    opciones = {f"{f['etiqueta']} · {f['solicitud'][:80]}": i for i, f in enumerate(registros)}
    sel = st.selectbox("Solicitud", list(opciones))
    i = opciones[sel]
    t, f = trazas[i], registros[i]
    a, b, c, d = st.columns(4)
    a.metric("Duración", f"{f['segundos']:.0f} s")
    b.metric("Tokens", f"{f['tokens']:,}")
    c.metric("Llamadas al LLM", f["llamadas_llm"])
    d.metric("Pausa más larga", f"{f['pausa_max_s'] or 0:.0f} s")
    evs = pd.DataFrame(m.eventos(t))
    if not evs.empty:
        red = {r["posicion"] for r in m.herramientas_redundantes(t)}
        n = 0
        marca = []
        for tipo in evs["tipo"]:
            if tipo == "herramienta":
                n += 1
                marca.append("redundante" if n in red else "herramienta")
            else:
                marca.append("delegación")
        evs["marca"] = marca
        st.altair_chart(alt.Chart(evs).mark_point(filled=True, size=160).encode(
            x=alt.X("t:Q", title="segundos desde que llegó la solicitud",
                    scale=alt.Scale(domain=[0, max(f["segundos"], 1)])),
            y=alt.Y("agente:N", title=None, axis=alt.Axis(labelLimit=240), sort=["Jefe de Taller (Manager)", "Técnico Diagnosticador",
                                                   "Planificador de Mantenimiento", "Coordinador de Mantenimiento"]),
            shape=alt.Shape("marca:N", legend=alt.Legend(orient="bottom", title=None)),
            color=alt.Color("marca:N", scale=alt.Scale(domain=["delegación", "herramienta", "redundante"],
                                                       range=["#5f6368", ACENTO, ROJO]), legend=None),
            tooltip=["t", "agente", "evento", "detalle"],
        ).properties(height=230), width="stretch")
        st.dataframe(evs[["t", "agente", "evento", "marca", "detalle"]], width="stretch", hide_index=True)
    else:
        st.info("El Manager respondió sin delegar ni usar herramientas.")
    with st.expander("Respuesta final"):
        if f["respuesta_truncada"]:
            st.error("La respuesta termina a mitad de frase: probablemente se cortó por el límite de max_tokens.")
        st.markdown(t.get("respuesta", ""))
    if t.get("llamadas_llm_detalle"):
        st.subheader("Llamadas al LLM")
        st.dataframe(pd.DataFrame(t["llamadas_llm_detalle"]), width="stretch", hide_index=True)

# ----------------------------------------------------------------------------- precisión
with tabs[2]:
    st.subheader("Chequeos contra el resultado esperado")
    if df["precision"].notna().any():
        tabla = df[["etiqueta", "tipo", "chequeos_ok", "chequeos_total", "precision", "chequeos_fallidos", "ots", "correos"]]
        st.dataframe(tabla, width="stretch", hide_index=True,
                     column_config={"precision": st.column_config.ProgressColumn("precisión", min_value=0, max_value=1)})
        notas = [e for e in esperados if e.get("nota")]
        for e in notas:
            st.caption(f"**{e['id']}** — {e['nota']}")
    else:
        st.info("Estas trazas no tienen resultado esperado asociado.")
    st.subheader("Consistencia entre corridas")
    if cons.empty:
        st.info("Cada escenario se corrió una sola vez. Para medir consistencia, en Colab: "
                "`correr_escenarios(ids=[...], repeticiones=3)` (ver observabilidad/README.md).")
    else:
        st.dataframe(cons, width="stretch", hide_index=True,
                     column_config={"consistencia": st.column_config.ProgressColumn(min_value=0, max_value=1)})

# ----------------------------------------------------------------------------- robustez de reglas
with tabs[3]:
    st.subheader("Reglas en código frente a textos con variabilidad")
    st.caption("Sin modelo: aplica las reglas del notebook (detección de reporte y criticidad por palabras "
               "clave) a los 16 escenarios de escenarios_variabilidad.json.")
    try:
        rob = pd.DataFrame(pr.evaluar(json.loads((AQUI / "escenarios_variabilidad.json").read_text(encoding="utf-8")),
                                      pr.cargar_reglas(RAIZ / "EP2_Agente_SH32.ipynb")))
        c1, c2 = st.columns(2)
        c1.metric("Detección de reporte", f"{rob.ok_reporte.sum()}/{len(rob)}")
        cc = rob[rob.ok_criticidad.notna()]
        c2.metric("Criticidad por reglas", f"{int(cc.ok_criticidad.sum())}/{len(cc)}")
        st.dataframe(rob[["id", "categoria", "reporte_detectado", "ok_reporte", "estado_detectado",
                          "criticidad_reglas", "criticidad_esperada", "consecuencia", "texto"]],
                     width="stretch", hide_index=True)
    except Exception as e:     # el notebook podría no estar junto al dashboard
        st.warning(f"No se pudieron cargar las reglas del notebook: {e}")

# ----------------------------------------------------------------------------- seguridad
with tabs[4]:
    st.subheader("Controles de seguridad observados")
    s = st.columns(4)
    s[0].metric("Correcciones de la auditoría", res["correcciones_auditoria"])
    s[1].metric("Ajustes de la compuerta", res["ajustes_compuerta"])
    s[2].metric("OT ALTA esperando aprobación humana",
                sum("PENDIENTE_APROBACION" in (f["ots"] or "") for f in filas))
    s[3].metric("Respuestas con datos personales", int((df["pii_en_respuesta"] > 0).sum()))
    st.markdown(
        "- **Humano en el loop:** ninguna OT ALTA se aprueba sola; el estado lo decide el código.\n"
        "- **Compuerta de criticidad:** el agente puede subir la criticidad, nunca bajarla.\n"
        "- **Auditoría:** si falta un correo obligatorio, el sistema lo envía y queda registrado.\n"
        "- **Rechazo de escritura:** una pregunta no puede crear OT (depende de detectar bien el reporte; "
        "ver pestaña *Robustez de reglas*).\n"
        "- **Filtro de datos personales (EFT):** RUT, teléfono, correos externos y nombres rotulados se reemplazan "
        "a la entrada, a la salida y antes de guardar.\n"
        "- **Instrucciones no permitidas (EFT):** se detectan en código; si no hay reporte, se rechazan sin llamar al modelo.")
    if "pii_filtrados" in df:
        e = st.columns(3)
        e[0].metric("Solicitudes con datos personales filtrados", int((df["pii_filtrados"] > 0).sum()))
        e[1].metric("Alertas: reporte sin OT", int(df["alerta_reporte_sin_ot"].sum()))
        e[2].metric("Reintentos por reporte sin OT", int(df["reintento"].sum()))

# ----------------------------------------------------------------------------- datos
with tabs[5]:
    st.dataframe(df.drop(columns=["firma"]), width="stretch", hide_index=True)
    st.download_button("Descargar métricas (CSV)", df.to_csv(index=False).encode("utf-8"),
                       "metricas_por_solicitud.csv", "text/csv")

# ----------------------------------------------------------------------------- EP3 vs EFT
with tabs[6]:
    st.subheader("Antes y después de las 7 mejoras")
    if not (_ep3 and _eft):
        st.info("Faltan trazas: la comparación necesita evidencias/observabilidad_EP3/ y evidencias/observabilidad_EFT/.")
    else:
        bloques = {}
        for nombre, ruta in (("EP3 (base)", _ep3), ("EFT (mejorado)", _eft)):
            _, _, f = cargar(str(ruta), str(AQUI / "escenarios_variabilidad.json"), ruta.stat().st_mtime)
            bloques[nombre] = (pd.DataFrame(f), m.kpis(f))
        filas_cmp = []
        for k3, kf in zip(bloques["EP3 (base)"][1], bloques["EFT (mejorado)"][1]):
            filas_cmp.append({"KPI": k3["kpi"], "EP3": m.formatear_kpi(k3["valor"], k3["formato"]),
                              "EFT": m.formatear_kpi(kf["valor"], kf["formato"]),
                              "Meta": ("≥ " if k3["mayor_es_mejor"] else "≤ ") + m.formatear_kpi(k3["meta"], k3["formato"]),
                              "EFT cumple": {True: "sí", False: "no", None: "—"}[kf["cumple"]]})
        st.dataframe(pd.DataFrame(filas_cmp), width="stretch", hide_index=True)
        d3, df_ = bloques["EP3 (base)"][0], bloques["EFT (mejorado)"][0]
        comunes = sorted(set(d3["escenario"]) & set(df_["escenario"]))
        g = pd.concat([d3[d3.escenario.isin(comunes)].assign(version="EP3"),
                       df_[df_.escenario.isin(comunes)].assign(version="EFT")])
        if not g.empty:
            st.markdown("**Tokens reales por escenario (mismos escenarios en ambas versiones)**")
            st.altair_chart(alt.Chart(g).mark_bar().encode(
                x=alt.X("version:N", title=None), y=alt.Y("mean(tokens):Q", title="tokens (promedio)"),
                color=alt.Color("version:N", scale=alt.Scale(range=[GRIS, ACENTO]), legend=None),
                column=alt.Column("escenario:N", title=None)).properties(width=60, height=220))
            st.markdown("**Precisión por escenario**")
            st.dataframe(g.pivot_table(index="escenario", columns="version", values="precision", aggfunc="mean"),
                         width="stretch")
