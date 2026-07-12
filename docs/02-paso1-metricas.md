# Paso 1 — Definiciones operativas de métricas

**Fecha:** 2026-07-09
**Propósito:** cerrar las definiciones que el Cap V reportará y que el pipeline debe
instrumentar desde el día 1. Cada métrica indica: definición, unidad, dónde se mide
(E1 vivo / E2 replay), cómo se reporta, y la justificación de la decisión.

> Regla general de reporte: **mediana de ≥5 corridas** con rango intercuartílico (IQR).
> La primera corrida de cada configuración se descarta (calentamiento de caché de SO).
> Reloj: `time.monotonic_ns()` (inmune a ajustes de NTP); nunca `time.time()`.

---

## M1. Tiempo de detección (latencia) — E1 y E2

Se definen **dos** latencias, porque mezclarlas es la objeción clásica:

- **L_pipeline** — desde que el flujo queda *cerrado* (fin de ventana/timeout de flujo,
  según la semántica de CICFlowMeter) hasta que el clasificador emite la etiqueta.
  Mide el costo del esquema propuesto: extracción de features + preprocesamiento +
  inferencia + colas.
- **L_total** — desde el timestamp del *primer paquete* del flujo hasta la etiqueta.
  Incluye la espera inherente a la agregación por flujo. Mide la realidad operativa
  de la detección.

**Por qué separarlas:** la espera de agregación (L_total − L_pipeline) es una propiedad
del esquema de features basado en flujos (CICFlowMeter), no del detector. La
paralelización solo puede reducir L_pipeline. Si se reportara únicamente L_total, la
mejora quedaría diluida por un término constante que ningún diseño puede eliminar sin
cambiar de esquema de features. Reportar ambas anticipa la pregunta «¿y de qué sirve
detectar cuando el flujo ya terminó?»: la respuesta es que la ventana de flujo es un
parámetro (timeout configurable) y su costo queda cuantificado explícitamente.

**Unidad y agregación:** milisegundos; **p50, p95 y p99**, no la media.
*Justificación:* las distribuciones de latencia tienen cola pesada; la media queda
dominada por outliers y no describe la experiencia típica (p50) ni el comportamiento
bajo carga (p95/p99). El criterio operativo de los análisis usa **p95**: es estándar
en la literatura de sistemas, y p99 con <10⁴ muestras por celda es demasiado ruidoso
como criterio (se reporta, pero no decide).

**Instrumentación:** cada flujo lleva un registro de timestamps en las fronteras de
etapa: `t_primer_pkt, t_cierre_flujo, t_features_listas, t_preproc, t_etiqueta`.
Esto además permite descomponer la latencia por etapa en la discusión.

---

## M2. Throughput sostenido — E2 (cifra principal), E1 (referencial)

**Definición:** flujos procesados por segundo, **X = N_flujos / Δt**, medido en régimen
estacionario: se excluye el 10% inicial de la corrida (calentamiento) y se exige que la
profundidad de las colas internas sea estable (sin crecimiento monótono) durante una
ventana de **≥60 segundos** continuos. Si la cola crece, no hay régimen sostenido y esa
carga se reporta como sobre-saturación (ver M5).

**Unidad primaria: flujos/s.** *Justificación:* el flujo es la unidad de trabajo de todo
el pipeline (CICFlowMeter emite flujos, el clasificador consume flujos); paquetes/s
depende de cuántos paquetes trae cada flujo, que varía por tipo de ataque y no describe
el trabajo del detector. Se reporta **paquetes/s como cifra secundaria** (describe la
carga de red de entrada y permite comparar con la literatura).

**Por qué 60 s:** los ataques individuales de CIC-DDoS2019 duran ~8–10 minutos; una
ventana de 60 s es lo bastante larga para promediar ráfagas y lo bastante corta para
caber dentro de un ataque con margen. Ventanas menores (p. ej. 5 s) capturan ráfagas,
no sostenimiento.

---

## M3. Speedup — E2 exclusivamente

**Definición:** S(n) = T_seq / T_par(n), sobre **tiempo de pared (wall-clock) del
pipeline completo**: desde el inicio de lectura del PCAP hasta la emisión de la última
etiqueta, con el mismo PCAP de entrada y salida bit-idéntica verificada.

- **T_seq** es el baseline del Paso 3: 1 worker, `n_jobs=1`, sin colas. No es la versión
  paralela con n=1 (esa se reporta aparte: la diferencia entre ambas es el *overhead* de
  la infraestructura de colas, que también es un resultado).
- Se reporta además el **speedup por etapa** (extracción sola; inferencia por lotes sola)
  para atribuir de dónde viene la ganancia, pero la cifra principal es el pipeline
  completo — ese es el aporte declarado de la investigación (Decisión 2 del handoff).

**Por qué pipeline completo y no solo extracción:** el objetivo específico 3 pide el
impacto de la paralelización sobre el esquema de detección, no sobre una subrutina.
Reportar solo la etapa más paralelizable infla el resultado (ley de Amdahl: la fracción
secuencial acota S); reportar el pipeline completo es la cifra honesta y defendible.

**Condiciones:** mismo hardware, mismos datos, semillas fijas, salida verificada
bit-idéntica contra el baseline (si la salida difiere, la medición es inválida — está
midiéndose otra computación). Máquina dedicada: sin Mininet/Ryu corriendo (§6 handoff).

---

## M4. Eficiencia — E2

**Definición:** E(n) = S(n) / n, con **n = número de workers del pool de extracción**
(el parámetro que se barre), no el número de hilos totales del proceso.

Barrido: **n ∈ {1, 2, 4, 8}**. Con 4 núcleos físicos / 8 hilos (SMT), se espera
E(2) > E(4) > E(8); la caída de E(8) por debajo de E(4) **no es un defecto sino un
resultado**: cuantifica el límite del SMT para esta carga y alimenta la discusión de
umbrales (objetivo 4). *Nota para la discusión:* el techo teórico con p≈0.9 por Amdahl
es S(4)≈3.1 → E(4)≈0.78; valores muy por debajo indican overhead de colas/serialización,
no «error de implementación».

---

## M5. Punto de saturación — E2 (replay a tasa controlada)

**Criterio primario (inequívoco):** la carga ofrecida λ* (flujos/s) más alta a la que
el sistema mantiene régimen estacionario según M2 (colas estables en ventana de 60 s).
Para λ > λ*, la profundidad de cola crece de forma monótona durante ≥30 s consecutivos
→ el sistema está saturado (la tasa de servicio quedó por debajo de la de llegada).

**Criterio secundario (perceptual):** la carga a la que **p95 de L_pipeline supera 2×**
su valor a carga baja (rodilla de la curva latencia-carga). Se reporta junto al
primario; si difieren, manda el primario.

**Por qué cola y no latencia como criterio primario:** el crecimiento monótono de cola
es una condición binaria y sin umbral arbitrario (teoría de colas: λ > μ); cualquier
umbral de latencia («X ms») exigiría justificar la cifra X para un sistema que no tiene
un SLA externo definido. El criterio de 2× se incluye porque es el que usa la literatura
de sistemas para localizar la rodilla, y da comparabilidad.

**Protocolo:** barrido de λ creciente (replay del PCAP a tasa controlada, no a máxima
velocidad), con los niveles definidos en el Paso 5. λ* se reporta por configuración
(n workers), dando la familia de curvas de saturación del objetivo 4.

---

## M6. Uso de recursos — E1 y E2

Se reportan **ambos**: CPU y memoria.

- **CPU:** utilización agregada (%) muestreada a 1 Hz con `psutil`, por proceso
  (workers, inferencia, colas) y total del sistema; se reporta la **media durante la
  ventana sostenida** y el perfil temporal en figura.
- **Memoria:** **RSS pico** por proceso (vía `psutil` a 1 Hz; contraste con
  `/usr/bin/time -v` por corrida). RSS y no VSZ: VSZ cuenta mapeos no residentes y
  sobreestima. Con swap deshabilitado (hardware de referencia), el RSS pico contra los
  19.3 GiB disponibles es directamente el margen de seguridad OOM.
- El muestreador es un **proceso aparte** (fuera del pipeline medido) que escribe CSV;
  su costo (~despreciable a 1 Hz) queda fuera del camino crítico.

---

## Resumen: qué métrica sale de qué experimento

| Métrica | E1 (vivo) | E2 (replay) | Alimenta |
|---|---|---|---|
| L_pipeline, L_total (p50/p95/p99) | ✅ principal | ✅ bajo carga | Cap V §5.2, obj. 3 |
| Throughput sostenido (flujos/s) | referencial | ✅ principal | Cap V §5.2–5.3, obj. 3–4 |
| Speedup S(n) | ✗ | ✅ | Cap V §5.2, obj. 3 |
| Eficiencia E(n) | ✗ | ✅ | Cap V §5.2, obj. 3 |
| Saturación λ* | ✗ | ✅ | Cap V §5.3, obj. 4 |
| CPU / RSS pico | ✅ | ✅ | Cap V §5.2–5.3, obj. 3–4 |
| Precisión, recall, F1 + costo de inferencia (por modelo) | — | (Paso 2, offline) | Cap V §5.1, obj. 2 |

**Nota metodológica** (para el Cap IV): E1 no produce cifras de speedup por contención
de núcleos entre Mininet/Ryu/detector; demuestra funcionamiento end-to-end y aporta las
latencias en condiciones realistas. Los números comparativos salen de E2 con la máquina
dedicada. Esta separación es una decisión metodológica explícita (§6 del handoff).

## Parámetros de reproducibilidad que estas métricas fijan

- Repeticiones: ≥5 por celda (configuración × carga), primera descartada, mediana + IQR.
- Semilla global fija (config), versiones de software congeladas (archivo de entorno).
- Verificación de salida bit-idéntica paralelo vs secuencial antes de aceptar una medición.
- Ventana sostenida: 60 s; muestreo de recursos: 1 Hz; criterio de cola: monótona ≥30 s.
- Todos los umbrales anteriores viven en el archivo de configuración del pipeline, no
  en el código (principio §9.1 del handoff).
