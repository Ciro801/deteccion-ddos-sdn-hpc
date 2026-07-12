"""E1 — Topología Mininet + orquestación de tráfico y captura.

Topología: 1 switch OVS (OpenFlow 1.3) + 3 hosts:
  h1 = cliente legítimo, h2 = víctima/servidor, h3 = atacante.
Controlador Ryu remoto (127.0.0.1:6653), lanzado aparte.

Fases:
  1. Captura: tcpdump en la interfaz de la víctima, ventanas rodantes de VENTANA_S.
  2. Tráfico benigno: h1 -> h2 (ping + descargas cortas) durante FASE_BENIGNA_S.
  3. Ataque DDoS: h3 -> h2 (hping3 SYN flood, o flood UDP de respaldo) durante
     FASE_ATAQUE_S.
El detector (proceso aparte) consume las ventanas y mide latencia (M1).

Uso (root, Python del sistema con módulo mininet):
    sudo python3 e1/topologia.py [dir_ventanas]
"""
import os
import shutil
import sys
import time
from pathlib import Path

from mininet.net import Mininet
from mininet.node import RemoteController, OVSSwitch
from mininet.topo import Topo
from mininet.log import setLogLevel

RAIZ = Path(__file__).resolve().parent.parent
VENTANA_S = 10          # duración de cada ventana PCAP
FASE_BENIGNA_S = 30
FASE_ATAQUE_S = 30
PUERTO_VICTIMA = 80


class TopoDDoS(Topo):
    def build(self):
        s1 = self.addSwitch("s1", protocols="OpenFlow13")
        for h in ("h1", "h2", "h3"):
            self.addHost(h)
            self.addLink(h, s1)


def main():
    setLogLevel("info")
    dir_ventanas = Path(sys.argv[1]) if len(sys.argv) > 1 else \
        RAIZ / "e1" / "salidas" / "ventanas"
    if dir_ventanas.exists():
        shutil.rmtree(dir_ventanas)
    dir_ventanas.mkdir(parents=True)

    net = Mininet(topo=TopoDDoS(),
                  controller=lambda n: RemoteController(n, ip="127.0.0.1", port=6653),
                  switch=OVSSwitch, autoSetMacs=True)
    net.start()
    h1, h2, h3 = net.get("h1", "h2", "h3")

    print("== esperando convergencia del controlador (pingAll)")
    net.pingAll()

    # Fase 1: captura en la víctima (ventanas rodantes por tiempo)
    patron = str(dir_ventanas / "ventana_%s.pcap")
    h2.cmd(f"tcpdump -i h2-eth0 -w '{patron}' -G {VENTANA_S} "
           f"-U -Z root >/dev/null 2>&1 &")
    print(f"== tcpdump capturando en h2-eth0 -> {dir_ventanas} (ventanas {VENTANA_S}s)")
    time.sleep(2)

    # servidor en la víctima
    h2.cmd(f"python3 -m http.server {PUERTO_VICTIMA} >/dev/null 2>&1 &")

    # Fase 2: tráfico benigno h1 -> h2
    print(f"== fase benigna ({FASE_BENIGNA_S}s): h1 -> h2")
    h1.cmd(f"ping -i 0.3 {h2.IP()} >/dev/null 2>&1 &")
    t_fin = time.time() + FASE_BENIGNA_S
    while time.time() < t_fin:
        h1.cmd(f"wget -q -O /dev/null http://{h2.IP()}:{PUERTO_VICTIMA}/ 2>/dev/null")
        time.sleep(1)

    # Fase 3: ataque DDoS h3 -> h2
    # Modo primario: REINYECTAR tráfico de ataque REAL de CIC-DDoS2019 con
    # tcpreplay. Un flood sintético (hping3) no se detecta por DOMAIN SHIFT:
    # el modelo se entrenó con la distribución del dataset y un flood limpio de
    # Mininet no se le parece (verificado empíricamente, ver E1-RESULTADOS.md).
    # Reinyectar el ataque real valida el pipeline vivo sobre la distribución
    # correcta; los IDs de flujo (IPs) se descartan como features, así que las
    # IPs del dataset no importan.
    ataque_real = RAIZ / "e1" / "ataque_real.pcap"
    usa_replay = shutil.which("tcpreplay") is not None and ataque_real.exists()
    if usa_replay:
        print(f"== fase ataque: h3 reinyecta ataque real (tcpreplay, ~10 Mbps)")
        h3.cmd(f"tcpreplay --mbps=10 -i h3-eth0 '{ataque_real}' >/dev/null 2>&1")
    elif shutil.which("hping3"):
        print(f"== fase ataque ({FASE_ATAQUE_S}s): hping3 SYN flood (sintético)")
        h3.cmd(f"timeout {FASE_ATAQUE_S} hping3 -S -i u200 "
               f"-p {PUERTO_VICTIMA} {h2.IP()} >/dev/null 2>&1")
    else:
        print(f"== fase ataque ({FASE_ATAQUE_S}s): UDP flood python (sintético)")
        h3.cmd(f"python3 {RAIZ}/e1/flood.py {h2.IP()} {PUERTO_VICTIMA} "
               f"{FASE_ATAQUE_S}")

    print("== ataque terminado, drenando última ventana")
    time.sleep(VENTANA_S + 2)

    h1.cmd("kill %ping 2>/dev/null")
    h2.cmd("kill %tcpdump 2>/dev/null; pkill -f http.server 2>/dev/null")
    net.stop()
    print(f"== E1 terminado. Ventanas en {dir_ventanas}")


if __name__ == "__main__":
    if os.geteuid() != 0:
        sys.exit("Mininet requiere root: sudo python3 e1/topologia.py")
    main()
