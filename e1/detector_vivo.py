"""E1 — Detector en vivo: consume ventanas PCAP y mide latencia de detección.

Vigila un directorio donde tcpdump escribe ventanas PCAP rodantes. Cuando una
ventana se cierra (aparece la siguiente), la procesa con el pipeline del Paso 3
(CICFlowMeter -> preprocesamiento -> MLP) y emite etiquetas por flujo, midiendo
la LATENCIA DE DETECCIÓN (M1 del Paso 1):

  L_pipeline = t(etiqueta emitida) - t(cierre de ventana)
  L_total    = t(etiqueta emitida) - t(primer paquete de la ventana)

Corre en PROCESO SEPARADO de Ryu (§5.2) y en el venv de ML (Python 3.14), no en
el de Ryu. Reutiliza pipeline/comun.py sin cambios: E1 y E2 comparten pipeline.

Uso (venv ml):
    python e1/detector_vivo.py <dir_ventanas> [--duracion 120]
"""
import argparse
import json
import os
import struct
import sys
import time
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

from pipeline.comun import cargar_config  # noqa: E402

_cfg = cargar_config()
for var in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(var, str(_cfg["pipeline"]["hilos_blas"]))

import joblib  # noqa: E402
import numpy as np  # noqa: E402

from pipeline import comun  # noqa: E402

SALIDAS = RAIZ / "e1" / "salidas"


def primer_timestamp_pcap(pcap: Path) -> float | None:
    """Lee el timestamp del primer paquete (cabecera de registro pcap)."""
    try:
        with open(pcap, "rb") as f:
            glob = f.read(24)
            if len(glob) < 24:
                return None
            # magic define endianness y resolución
            magic = glob[:4]
            le = magic in (b"\xd4\xc3\xb2\xa1", b"\x4d\x3c\xb2\xa1")
            rec = f.read(16)
            if len(rec) < 16:
                return None
            ts_sec, ts_frac = struct.unpack(("<" if le else ">") + "II", rec[:8])
            nano = magic in (b"\x4d\x3c\xb2\xa1", b"\xa1\xb2\x3c\x4d")
            return ts_sec + ts_frac / (1e9 if nano else 1e6)
    except OSError:
        return None


def procesar_ventana(pcap: Path, modelo, cfg, t_cierre: float) -> dict:
    """Corre el pipeline sobre una ventana y mide latencia."""
    dir_out = SALIDAS / "ventanas_out" / pcap.stem
    dir_out.mkdir(parents=True, exist_ok=True)
    t_primer_pkt = primer_timestamp_pcap(pcap)

    t0 = time.monotonic()
    csv = comun.extraer_features(pcap, dir_out, cfg)
    ids, X = comun.preprocesar(csv, cfg)
    if len(X):
        y = comun.inferir(modelo, X, cfg["pipeline"]["lote_inferencia"])
    else:
        y = np.array([], dtype=np.int8)
    t_etiqueta = time.monotonic()
    t_etiqueta_wall = time.time()

    l_pipeline = t_etiqueta - t0
    # L_total: desde el primer paquete hasta la etiqueta, en reloj de pared
    l_total = (t_etiqueta_wall - t_primer_pkt) if t_primer_pkt else None

    ids = ids.copy()
    ids["Prediccion"] = np.where(y == 1, "ATAQUE", "BENIGNO")
    ids.to_csv(dir_out / "etiquetas.csv", index=False)

    n_ataque = int(y.sum())
    return {
        "ventana": pcap.name,
        "n_flujos": int(len(X)),
        "n_ataque": n_ataque,
        "frac_ataque": round(n_ataque / len(X), 3) if len(X) else 0.0,
        "veredicto": "ATAQUE" if len(X) and n_ataque / len(X) > 0.5 else "BENIGNO",
        "l_pipeline_s": round(l_pipeline, 3),
        "l_total_s": round(l_total, 3) if l_total else None,
        "t_etiqueta": round(t_etiqueta_wall, 3),
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("dir_ventanas", type=Path)
    ap.add_argument("--duracion", type=float, default=120,
                    help="segundos a vigilar antes de terminar")
    ap.add_argument("--patron", default="ventana_*.pcap")
    args = ap.parse_args()

    SALIDAS.mkdir(parents=True, exist_ok=True)
    modelo = joblib.load(RAIZ / _cfg["pipeline"]["modelo"])
    reporte = SALIDAS / "detecciones.jsonl"
    reporte.write_text("")
    print(f"detector vivo: vigilando {args.dir_ventanas}/{args.patron} "
          f"({args.duracion}s)")

    procesadas = set()
    t_fin = time.monotonic() + args.duracion
    resultados = []
    while time.monotonic() < t_fin:
        # una ventana está "cerrada" si existe otra más nueva (tcpdump rota)
        vistas = sorted(args.dir_ventanas.glob(args.patron))
        cerradas = vistas[:-1] if len(vistas) > 1 else []
        for pcap in cerradas:
            if pcap in procesadas:
                continue
            t_cierre = time.monotonic()
            try:
                r = procesar_ventana(pcap, modelo, _cfg, t_cierre)
            except Exception as e:  # una ventana corrupta no debe tumbar E1
                print(f"  {pcap.name}: error {e}")
                procesadas.add(pcap)
                continue
            procesadas.add(pcap)
            resultados.append(r)
            with open(reporte, "a") as f:
                f.write(json.dumps(r) + "\n")
            print(f"  {r['ventana']}: {r['veredicto']} "
                  f"({r['n_ataque']}/{r['n_flujos']} flujos ataque) "
                  f"L_pipeline={r['l_pipeline_s']}s L_total={r['l_total_s']}s")
        time.sleep(0.5)

    if resultados:
        lp = sorted(r["l_pipeline_s"] for r in resultados)
        import statistics
        resumen = {
            "ventanas": len(resultados),
            "veredicto_ataque": sum(r["veredicto"] == "ATAQUE" for r in resultados),
            "l_pipeline_p50": round(statistics.median(lp), 3),
            "l_pipeline_p95": round(lp[int(len(lp) * 0.95)], 3) if len(lp) > 1 else lp[0],
            "l_pipeline_max": round(max(lp), 3),
        }
        (SALIDAS / "resumen_e1.json").write_text(json.dumps(resumen, indent=2))
        print(f"\nresumen: {json.dumps(resumen, indent=2)}")
    else:
        print("\nsin ventanas procesadas (¿generó tráfico? ¿rotó tcpdump?)")


if __name__ == "__main__":
    main()
