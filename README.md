# Detección paralelizada de ataques DDoS en redes SDN mediante ML y HPC

Implementación y evaluación reproducible del trabajo de investigación:

> **Diseño y evaluación de un esquema paralelizado de detección de ataques DDoS
> para redes SDN, mediante aprendizaje automático y técnicas de HPC**
>
> Cesar Ciro Olarte Bautista — UNSAAC, EP Ingeniería Informática y de Sistemas
> Trabajo de investigación para optar al grado de Bachiller · Seminario de
> Investigación II (2026-I) · Asesor: Mgt. Lino Prisciliano Flores Pacheco

Este repositorio es el **anexo de ingeniería** de la tesis: contiene todo el
código, los protocolos de medición y los resultados que sustentan los capítulos
IV y V. Los detalles metodológicos de cada etapa están en [`docs/`](docs/).

---

## Qué hace

Un pipeline que detecta ataques DDoS a partir de capturas de red, entrenado con
**CIC-DDoS2019**, e instrumentado para medir el impacto de **paralelizarlo sobre
CPU multinúcleo (HPC)**:

```
PCAP ─▶ CICFlowMeter (extracción de features) ─▶ preprocesamiento ─▶ MLP ─▶ etiqueta
```

Se evalúa en dos experimentos:

- **E2 (replay / benchmark):** mide speedup, eficiencia y saturación offline.
- **E1 (vivo):** demuestra el esquema end-to-end sobre una red SDN emulada
  (Mininet + Ryu + OVS) y mide la latencia de detección en tiempo real.

## Resultados principales

| Aspecto | Resultado |
|---|---|
| Modelo seleccionado | **MLP (128-64-32)** — F1 0.997, FPR 0.95% sobre CIC-DDoS2019 |
| Speedup óptimo (E2) | **S = 1.65** (4 workers × 16 shards) sobre 2.46 M flujos |
| Eficiencia / saturación | E(w) 0.95→0.17; saturación en w = 4 (4 núcleos físicos) |
| Salida paralela | **bit-idéntica** a la secuencial (≤ 5 flujos de 2.46 M) |
| Latencia de detección (E1) | L_pipeline p95 = **1.03 s**; ataque real detectado al 100% |

> **Nota de hardware.** La evaluación se hizo en una laptop de 4 núcleos sin GPU
> (techo de speedup ~3-4× por la ley de Amdahl). Todo el código está
> **parametrizado** (nº de workers, backend, shards, rutas → `config.yaml`) para
> escalar sin reescritura en el hardware superior de la tesis de título.

## Estructura del repositorio

```
config.yaml              parámetros centrales (semilla, workers, backend, rutas…)
docs/                    metodología y resultados por etapa (leer en orden)
paso0/                   validación del puente CICFlowMeter ↔ CIC-DDoS2019
paso2/                   preprocesamiento, entrenamiento y comparación de modelos
pipeline/                pipeline de detección (compartido por E1 y E2)
  ├─ comun.py            etapas: extracción, preprocesamiento, inferencia
  ├─ secuencial.py       baseline secuencial instrumentado (n_jobs=1)
  ├─ paralelo.py         versión paralela (sharding + pool de workers)
  ├─ splitter5t.py       sharding por hash de 5-tupla (salida bit-idéntica)
  └─ validar_vs_oficial.py   validación contra etiquetas oficiales
paso5/                   arnés de medición E2, análisis y figuras del Cap V
e1/                      experimento vivo (Mininet + Ryu + detector) → ver e1/RUNBOOK.md
cicflowmeter-parche/     parche a CICFlowMeter (expulsión de flujos por timestamp)
```

Los datos (34 GB), los modelos entrenados y las salidas intermedias **no se
versionan** (ver `.gitignore`); se regeneran con el código siguiendo los pasos.

## Reproducción

**Requisitos:** Python 3.9 (Ryu) y 3.12+ (ML) en venvs separados, Java 17,
Mininet + Open vSwitch, `tcpdump`, `tcpreplay`, `hping`. Dependencias Python en
[`paso2/requirements-freeze.txt`](paso2/requirements-freeze.txt).

1. **Dataset.** Descargar CIC-DDoS2019 (PCAP + CSV) de
   [cicresearch.ca](https://www.unb.ca/cic/datasets/ddos-2019.html) a `datasets/`.
2. **CICFlowMeter.** Clonar [ahlashkari/CICFlowMeter](https://github.com/ahlashkari/CICFlowMeter)
   y aplicar el parche:
   `git apply cicflowmeter-parche/expulsion-timestamp.patch` (imprescindible para
   procesar capturas DDoS grandes sin agotar la memoria; ver
   [`docs/06`](docs/06-paso5-medicion-e2.md)).
3. **Modelos.** `python paso2/preparar_datos.py && python paso2/entrenar_evaluar.py`
   y la variante robusta `paso2/entrenar_robusto.py`.
4. **Baseline y paralelo.** `python pipeline/secuencial.py <pcap>` y
   `python pipeline/paralelo.py <pcap>` (config en `config.yaml`).
5. **Medición E2.** `python paso5/medir.py <pcap> --reps 5` → `paso5/analizar.py`
   → `paso5/figuras.py`.
6. **Experimento vivo E1.** `sudo bash e1/correr_e1.sh` (ver
   [`e1/RUNBOOK.md`](e1/RUNBOOK.md)).

## Documentación por etapa

| Doc | Contenido |
|---|---|
| [00 — Diseño y decisiones](docs/00-diseno-y-decisiones.md) | contexto, decisiones de arquitectura y trampas técnicas |
| [01 — Paso 0: puente CICFlowMeter](docs/01-paso0-puente-cicflowmeter.md) | validación de features vs CSV oficiales |
| [02 — Paso 1: métricas](docs/02-paso1-metricas.md) | definiciones operativas (latencia, speedup, saturación) |
| [03 — Paso 2: modelos ML](docs/03-paso2-modelos-ml.md) | RF, XGBoost, SVM, MLP + selección |
| [04 — Paso 3: baseline secuencial](docs/04-paso3-baseline-secuencial.md) | pipeline determinista + hallazgo del FPR |
| [05 — Paso 4: paralelización](docs/05-paso4-paralelizacion.md) | sharding por flujo, backends, bit-identidad |
| [06 — Paso 5: medición E2](docs/06-paso5-medicion-e2.md) | speedup, eficiencia, recursos, parche de memoria |
| [07 — E1: experimento vivo](docs/07-e1-experimento-vivo.md) | SDN + detección + latencia, hallazgo de domain shift |

## Licencia y cita

Código con fines académicos. El dataset CIC-DDoS2019 requiere citar a Sharafaldin
et al. (IEEE Carnahan, 2019). Al reutilizar este trabajo, citar la investigación
correspondiente.
