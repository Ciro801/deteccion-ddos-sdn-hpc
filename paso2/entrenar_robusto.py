"""Variante robusta: MLP sin las 11 features de discrepancia menor del Paso 0.

Motivación (hallazgo del Paso 3): el MLP de 71 features tiene FPR 43.6% sobre
benignos cuando las features vienen del CICFlowMeter v4 local, porque las 11
features con discrepancia menor (90-99% de coincidencia) desplazan la
distribución. Se reentrena excluyéndolas y se compara.

Uso: python paso2/entrenar_robusto.py
"""
import json
import time
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
import yaml
from sklearn.metrics import f1_score, precision_score, recall_score
from sklearn.neural_network import MLPClassifier
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

RAIZ = Path(__file__).resolve().parent.parent

# discrepancia menor 90-99% (PASO-0-RESULTADOS.md §2), nombres oficiales
DISCREPANCIA_MENOR = [
    "Flow Bytes/s", "Flow Packets/s", "Bwd Header Length",
    "Packet Length Mean", "ACK Flag Count", "Average Packet Size",
    "Bwd Avg Bytes/Bulk", "Bwd Avg Packets/Bulk", "Bwd Avg Bulk Rate",
    "Subflow Bwd Packets", "Subflow Bwd Bytes",
]

cfg = yaml.safe_load(open(RAIZ / "config.yaml"))
semilla = cfg["semilla"]
mlp_cfg = cfg["entrenamiento"]["modelos"]["mlp"]
salidas = RAIZ / cfg["rutas"]["salidas"]

train = pd.read_parquet(salidas / "train.parquet")
test = pd.read_parquet(salidas / "test.parquet")
feats71 = json.load(open(salidas / "features.json"))
feats = [c for c in feats71 if c not in DISCREPANCIA_MENOR]
print(f"features: {len(feats71)} -> {len(feats)}")

X_tr = train[feats].to_numpy(np.float32)
y_tr = (train["Label"] != "BENIGN").to_numpy(np.int8)
X_te = test[feats].to_numpy(np.float32)
y_te = (test["Label"] != "BENIGN").to_numpy(np.int8)

modelo = Pipeline([
    ("escala", StandardScaler()),
    ("clf", MLPClassifier(
        hidden_layer_sizes=tuple(mlp_cfg["hidden_layer_sizes"]),
        activation=mlp_cfg["activation"], max_iter=mlp_cfg["max_iter"],
        early_stopping=mlp_cfg["early_stopping"],
        batch_size=mlp_cfg["batch_size"], random_state=semilla)),
])
t0 = time.monotonic()
modelo.fit(X_tr, y_tr)
print(f"entrenado en {time.monotonic()-t0:.1f}s")

y_pred = modelo.predict(X_te)
fpr = float(y_pred[y_te == 0].mean())
print(f"test oficial 03-11: P={precision_score(y_te, y_pred):.6f} "
      f"R={recall_score(y_te, y_pred):.6f} F1={f1_score(y_te, y_pred):.6f} "
      f"FPR={fpr:.6f}")

joblib.dump(modelo, RAIZ / cfg["rutas"]["modelos"] / "mlp_robusto.joblib")
json.dump(feats, open(salidas / "features_robustas.json", "w"), indent=1)
print("guardado: mlp_robusto.joblib + features_robustas.json")
