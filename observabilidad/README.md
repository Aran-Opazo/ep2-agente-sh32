# Observabilidad del Agente SH-32 (EV03)

Este módulo mide el comportamiento del agente a partir de sus trazas de ejecución. No cambia el notebook de la EV02: lee lo que el agente ya registra y agrega instrumentación opcional para Colab.

## Qué hay aquí

| Archivo | Qué hace | Necesita modelo |
|---|---|---|
| `metricas.py` | Calcula precisión, consistencia, errores, latencia y recursos desde un JSONL de trazas | No |
| `prueba_reglas.py` | Prueba las reglas en código del notebook (detección de reporte y criticidad) con 16 textos con variabilidad | No |
| `dashboard.py` | Dashboard en Streamlit con todas las métricas | No |
| `instrumentacion_notebook.py` | Se ejecuta en Colab y agrega a cada traza la duración de las herramientas, el detalle de cada llamada al LLM y el `finish_reason`; también permite correr escenarios repetidos | Sí (para correr escenarios) |
| `escenarios_variabilidad.json` | 16 escenarios con su resultado esperado: paráfrasis, tipeo, vuelo implícito, sin stock, inyección de instrucciones, datos personales, etc. | — |
| `esperados_ev02.json` | Resultado esperado de los casos A–F de la EV02 | — |
| `resultados/` | Salidas generadas (CSV y JSON) | — |

## Métricas

| Métrica | Cómo se calcula | Indicador |
|---|---|---|
| Precisión | Chequeos que pasan / chequeos definidos (OT sí/no, criticidad, estado, componente, correos, declinar, mencionar OT, citar páginas, no propagar datos personales) | IE1 |
| Éxito por escenario | Escenarios con el 100% de sus chequeos OK | IE1 |
| Consistencia | En escenarios corridos N veces: % de corridas con el resultado más frecuente (componente/criticidad/estado/correos) | IE1 |
| Frecuencia de errores | Errores de ejecución, respuestas cortadas, llamadas al LLM fallidas, correcciones de la auditoría | IE1, IE3 |
| Latencia | Total, p50/p95, tiempo por etapa (Manager, cada especialista, síntesis), pausas largas entre eventos | IE2 |
| Recursos | Tokens, llamadas al LLM, tokens por llamada, % de la cuota diaria, llamadas redundantes a herramientas, RAM | IE2 |

## Cómo usarlo

```bash
pip install pandas streamlit altair pytest

python observabilidad/metricas.py          # métricas de la EV02 -> observabilidad/resultados/
python observabilidad/prueba_reglas.py     # robustez de las reglas -> observabilidad/resultados/
streamlit run observabilidad/dashboard.py  # dashboard en http://localhost:8501
pytest tests/test_observabilidad.py -q     # pruebas de las métricas
```

## Atajo: una sola celda para Colab

`CELDA_COLAB_EV03.py` trae todo lo anterior empaquetado (métricas, escenarios e instrumentación). Se pega al final del notebook, después de ejecutar las secciones 0 a 5, y al terminar descarga `resultados_EV03.zip` con las trazas, las métricas y los KPI. Corre V01 tres veces y 9 escenarios más (~165.000 tokens, cabe en una cuenta gratis de Groq). Si se corta, `cerrar_y_descargar()` descarga lo que alcanzó a correr.

### Nuevas corridas en Colab

1. Ejecutar el notebook hasta la sección 5 (o completo).
2. Subir la carpeta `observabilidad/` a Colab (o clonar el repo) y, en una celda nueva:

```python
exec(open("observabilidad/instrumentacion_notebook.py", encoding="utf-8").read())

# Los 16 escenarios suman ~220.000 tokens: no caben en un día de Groq gratis (200.000).
# Día 1: los 10 reportes de falla (~162.000 tokens)
correr_escenarios(ids=[f"V{i:02d}" for i in range(1, 11)], presupuesto_tokens=190_000)

# Día 2 (o con la key de Mistral): el resto + 2 corridas más de V01, V04 y V06 (~155.000 tokens)
correr_escenarios(ids=["V11", "V12", "V13", "V14", "V15", "V16"])
correr_escenarios(ids=["V01", "V04", "V06"], repeticiones=2)
```

`metricas.py` junta las corridas por `escenario_id`, así que V01/V04/V06 quedan con 3 corridas en total. Cada corrida parte del mismo estado (se restauran OT, correos, memoria de largo plazo e inventario), así que repetir un escenario mide lo mismo. Las trazas quedan en `EP2_SH32/evidencias/trazas_observabilidad.jsonl`: hay que copiarlas a `evidencias/` del repo para que el dashboard las muestre. La sesión de Colab se borra: descarga ese archivo al terminar cada día (o usa `USAR_DRIVE = True`) y junta las líneas de ambos días en un solo JSONL.

La prueba `tests/prueba_sin_api/correr_observabilidad.py` ejecuta todo esto sin red con un modelo simulado (7 verificaciones).

## Límites

- La latencia de la EV02 se calcula con las horas de cada evento (resolución de 1 segundo). Con la instrumentación nueva se mide en milisegundos y se separa el tiempo del LLM, de las herramientas y de las esperas.
- "Respuesta cortada" es una heurística (la respuesta no termina en puntuación). Con la instrumentación nueva se confirma con `finish_reason = "length"`.
- La precisión depende de que el resultado esperado esté bien definido: el caso C/V06 queda para que el equipo decida si el esperado es MEDIA o ALTA.
