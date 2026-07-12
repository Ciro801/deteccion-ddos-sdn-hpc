# Paso 0 — Calibración del puente CICFlowMeter ↔ CIC-DDoS2019

**Fecha:** 2026-07-09
**Veredicto: ✅ OPCIÓN A VIABLE** — con exclusión documentada de 6 features divergentes.

---

## 1. Materiales

| Artefacto | Ubicación | Detalle |
|---|---|---|
| PCAP de muestra | `datasets/PCAP-03-11/SAT-03-11-2018_0.pcap` | 200 MB, primer chunk del día de prueba (03-11). Cubre 09:18–10:01 ADT: ataque **Portmap** completo + inicio de NetBIOS |
| CSV oficial | `datasets/CSV-03-11/03-11/Portmap.csv` | 191,694 flujos (4,734 BENIGN / 186,960 Portmap) |
| ZIP CSV completo día 03-11 | `datasets/CSV-03-11.zip` | 919 MB (7 CSV, 8.7 GB descomprimido) |
| CICFlowMeter | `CICFlowMeter/` | Repo oficial (ahlashkari), **versión Java (v4)** |
| Salida local | `datasets/cfm-output/SAT-03-11-2018_0.pcap_Flow.csv` | 190,975 flujos, 84 columnas |

(Rutas relativas a la carpeta del proyecto. Ojo: la ruta del proyecto contiene espacios
— citar siempre las rutas absolutas al invocar herramientas.)
| Script de comparación | `paso0/compare_paso0.py` (este proyecto) | matching por 5-tupla + timestamp |

Notas de instalación (reproducibilidad):

- El build Gradle del repo (Gradle 4.2 + plugin `maven`) es incompatible con toolchains
  modernos. Se **compiló sin Gradle**: dependencias bajadas de Maven Central a `libs/`,
  compilación con `javac --release 8` (JDK 17), ejecución de `cic.cs.unb.ca.ifm.Cmd`.
- La librería nativa `jnetpcap` bundled (linux/jnetpcap-1.4.r1425) funciona sin cambios
  sobre libpcap 1.10.6 de Arch (enlaza `libpcap.so` sin versión).
- Comando (desde `CICFlowMeter/`): `java -Djava.library.path=jnetpcap/linux/jnetpcap-1.4.r1425 -cp "build/classes:libs/*:jnetpcap/linux/jnetpcap-1.4.r1425/jnetpcap.jar" cic.cs.unb.ca.ifm.Cmd <pcap> <outdir>`
- 511,063 paquetes → 190,976 flujos (~1 min de procesamiento).

## 2. Resultados de la comparación

### Cabeceras
- Local: 84 columnas. Oficial: 88 columnas.
- 61 nombres idénticos; 23 difieren **solo en redacción** (ej. `Total Fwd Packet` ↔
  `Total Fwd Packets`, `FWD Init Win Bytes` ↔ `Init_Win_bytes_forward`) — mapeo 1:1 completo.
- Exclusivas del oficial (4): `Unnamed: 0` (índice de pandas), `Fwd Header Length.1`
  (columna duplicada, bug conocido), `SimillarHTTP`, `Inbound` (post-procesamiento CIC,
  no las emite CICFlowMeter).

### Flujos
- **190,837 de 190,975 flujos locales emparejados (99.93%)** por 5-tupla + timestamp
  (corrección de TZ: máquina en UTC-5, dataset en ADT UTC-3 → +2h).
- La segmentación de flujos es esencialmente idéntica → el sharding por 5-tupla
  producirá la misma computación que el oficial.

### Valores (tolerancia relativa 1%)
- **59 / 76 features coinciden en ≥99% de los flujos.**
- 11 con discrepancia menor (90–99% ok): `Flow Bytes/s`, `Flow Packets/s` (sensibles a
  precisión de duración en flujos muy cortos), `Bwd Header Length`, `Packet Length Mean`,
  `ACK Flag Count`, `Average Packet Size`, `Bwd Bytes/Bulk Avg`, `Bwd Packet/Bulk Avg`,
  `Bwd Bulk Rate Avg`, `Subflow Bwd Packets`, `Subflow Bwd Bytes`.
- **6 con discrepancia grave (<90% ok) — EXCLUIR del entrenamiento:**

| Feature (nombre local) | % coincidencia | Causa probable |
|---|---|---|
| `Subflow Fwd Packets` | 0.1% | cambio de semántica de subflujos entre V3 (oficial) y v4 |
| `Subflow Fwd Bytes` | 0.2% | ídem |
| `FWD Init Win Bytes` | 1.2% | manejo distinto de ventana inicial / valores -1 |
| `Bwd Init Win Bytes` | 0.9% | ídem (oficial usa -1 como centinela) |
| `Fwd Header Length` | 50.2% | bug conocido de la V3 (columna incluso duplicada en el CSV oficial) |
| `Fwd Seg Size Min` | 50.7% | relacionado al anterior (20 vs 32: inclusión de opciones TCP) |

## 3. Decisión y consecuencias para el Cap IV

1. **Se confirma la Opción A** (tráfico → PCAP → CICFlowMeter → modelo entrenado en
   CIC-DDoS2019). No se necesita la Opción C.
2. El preprocesamiento debe **excluir las 6 features divergentes** además de las de fuga
   de etiquetas (§5.3 del handoff). Quedan ~70 features utilizables — sobra para los
   modelos previstos.
3. Las 4 columnas exclusivas del oficial (`Unnamed: 0`, `Fwd Header Length.1`,
   `SimillarHTTP`, `Inbound`) se descartan del CSV oficial al entrenar, porque el
   pipeline en vivo no puede producirlas.
4. Documentar en el Cap IV: la verificación empírica del puente es en sí un resultado
   metodológico (versiones distintas de CICFlowMeter **no** son intercambiables a ciegas;
   el port de Python en pip habría sido incompatible).
5. Ojo con el timestamp de CICFlowMeter: usa el **locale del sistema** (aquí salió
   `03/11/2018 07:18:18 a. m.` con U+00A0 y en hora de Lima). Para el pipeline, fijar
   `-Duser.language=en -Duser.country=US` y/o `TZ` para salida determinista.

## 4. Registro del dataset

Descargado del sitio oficial CIC/UNB (cicresearch.ca) el 2026-07-09, previo registro.
Cita obligatoria: Sharafaldin et al., "Developing Realistic Distributed Denial of Service
(DDoS) Attack Dataset and Taxonomy", IEEE Carnahan 2019 (ya está en `referencias.bib`
del proyecto Typst — verificar).
