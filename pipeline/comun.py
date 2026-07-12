"""Funciones compartidas del pipeline de detección (Pasos 3 y 4).

El preprocesamiento replica EXACTAMENTE el del entrenamiento (paso2):
mismas exclusiones, misma limpieza, mismo orden de features. La única
pieza nueva es el mapeo de nombres CICFlowMeter v4 -> oficiales, calibrado
en el Paso 0 (PASO-0-RESULTADOS.md).
"""
import json
import subprocess
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

RAIZ = Path(__file__).resolve().parent.parent


def cargar_config():
    with open(RAIZ / "config.yaml") as f:
        return yaml.safe_load(f)


def _norm(c: str) -> str:
    return "".join(c.lower().split()).replace("_", "").replace("/", "")


# nombre v4 (local) -> nombre oficial (con el que se entrenó), solo los que
# difieren en redacción; verificado empíricamente en el Paso 0
ALIAS_V4_A_OFICIAL = {
    "Total Fwd Packet": "Total Fwd Packets",
    "Total Bwd packets": "Total Backward Packets",
    "Total Length of Fwd Packet": "Total Length of Fwd Packets",
    "Total Length of Bwd Packet": "Total Length of Bwd Packets",
    "Fwd Segment Size Avg": "Avg Fwd Segment Size",
    "Bwd Segment Size Avg": "Avg Bwd Segment Size",
    "Fwd Bytes/Bulk Avg": "Fwd Avg Bytes/Bulk",
    "Fwd Packet/Bulk Avg": "Fwd Avg Packets/Bulk",
    "Fwd Bulk Rate Avg": "Fwd Avg Bulk Rate",
    "Bwd Bytes/Bulk Avg": "Bwd Avg Bytes/Bulk",
    "Bwd Packet/Bulk Avg": "Bwd Avg Packets/Bulk",
    "Bwd Bulk Rate Avg": "Bwd Avg Bulk Rate",
    "Packet Length Min": "Min Packet Length",
    "Packet Length Max": "Max Packet Length",
    "CWR Flag Count": "CWE Flag Count",
    # divergentes del Paso 0 (excluidas del modelo, se mapean por completitud)
    "Subflow Fwd Packets": "Subflow Fwd Packets",
    "FWD Init Win Bytes": "Init_Win_bytes_forward",
    "Bwd Init Win Bytes": "Init_Win_bytes_backward",
    "Fwd Act Data Pkts": "act_data_pkt_fwd",
    "Fwd Seg Size Min": "min_seg_size_forward",
}


def extraer_features(pcap: Path, dir_salida: Path, cfg: dict) -> Path:
    """Etapa 1: CICFlowMeter sobre un PCAP -> CSV de flujos."""
    cfm = cfg["pipeline"]["cicflowmeter"]
    dir_cfm = RAIZ / cfm["dir"]
    dir_salida.mkdir(parents=True, exist_ok=True)
    cp = f"build/classes:libs/*:jnetpcap/linux/jnetpcap-1.4.r1425/jnetpcap.jar"
    cmd = [cfm["java"], *cfm["jvm_args"],
           "-Djava.library.path=jnetpcap/linux/jnetpcap-1.4.r1425",
           "-cp", cp, "cic.cs.unb.ca.ifm.Cmd", str(pcap), str(dir_salida)]
    subprocess.run(cmd, cwd=dir_cfm, check=True,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    out = dir_salida / f"{pcap.name}_Flow.csv"
    if not out.exists():
        raise FileNotFoundError(f"CICFlowMeter no produjo {out}")
    return out


def preprocesar(csv_flujos: Path, cfg: dict) -> tuple[pd.DataFrame, np.ndarray]:
    """Etapa 2: CSV de CICFlowMeter v4 -> matriz float32 en orden de entrenamiento.

    Devuelve (df_id, X): df_id conserva la 5-tupla para el reporte.
    """
    with open(RAIZ / cfg["pipeline"]["features"]) as f:
        features = json.load(f)

    df = pd.read_csv(csv_flujos, low_memory=False)
    df.columns = [c.strip() for c in df.columns]
    df = df.rename(columns=ALIAS_V4_A_OFICIAL)

    faltantes = [c for c in features if c not in df.columns]
    if faltantes:
        raise ValueError(f"features ausentes tras el mapeo: {faltantes}")

    X = df[features].apply(pd.to_numeric, errors="coerce")
    X = X.replace([np.inf, -np.inf], np.nan).fillna(0.0).astype(np.float32)
    id_cols = [c for c in ("Flow ID", "Src IP", "Src Port", "Dst IP",
                           "Dst Port", "Protocol", "Timestamp") if c in df.columns]
    return df[id_cols], X.to_numpy()


def inferir(modelo, X: np.ndarray, lote: int) -> np.ndarray:
    """Etapa 3: inferencia por lotes."""
    partes = [modelo.predict(X[i:i + lote]) for i in range(0, len(X), lote)]
    return np.concatenate(partes) if partes else np.array([], dtype=np.int8)


def orden_canonico(df: pd.DataFrame) -> pd.DataFrame:
    """Orden determinista e independiente del orden de cómputo.

    El secuencial emite flujos en orden de cierre sobre el PCAP completo; el
    paralelo los emite agrupados por shard. Para que la comparación bit a bit
    tenga sentido, ambas versiones escriben en este orden canónico.
    """
    # Ordena por las columnas identificadoras primero y luego por TODAS las
    # demás como desempate: dos sub-flujos de la misma 5-tupla partidos en el
    # mismo segundo comparten las columnas de identidad, así que se desempatan
    # por su predicción/contenido → orden determinista e independiente de si la
    # fuente fue un stream único (secuencial) o shards concatenados (paralelo).
    ident = [c for c in ("Timestamp", "Flow ID", "Src IP", "Src Port",
                         "Dst IP", "Dst Port", "Protocol") if c in df.columns]
    resto = [c for c in df.columns if c not in ident]
    return df.sort_values(ident + resto, kind="stable").reset_index(drop=True)
