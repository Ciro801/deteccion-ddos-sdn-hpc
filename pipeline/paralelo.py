"""Paso 4 — Pipeline paralelizado (productor-consumidor por shards).

Fases:
  S) sharding del PCAP por hash(5-tupla) mod N  (PcapSplitter -m connection)
  P) pool de n_workers: extracción de features + preprocesamiento por shard
  M) fusión, inferencia por lotes, orden canónico

La salida debe ser bit-idéntica a la de pipeline/secuencial.py — esa es la
prueba de que el sharding preserva la computación (handoff §5.1 y §9.3).

Uso: python pipeline/paralelo.py <archivo.pcap> [etiqueta_corrida]
     n_workers, backend y modo de sharding vienen de config.yaml (pipeline:).
"""
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

from pipeline.comun import cargar_config  # noqa: E402

_cfg = cargar_config()
_hilos = str(_cfg["pipeline"]["hilos_blas"])
for var in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(var, _hilos)

import joblib  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from pipeline import comun  # noqa: E402


def shardear(pcap: Path, dir_shards: Path, n: int, modo: str) -> list[Path]:
    """Fase S: parte el PCAP en n shards con PcapSplitter."""
    if dir_shards.exists():
        shutil.rmtree(dir_shards)
    dir_shards.mkdir(parents=True)
    splitter = RAIZ / "herramientas" / "PcapSplitter"
    if modo == "flujo":               # hash(5-tupla bidireccional) — clave
        from pipeline.splitter5t import dividir  # idéntica a CICFlowMeter
        return dividir(pcap, dir_shards, n)
    if modo == "connection":          # por conexión TCP (PcapSplitter)
        args = ["-m", "connection", "-p", str(n)]
    elif modo == "ip-src-dst":
        args = ["-m", "ip-src-dst", "-p", str(n)]
    elif modo == "packet-count":      # temporal ingenuo (experimento §5.1)
        import struct
        with open(pcap, "rb") as f:   # contar paquetes para n trozos iguales
            f.seek(24)
            total = 0
            while True:
                h = f.read(16)
                if len(h) < 16:
                    break
                total += 1
                f.seek(struct.unpack("<I", h[8:12])[0], 1)
        args = ["-m", "packet-count", "-p", str(total // n + 1)]
    else:
        raise ValueError(f"modo de sharding desconocido: {modo}")
    subprocess.run([str(splitter), "-f", str(pcap), "-o", str(dir_shards), *args],
                   check=True, stdout=subprocess.DEVNULL)
    shards = sorted(dir_shards.glob("*.pcap"))
    if not shards:
        raise RuntimeError("PcapSplitter no produjo shards")
    return shards


def procesar_shard(shard_str: str) -> tuple[str, str]:
    """Fase P (worker): extracción + preprocesamiento de un shard.

    Devuelve rutas a resultados en disco (evita picklear matrices grandes
    por la cola del pool).
    """
    cfg = cargar_config()
    shard = Path(shard_str)
    dir_out = shard.parent / (shard.stem + "_out")
    dir_out.mkdir(exist_ok=True)
    csv = comun.extraer_features(shard, dir_out, cfg)
    ids, X = comun.preprocesar(csv, cfg)
    ids_path = dir_out / "ids.parquet"
    x_path = dir_out / "X.npy"
    ids.to_parquet(ids_path, index=False)
    np.save(x_path, X)
    return str(ids_path), str(x_path)


def mapear(shards: list[Path], backend: str, n_workers: int):
    rutas = [str(s) for s in shards]
    if backend == "multiprocessing":
        import multiprocessing as mp
        with mp.Pool(n_workers) as pool:
            # chunksize=1: reparto dinámico (los shards no son homogéneos)
            return pool.map(procesar_shard, rutas, chunksize=1)
    if backend == "joblib":
        from joblib import Parallel, delayed
        return Parallel(n_jobs=n_workers)(delayed(procesar_shard)(r) for r in rutas)
    if backend == "dask":
        from dask.distributed import Client
        with Client(n_workers=n_workers, threads_per_worker=1) as cliente:
            return cliente.gather(cliente.map(procesar_shard, rutas))
    raise ValueError(f"backend desconocido: {backend}")


def main():
    if len(sys.argv) < 2:
        sys.exit("uso: paralelo.py <archivo.pcap> [etiqueta_corrida]")
    pcap = Path(sys.argv[1]).resolve()
    etiqueta = sys.argv[2] if len(sys.argv) > 2 else "paralelo"
    cfg = _cfg
    pl = cfg["pipeline"]
    n = pl["n_workers"]
    m = pl.get("n_shards") or n      # shards > workers => balanceo dinámico
    modo = pl.get("sharding", "flujo")

    dir_trabajo = RAIZ / pl["dir_trabajo"] / etiqueta
    dir_trabajo.mkdir(parents=True, exist_ok=True)

    modelo = joblib.load(RAIZ / pl["modelo"])
    marcas = {"inicio": time.monotonic_ns()}

    shards = shardear(pcap, dir_trabajo / "shards", m, modo)
    marcas["shardeado"] = time.monotonic_ns()

    resultados = mapear(shards, pl["backend"], n)
    marcas["procesado"] = time.monotonic_ns()

    ids = pd.concat([pd.read_parquet(i) for i, _ in resultados], ignore_index=True)
    X = np.concatenate([np.load(x) for _, x in resultados])
    marcas["fusionado"] = time.monotonic_ns()

    y = comun.inferir(modelo, X, pl["lote_inferencia"])
    marcas["inferido"] = time.monotonic_ns()

    ids["Prediccion"] = np.where(y == 1, "ATAQUE", "BENIGNO")
    ids = comun.orden_canonico(ids)
    salida = dir_trabajo / f"{pcap.stem}_etiquetas.csv"
    ids.to_csv(salida, index=False)

    ns = lambda a, b: (marcas[b] - marcas[a]) / 1e9
    t_total = ns("inicio", "inferido")
    reporte = {
        "corrida": etiqueta,
        "pcap": str(pcap),
        "n_flujos": int(len(X)),
        "n_ataque": int(y.sum()),
        "config": {"n_workers": n, "n_shards": m,
                   "backend": pl["backend"], "sharding": modo,
                   "hilos_blas": pl["hilos_blas"],
                   "lote_inferencia": pl["lote_inferencia"]},
        "n_shards": len(shards),
        "tiempos_s": {
            "sharding": round(ns("inicio", "shardeado"), 3),
            "extraccion+preproc_paralelo": round(ns("shardeado", "procesado"), 3),
            "fusion": round(ns("procesado", "fusionado"), 3),
            "inferencia": round(ns("fusionado", "inferido"), 3),
            "pipeline_total": round(t_total, 3),
        },
        "throughput_flujos_s": round(len(X) / t_total, 1) if len(X) else None,
    }
    rep_path = dir_trabajo / f"{pcap.stem}_reporte.json"
    rep_path.write_text(json.dumps(reporte, indent=2))
    print(json.dumps(reporte, indent=2))
    print(f"\netiquetas -> {salida}\nreporte -> {rep_path}")


if __name__ == "__main__":
    main()
