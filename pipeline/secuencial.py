"""Paso 3 — Pipeline secuencial end-to-end (BASELINE).

PCAP -> CICFlowMeter -> preprocesamiento -> MLP -> etiquetas.
1 worker, sin colas, hilos BLAS limitados por config (baseline honesto).
Instrumentado por etapa con time.monotonic_ns (PASO-1-METRICAS.md).

Uso: python pipeline/secuencial.py <archivo.pcap> [etiqueta_corrida]
"""
import json
import os
import sys
import time
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

from pipeline.comun import cargar_config  # noqa: E402

# limitar hilos BLAS ANTES de importar numpy/sklearn (si config lo pide)
_cfg = cargar_config()
_hilos = str(_cfg["pipeline"]["hilos_blas"])
for var in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(var, _hilos)

import joblib  # noqa: E402
import numpy as np  # noqa: E402

from pipeline import comun  # noqa: E402


def main():
    if len(sys.argv) < 2:
        sys.exit("uso: secuencial.py <archivo.pcap> [etiqueta_corrida]")
    pcap = Path(sys.argv[1]).resolve()
    etiqueta = sys.argv[2] if len(sys.argv) > 2 else "baseline"
    cfg = _cfg

    dir_trabajo = RAIZ / cfg["pipeline"]["dir_trabajo"] / etiqueta
    dir_trabajo.mkdir(parents=True, exist_ok=True)

    marcas = {"inicio": time.monotonic_ns()}

    # Etapa 0: carga del modelo (fuera del tiempo del pipeline: en producción
    # el modelo vive cargado; se reporta aparte)
    modelo = joblib.load(RAIZ / cfg["pipeline"]["modelo"])
    marcas["modelo_cargado"] = time.monotonic_ns()

    # Etapa 1: extracción de features
    csv_flujos = comun.extraer_features(pcap, dir_trabajo, cfg)
    marcas["features_extraidas"] = time.monotonic_ns()

    # Etapa 2: preprocesamiento
    ids, X = comun.preprocesar(csv_flujos, cfg)
    marcas["preprocesado"] = time.monotonic_ns()

    # Etapa 3: inferencia por lotes
    y = comun.inferir(modelo, X, cfg["pipeline"]["lote_inferencia"])
    marcas["inferido"] = time.monotonic_ns()

    # salida: etiquetas por flujo (esta es la salida cuya identidad bit a bit
    # debe preservar la versión paralela)
    ids = ids.copy()
    ids["Prediccion"] = np.where(y == 1, "ATAQUE", "BENIGNO")
    ids = comun.orden_canonico(ids)
    salida = dir_trabajo / f"{pcap.stem}_etiquetas.csv"
    ids.to_csv(salida, index=False)

    ns = lambda a, b: (marcas[b] - marcas[a]) / 1e9
    t_pipeline = ns("modelo_cargado", "inferido")
    reporte = {
        "corrida": etiqueta,
        "pcap": str(pcap),
        "n_flujos": int(len(X)),
        "n_ataque": int(y.sum()),
        "frac_ataque": round(float(y.mean()), 4) if len(y) else None,
        "config": {k: cfg["pipeline"][k] for k in
                   ("n_workers", "backend", "hilos_blas", "lote_inferencia")},
        "tiempos_s": {
            "carga_modelo": round(ns("inicio", "modelo_cargado"), 3),
            "extraccion": round(ns("modelo_cargado", "features_extraidas"), 3),
            "preprocesamiento": round(ns("features_extraidas", "preprocesado"), 3),
            "inferencia": round(ns("preprocesado", "inferido"), 3),
            "pipeline_total": round(t_pipeline, 3),
        },
        "throughput_flujos_s": round(len(X) / t_pipeline, 1) if len(X) else None,
    }
    rep_path = dir_trabajo / f"{pcap.stem}_reporte.json"
    rep_path.write_text(json.dumps(reporte, indent=2))
    print(json.dumps(reporte, indent=2))
    print(f"\netiquetas -> {salida}\nreporte -> {rep_path}")


if __name__ == "__main__":
    main()
