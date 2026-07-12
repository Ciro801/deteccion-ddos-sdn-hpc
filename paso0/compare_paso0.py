"""Paso 0: comparar salida de CICFlowMeter local vs CSV oficial CIC-DDoS2019.

Uso: python compare_paso0.py <local.csv> <oficial.csv>

Matching por (Src IP, Src Port, Dst IP, Dst Port, Protocol) + timestamp cercano.
El local corre en TZ America/Lima (UTC-5); el oficial esta en ADT (UTC-3): +2h.
"""
import sys, csv
from collections import defaultdict
from datetime import datetime, timedelta

local_path, official_path = sys.argv[1], sys.argv[2]

def parse_local_ts(s):
    # "03/11/2018 07:18:18 a. m." (dd/MM/yyyy, locale es, con U+00A0)
    s = s.replace("\xa0", " ").replace(" ", " ")
    s = s.replace("a. m.", "AM").replace("p. m.", "PM")
    s = s.replace("a.m.", "AM").replace("p.m.", "PM")
    return datetime.strptime(s, "%d/%m/%Y %I:%M:%S %p")

def parse_official_ts(s):
    # formatos posibles: "2018-11-03 09:18:18.123456" o "03/11/2018 09:18" etc.
    for fmt in ("%Y-%m-%d %H:%M:%S.%f", "%Y-%m-%d %H:%M:%S",
                "%d/%m/%Y %H:%M:%S", "%d/%m/%Y %H:%M",
                "%d/%m/%Y %I:%M:%S %p", "%m/%d/%Y %I:%M:%S %p"):
        try:
            return datetime.strptime(s.strip(), fmt)
        except ValueError:
            pass
    raise ValueError(f"ts no reconocido: {s!r}")

print("=== 1. HEADERS ===")
with open(local_path, newline="") as f:
    lr = csv.reader(f)
    local_hdr = next(lr)
    local_rows = list(lr)

with open(official_path, newline="", encoding="utf-8", errors="replace") as f:
    orr = csv.reader(f)
    off_hdr = [c.strip() for c in next(orr)]
    off_rows = []
    for row in orr:
        off_rows.append(row)

print(f"local:   {len(local_hdr)} columnas")
print(f"oficial: {len(off_hdr)} columnas")

lset = {c.strip() for c in local_hdr}
oset = set(off_hdr)
print(f"\ncolumnas EXACTAMENTE iguales: {len(lset & oset)}")
print(f"solo en local   ({len(lset - oset)}): {sorted(lset - oset)}")
print(f"solo en oficial ({len(oset - lset)}): {sorted(oset - lset)}")

print(f"\nfilas: local={len(local_rows):,}  oficial={len(off_rows):,}")

# indices de campos clave
def idx(hdr, *names):
    for n in names:
        for i, c in enumerate(hdr):
            if c.strip().lower() == n.lower():
                return i
    raise KeyError(names)

li = {k: idx(local_hdr, *v) for k, v in {
    "sip": ("Src IP", "Source IP"), "sport": ("Src Port", "Source Port"),
    "dip": ("Dst IP", "Destination IP"), "dport": ("Dst Port", "Destination Port"),
    "proto": ("Protocol",), "ts": ("Timestamp",), "dur": ("Flow Duration",),
}.items()}
oi = {k: idx(off_hdr, *v) for k, v in {
    "sip": ("Src IP", "Source IP"), "sport": ("Src Port", "Source Port"),
    "dip": ("Dst IP", "Destination IP"), "dport": ("Dst Port", "Destination Port"),
    "proto": ("Protocol",), "ts": ("Timestamp",), "dur": ("Flow Duration",),
}.items()}

# index oficial por 5-tupla
off_by_key = defaultdict(list)
for r in off_rows:
    if len(r) <= max(oi.values()):
        continue
    key = (r[oi["sip"]].strip(), r[oi["sport"]].strip(), r[oi["dip"]].strip(),
           r[oi["dport"]].strip(), r[oi["proto"]].strip())
    off_by_key[key].append(r)

TZ_SHIFT = timedelta(hours=2)  # Lima(-5) -> ADT(-3)

print("\n=== 2. MATCHING por 5-tupla + timestamp ===")
matched = []
unmatched = 0
amb = 0
for r in local_rows:
    key = (r[li["sip"]].strip(), r[li["sport"]].strip(), r[li["dip"]].strip(),
           r[li["dport"]].strip(), r[li["proto"]].strip())
    cands = off_by_key.get(key)
    if not cands:
        unmatched += 1
        continue
    try:
        lts = parse_local_ts(r[li["ts"]]) + TZ_SHIFT
    except ValueError:
        unmatched += 1
        continue
    best, bestdt = None, None
    for c in cands:
        try:
            ots = parse_official_ts(c[oi["ts"]])
        except ValueError:
            continue
        dt = abs((ots - lts).total_seconds())
        if bestdt is None or dt < bestdt:
            best, bestdt = c, dt
    if best is not None and bestdt is not None and bestdt <= 3.0:
        matched.append((r, best))
    else:
        unmatched += 1

print(f"emparejados: {len(matched):,}  |  sin par: {unmatched:,}")

if not matched:
    sys.exit("Sin matches — revisar formato de timestamp/TZ")

# columnas numericas comunes (mapeo por normalizacion de nombre)
def norm(c):
    return "".join(c.lower().split()).replace("_", "").replace("/", "")

# mapeo manual v4 -> oficial (nombres que difieren solo en redaccion)
ALIAS = {
    "totalfwdpacket": "totalfwdpackets",
    "totalbwdpackets": "totalbackwardpackets",
    "totallengthoffwdpacket": "totallengthoffwdpackets",
    "totallengthofbwdpacket": "totallengthofbwdpackets",
    "fwdsegmentsizeavg": "avgfwdsegmentsize",
    "bwdsegmentsizeavg": "avgbwdsegmentsize",
    "fwdbytesbulkavg": "fwdavgbytesbulk",
    "fwdpacketbulkavg": "fwdavgpacketsbulk",
    "fwdbulkrateavg": "fwdavgbulkrate",
    "bwdbytesbulkavg": "bwdavgbytesbulk",
    "bwdpacketbulkavg": "bwdavgpacketsbulk",
    "bwdbulkrateavg": "bwdavgbulkrate",
    "fwdinitwinbytes": "initwinbytesforward",
    "bwdinitwinbytes": "initwinbytesbackward",
    "fwdactdatapkts": "actdatapktfwd",
    "fwdsegsizemin": "minsegsizeforward",
    "packetlengthmin": "minpacketlength",
    "packetlengthmax": "maxpacketlength",
    "cwrflagcount": "cweflagcount",
    "averagepacketsize": "averagepacketsize",
}

off_norm = {norm(c): i for i, c in enumerate(off_hdr)}
pairs = []  # (nombre_local, idx_local, idx_oficial)
skip = {"flowid", "srcip", "srcport", "dstip", "dstport", "protocol",
        "timestamp", "label", "sourceip", "sourceport", "destinationip",
        "destinationport", "unnamed:0", "similarhttp", "simillarhttp", "inbound"}
for i, c in enumerate(local_hdr):
    n = norm(c)
    if n in skip:
        continue
    target = n if n in off_norm else ALIAS.get(n)
    if target and target in off_norm:
        pairs.append((c.strip(), i, off_norm[target]))

print(f"\n=== 3. VALORES: {len(pairs)} features numericas mapeadas ===")

REL_TOL = 0.01  # 1%
ABS_TOL = 1e-6

stats = {name: {"n": 0, "ok": 0, "bad": 0, "maxrel": 0.0} for name, _, _ in pairs}
bad_examples = defaultdict(list)
for r, o in matched:
    for name, iL, iO in pairs:
        try:
            a = float(r[iL]); b = float(o[iO])
        except (ValueError, IndexError):
            continue
        s = stats[name]
        s["n"] += 1
        denom = max(abs(a), abs(b))
        if denom < ABS_TOL:
            s["ok"] += 1
            continue
        rel = abs(a - b) / denom
        s["maxrel"] = max(s["maxrel"], rel)
        if rel <= REL_TOL:
            s["ok"] += 1
        else:
            s["bad"] += 1
            if len(bad_examples[name]) < 3:
                bad_examples[name].append((a, b))

perfect, minor, broken = [], [], []
for name, _, _ in pairs:
    s = stats[name]
    if s["n"] == 0:
        continue
    frac_ok = s["ok"] / s["n"]
    if frac_ok >= 0.99:
        perfect.append((name, frac_ok))
    elif frac_ok >= 0.90:
        minor.append((name, frac_ok))
    else:
        broken.append((name, frac_ok))

print(f"\ncoinciden (>=99% de flujos dentro de 1%): {len(perfect)}")
print(f"discrepancia menor (90-99%): {len(minor)}")
for name, f in minor:
    print(f"   {name}: {f:.1%} ok, ej: {bad_examples[name][:2]}")
print(f"discrepancia GRAVE (<90%): {len(broken)}")
for name, f in broken:
    print(f"   {name}: {f:.1%} ok, ej: {bad_examples[name][:2]}")

print("\nfeatures locales sin mapeo en oficial:",
      [c for c, i, _ in [(c.strip(), i, None) for i, c in enumerate(local_hdr)]
       if norm(c) not in off_norm and norm(c) not in {ALIAS.get(norm(c), '')}
       and norm(c) not in skip and ALIAS.get(norm(c)) not in off_norm])
