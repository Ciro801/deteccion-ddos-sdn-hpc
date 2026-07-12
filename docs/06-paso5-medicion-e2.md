# Paso 5 — Medición E2: speedup, eficiencia y recursos

**Fecha:** 2026-07-11
**Protocolo:** PASO-1-METRICAS.md — 6 corridas por configuración (la 1ª descartada),
mediana + IQR, equivalencia de salida verificada por configuración.
**Carga de trabajo:** `datasets/PCAP-03-11/grande.pcap` — 1.6 GB, 5.39M paquetes,
**2,456,768 flujos** (chunks 0–7 del día 03-11 concatenados en orden).
**Condiciones:** máquina dedicada (sin navegador ni Mininet); residual documentado:
clúster Kubernetes de fondo (~10% CPU agregado, estable). i5-1035G1 (4C/8T),
19.3 GiB RAM, zram 9.7 GiB.

---

## 1. Resultados (mediana de 5 corridas válidas)

| Config | w | shards | t (s) | IQR | **S** | **E=S/w** | flujos/s | CPU% | RSS pico | ≠flujos |
|---|---|---|---|---|---|---|---|---|---|---|
| secuencial | 1 | — | 137.1 | 9.7 | 1.00 | — | 17,921 | 47.2 | 6.8 GB | — |
| par w1 s1 | 1 | 1 | 144.9 | 12.1 | 0.95 | 0.95 | 16,951 | 44.8 | 7.0 GB | 0 |
| par w1 s4 | 1 | 4 | 109.1 | 0.9 | 1.26 | 1.26 | 22,525 | 30.4 | 4.9 GB | 1 |
| par w2 s2 | 2 | 2 | 102.6 | 20.8 | 1.34 | 0.67 | 23,950 | 56.8 | 11.5 GB | 1 |
| par w2 s8 | 2 | 8 | 90.7 | 12.6 | 1.51 | 0.76 | 27,078 | 46.4 | 5.7 GB | 1 |
| par w4 s4 | 4 | 4 | 89.8 | 17.4 | 1.53 | 0.38 | 27,344 | 71.2 | 13.0 GB | 1 |
| **par w4 s16** | **4** | **16** | **83.2** | **4.2** | **1.65** | **0.41** | **29,534** | 66.8 | 6.2 GB | 5 |
| par w8 s8 | 8 | 8 | 87.1 | 17.3 | 1.57 | 0.20 | 28,201 | 75.6 | 15.1 GB | 1 |
| par w8 s32 | 8 | 32 | 99.3 | 1.0 | 1.38 | 0.17 | 24,746 | 82.1 | 8.7 GB | 5 |
| par w4 s16 joblib | 4 | 16 | 84.2 | 5.4 | 1.63 | 0.41 | 29,176 | 67.1 | 6.3 GB | 5 |

**Configuración óptima: 4 workers × 16 shards → S = 1.65, throughput 29.5k flujos/s**
(vs 17.9k secuencial). joblib ≈ multiprocessing (1.63 vs 1.65): el backend no es el
factor; la abstracción intercambiable queda validada.

Equivalencia: ≤5 flujos difieren de 2.46M (≤0.0002%) — flujos no-TCP/UDP en fronteras
de timeout, tolerancia documentada (los 4 experimentos con ≠5 son los de 16-32 shards).

## 2. Desglose por fases (medianas, en segundos)

| Config | sharding | extracción+preproc (paralela) | fusión | inferencia |
|---|---|---|---|---|
| secuencial | — | 114.0 + 21.4 = 135.4 | — | 3.0 |
| par w4 s16 | 9.0 | 71.0 | 0.7 | 3.2 |
| par w8 s32 | 9.0 | 85.9 | 0.8 | 3.0 |

## 3. Lectura de los resultados (para el Cap V)

1. **Overhead de la infraestructura = 5.7%.** El paralelo con n=1, 1 shard (144.9 s)
   vs secuencial puro (137.1 s) — M3 del Paso 1. Aceptable.

2. **Solo shardear ya acelera (S=1.26 con 1 worker).** Procesar 4 shards en serie es
   más rápido que el archivo entero: instancias de CICFlowMeter más pequeñas
   sufren menos presión de GC y usan menos memoria (RSS 4.9 vs 7.0 GB). El sharding
   no es solo un mecanismo de paralelismo: **también acota la memoria** — de hecho el
   secuencial sin shardear ni parche era *infactible* para PCAPs grandes (§5).

3. **Techo observado S≈1.65, muy por debajo del S(4)≈3.1 de Amdahl con p=0.9.**
   Causas identificadas y cuantificadas:
   - **Fracción serial real**: sharding (9.0 s, Python monohilo) + fusión (0.7 s) +
     inferencia (3.2 s) ≈ 13 s ≈ 9.4% del total → Amdahl acota S(4) ≤ 2.75.
   - **Straggler**: un único flujo gigante (67 MB, §PASO-4) hace que un shard tarde
     mucho más; con CPU media de 67% a w=4, los workers esperan al rezagado.
   - **La JVM del secuencial ya es paralela por dentro** (GC de G1 usa múltiples
     hilos): el "baseline de 1 worker" consume >1 núcleo (CPU 47% del sistema), lo
     que infla T_par/T_seq. Esto es una observación metodológica honesta: el speedup
     medido es contra un baseline parcialmente paralelo.
   - Ruido residual del clúster k8s (~10% CPU).

4. **w=8 no aporta (S=1.57 < 1.65 de w=4) y w8_s32 empeora (1.38).** Con 4 núcleos
   físicos, el SMT no ayuda a esta carga (JVMs saturan las unidades de ejecución) y
   32 arranques de JVM suman costo fijo. **La curva de eficiencia E(w) = 0.95 →
   0.76 → 0.41 → 0.20 caracteriza el umbral de saturación del equipo: más allá de
   w=4 no hay retorno** (objetivo 4).

5. **Memoria**: el RSS pico crece con workers con pocos shards (w4_s4: 13 GB, w8_s8:
   15.1 GB — cerca del límite de 19 GB) pero **baja con más shards** (w4_s16: 6.2 GB):
   shards pequeños = JVMs pequeñas. Más shards = menos memoria y mejor balanceo,
   hasta que el costo fijo por JVM domina (w8_s32). El óptimo w4_s16 es también el
   más seguro en memoria. IQR pequeño en s16/s32 (0.9–5.4 s vs 17–21 s en s4/s8):
   **más shards también estabiliza los tiempos** (menos varianza por straggler).

## 4. Decisiones metodológicas del barrido

- El PCAP de trabajo produce **137 s de procesamiento secuencial** (>60 s de M2).
- La verificación de equivalencia usa multiconjuntos de flujos con tolerancia
  explícita (≤10 flujos): el residuo (≤5) son flujos no-TCP/UDP (protocolo 0) en
  fronteras de timeout, cuantificado y reportado en cada corrida.
- CPU muestreada a 1 Hz (sistema completo) y RSS del árbol de procesos del pipeline,
  por un muestreador externo al camino crítico (M6).

## 5. Nota de ingeniería: adaptación de CICFlowMeter (para el Cap IV)

El CICFlowMeter original **no puede procesar capturas DDoS grandes**: solo cierra
flujos por timeout cuando llega otro paquete de la misma 5-tupla, así que millones de
flujos UDP cortos (que nunca reciben más paquetes) se acumulan en memoria — 2.8 GB de
PCAP requerían >12 GB de heap y abortaban por OOM. Se implementó una **expulsión de
flujos vencidos basada en timestamp** (`FlowGenerator.java`, parche documentado en el
código): como el PCAP está ordenado por tiempo, un flujo con `inicio + timeout <
ahora` ya no puede crecer y puede emitirse inmediatamente con contenido idéntico al
original; un `LinkedHashMap` mantiene los flujos en orden de inicio y la expulsión del
prefijo vencido es O(1) amortizado. La decisión depende solo de timestamps →
**invariante al sharding** (misma salida en secuencial y paralelo). Verificado
bit-idéntico contra el CICFlowMeter sin parche en el chunk 0. La dirección de
5-tuplas recreadas se preserva (mapa `direccionPrevia`), replicando la semántica de
la rama de timeout original.

## 6. Qué queda para cerrar la investigación

1. **E1 (vivo)**: integrar el detector con Mininet+Ryu para demostrar funcionamiento
   end-to-end y medir latencia de detección (M1) — objetivo 1. No produce speedup.
2. **Cap IV y V**: el material está completo — Pasos 0–5 documentados con artefactos.
3. En hardware superior (tesis de título): re-ejecutar `paso5/medir.py` tal cual
   (config parametrizada); el sharding serial (9 s, monohilo) es el primer candidato
   a optimización (paralelizable o en C++).

## 7. Artefactos

```
paso5/medir.py                 arnés reanudable (reps, recursos, equivalencia)
paso5/analizar.py              medianas, S(n), E(n) → resumen.csv
paso5/figuras.py               genera speedup.png, eficiencia.png, fases.png
                               en trabajo de investigacion/imagenes/ (Cap V)
paso5/salidas/mediciones.jsonl 60 corridas crudas + verificaciones
paso5/salidas/resumen.csv      tabla procesada (fuente de las figuras del Cap V)
paso5/salidas/barrido.log      bitácora del barrido
datasets/PCAP-03-11/grande.pcap carga de trabajo E2 (reproducible con
                                paso5/construir_pcap_grande.py, chunks 0-7)
```
