"""Figuras del Cap V a partir de paso5/salidas/resumen.csv.

Genera 3 PNG en la carpeta imagenes/ de la tesis:
  - speedup.png       curva S(n) con referencia ideal
  - eficiencia.png    curva E(n) = S/n
  - fases.png         desglose por fases (secuencial vs paralelo)

Paleta Okabe-Ito (colorblind-safe por construcción) + marcadores y estilos de
línea distintos → legibles también impresas en escala de grises.

Uso: python paso5/figuras.py
"""
import csv
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

RAIZ = Path(__file__).resolve().parent.parent
DEST = RAIZ.parent / "trabajo de investigacion" / "imagenes"
DEST.mkdir(parents=True, exist_ok=True)

# Okabe-Ito
AZUL, NARANJA, VERDE, AMBAR = "#0072B2", "#D55E00", "#009E73", "#E69F00"
CIELO, GRIS = "#56B4E9", "#7A7A7A"
TINTA, TINTA2 = "#1a1a1a", "#555555"

plt.rcParams.update({
    "figure.dpi": 200, "savefig.dpi": 200, "savefig.bbox": "tight",
    "font.size": 11, "axes.titlesize": 12, "axes.labelsize": 11,
    "axes.edgecolor": "#999999", "axes.linewidth": 0.8,
    "axes.spines.top": False, "axes.spines.right": False,
    "xtick.color": TINTA2, "ytick.color": TINTA2,
    "axes.labelcolor": TINTA, "text.color": TINTA,
    "grid.color": "#DDDDDD", "grid.linewidth": 0.7,
})

# --- datos ---
filas = {r["config"]: r for r in csv.DictReader(
    open(RAIZ / "paso5" / "salidas" / "resumen.csv"))}

def f(cfg, col):
    v = filas[cfg][col]
    return float(v) if v else None

workers = [1, 2, 4, 8]
x = list(range(len(workers)))  # posiciones equiespaciadas para 1,2,4,8
# dos estrategias de sharding: shards = w  y  shards = 4w
cfg_sn = ["par_w1_s1", "par_w2_s2", "par_w4_s4", "par_w8_s8"]
cfg_s4 = ["par_w1_s4", "par_w2_s8", "par_w4_s16", "par_w8_s32"]


# ============ Figura 1: Speedup ============
fig, ax = plt.subplots(figsize=(6.2, 3.9))
ax.plot(x, workers, ls=":", color=GRIS, lw=1.3, marker=None, zorder=1,
        label="Ideal (lineal)")
s_sn = [f(c, "speedup") for c in cfg_sn]
s_s4 = [f(c, "speedup") for c in cfg_s4]
ax.plot(x, s_s4, color=AZUL, lw=2, marker="o", ms=7, zorder=3,
        label="shards = 4×workers")
ax.plot(x, s_sn, color=NARANJA, lw=2, marker="s", ms=6, ls="--", zorder=2,
        label="shards = workers")
# marcar el óptimo
ix = 2  # w=4
ax.annotate(f"óptimo\nS = {s_s4[ix]:.2f}", (x[ix], s_s4[ix]),
            textcoords="offset points", xytext=(6, 14), fontsize=9,
            color=AZUL, fontweight="bold")
ax.scatter([x[ix]], [s_s4[ix]], s=120, facecolors="none",
           edgecolors=AZUL, linewidths=1.6, zorder=4)
ax.set_xticks(x); ax.set_xticklabels(workers)
ax.set_xlabel("Número de workers (n)")
ax.set_ylabel("Speedup  S(n) = T₁ / Tₙ")
ax.set_title("Speedup del pipeline paralelo", loc="left", fontweight="bold")
ax.set_ylim(0, 8.4)
ax.grid(axis="y")
ax.legend(frameon=False, fontsize=9, loc="upper left")
fig.savefig(DEST / "speedup.png")
plt.close(fig)

# ============ Figura 2: Eficiencia ============
fig, ax = plt.subplots(figsize=(6.2, 3.9))
ax.axhline(1.0, ls=":", color=GRIS, lw=1.3, label="Ideal (E = 1)")
e_sn = [f(c, "eficiencia") for c in cfg_sn]
e_s4 = [f(c, "eficiencia") for c in cfg_s4]
ax.plot(x, e_s4, color=AZUL, lw=2, marker="o", ms=7, label="shards = 4×workers")
ax.plot(x, e_sn, color=NARANJA, lw=2, marker="s", ms=6, ls="--",
        label="shards = workers")
ax.set_xticks(x); ax.set_xticklabels(workers)
ax.set_xlabel("Número de workers (n)")
ax.set_ylabel("Eficiencia  E(n) = S / n")
ax.set_title("Eficiencia y saturación", loc="left", fontweight="bold")
ax.set_ylim(0, 1.35)
ax.grid(axis="y")
ax.legend(frameon=False, fontsize=9, loc="upper right")
fig.savefig(DEST / "eficiencia.png")
plt.close(fig)

# ============ Figura 3: Fases ============
fig, ax = plt.subplots(figsize=(6.6, 2.7))
# (etiqueta, valor, color) por barra
# "Extracción de features" es la fase dominante (CICFlowMeter) en ambos; en el
# paralelo la medición incluye el preprocesamiento por shard (misma etiqueta/color
# → una sola entrada en la leyenda). En el secuencial el preproc se mide aparte.
EXTR = "Extracción de features"
seq = [(EXTR, f("seq", "fase_extraccion"), AZUL),
       ("Preprocesamiento", f("seq", "fase_preprocesamiento"), VERDE),
       ("Inferencia", f("seq", "fase_inferencia"), AMBAR),
       ("Carga modelo", f("seq", "fase_carga_modelo"), GRIS)]
par = [("Sharding", f("par_w4_s16", "fase_sharding"), NARANJA),
       (EXTR, f("par_w4_s16", "fase_extraccion+preproc_paralelo"), AZUL),
       ("Fusión", f("par_w4_s16", "fase_fusion"), CIELO),
       ("Inferencia", f("par_w4_s16", "fase_inferencia"), AMBAR)]

vistos = set()
for y, (nombre, segs) in enumerate([("Paralelo\n(4w × 16 shards)", par),
                                    ("Secuencial", seq)]):
    izq = 0
    for etq, val, col in segs:
        ax.barh(y, val, left=izq, color=col, height=0.55,
                edgecolor="white", linewidth=1.5,
                label=etq if etq not in vistos else None)
        vistos.add(etq)
        if val > 6:  # etiqueta el valor dentro del segmento si cabe
            ax.text(izq + val / 2, y, f"{val:.0f}s", ha="center", va="center",
                    color="white", fontsize=8.5, fontweight="bold")
        izq += val
    ax.text(izq + 2, y, f"total {izq:.0f}s", va="center", fontsize=9.5,
            color=TINTA, fontweight="bold")

ax.set_yticks([0, 1]); ax.set_yticklabels(["Paralelo\n4w×16sh", "Secuencial"])
ax.set_xlabel("Tiempo (s)")
ax.set_title("Desglose por fases del pipeline", loc="left", fontweight="bold")
ax.set_xlim(0, 152)
ax.spines["left"].set_visible(False)
ax.tick_params(axis="y", length=0)
# leyenda en orden lógico (compute primero, overhead paralelo después)
orden = [EXTR, "Preprocesamiento", "Inferencia", "Sharding", "Fusión",
         "Carga modelo"]
manijas, etqs = ax.get_legend_handles_labels()
por_etq = dict(zip(etqs, manijas))
manijas = [por_etq[e] for e in orden if e in por_etq]
etqs = [e for e in orden if e in por_etq]
ax.legend(manijas, etqs, frameon=False, fontsize=8.5, ncol=3,
          loc="lower center", bbox_to_anchor=(0.5, -0.55))
fig.savefig(DEST / "fases.png")
plt.close(fig)

print("figuras generadas en:", DEST)
for p in ("speedup.png", "eficiencia.png", "fases.png"):
    print("  -", (DEST / p).exists(), p)
