"""Construye el PCAP de trabajo de E2 concatenando chunks del día 03-11.

1) Extrae todas las entradas COMPLETAS de un zip parcial (descarga truncada,
   recorriendo cabeceras locales secuencialmente).
2) Concatena los chunks pcap (mismo enlace/captura continua) quitando la
   cabecera global de 24 bytes de los siguientes.

Uso: python paso5/construir_pcap_grande.py <zip_parcial> <pcap_existente_0> <salida.pcap>
"""
import struct
import sys
import zlib
from pathlib import Path


def extraer_entradas(zip_parcial: Path, dir_out: Path) -> list[Path]:
    dir_out.mkdir(parents=True, exist_ok=True)
    extraidos = []
    with open(zip_parcial, "rb") as f:
        while True:
            hdr = f.read(30)
            if len(hdr) < 30 or hdr[:4] != b"PK\x03\x04":
                break
            _, _, _, metodo, _, _, crc, csize, usize, nlen, elen = \
                struct.unpack("<IHHHHHIIIHH", hdr)
            nombre = f.read(nlen).decode()
            f.read(elen)
            comp = f.read(csize)
            if len(comp) < csize:
                print(f"  {nombre}: truncado, se descarta")
                break
            datos = zlib.decompress(comp, -15) if metodo == 8 else comp
            if len(datos) != usize or (zlib.crc32(datos) & 0xFFFFFFFF) != crc:
                print(f"  {nombre}: CRC inválido, se descarta")
                break
            out = dir_out / (nombre if nombre.endswith(".pcap") else nombre + ".pcap")
            out.write_bytes(datos)
            extraidos.append(out)
            print(f"  {nombre}: {usize:,} bytes OK")
    return extraidos


def concatenar(pcaps: list[Path], salida: Path):
    with open(salida, "wb") as o:
        for i, p in enumerate(sorted(pcaps)):
            with open(p, "rb") as f:
                if i > 0:
                    f.seek(24)  # saltar cabecera global duplicada
                while True:
                    b = f.read(1 << 20)
                    if not b:
                        break
                    o.write(b)
    print(f"-> {salida} ({salida.stat().st_size:,} bytes)")


if __name__ == "__main__":
    zip_parcial, chunk0, salida = map(Path, sys.argv[1:4])
    dir_tmp = salida.parent / "chunks_tmp"
    nuevos = extraer_entradas(zip_parcial, dir_tmp)
    # el chunk 0 ya estaba extraído del Paso 0; los nuevos incluyen el 0 otra
    # vez (misma posición del zip) — usar el conjunto extraído directamente
    concatenar(nuevos if nuevos else [chunk0], salida)
