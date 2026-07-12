"""Splitter de PCAP por hash de 5-tupla bidireccional pura.

Usa exactamente la misma clave de flujo que CICFlowMeter (5-tupla canónica,
sin estado TCP), garantizando que todo paquete de un flujo cae en el mismo
shard — condición necesaria para que la salida paralela sea bit-idéntica a
la secuencial. PcapSplitter 'connection' usa semántica de conexión TCP
(SYN nuevo = conexión nueva) y difiere en fronteras FIN/SYN con 5-tupla
reutilizada; 'ip-src-dst' es correcta pero desbalancea bajo DDoS (una sola
víctima concentra el tráfico).

Hash estable: crc32 (el hash() de Python está aleatorizado por proceso).
Paquetes no IPv4/TCP/UDP van al shard 0 (CICFlowMeter los descarta).
"""
import struct
import zlib
from pathlib import Path


def dividir(pcap: Path, dir_out: Path, n_shards: int) -> list[Path]:
    dir_out.mkdir(parents=True, exist_ok=True)
    salidas = [open(dir_out / f"shard-{i:04d}.pcap", "wb") for i in range(n_shards)]
    with open(pcap, "rb") as f:
        cab_global = f.read(24)
        for s in salidas:
            s.write(cab_global)
        while True:
            cab = f.read(16)
            if len(cab) < 16:
                break
            caplen = struct.unpack_from("<I", cab, 8)[0]
            datos = f.read(caplen)
            idx = 0
            # Ethernet: ethertype en [12:14]; IPv4 = 0x0800
            if caplen >= 34 and datos[12:14] == b"\x08\x00":
                ihl = (datos[14] & 0x0F) * 4
                proto = datos[23]
                ips = datos[26:34]  # src(4) + dst(4)
                base = 14 + ihl
                if proto in (6, 17) and caplen >= base + 4:
                    puertos = datos[base:base + 4]  # sport(2) + dport(2)
                    a = ips[0:4] + puertos[0:2]
                    b = ips[4:8] + puertos[2:4]
                else:
                    a, b = ips[0:4], ips[4:8]
                # canónico bidireccional: extremo menor primero
                clave = (a + b if a <= b else b + a) + bytes([proto])
                idx = zlib.crc32(clave) % n_shards
            salidas[idx].write(cab)
            salidas[idx].write(datos)
    for s in salidas:
        s.close()
    return sorted(dir_out.glob("shard-*.pcap"))
