# E1 — Runbook de ejecución (experimento vivo)

E1 demuestra el esquema **end-to-end** (SDN + detección) y mide la **latencia de
detección** (M1). No produce cifras de speedup (eso es E2, Paso 5).

## Arquitectura

```
h1 (benigno) ─┐
h3 (atacante) ┼─ [OVS s1, OpenFlow 1.3] ── Ryu (controlador, proceso aparte)
h2 (víctima) ─┘         │
              tcpdump en h2-eth0 → ventanas PCAP rodantes (10 s)
                        │
         detector_vivo.py (proceso aparte, venv ml) → pipeline Paso 3 → etiqueta + latencia
```

El detector vive **fuera** de Ryu (§5.2 del handoff: Ryu corre sobre eventlet y no
tolera multiprocessing dentro). Las features salen de captura PCAP (Opción A), no de
las stats de Ryu; el controlador igual las exporta a `salidas/ryu_flowstats.jsonl`
como artefacto del objetivo 1.

## Requisitos (instalar una vez)

```bash
sudo pacman -S --needed tcpdump tcpreplay hping
```

- `tcpdump`: **requerido** (captura).
- `tcpreplay`: **requerido** para el modo de ataque realista — reinyecta tráfico de
  ataque REAL de CIC-DDoS2019 (`e1/ataque_real.pcap`). Un flood sintético (hping3) no
  se detecta por *domain shift*; el ataque real sí (100% en prueba directa).
- `hping`: opcional (flood sintético de respaldo, sirve para ilustrar el domain shift).

El orden de preferencia del ataque es: tcpreplay (real) → hping3 → flood UDP python.

## Ejecución (una sola orden)

Desde la raíz del proyecto:

```bash
sudo bash e1/correr_e1.sh
```

El script (baja privilegios donde corresponde):
1. Arranca Ryu (`ryu-manager e1/controlador.py`, venv ryu, como tu usuario).
2. Arranca el detector en vivo (venv ml, como tu usuario).
3. Levanta la topología Mininet (root), genera 30 s de tráfico benigno y 30 s de
   ataque, capturando ventanas.
4. Espera a que el detector procese la última ventana e imprime el resumen.

Duración total ≈ 100 s. Salidas en `e1/salidas/`.

## Resultado

- `e1/salidas/resumen_e1.json` — ventanas, veredictos y latencia p50/p95/max.
- `e1/salidas/detecciones.jsonl` — una línea por ventana (veredicto + latencia).
- `e1/salidas/ventanas/` — PCAPs capturados.
- `e1/salidas/{ryu,detector,mininet}.log` — bitácoras de cada componente.

Se espera: ventanas de la fase benigna → veredicto BENIGNO; ventanas de la fase de
ataque → veredicto ATAQUE; latencia L_pipeline de ~1–3 s por ventana.

## Ejecución manual (si el orquestador falla)

Tres terminales:

```bash
# T1 — controlador (venv ryu)
~/.venvs/ryu/bin/ryu-manager e1/controlador.py

# T2 — detector (venv ml)
~/.venvs/ml/bin/python e1/detector_vivo.py e1/salidas/ventanas --duracion 105

# T3 — topología + tráfico (root)
sudo /usr/bin/python e1/topologia.py e1/salidas/ventanas
```

Limpieza si algo queda colgado: `sudo mn -c`

## Notas

- Usa `/usr/bin/python` para la topología (tiene el módulo `mininet`); el `python3`
  del shell es el shim de pyenv y **no** lo tiene.
- Si el detector reporta 0 ventanas: confirma que tcpdump escribió en
  `e1/salidas/ventanas/` y que hubo rotación (>1 archivo).
- El caveat de dominio (para el Cap V): el modelo se entrenó con CIC-DDoS2019; un
  flood sintético de Mininet puede diferir en distribución. E1 valida el **mecanismo
  y la latencia**, no la exactitud (esa se midió en E2/Paso 3 contra etiquetas
  oficiales).
```
