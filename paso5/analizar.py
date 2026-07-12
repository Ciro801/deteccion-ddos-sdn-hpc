"""Paso 5 — Análisis del barrido: S(n), E(n), fases y recursos.

Lee mediciones.jsonl, calcula mediana+IQR por configuración (descartando
rep0), speedup vs seq y eficiencia S/n. Emite tabla y CSV para el Cap V.

Uso: python paso5/analizar.py
"""
import json
from pathlib import Path
from statistics import median, quantiles

RAIZ = Path(__file__).resolve().parent.parent
SAL = RAIZ / "paso5" / "salidas"

regs = [json.loads(l) for l in (SAL / "mediciones.jsonl").read_text().splitlines()]
reps = [r for r in regs if "rep" in r and not r["descartada"]]
equiv = {r["config"]: r["flujos_diferentes"] for r in regs
         if r.get("verificacion_equivalencia")}

por_cfg = {}
for r in reps:
    por_cfg.setdefault(r["config"], []).append(r)

def stats(vals):
    q = quantiles(vals, n=4)
    return median(vals), q[2] - q[0]  # mediana, IQR

orden = ["seq", "par_w1_s1", "par_w1_s4", "par_w2_s2", "par_w2_s8",
         "par_w4_s4", "par_w4_s16", "par_w8_s8", "par_w8_s32",
         "par_w4_s16_joblib"]

t_seq = stats([r["tiempos_s"]["pipeline_total"] for r in por_cfg["seq"]])[0]
n_flujos = por_cfg["seq"][0]["n_flujos"]

filas = []
for cfg in orden:
    rs = por_cfg.get(cfg)
    if not rs:
        continue
    med, iqr = stats([r["tiempos_s"]["pipeline_total"] for r in rs])
    cpu, _ = stats([r["cpu_medio_pct"] for r in rs if r["cpu_medio_pct"]])
    rss, _ = stats([r["rss_pico_mb"] for r in rs])
    w = rs[0]["n_workers"]
    fila = {
        "config": cfg, "workers": w, "shards": rs[0]["n_shards"],
        "backend": rs[0]["backend"],
        "t_mediana_s": round(med, 1), "iqr_s": round(iqr, 1),
        "speedup": round(t_seq / med, 2),
        "eficiencia": round(t_seq / med / w, 2) if cfg != "seq" else None,
        "throughput_flujos_s": round(n_flujos / med, 0),
        "cpu_pct": round(cpu, 1), "rss_pico_mb": round(rss, 0),
        "flujos_dif": equiv.get(cfg, 0),
    }
    # fases (mediana)
    for fase in rs[0]["tiempos_s"]:
        if fase != "pipeline_total":
            fila[f"fase_{fase}"] = round(stats(
                [r["tiempos_s"][fase] for r in rs])[0], 1)
    filas.append(fila)

import csv
claves = list(filas[0].keys()) | filas[-1].keys()
claves = list(dict.fromkeys(sum([list(f.keys()) for f in filas], [])))
with open(SAL / "resumen.csv", "w", newline="") as f:
    wtr = csv.DictWriter(f, fieldnames=claves)
    wtr.writeheader()
    wtr.writerows(filas)

anchos = "%-18s %2s %3s %8s %6s %7s %6s %10s %6s %8s"
print(anchos % ("config", "w", "sh", "t_med(s)", "IQR", "S", "E",
                "flujos/s", "CPU%", "RSS(MB)"))
for f in filas:
    print(anchos % (f["config"], f["workers"], f["shards"], f["t_mediana_s"],
                    f["iqr_s"], f["speedup"], f["eficiencia"] or "-",
                    int(f["throughput_flujos_s"]), f["cpu_pct"],
                    int(f["rss_pico_mb"])))
print(f"\nflujos procesados: {n_flujos:,} | T_seq mediana: {t_seq:.1f}s")
print("resumen -> paso5/salidas/resumen.csv")
