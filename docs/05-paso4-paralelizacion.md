# Paso 4 — Paralelización del pipeline

**Fecha:** 2026-07-10
**Estado: ✅ pipeline paralelo correcto (bit-idéntico al baseline) con backend y
sharding intercambiables.** Las cifras de speedup definitivas quedan para el Paso 5
(este día la máquina tenía carga de fondo y el PCAP de prueba es demasiado corto).

---

## 1. Arquitectura (`pipeline/paralelo.py`)

```
PCAP ─▶ [S: sharding, m shards] ─▶ [P: pool n_workers × (CICFlowMeter + preproc)]
     ─▶ [M: fusión → inferencia por lotes → orden canónico] ─▶ etiquetas
```

- `n_workers`, `n_shards`, `backend` y modo de `sharding` en `config.yaml` (§9.1).
- Backends implementados y verificados: **multiprocessing** y **joblib**
  (`dask` queda enchufable en `mapear()`).
- Workers devuelven rutas (parquet/npy), no objetos — evita picklear matrices.
- `chunksize=1` en el pool: reparto dinámico porque los shards no son homogéneos (§3).

## 2. El sharding importa: tres modos, tres lecciones

| Modo | ¿Bit-idéntico? | Balance | Nota |
|---|---|---|---|
| `connection` (PcapSplitter) | ✗ (7 flujos extra) | medio | semántica de *conexión TCP*: un SYN con 5-tupla reutilizada abre conexión nueva → puede caer en otro shard; difiere de la clave por 5-tupla pura de CICFlowMeter en fronteras FIN/SYN (se detectó en sesiones SSH del atacante) |
| `ip-src-dst` (PcapSplitter) | ✅ | pésimo | correcto por construcción, pero bajo DDoS la víctima única concentra el tráfico: un shard con 57% de los bytes |
| **`flujo` (propio, `pipeline/splitter5t.py`)** | ✅ | bueno* | hash crc32 de la 5-tupla bidireccional canónica — exactamente la clave de CICFlowMeter. crc32 y no `hash()` de Python (aleatorizado por proceso) |

**La salida de los modos correctos es bit-idéntica a la del secuencial** (diff binario
limpio, 190,975 flujos), verificada con multiprocessing y joblib. Para poder comparar,
ambas versiones escriben en **orden canónico** (ordenación por columnas identificadoras:
el secuencial emite por orden de cierre, el paralelo por shard — `comun.orden_canonico`).

\* **Hallazgo — límite de granularidad:** incluso hasheando sobre 16 shards, un shard
concentra 67 MB (~34%) porque existe **un único flujo gigante**. Ningún sharding por
flujo puede partir un flujo: el flujo más pesado acota el speedup de la extracción
(ley de Amdahl a nivel de datos). Reportar en Cap V §5.3.

## 3. Experimento: sharding temporal ingenuo (`packet-count`)

- La salida **difiere** del secuencial: 190,998 flujos (+23 cortados en fronteras),
  203 sin par contra el CSV oficial (vs 138 del modo flujo).
- Métricas agregadas a N=4 casi no se mueven (F1 0.99763 vs 0.99762): los flujos DDoS
  son tan cortos que pocos cruzan las 3 fronteras. **El argumento honesto no es la
  degradación agregada** (crece con N y con flujos largos) **sino que el temporal rompe
  la equivalencia con el secuencial** → no se puede validar que se mide la misma
  computación → invalida la comparación de speedup. Además, curiosamente balancea
  mejor (paquetes parejos por shard, sin straggler).

## 4. Tiempos observados (orientativos — NO son las cifras del Cap V)

Sobre SAT-03-11-2018_0.pcap (200 MB, ~11 s secuencial), con Brave + clúster
Kubernetes de fondo (load 3-5) — condiciones **inválidas** para E2:

| Config | t total | vs baseline 11.0 s |
|---|---|---|
| flujo, 4 shards, 4 workers, multiprocessing | 13.0 s | 0.85× |
| flujo, 16 shards, 4 workers | 27.2 s | 0.40× |
| temporal, 4 shards | 12.4 s | 0.89× |

Causas identificadas (a controlar en el Paso 5):
1. **Costo fijo por JVM** (~1-2 s por invocación de CICFlowMeter): con 16 shards son
   16 arranques; en un PCAP de 10 s el costo fijo domina. Con PCAPs grandes se
   amortiza. → Paso 5 debe usar cargas ≥60 s (que además lo exige M2 del Paso 1).
2. **Contención de fondo**: navegador + kube-apiserver/kubelet consumen ~2 núcleos.
   E2 exige máquina dedicada (apagar el clúster k8s y el navegador).
3. **Flujo gigante** (§2): con este PCAP el techo de speedup de extracción es ~2.6×,
   no 4×, por el straggler irreducible.

## 5. Artefactos

```
pipeline/paralelo.py           runner paralelo (S/P/M instrumentadas)
pipeline/splitter5t.py         splitter propio por 5-tupla bidireccional
herramientas/PcapSplitter      binario compilado de PcapPlusPlus (comparativa)
pipeline/trabajo/<corrida>/    reportes JSON con tiempos por fase
```

## 6. Qué hereda el Paso 5 (medición)

1. Conseguir un PCAP de trabajo ≥60 s de procesamiento secuencial (descargar más
   chunks del día 03-11 y concatenar, o usar el día completo).
2. Máquina quieta: sin navegador, sin k8s, sin Mininet (protocolo E2).
3. Barridos: `n_workers` ∈ {1,2,4,8} × `n_shards` ∈ {n, 2n, 4n} × backend.
4. ≥5 repeticiones, mediana + IQR (PASO-1-METRICAS.md).
5. Paralelo n=1 vs secuencial = overhead de la infraestructura (M3).
6. Muestreo de CPU/RSS a 1 Hz con proceso aparte (M6).
