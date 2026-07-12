# Paso 2 — Preprocesamiento, entrenamiento y selección del modelo

**Fecha:** 2026-07-10
**Modelo seleccionado: MLP** (arquitectura profunda de referencia), con XGBoost como
alternativa si el pipeline llegara a necesitar throughput extremo.

---

## 1. Datos

**Protocolo:** entrenamiento con el día **01-12** (12 tipos de ataque) y evaluación con
el día **03-11** (7 tipos), siguiendo el diseño del propio dataset. Esto mide
**generalización temporal y de variante**: el test contiene Portmap (ausente en
entrenamiento) y las variantes no-DrDoS de LDAP/MSSQL/NetBIOS/UDP.

| Conjunto | Filas originales | Muestreadas | Composición |
|---|---|---|---|
| Train (01-12) | 49,962,462 | 189,302 | 56,863 BENIGN (todos) + 12,000/clase × 12 + 439 WebDDoS |
| Test (03-11) | 20,364,525 | 178,838 | 56,965 BENIGN (todos) + 20,000/clase × 6 + 1,873 UDPLag |

**Preprocesamiento** (`paso2/preparar_datos.py`, parámetros en `config.yaml`):
lectura por chunks de 250k filas (RAM acotada), strip de nombres de columna,
eliminación de 9 columnas de fuga/post-procesamiento (`Unnamed: 0`, `Flow ID`, IPs,
puertos, `Timestamp`, `SimillarHTTP`, `Inbound`) y de las 7 divergentes del Paso 0,
`±inf → NaN → 0` (tasas con división por cero en flujos de duración 0), downcast a
float32, muestreo estratificado con benignos completos (clase minoritaria) y tope por
clase de ataque, barajado con semilla fija (42). Resultado: **71 features**.

Tarea: **binaria** (BENIGN=0, ataque=1) — es la decisión operativa del detector; la
clasificación por tipo de ataque queda fuera del alcance (coherente con los objetivos).

## 2. Resultados (test = día 03-11, 178,838 flujos, 68.1% ataque)

| Modelo | Acc | Precision | Recall | F1 | t_train | Lote (flujos/s) | Unitaria (µs) |
|---|---|---|---|---|---|---|---|
| Random Forest | 0.9879 | 0.9915 | 0.9907 | 0.9911 | 13.0 s | 453,826 | 22,242 |
| XGBoost | 0.9853 | 0.9849 | 0.9936 | 0.9893 | 3.7 s | **1,106,633** | 551 |
| SVM (RBF, n=60k) | 0.9938 | 0.9944 | 0.9965 | 0.9954 | 9.9 s | 12,016 | **363** |
| **MLP (128-64-32)** | **0.9959** | **0.9956** | **0.9985** | **0.9970** | 21.3 s | 796,793 | 479 |

Recall por tipo de ataque y tasa de falsos positivos sobre benignos
(`paso2/salidas/recall_por_clase.csv`):

| Modelo | FPR benigno | LDAP | MSSQL | NetBIOS | Portmap* | Syn | UDP | UDPLag |
|---|---|---|---|---|---|---|---|---|
| Random Forest | 1.82% | 0.9999 | 0.9998 | 0.9999 | 0.9987 | 0.9501 | 0.9999 | 0.9493 |
| XGBoost | 3.25% | 0.9999 | 0.9999 | 0.9999 | 0.9994 | 0.9637 | 0.9999 | 0.9834 |
| SVM | 1.21% | 0.9999 | 0.9998 | 1.0000 | 0.9992 | 0.9853 | 0.9999 | 0.9455 |
| **MLP** | **0.95%** | 1.0000 | 0.9996 | 1.0000 | 0.9987 | **0.9987** | 0.9999 | 0.9381 |

\* Portmap no existe en el día de entrenamiento: es detección de un ataque *nunca visto*.

## 3. Selección: MLP

Criterio del Cap III: mejor compromiso precisión ↔ costo computacional.

1. **Mejor en todas las métricas de clasificación**: F1 0.9970, recall 0.9985, y la
   menor tasa de falsos positivos (0.95% — relevante en SDN, donde un FP puede
   traducirse en bloquear tráfico legítimo).
2. **Costo de inferencia sobrado para el pipeline**: ~797k flujos/s en lote. La
   extracción de features (CICFlowMeter, ~3k flujos/s observados en el Paso 0) es el
   cuello de botella real; a ese nivel de demanda, la diferencia con XGBoost (1.1M/s)
   es irrelevante y la ventaja de precisión de MLP domina.
3. Generaliza a ataques no vistos (Portmap 0.9987) y es el único que mantiene Syn
   por encima de 0.99.
4. Debilidad conocida: UDPLag (0.938, vs 0.983 de XGBoost) — clase minoritaria en test
   (1,873 flujos). Documentar en la discusión.

Cumple con holgura el criterio de éxito del Cap I (>95%) y es consistente con el
estado del arte (~99%).

**Nota para el Cap IV/V (anticipar objeción):** la latencia "unitaria" alta de RF
(22 ms/flujo) es *overhead por llamada* de scikit-learn, no costo del modelo; por eso
el pipeline infiere **por lotes** (Decisión 2 del handoff). Estas cifras de inferencia
se midieron con `n_jobs=-1`; el baseline del Paso 3 las volverá a medir con `n_jobs=1`.

## 4. Artefactos (entregables §9.5)

```
config.yaml                        parámetros de todo el paso (semilla=42)
paso2/preparar_datos.py            preprocesamiento chunked reproducible
paso2/entrenar_evaluar.py          entrenamiento + evaluación + costo de inferencia
paso2/modelos/{rf,xgb,svm,mlp}.joblib   modelos entrenados
paso2/salidas/train.parquet, test.parquet
paso2/salidas/resultados_modelos.json   métricas completas (incl. matrices de confusión)
paso2/salidas/recall_por_clase.csv
paso2/requirements-freeze.txt      versiones exactas del entorno (Python 3.14.6)
```

Entorno: venv en `~/.venvs/ml` (fuera del proyecto por los espacios en la ruta).
Hardware: i5-1035G1 (4C/8T), 19.3 GiB RAM, zram 9.7 GiB activado tras incidente OOM
(el language server del IDE consumió 14 GiB indexando `datasets/`; mitigado con
exclusiones en `.vscode/settings.json` — los cuelgues del 09-10/07 fueron eso, no el
entrenamiento).

## 5. Pendientes que hereda el Paso 3

- El pipeline secuencial debe usar el MLP guardado (`paso2/modelos/mlp.joblib`) y
  reproducir exactamente este preprocesamiento sobre la salida de CICFlowMeter local
  (mapeo de nombres v4 → oficiales del Paso 0 incluido).
- Fijar `n_jobs=1` en el baseline y re-medir inferencia.
- El escalador (StandardScaler) viaja dentro del Pipeline de sklearn — no hay que
  ajustarlo aparte.
