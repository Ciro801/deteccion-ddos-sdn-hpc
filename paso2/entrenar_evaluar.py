"""Paso 2b — Entrenamiento y comparación de clasificadores.

Entrena RF, XGBoost, SVM (RBF) y MLP (arquitectura profunda de referencia)
sobre el día 01-12 y evalúa sobre el día 03-11 (generalización temporal).
Registra precisión, recall, F1 y costo computacional de inferencia.

Uso: python paso2/entrenar_evaluar.py [nombre_modelo ...]
     (sin argumentos entrena los cuatro)
"""
import json
import sys
import time
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
import yaml
from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import (accuracy_score, confusion_matrix, f1_score,
                             precision_score, recall_score)
from sklearn.neural_network import MLPClassifier
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler
from sklearn.svm import SVC
from xgboost import XGBClassifier

RAIZ = Path(__file__).resolve().parent.parent


def cargar_config():
    with open(RAIZ / "config.yaml") as f:
        return yaml.safe_load(f)


def construir_modelos(cfg, semilla):
    m = cfg["entrenamiento"]["modelos"]
    n_jobs = cfg["entrenamiento"]["n_jobs"]
    rf, xgb, svm, mlp = (m["random_forest"], m["xgboost"], m["svm"], m["mlp"])
    return {
        "random_forest": RandomForestClassifier(
            n_estimators=rf["n_estimators"], max_depth=rf["max_depth"],
            class_weight=rf["class_weight"], n_jobs=n_jobs, random_state=semilla),
        "xgboost": XGBClassifier(
            n_estimators=xgb["n_estimators"], max_depth=xgb["max_depth"],
            tree_method=xgb["tree_method"], eval_metric=xgb["eval_metric"],
            n_jobs=n_jobs, random_state=semilla),
        "svm": Pipeline([
            ("escala", StandardScaler()),
            ("clf", SVC(kernel=svm["kernel"], C=svm["C"], gamma=svm["gamma"],
                        cache_size=svm["cache_size"],
                        class_weight=svm["class_weight"], random_state=semilla)),
        ]),
        "mlp": Pipeline([
            ("escala", StandardScaler()),
            ("clf", MLPClassifier(
                hidden_layer_sizes=tuple(mlp["hidden_layer_sizes"]),
                activation=mlp["activation"], max_iter=mlp["max_iter"],
                early_stopping=mlp["early_stopping"],
                batch_size=mlp["batch_size"], random_state=semilla)),
        ]),
    }


def medir_inferencia(modelo, X, repeticiones=3):
    """Costo de inferencia: por lotes (todo el test) y por flujo unitario."""
    tiempos = []
    for _ in range(repeticiones + 1):
        t0 = time.monotonic_ns()
        modelo.predict(X)
        tiempos.append((time.monotonic_ns() - t0) / 1e9)
    lote_s = float(np.median(tiempos[1:]))  # 1a corrida descartada (caché)

    rng = np.random.default_rng(0)
    idx = rng.choice(len(X), min(200, len(X)), replace=False)
    t0 = time.monotonic_ns()
    for i in idx:
        modelo.predict(X[i:i + 1])
    unit_us = (time.monotonic_ns() - t0) / 1e3 / len(idx)

    return {
        "t_lote_s": round(lote_s, 4),
        "throughput_flujos_s": round(len(X) / lote_s, 0),
        "latencia_unitaria_us": round(unit_us, 1),
    }


def main():
    cfg = cargar_config()
    semilla = cfg["semilla"]
    col_label = cfg["preprocesamiento"]["columna_etiqueta"]
    benigna = cfg["preprocesamiento"]["etiqueta_benigna"]
    salidas = RAIZ / cfg["rutas"]["salidas"]
    dir_modelos = RAIZ / cfg["rutas"]["modelos"]
    dir_modelos.mkdir(parents=True, exist_ok=True)

    train = pd.read_parquet(salidas / "train.parquet")
    test = pd.read_parquet(salidas / "test.parquet")

    features = [c for c in train.columns if c != col_label and c in test.columns]
    X_tr = train[features].to_numpy(dtype=np.float32)
    y_tr = (train[col_label] != benigna).to_numpy(dtype=np.int8)
    X_te = test[features].to_numpy(dtype=np.float32)
    y_te = (test[col_label] != benigna).to_numpy(dtype=np.int8)

    print(f"train: {X_tr.shape} ataque={y_tr.mean():.1%} | "
          f"test: {X_te.shape} ataque={y_te.mean():.1%} | {len(features)} features")

    modelos = construir_modelos(cfg, semilla)
    pedidos = sys.argv[1:] or list(modelos)
    resultados = []

    for nombre in pedidos:
        modelo = modelos[nombre]
        Xf, yf = X_tr, y_tr
        if nombre == "svm":
            tope = cfg["entrenamiento"]["svm_max_train"]
            if len(Xf) > tope:  # SVC es O(n^2); subconjunto documentado
                rng = np.random.default_rng(semilla)
                idx = rng.choice(len(Xf), tope, replace=False)
                Xf, yf = Xf[idx], yf[idx]

        print(f"\n== {nombre} (train n={len(Xf):,})")
        t0 = time.monotonic()
        modelo.fit(Xf, yf)
        t_fit = time.monotonic() - t0
        print(f"   entrenado en {t_fit:.1f}s")

        y_pred = modelo.predict(X_te)
        inf = medir_inferencia(modelo, X_te)
        res = {
            "modelo": nombre,
            "n_train": len(Xf),
            "t_entrenamiento_s": round(t_fit, 1),
            "accuracy": round(accuracy_score(y_te, y_pred), 6),
            "precision": round(precision_score(y_te, y_pred), 6),
            "recall": round(recall_score(y_te, y_pred), 6),
            "f1": round(f1_score(y_te, y_pred), 6),
            "matriz_confusion": confusion_matrix(y_te, y_pred).tolist(),
            **inf,
        }
        resultados.append(res)
        print(f"   acc={res['accuracy']} P={res['precision']} "
              f"R={res['recall']} F1={res['f1']}")
        print(f"   inferencia: {inf['throughput_flujos_s']:,.0f} flujos/s en lote, "
              f"{inf['latencia_unitaria_us']} µs/flujo unitario")
        joblib.dump(modelo, dir_modelos / f"{nombre}.joblib")

    out = salidas / "resultados_modelos.json"
    por_nombre = {r["modelo"]: r
                  for r in (json.loads(out.read_text()) if out.exists() else [])}
    for r in resultados:
        por_nombre[r["modelo"]] = r
    out.write_text(json.dumps(list(por_nombre.values()), indent=2))
    print(f"\nResultados -> {out}")


if __name__ == "__main__":
    main()
