# Paso 3 — Pipeline secuencial end-to-end (baseline)

**Fecha:** 2026-07-10
**Estado: ✅ baseline funcional, determinista y validado contra etiquetas oficiales.**

---

## 1. Arquitectura

```
PCAP ──▶ [E1: CICFlowMeter (Java)] ──▶ CSV flujos v4
     ──▶ [E2: mapeo v4→oficial + limpieza + float32, orden de entrenamiento]
     ──▶ [E3: MLP inferencia por lotes de 8192] ──▶ etiquetas por flujo + reporte JSON
```

- `pipeline/comun.py` — etapas como funciones puras (el Paso 4 las paraleliza sin tocarlas).
- `pipeline/secuencial.py` — runner baseline: 1 worker, sin colas, **hilos BLAS=1**
  (fijado por env vars antes de importar numpy — sin esto el "secuencial" usaría
  los 8 hilos en la inferencia y el speedup del Paso 4 quedaría subestimado).
- Instrumentación con `time.monotonic_ns()` en cada frontera de etapa (M1 del Paso 1).
- CICFlowMeter se invoca con `-Duser.language=en -Duser.timezone=America/Halifax`:
  salida determinista e independiente del locale de la máquina (lección del Paso 0);
  además los timestamps quedan directamente en la zona del dataset.
- Todo parametrizado en `config.yaml` sección `pipeline:` (§9.1 del handoff).

## 2. Baseline medido (SAT-03-11-2018_0.pcap: 200 MB, 511k paquetes, 190,975 flujos)

| Etapa | Tiempo | % |
|---|---|---|
| Extracción (CICFlowMeter) | 8.3 s | 77% |
| Preprocesamiento | 2.2 s | 20% |
| Inferencia (MLP, lotes) | 0.25 s | 2.3% |
| **Pipeline total** | **10.8 s** | — |

Throughput secuencial: **~17,700 flujos/s** (con modelo de 71 features);
~19,700 flujos/s con el modelo robusto de 60 (ver §4). Carga del modelo (0.9 s)
se reporta aparte: en operación el modelo vive cargado.

El perfil confirma la Decisión 2 del handoff: la extracción domina el costo y es
el objetivo principal de la paralelización; la inferencia por lotes es marginal.

**Nota:** cifras de UNA corrida orientativa. Las cifras del Cap V saldrán del
protocolo del Paso 5 (≥5 corridas, mediana + IQR, máquina dedicada).

## 3. Determinismo

Dos corridas independientes producen salidas **bit-idénticas** (diff binario limpio).
Esta es la precondición del §9.3: la versión paralela deberá reproducir esta salida
exactamente.

## 4. Validación end-to-end y hallazgo principal

Se cruzaron las predicciones del pipeline con las etiquetas oficiales por
5-tupla + timestamp (99.93% de emparejamiento; `pipeline/validar_vs_oficial.py`):

| Modelo | Accuracy | Precision | Recall | F1 | FPR benigno |
|---|---|---|---|---|---|
| MLP 71 features | 0.9888 | 0.9909 | 0.9977 | 0.9943 | **43.6%** ⚠️ |
| **MLP robusto (60 features)** | **0.9953** | **0.9980** | **0.9972** | **0.9976** | **9.4%** |

**Hallazgo (para Cap IV/V):** el modelo de 71 features rinde 0.95% de FPR sobre los
CSV oficiales, pero **43.6%** sobre features extraídas localmente: las 11 features con
discrepancia *menor* del Paso 0 (Flow Bytes/s, ACK Flag Count, Bwd Header Length, …)
desplazan la distribución de los benignos limítrofes. Reentrenando sin ellas
(`paso2/entrenar_robusto.py` → `mlp_robusto.joblib`, 60 features):

- Sin costo sobre datos oficiales (F1 0.99695 vs 0.99703).
- FPR end-to-end baja 4.6× (43.6% → 9.4%) y F1 sube a 0.9976.
- El pipeline queda ~10% más rápido (menos columnas).

El pipeline queda configurado con el **modelo robusto**. El FPR residual (9.4% vs
0.96% en oficial) es distribución shift remanente del extractor y queda documentado
como límite del puente dataset↔vivo; los benignos de esta ventana son además solo el
2% de los flujos (3,933), o sea 370 falsos positivos absolutos.

## 5. Artefactos

```
pipeline/comun.py                  etapas compartidas (extracción, preproc, inferencia)
pipeline/secuencial.py             runner baseline instrumentado
pipeline/validar_vs_oficial.py     validación vs etiquetas oficiales
paso2/entrenar_robusto.py          variante 60 features
paso2/modelos/mlp_robusto.joblib   modelo en producción del pipeline
paso2/salidas/features_robustas.json
pipeline/trabajo/<corrida>/        etiquetas CSV + reporte JSON por corrida
```

## 6. Qué hereda el Paso 4 (paralelización)

1. Shardear el PCAP por `hash(5-tupla) mod N` (PcapSplitter `-m connection`), correr
   `extraer_features`+`preprocesar` por shard en un pool de `n_workers`, concatenar
   en orden determinista, inferir por lotes.
2. La salida debe ser **bit-idéntica** a la del secuencial (§3) — es la prueba del
   sharding correcto.
3. Backend intercambiable (`multiprocessing`/`joblib`/`dask`) vía config.
4. Bonus reportable: sharding temporal ingenuo vs por flujo (misma velocidad,
   precisión degradada) — los FP del §4 sugieren que los flujos cortados en
   fronteras serán aún más sensibles.
