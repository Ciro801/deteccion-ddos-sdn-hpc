"""Paso 2a — Preparación de datos de CIC-DDoS2019.

Lee los CSV oficiales por chunks, elimina columnas de fuga y divergentes,
limpia inf/NaN, hace downcast a float32 y muestrea estratificadamente.
Produce dos parquet: train (01-12) y test (03-11).

Uso: python paso2/preparar_datos.py
"""
import time
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

RAIZ = Path(__file__).resolve().parent.parent


def cargar_config():
    with open(RAIZ / "config.yaml") as f:
        return yaml.safe_load(f)


def preparar_dia(dir_csv: Path, cfg: dict, max_por_clase: int, semilla: int) -> pd.DataFrame:
    """Carga todos los CSV de un día, limpia y muestrea por clase."""
    pre = cfg["preprocesamiento"]
    col_label = pre["columna_etiqueta"]
    benigna = pre["etiqueta_benigna"]
    excluir = set(pre["columnas_fuga"]) | set(pre["columnas_divergentes"])
    rng = np.random.default_rng(semilla)

    partes = []
    conteos = {}
    for csv in sorted(dir_csv.glob("*.csv")):
        t0 = time.monotonic()
        n_leidas = 0
        for chunk in pd.read_csv(csv, chunksize=pre["tam_chunk"], low_memory=False):
            chunk.columns = [c.strip() for c in chunk.columns]
            n_leidas += len(chunk)
            chunk = chunk.drop(columns=[c for c in excluir if c in chunk.columns])
            chunk[col_label] = chunk[col_label].astype(str).str.strip()

            # limpieza: ±inf -> NaN -> 0 (tasas con división por cero en
            # flujos de duración 0; documentado en PASO-2 §preprocesamiento)
            num = chunk.columns.drop(col_label)
            chunk[num] = chunk[num].apply(pd.to_numeric, errors="coerce")
            chunk[num] = chunk[num].replace([np.inf, -np.inf], np.nan).fillna(0.0)
            chunk[num] = chunk[num].astype(np.float32)

            # muestreo dentro del chunk: benignos completos, ataque con tope
            # proporcional (se re-aplica el tope global al final)
            for etiqueta, grupo in chunk.groupby(col_label):
                conteos[etiqueta] = conteos.get(etiqueta, 0) + len(grupo)
                if etiqueta == benigna:
                    partes.append(grupo)
                else:
                    # reservorio simple: tomar hasta el tope por archivo-chunk;
                    # el recorte exacto por clase se hace al final
                    if len(grupo) > max_por_clase:
                        idx = rng.choice(len(grupo), max_por_clase, replace=False)
                        grupo = grupo.iloc[np.sort(idx)]
                    partes.append(grupo)
        print(f"  {csv.name}: {n_leidas:,} filas leídas ({time.monotonic()-t0:.0f}s)")

    df = pd.concat(partes, ignore_index=True)
    # tope global exacto por clase de ataque
    finales = []
    for etiqueta, grupo in df.groupby(col_label):
        if etiqueta != benigna and len(grupo) > max_por_clase:
            grupo = grupo.sample(n=max_por_clase, random_state=semilla)
        finales.append(grupo)
    df = pd.concat(finales, ignore_index=True)
    df = df.sample(frac=1.0, random_state=semilla).reset_index(drop=True)  # barajar

    print("  distribución original:", {k: f"{v:,}" for k, v in sorted(conteos.items())})
    print("  distribución muestreada:", df[col_label].value_counts().to_dict())
    return df


def main():
    cfg = cargar_config()
    semilla = cfg["semilla"]
    pre = cfg["preprocesamiento"]
    salidas = RAIZ / cfg["rutas"]["salidas"]
    salidas.mkdir(parents=True, exist_ok=True)

    for nombre, clave_dir, clave_max in [
        ("train", "csv_entrenamiento", "max_por_clase_ataque_train"),
        ("test", "csv_prueba", "max_por_clase_ataque_test"),
    ]:
        dir_csv = RAIZ / cfg["rutas"][clave_dir]
        if not dir_csv.exists():
            print(f"AVISO: no existe {dir_csv} — se omite '{nombre}'")
            continue
        if (salidas / f"{nombre}.parquet").exists():
            print(f"AVISO: ya existe {nombre}.parquet — se omite (borrar para regenerar)")
            continue
        print(f"== Preparando {nombre} desde {dir_csv}")
        df = preparar_dia(dir_csv, cfg, pre[clave_max], semilla)
        out = salidas / f"{nombre}.parquet"
        df.to_parquet(out, index=False)
        print(f"  -> {out} ({len(df):,} filas, {df.shape[1]} columnas)\n")


if __name__ == "__main__":
    main()
