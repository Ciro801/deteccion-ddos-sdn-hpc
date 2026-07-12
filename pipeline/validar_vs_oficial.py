"""Valida las predicciones del pipeline contra las etiquetas oficiales.

Cruza la salida del pipeline (etiquetas por flujo) con el CSV oficial de
CIC-DDoS2019 por 5-tupla + timestamp (mismo matching del Paso 0) y reporta
las métricas end-to-end del sistema completo.

Uso: python pipeline/validar_vs_oficial.py <etiquetas.csv> <oficial.csv>
"""
import csv
import sys
from collections import defaultdict
from datetime import datetime, timedelta


def parse_ts_local(s):
    # con -Duser.language=en: "03/11/2018 04:18:18 AM" (TZ Halifax fijada)
    s = s.replace("\xa0", " ")
    for fmt in ("%d/%m/%Y %I:%M:%S %p", "%d/%m/%Y %H:%M:%S"):
        try:
            return datetime.strptime(s.strip(), fmt)
        except ValueError:
            pass
    raise ValueError(s)


def parse_ts_oficial(s):
    for fmt in ("%Y-%m-%d %H:%M:%S.%f", "%Y-%m-%d %H:%M:%S"):
        try:
            return datetime.strptime(s.strip(), fmt)
        except ValueError:
            pass
    raise ValueError(s)


def main():
    pred_csv, oficial_csv = sys.argv[1], sys.argv[2]

    oficial = defaultdict(list)
    with open(oficial_csv, newline="", encoding="utf-8", errors="replace") as f:
        r = csv.reader(f)
        hdr = [c.strip() for c in next(r)]
        i = {c: hdr.index(c) for c in ("Source IP", "Source Port",
                                       "Destination IP", "Destination Port",
                                       "Protocol", "Timestamp", "Label")}
        for row in r:
            if len(row) < len(hdr):
                continue
            k = tuple(row[i[c]].strip() for c in ("Source IP", "Source Port",
                                                  "Destination IP",
                                                  "Destination Port", "Protocol"))
            oficial[k].append((row[i["Timestamp"]], row[i["Label"]].strip()))

    tp = tn = fp = fn = sin_par = 0
    with open(pred_csv, newline="") as f:
        r = csv.DictReader(f)
        for row in r:
            k = (row["Src IP"], row["Src Port"], row["Dst IP"],
                 row["Dst Port"], row["Protocol"])
            cands = oficial.get(k)
            if not cands:
                sin_par += 1
                continue
            try:
                lts = parse_ts_local(row["Timestamp"])
            except ValueError:
                sin_par += 1
                continue
            mejor, dt_min = None, None
            for ts_of, lab in cands:
                try:
                    dt = abs((parse_ts_oficial(ts_of) - lts).total_seconds())
                except ValueError:
                    continue
                if dt_min is None or dt < dt_min:
                    mejor, dt_min = lab, dt
            if mejor is None or dt_min > 3.0:
                sin_par += 1
                continue
            real_ataque = mejor != "BENIGN"
            pred_ataque = row["Prediccion"] == "ATAQUE"
            if real_ataque and pred_ataque:
                tp += 1
            elif real_ataque:
                fn += 1
            elif pred_ataque:
                fp += 1
            else:
                tn += 1

    n = tp + tn + fp + fn
    prec = tp / (tp + fp) if tp + fp else 0
    rec = tp / (tp + fn) if tp + fn else 0
    f1 = 2 * prec * rec / (prec + rec) if prec + rec else 0
    print(f"emparejados: {n:,} | sin par: {sin_par:,}")
    print(f"TP={tp:,} TN={tn:,} FP={fp:,} FN={fn:,}")
    print(f"accuracy={(tp+tn)/n:.6f} precision={prec:.6f} "
          f"recall={rec:.6f} f1={f1:.6f}")
    print(f"FPR benigno={(fp/(fp+tn)) if fp+tn else 0:.6f}")


if __name__ == "__main__":
    main()
