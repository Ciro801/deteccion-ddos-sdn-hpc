# Estado del Trabajo de Investigación — Handoff Técnico

**Título:** Diseño y evaluación de un esquema paralelizado de detección de ataques DDoS para redes SDN, mediante aprendizaje automático y técnicas de HPC

**Autor:** Cesar Ciro Olarte Bautista (cód. 200785)
**Asesor:** Mgt. Lino Prisciliano Flores Pacheco
**Curso:** Seminario de Investigación II — UNSAAC, EP Ingeniería Informática y de Sistemas
**Grado que se persigue:** Bachiller
**Semestre:** 2026-I

---

## 0. Contexto crítico para quien retome esto

Este documento **no es una tesis de título**. Es el trabajo de investigación para optar al
grado de **Bachiller**. La distinción tiene consecuencias técnicas concretas:

- El hardware disponible **hoy** es una laptop de 4 núcleos sin GPU CUDA. El speedup
  alcanzable está acotado a ~3-4x, no a los 116x que reportan trabajos con GPU dedicada.
- La tesis posterior (título de Ingeniero) se ejecutará sobre **mejor hardware**
  (más núcleos y/o GPU NVIDIA).
- **Por tanto: todo el código debe escribirse para escalar sin reescritura.** Nada de
  cablear `n_workers=4`. El número de workers, el backend de paralelización y la
  presencia o ausencia de GPU deben ser parámetros de configuración, no supuestos
  incrustados en el código.

Esto no es una limitación a disimular: es una **decisión de diseño a documentar**. El
resultado de este trabajo (baseline secuencial + versión paralela + protocolo de medición
+ artefactos reproducibles) es precisamente la base sobre la que la tesis de título
levantará la evaluación en hardware superior.

---

## 1. Qué está hecho

### Documentación (Typst) — COMPLETO hasta Cap III

Proyecto modular, compila limpio con `typst compile main.typ`.

```
tesis/
├── bibliografia/
│   └── referencias.bib          ✅ 22 entradas, DOIs verificados
├── capitulos/
│   ├── 00-resumen.typ           ⬜ vacío (se escribe al final)
│   ├── 01-introduccion.typ      ✅ completo
│   ├── 02-cap1-aspectos-generales.typ  ✅ completo (2 tablas comparativas)
│   ├── 03-cap2-marco-teorico.typ       ✅ completo (5 bloques)
│   ├── 04-cap3-metodologia.typ         ✅ completo (figura pipeline.png)
│   ├── 05-cap4-desarrollo.typ          ⬜ ESQUELETO — núcleo técnico
│   ├── 06-cap5-resultados.typ          ⬜ ESQUELETO — depende de experimentos
│   ├── 07-conclusiones.typ             ⬜ vacío
│   ├── 08-recomendaciones.typ          ⬜ vacío
│   └── 09-anexos.typ                   ⬜ vacío
├── imagenes/
│   └── pipeline.png             ✅ diagrama metodológico (Canva)
├── main.typ                     ✅
└── plantilla.typ                ✅
```

Notas de la plantilla:
- Helper `#seccion[...]` para secciones sin numeración de capítulo.
- Tablas requieren `kind: table, supplement: [Tabla]` (evita colisión de contadores
  con `set figure(supplement: [Figura])` global).
- Rutas de imágenes desde `capitulos/` van con `../imagenes/...`.
- Caption de figura usa `#context it.counter.display(it.numbering)` (requerido en
  Typst ≥0.13).

### Stack SDN — VALIDADO

Ryu ejecutando `simple_switch_13` con Mininet
(`--topo=single,3 --switch=ovsk,protocols=OpenFlow13`). Confirmados eventos
`PACKET_IN` y `pingall` exitoso.

- Ryu 4.34 requiere Python ≤3.9 (gestionado con pyenv).
- venv en `~/.venvs/ryu` (espacios en la ruta del proyecto rompen el shebang).

---

## 2. Qué falta

| Entregable | Estado | Depende de |
|---|---|---|
| Cap IV — Desarrollo e implementación | ⬜ | Decisiones 1 y 2 (abajo) |
| Cap V — Resultados y discusión | ⬜ | Experimentos corridos |
| Resumen / Abstract | ⬜ | Cap V |
| Introducción (ajuste final) | 🟡 | Cap V |
| Conclusiones / Recomendaciones | ⬜ | Cap V |

---

## 3. Hardware de referencia (actual)

```
CPU     Intel Core i5-1035G1 — 4 núcleos físicos / 8 hilos @ 3.60 GHz
GPU     Intel Iris Plus G1 (Ice Lake) — SIN CUDA
RAM     19.33 GiB
Swap    DESHABILITADO
Disco   913 GiB ext4 (~363 GiB libres)
SO      Nyarch Linux (Arch), kernel 7.0.12, Hyprland/Wayland
Shell   bash 5.3.15 / fish
```

Consecuencias:

1. **Sin CUDA → sin RAPIDS/cuML.** El HPC de este trabajo es **CPU multinúcleo**.
   El Cap III ya contempla esto ("reservando la aceleración por GPU para el caso en
   que la infraestructura disponible lo habilite"). Cerrar esa puerta explícitamente.
2. **Speedup techo ~3-4x.** Por Amdahl, con 4 núcleos y fracción paralelizable
   p≈0.9 → S ≈ 3.1x. Reportar **eficiencia (S/n)** además de speedup bruto.
3. **Swap deshabilitado + CSV grandes → riesgo de OOM.** Activar zram o un swapfile
   como red de seguridad durante el entrenamiento.
4. **Contención de núcleos:** Mininet + Ryu + generador de tráfico + detector compiten
   por los mismos 4 cores. Ver §6 (separación E1/E2).

---

## 4. Decisiones de diseño tomadas

### Decisión 1 — Puente dataset ↔ tráfico en vivo: **OPCIÓN A**

Se adopta la ruta de **fidelidad total al dataset**:

```
tráfico → captura PCAP → CICFlowMeter → 80+ features → modelo entrenado en CIC-DDoS2019
```

Descartadas:
- **(B)** Stats nativas de OpenFlow desde Ryu → obligaría a construir dataset propio;
  replicaría a Mahar et al. (2026) y perdería el anclaje en CIC-DDoS2019.
- **(C)** Subconjunto de features compatible con OpenFlow → reservada como *fallback*
  si el paso 0 (§7) revela incompatibilidad irreparable del extractor.

**Justificación clave:** CICFlowMeter es lento y orientado a lotes. Ese costo
computacional **es precisamente lo que da sentido a la paralelización.** En un pipeline
con features baratas no habría nada que paralelizar.

### Decisión 2 — Unidad de paralelización: **stage-level, no algoritmo**

Dónde está el costo:

| Etapa | Costo | ¿Paralelizar? |
|---|---|---|
| Captura de paquetes | Bajo | No |
| **Extracción de features (CICFlowMeter)** | **Alto** | **Sí — principal** |
| Preprocesamiento (escalado, encoding) | Medio | Sí, por lotes |
| Inferencia por flujo individual | µs | No |
| **Inferencia sobre lotes concurrentes** | Alto bajo carga | **Sí** |

Arquitectura: **productor–consumidor**.

```
[fuente] → cola → N workers (extracción features) → cola → inferencia por lotes → etiqueta
```

**Baseline secuencial:** 1 worker, `n_jobs=1`, sin colas.

> **Anticipar la objeción del jurado.** `scikit-learn` ya paraleliza inferencia con
> `n_jobs=-1`. Hay que decirlo explícitamente en el Cap IV: el baseline fija `n_jobs=1`,
> y el aporte de esta investigación es el **paralelismo del pipeline completo**, no de la
> inferencia del clasificador. Si no se anticipa, la pregunta llega en la sustentación.

---

## 5. Trampas técnicas identificadas (LEER ANTES DE CODIFICAR)

### 5.1. Sharding: por clave de flujo, NUNCA por tiempo ⚠️

**El error:** partir el PCAP en trozos temporales y dar uno a cada worker.

**Por qué falla:** un flujo (5-tupla) que empieza en el chunk 3 y termina en el 4 queda
cortado. CICFlowMeter lo ve como dos flujos distintos, con duración, conteos e IAT
erróneos. La salida paralela **difiere** de la secuencial → la comparación deja de ser
válida (ya no se compara la misma computación a distinta velocidad).

**La solución:** shardear por `hash(5-tupla) mod N`. Cada worker recibe *todos* los
paquetes de sus flujos. La salida paralela es **idéntica** a la secuencial.

Herramienta: `PcapSplitter` de PcapPlusPlus, modo `-m connection`.

**Bonus reportable:** comparar *sharding ingenuo (temporal)* vs *sharding por flujo*.
Mismo speedup, pero el ingenuo degrada la precisión. Esto es contribución de ingeniería
real para el Cap IV.

### 5.2. Ryu + multiprocessing = conflicto ⚠️

Ryu 4.34 corre sobre **eventlet** con monkey-patching del stdlib. Meter
`multiprocessing`/`joblib` **dentro** de la app de Ryu produce bloqueos y comportamiento
no determinista.

**Solución:** el detector vive en **proceso separado**. Ryu solo exporta eventos/stats
(socket, cola, archivo o Redis); el pipeline paralelizado los consume desde afuera.

Esto además es coherente con el marco teórico, que ya ubica al detector en el **plano de
aplicación**, no dentro del controlador.

### 5.3. Fuga de etiquetas en CIC-DDoS2019 ⚠️

Todos los ataques van contra una misma víctima. Si se dejan como features:

`Flow ID`, `Source IP`, `Destination IP`, `Source Port`, `Timestamp`, y muy
probablemente `Destination Port`

…el modelo aprende «IP X = ataque» y reporta 99.99% que no significa nada.

**Eliminarlas en el preprocesamiento y documentarlo explícitamente en el Cap IV.**

### 5.4. Manejo de memoria

- Cargar CSV por chunks (`pd.read_csv(..., chunksize=...)`).
- Downcast `float64` → `float32`.
- Muestreo estratificado si no entra en RAM.
- Limpiar `inf` / `NaN` (CIC-DDoS2019 los tiene en columnas de tasa: división por cero
  en flujos de duración 0).

---

## 6. Diseño experimental: separar E1 y E2

Por la contención de núcleos (§3.4), **no se puede medir speedup mientras Mininet corre.**
Se separan dos experimentos:

**E1 — Vivo (funcional).**
Mininet + Ryu + detector corriendo juntos, carga modesta.
→ Demuestra que el esquema funciona end-to-end.
→ Mide **latencia de detección**.
→ **No** produce cifras de speedup.

**E2 — Replay (benchmark).**
PCAP capturados una vez; se procesan offline con la máquina dedicada al detector.
→ Produce **speedup, throughput sostenido, curvas de saturación**.
→ Sin contención.

Los números del Cap V salen de **E2**. E1 justifica que E2 no es un ejercicio desconectado
de la realidad. **Documentar esta separación como decisión metodológica explícita.**

---

## 7. RUTA DE TRABAJO

### Paso 0 — Calibrar el puente ⚠️ BLOQUEA TODO

**Hacer esto antes de escribir una línea del Cap IV.**

CIC-DDoS2019 publica **PCAP y CSV**. Entonces:

1. Tomar un PCAP pequeño del dataset.
2. Procesarlo con *la instalación local* de CICFlowMeter.
3. Comparar la salida contra las filas del CSV oficial para esos mismos flujos.

**Verificar:** ¿coinciden los nombres de columna? ¿coincide el número de features?
¿coinciden los valores numéricos (dentro de tolerancia)?

> **Riesgo real:** existen varias versiones de CICFlowMeter, y el port en Python
> (`cicflowmeter` de pip) **no produce el mismo conjunto de features ni los mismos
> nombres de columna** que los CSV originales. Es un problema documentado.
> **Verificar empíricamente, no asumir.**

- ✅ **Si calza:** la Opción A es viable. Continuar.
- ❌ **Si no calza:** o se parchea/reimplementa el extractor, o se migra a la
  **Opción C** (subconjunto de features compatible). Mejor saberlo ahora.

### Paso 1 — Definir métricas operativas

Sin definiciones cerradas no se puede escribir el Cap V. Definir por escrito:

- **Tiempo de detección:** ¿desde la llegada del primer paquete del flujo hasta la
  etiqueta? ¿desde el cierre de la ventana de flujo? ¿percentil p50/p95/p99 o media?
- **Throughput sostenido:** ¿flujos/s o paquetes/s? ¿durante cuánto tiempo para
  considerarse «sostenido»?
- **Speedup:** `T_secuencial / T_paralelo`, ¿sobre qué etapa? ¿pipeline completo o solo
  la extracción?
- **Eficiencia:** `S/n` donde `n` = número de workers.
- **Punto de saturación:** criterio operativo (ej. la latencia p95 supera X ms, o la cola
  crece de forma monótona).
- **Uso de recursos:** ¿CPU% agregado, RSS pico, ambos?

### Paso 2 — Preprocesamiento y entrenamiento

- Carga por chunks, sin fuga de etiquetas (§5.3), limpieza de `inf`/`NaN`.
- Manejo de desbalance (el tráfico benigno es minoritario).
- Entrenar y comparar: **Random Forest, XGBoost, SVM, y una arquitectura profunda de
  referencia** (según Cap III).
- Registrar para cada uno: precisión, recall, F1 **y costo computacional de inferencia**.
- Seleccionar el de mejor compromiso.
- → alimenta Cap IV §4.2 y Cap V §5.1

### Paso 3 — Pipeline secuencial end-to-end

Feo pero funcional. Instrumentado desde el inicio.
Este es el **baseline**. Nada de lo posterior tiene sentido sin él.

### Paso 4 — Paralelización

- Sharding por clave de flujo (§5.1).
- Pool de workers, `n_workers` **parametrizable** (§0).
- Backend abstraído: `multiprocessing` / `joblib` / `Dask` intercambiables.
- Dejar el gancho para GPU aunque hoy no se use.
- → alimenta Cap IV §4.3

### Paso 5 — Medición

- E1 (vivo) y E2 (replay), según §6.
- Barrido de niveles de carga crecientes.
- Barrido de `n_workers` ∈ {1, 2, 4, 8} → curva de speedup y de eficiencia.
- Comparar sharding por flujo vs sharding temporal.
- → alimenta Cap V completo

---

## 8. Corrección pendiente en el documento

**Inconsistencia del umbral de precisión.** En Cap I §1.5 (pregunta específica 2) se
exige *«precisión superior al 95%»*, mientras que §1.2.1 y la Introducción citan el *99%*
reportado por la literatura.

Es defendible (95% = criterio mínimo de éxito; 99% = estado del arte), pero **decidirlo
conscientemente** y dejarlo coherente. Un jurado lo nota.

Corrección menor: una frase en el antecedente de Mahar dice «equivalente a la propuesta
en esta tesis» — cambiar «tesis» por «investigación» si se busca coherencia total.

---

## 9. Principios de escritura del código

1. **Parametrizar, no cablear.** `n_workers`, backend, rutas, tamaños de lote y
   ventanas → archivo de config (YAML/TOML), no constantes en el código.
2. **Instrumentar desde el día 1.** Cada etapa del pipeline emite su tiempo. No agregar
   la instrumentación al final.
3. **Determinismo.** Semillas fijas. La salida del pipeline paralelo debe ser
   **bit-idéntica** a la del secuencial (esa es la prueba de que el sharding está bien).
4. **Reproducibilidad.** Versionar: versiones de software, topología, parámetros de
   generación de tráfico, semillas. Es un requisito explícito del Cap III.
5. **Los artefactos son entregables.** Topologías, modelos entrenados, configs del
   controlador y protocolos de medición quedan documentados como base reutilizable
   (así se prometió en §1.3 Justificación práctica y en §1.6 Alcances).

---

## 10. Correspondencia objetivo ↔ capítulo ↔ paso

| Objetivo específico | Cap | Paso |
|---|---|---|
| 1. Arquitectura SDN Mininet+Ryu reproducible | IV §4.1 | (ya validado) + E1 |
| 2. Comparar algoritmos ML (precisión vs costo) | IV §4.2 → V §5.1 | Paso 2 |
| 3. Cuantificar impacto de la paralelización | IV §4.3 → V §5.2 | Pasos 3-5 |
| 4. Caracterizar umbrales de saturación | V §5.3 | Paso 5 |

Cada conclusión del documento final debe responder a un objetivo con evidencia del Cap V.

---

## 11. Antecedentes que fijan el gap (para la discusión del Cap V)

- **Yue et al. (2025)** — CIC-DDoS2019 + SDN + métricas computacionales, pero **sin
  paralelización explícita ni baseline secuencial**. GPU RTX 2060. 99.54% acc.
- **Mahar et al. (2026)** — mismo stack Ryu + OVS + Mininet, pero **solo métricas de
  clasificación**; sin tiempo de inferencia ni carga sostenida. 99.36% acc.
- **Huang et al. (2025)** — 116x de speedup, pero sobre **NSL-KDD**, no DDoS ni SDN, y
  con GPU RTX 4070 Ti. Útil como referencia de magnitud, **no como comparación directa**.
- **Riggs et al. (2025)** — 10.82x en tarea afín de seguridad SDN (CELT-Secure).

En la discusión, **contrastar explícitamente la plataforma**: los 116x de Huang provienen
de una GPU dedicada; este trabajo dispone de 4 núcleos CPU. La diferencia es de
plataforma, no de método.
