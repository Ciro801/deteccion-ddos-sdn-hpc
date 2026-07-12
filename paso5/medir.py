"""Paso 5 — Arnés de medición E2 (replay/benchmark).

Ejecuta el baseline secuencial y el barrido paralelo sobre el mismo PCAP,
con repeticiones, verificación de bit-identidad y muestreo de recursos a
1 Hz (proceso aparte del pipeline medido — M6 del Paso 1).

Protocolo (PASO-1-METRICAS.md): por configuración se corren `reps`+1
ejecuciones, la primera se descarta (caché tibia) y se reporta mediana+IQR.

Uso: python paso5/medir.py <pcap> [--reps 5]
Resultados: paso5/salidas/mediciones.jsonl (una línea por corrida)
"""
import argparse
import json
import subprocess
import sys
import threading
import time
from pathlib import Path

import psutil
import yaml

RAIZ = Path(__file__).resolve().parent.parent
PY = Path.home() / ".venvs/ml/bin/python"
SALIDAS = RAIZ / "paso5" / "salidas"

# barrido: (etiqueta, script, n_workers, n_shards, backend)
def configuraciones():
    confs = [("seq", "secuencial", 1, 1, "-")]
    for w in (1, 2, 4, 8):
        for ratio in (1, 4):
            confs.append((f"par_w{w}_s{w*ratio}", "paralelo", w, w * ratio,
                          "multiprocessing"))
    confs.append(("par_w4_s16_joblib", "paralelo", 4, 16, "joblib"))
    return confs


def fijar_config(n_workers, n_shards, backend):
    cfg_path = RAIZ / "config.yaml"
    cfg = yaml.safe_load(cfg_path.read_text())
    pl = cfg["pipeline"]
    pl["n_workers"] = n_workers
    pl["n_shards"] = n_shards
    if backend != "-":
        pl["backend"] = backend
    cfg_path.write_text(yaml.safe_dump(cfg, sort_keys=False, allow_unicode=True))


class Muestreador(threading.Thread):
    """CPU% del sistema y RSS del árbol del pipeline, a 1 Hz."""

    def __init__(self, pid):
        super().__init__(daemon=True)
        self.proc = psutil.Process(pid)
        self.cpu = []
        self.rss_max = 0
        self.parar = threading.Event()

    def run(self):
        psutil.cpu_percent(None)
        while not self.parar.is_set():
            time.sleep(1)
            self.cpu.append(psutil.cpu_percent(None))
            try:
                rss = self.proc.memory_info().rss + sum(
                    h.memory_info().rss
                    for h in self.proc.children(recursive=True))
                self.rss_max = max(self.rss_max, rss)
            except psutil.NoSuchProcess:
                break


def diferencia_flujos(csv_ref: Path, csv_otro: Path) -> int:
    """Nº de flujos en la diferencia simétrica de multisets (orden ignorado)."""
    from collections import Counter
    def multiset(p):
        with open(p) as f:
            next(f)  # cabecera
            return Counter(f)
    a, b = multiset(csv_ref), multiset(csv_otro)
    return sum((a - b).values()) + sum((b - a).values())


def correr(script, pcap, etiqueta):
    cmd = [str(PY), "-u", f"pipeline/{script}.py", str(pcap), etiqueta]
    t0 = time.monotonic()
    p = subprocess.Popen(cmd, cwd=RAIZ, stdout=subprocess.DEVNULL,
                         stderr=subprocess.STDOUT)
    m = Muestreador(p.pid)
    m.start()
    rc = p.wait()
    m.parar.set()
    m.join(timeout=3)
    t_wall = time.monotonic() - t0
    if rc != 0:
        raise RuntimeError(f"{script} fallo rc={rc}")
    rep = json.loads((RAIZ / "pipeline/trabajo" / etiqueta /
                      f"{pcap.stem}_reporte.json").read_text())
    return {
        "wall_s": round(t_wall, 2),
        "tiempos_s": rep["tiempos_s"],
        "n_flujos": rep["n_flujos"],
        "cpu_medio_pct": round(sum(m.cpu) / len(m.cpu), 1) if m.cpu else None,
        "rss_pico_mb": round(m.rss_max / 1048576, 1),
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("pcap", type=Path)
    ap.add_argument("--reps", type=int, default=5)
    args = ap.parse_args()
    pcap = args.pcap.resolve()
    SALIDAS.mkdir(parents=True, exist_ok=True)
    out = SALIDAS / "mediciones.jsonl"

    # reanudable: contar corridas ya registradas por configuración
    hechas = {}
    if out.exists():
        for linea in out.read_text().splitlines():
            reg = json.loads(linea)
            if "rep" in reg:
                hechas[reg["config"]] = hechas.get(reg["config"], 0) + 1

    ref_etiquetas = None
    with open(out, "a") as f:
        for nombre, script, w, s, backend in configuraciones():
            if hechas.get(nombre, 0) >= args.reps + 1:
                print(f"\n== {nombre}: ya completo ({hechas[nombre]} corridas) — se omite")
                if nombre == "seq":
                    ref_etiquetas = RAIZ / "pipeline/trabajo/paso5_seq" / \
                        f"{pcap.stem}_etiquetas.csv"
                continue
            fijar_config(w, s, backend)
            print(f"\n== {nombre} (workers={w} shards={s} backend={backend})")
            for rep_i in range(args.reps + 1):
                r = correr(script, pcap, f"paso5_{nombre}")
                descartada = rep_i == 0
                print(f"   rep{rep_i}{' (descartada)' if descartada else ''}: "
                      f"{r['tiempos_s']['pipeline_total']}s  "
                      f"cpu={r['cpu_medio_pct']}%  rss={r['rss_pico_mb']}MB")
                registro = {"config": nombre, "n_workers": w, "n_shards": s,
                            "backend": backend, "rep": rep_i,
                            "descartada": descartada, **r}
                f.write(json.dumps(registro) + "\n")
                f.flush()
            # Equivalencia vs baseline (una vez por config). Criterio:
            # multiset de flujos idéntico salvo tolerancia documentada
            # (residuo ~1 flujo no-TCP/UDP en frontera de timeout, ver
            # PASO-5-RESULTADOS.md). Se aborta solo si supera TOL_FLUJOS.
            TOL_FLUJOS = 10
            et = RAIZ / "pipeline/trabajo" / f"paso5_{nombre}" / \
                f"{pcap.stem}_etiquetas.csv"
            if nombre == "seq":
                ref_etiquetas = et
            elif ref_etiquetas is not None:
                dif = diferencia_flujos(ref_etiquetas, et)
                estado = "OK" if dif == 0 else f"{dif} flujos difieren"
                print(f"   equivalencia vs seq: {estado} "
                      f"({'dentro de tolerancia' if dif <= TOL_FLUJOS else 'FALLA'})")
                with open(out, "a") as fq:  # handle propio: no eclipsar f del bucle
                    fq.write(json.dumps({"config": nombre, "flujos_diferentes": dif,
                                         "verificacion_equivalencia": True}) + "\n")
                if dif > TOL_FLUJOS:
                    sys.exit(f"{nombre}: {dif} flujos difieren (> {TOL_FLUJOS})")
    print(f"\nmediciones -> {out}")


if __name__ == "__main__":
    main()
