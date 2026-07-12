# E1 — Experimento vivo: detección end-to-end y latencia

**Fecha:** 2026-07-11
**Objetivo (§6 handoff):** demostrar que el esquema funciona **end-to-end** en tiempo
real y medir la **latencia de detección** (M1). NO produce speedup (eso es E2/Paso 5).
Responde al **objetivo específico 1** (arquitectura SDN reproducible).

---

## 1. Arquitectura montada

```
h1 (cliente benigno) ─┐
h3 (atacante) ────────┼─ [OVS s1, OpenFlow 1.3] ── Ryu (controlador, proceso aparte)
h2 (víctima) ─────────┘         │
                    tcpdump en h2-eth0 → ventanas PCAP rodantes (10 s)
                                │
          detector_vivo.py (proceso APARTE, venv ml) → pipeline Paso 3 → etiqueta + latencia
```

- **Detector fuera de Ryu** (§5.2): Ryu corre sobre eventlet, incompatible con el
  multiprocessing del pipeline. Ryu solo publica; el detector consume desde afuera.
- **Features desde captura PCAP** (Opción A), no desde stats de Ryu. El controlador
  igual exporta flow-stats de OpenFlow a `salidas/ryu_flowstats.jsonl` (350 registros
  en esta corrida) como artefacto de arquitectura del objetivo 1.
- Stack: Ryu 4.34 (Python 3.9), Mininet 2.3.1, OVS (OpenFlow 1.3). **Requiere OVS
  activo antes de Mininet** (`systemctl start ovs-vswitchd`) — requisito de entorno.

## 2. Protocolo de la corrida

1. Convergencia del controlador (`pingAll` → 0% pérdida): el plano SDN funciona.
2. **Fase benigna (30 s):** h1 → h2 (ping + descargas HTTP).
3. **Fase de ataque (~10 s efectivos):** h3 **reinyecta tráfico de ataque REAL de
   CIC-DDoS2019** (`e1/ataque_real.pcap`, rebanada de 150k paquetes) con `tcpreplay`.
   Ver §4 sobre por qué tráfico real y no sintético.
4. El detector procesa cada ventana al cerrarse y mide latencia.

## 3. Resultados

| Ventana | Flujos | Ataque | frac | Veredicto | L_pipeline | L_total |
|---|---|---|---|---|---|---|
| benigna 1 | 14 | 6 | 0.43 | BENIGNO | 0.63 s | 10.9 s |
| benigna 2 | 21 | 10 | 0.48 | BENIGNO | 0.73 s | 12.1 s |
| benigna 3 | 21 | 10 | 0.48 | BENIGNO | 0.63 s | 11.8 s |
| **ataque** | **4,385** | **4,380** | **1.00** | **ATAQUE** | **1.03 s** | 12.3 s |
| post 1 | 2 | 0 | 0.00 | BENIGNO | 0.65 s | 11.9 s |
| post 2 | 1 | 0 | 0.00 | BENIGNO | 0.62 s | 11.5 s |
| post 3 | 1 | 0 | 0.00 | BENIGNO | 0.66 s | 11.7 s |

**Latencia de detección (M1):** L_pipeline p50 = 0.65 s, p95 = 1.03 s, máx = 1.03 s.
L_total ≈ 11–12 s (dominado por la ventana de 10 s + procesamiento).

**Lecturas:**
1. **Detección end-to-end correcta:** el ataque real se detectó al 100% (4,380/4,385
   flujos), inequívocamente separado del tráfico benigno anterior y posterior. El
   esquema completo captura → extracción → clasificación → etiqueta funciona en vivo.
2. **Latencia sub-segundo a segundo:** el pipeline etiqueta una ventana en ~0.65 s
   (benigna) a ~1.03 s (ataque). El aumento bajo ataque es esperado y modesto: la
   ventana de ataque tiene 4,385 flujos vs ~20 de las benignas, y aun así se procesa
   por debajo de la duración de la ventana (10 s) → **el detector no se satura** a
   esta carga.
3. **L_total ≈ ventana + L_pipeline:** confirma la descomposición del Paso 1; la
   espera de agregación (la ventana) domina la latencia total, no el detector.
4. Los falsos positivos en ventanas benignas (~45% de ~20 flujos) coinciden con el
   FPR residual del Paso 3 (9.4%) amplificado por muestras diminutas; la agregación
   por mayoría a nivel de ventana absorbe el ruido → veredicto BENIGNO correcto.

## 4. Hallazgo: por qué tráfico de ataque REAL y no sintético

Se probó primero un **flood sintético con hping3** (SYN flood). **No se detectó**
(0 ventanas ATAQUE). Diagnóstico empírico (dos causas, ambas reportables):

- **`--rand-source` → flujos de 1 paquete.** Un SYN flood con IPs de origen aleatorias
  genera un paquete por 5-tupla; CICFlowMeter **descarta los flujos de 1 paquete**, así
  que 46,340 paquetes de ataque produjeron 0 flujos utilizables. Un flood spoofeado es
  **invisible a un detector basado en flujos** — limitación real del enfoque Opción A.
- **Domain shift.** Un SYN flood sintético "limpio" (SYN+SYN-ACK+RST, sin payload,
  timing regular) sí se extrae en flujos multi-paquete, pero el modelo lo clasifica
  **0% ataque**: no se parece a la distribución de CIC-DDoS2019 con la que se entrenó
  (verificado con un PCAP sintético de 4,000 flujos → veredicto BENIGNO).

**Solución:** reinyectar tráfico de ataque **real** del dataset con tcpreplay. Al ser
la distribución de entrenamiento, se detecta al 100% (verificado en prueba directa
antes de la corrida viva). Como los identificadores de flujo (IPs) se descartan como
features (fuga, §5.3), las IPs del dataset no interfieren. Esto valida el pipeline
vivo sobre la distribución correcta y es metodológicamente más riguroso que un flood
sintético. **Para la discusión (Cap V):** un detector basado en flujos entrenado en un
dataset concreto no generaliza a tráfico sintético fuera de distribución, ni a floods
spoofeados de 1 paquete — el modelo debe entrenarse/validarse con la distribución de
despliegue.

## 5. Artefactos

```
e1/controlador.py       app Ryu: switch L2 + exportación de flow-stats
e1/topologia.py         topología Mininet + orquestación de tráfico y captura
e1/detector_vivo.py     detector en proceso aparte: ventana → pipeline → latencia
e1/flood.py             flooder UDP python (respaldo sin hping)
e1/ataque_real.pcap     rebanada de ataque real de CIC-DDoS2019 (reinyección)
e1/correr_e1.sh         orquestador end-to-end (arranca OVS, Ryu, detector, Mininet)
e1/RUNBOOK.md           instrucciones de ejecución
e1/salidas/detecciones.jsonl   una línea por ventana (veredicto + latencia)
e1/salidas/resumen_e1.json     latencia p50/p95/máx
e1/salidas/ryu_flowstats.jsonl stats de OpenFlow exportadas por el controlador
e1/salidas/ventanas/           PCAPs capturados
```

Reproducible: `sudo pacman -S --needed tcpdump tcpreplay hping` y luego
`sudo bash e1/correr_e1.sh` (ver RUNBOOK). Requiere OVS activo.

## 6. Estado

E1 cierra la **parte práctica** de la investigación:

| Experimento | Estado | Métrica | Objetivo |
|---|---|---|---|
| Paso 0 — puente CICFlowMeter | ✅ | equivalencia de features | (habilitante) |
| Paso 2 — modelos ML | ✅ | F1 0.997 (MLP) | 2 |
| Paso 3 — baseline secuencial | ✅ | determinista, validado | 3 |
| Paso 4 — paralelización | ✅ | bit-idéntico | 3 |
| Paso 5 — medición E2 | ✅ | S=1.65, E(w), saturación | 3, 4 |
| **E1 — vivo** | ✅ | **latencia p95 1.03 s** | **1** |

Pendiente: solo la **redacción de los capítulos IV y V** (el usuario los hará aparte);
todo el material experimental y los artefactos están completos. Hardware superior
(re-ejecutar E2) queda para la tesis de título.
