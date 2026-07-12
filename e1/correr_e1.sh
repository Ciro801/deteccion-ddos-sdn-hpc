#!/usr/bin/env bash
# E1 — Orquestador end-to-end. Lanza los tres componentes con el intérprete y
# privilegio correcto de cada uno, mide latencia de detección y limpia al final.
#
# DEBE correrse con sudo (Mininet requiere root). El script baja privilegios
# para Ryu y el detector, que NO deben correr como root.
#
#   sudo bash e1/correr_e1.sh
#
# Requisitos previos (instalar una vez, ver runbook):
#   sudo pacman -S --needed tcpdump hping
set -u

if [[ $EUID -ne 0 ]]; then
  echo "Debe correr con sudo: sudo bash e1/correr_e1.sh"; exit 1
fi
USUARIO="${SUDO_USER:-luxfoo}"
RAIZ="$(cd "$(dirname "$0")/.." && pwd)"
cd "$RAIZ"
VENV_RYU="/home/$USUARIO/.venvs/ryu/bin"
VENV_ML="/home/$USUARIO/.venvs/ml/bin"
VENTANAS="$RAIZ/e1/salidas/ventanas"
LOGDIR="$RAIZ/e1/salidas"
mkdir -p "$LOGDIR"; chown "$USUARIO" "$LOGDIR"

limpiar() {
  echo "== limpieza"
  kill "$PID_RYU" "$PID_DET" 2>/dev/null
  mn -c >/dev/null 2>&1
  pkill -f "http.server 80" 2>/dev/null
}
trap limpiar EXIT

echo "== [0/3] asegurando Open vSwitch activo"
if ! ovs-vsctl show >/dev/null 2>&1; then
  systemctl start ovs-vswitchd 2>/dev/null
  sleep 2
  if ! ovs-vsctl show >/dev/null 2>&1; then
    echo "OVS no arrancó. Ejecuta: sudo systemctl start ovs-vswitchd"; exit 1
  fi
  echo "   OVS iniciado"
fi

echo "== [1/3] arrancando controlador Ryu (usuario $USUARIO, venv ryu)"
sudo -u "$USUARIO" "$VENV_RYU/ryu-manager" e1/controlador.py \
  > "$LOGDIR/ryu.log" 2>&1 &
PID_RYU=$!
sleep 4
if ! kill -0 "$PID_RYU" 2>/dev/null; then
  echo "Ryu no arrancó — ver $LOGDIR/ryu.log"; cat "$LOGDIR/ryu.log"; exit 1
fi

echo "== [2/3] arrancando detector en vivo (usuario $USUARIO, venv ml)"
# duración = benigna + ataque + margen de drenaje (ver topologia.py)
# duración: setup(~20) + benigna(30) + ataque(30) + drenaje(12) + margen
sudo -u "$USUARIO" "$VENV_ML/python" -u e1/detector_vivo.py "$VENTANAS" \
  --duracion 150 > "$LOGDIR/detector.log" 2>&1 &
PID_DET=$!

echo "== [3/3] lanzando topología Mininet + tráfico (root)"
/usr/bin/python -u e1/topologia.py "$VENTANAS" 2>&1 | tee "$LOGDIR/mininet.log"

echo "== esperando a que el detector procese la última ventana"
wait "$PID_DET" 2>/dev/null

echo
echo "== RESULTADO E1 =="
cat "$LOGDIR/resumen_e1.json" 2>/dev/null || echo "(sin resumen; ver $LOGDIR/detector.log)"
chown -R "$USUARIO" "$LOGDIR"
