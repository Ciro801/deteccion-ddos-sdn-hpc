"""E1 — Controlador Ryu: switch de aprendizaje L2 + exportación de flow-stats.

Extiende simple_switch_13 (ya validado) con un hilo que sondea las estadísticas
de flujo de OpenFlow y las EXPORTA a un archivo JSON-lines. Esto materializa la
decisión de diseño del §5.2 del handoff: el detector NO vive dentro de Ryu (que
corre sobre eventlet); Ryu solo publica eventos/stats y el pipeline los consume
desde afuera, en proceso separado.

Nota: en E1 las features del clasificador salen de la captura PCAP (Opción A);
esta exportación de stats documenta la arquitectura y da el artefacto de
"SDN reproducible" del objetivo 1, además de un canal de eventos alternativo.

Uso (venv ryu, Python 3.9):
    ryu-manager e1/controlador.py
"""
import json
import time
from pathlib import Path

from ryu.base import app_manager
from ryu.controller import ofp_event
from ryu.controller.handler import (CONFIG_DISPATCHER, MAIN_DISPATCHER,
                                     DEAD_DISPATCHER, set_ev_cls)
from ryu.lib import hub
from ryu.ofproto import ofproto_v1_3
from ryu.lib.packet import packet, ethernet, ether_types

SALIDA_STATS = Path("e1/salidas/ryu_flowstats.jsonl")
INTERVALO_SONDEO = 2  # segundos


class DetectorSwitch(app_manager.RyuApp):
    OFP_VERSIONS = [ofproto_v1_3.OFP_VERSION]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.mac_to_port = {}
        self.datapaths = {}
        SALIDA_STATS.parent.mkdir(parents=True, exist_ok=True)
        # truncar al iniciar
        SALIDA_STATS.write_text("")
        self.hilo_sondeo = hub.spawn(self._sondear)

    # --- switch de aprendizaje L2 (simple_switch_13) ---
    @set_ev_cls(ofp_event.EventOFPSwitchFeatures, CONFIG_DISPATCHER)
    def switch_features_handler(self, ev):
        dp = ev.msg.datapath
        ofp, parser = dp.ofproto, dp.ofproto_parser
        match = parser.OFPMatch()
        acciones = [parser.OFPActionOutput(ofp.OFPP_CONTROLLER,
                                           ofp.OFPCML_NO_BUFFER)]
        self._add_flow(dp, 0, match, acciones)

    def _add_flow(self, dp, prio, match, acciones):
        ofp, parser = dp.ofproto, dp.ofproto_parser
        inst = [parser.OFPInstructionActions(ofp.OFPIT_APPLY_ACTIONS, acciones)]
        dp.send_msg(parser.OFPFlowMod(datapath=dp, priority=prio,
                                      match=match, instructions=inst))

    @set_ev_cls(ofp_event.EventOFPPacketIn, MAIN_DISPATCHER)
    def packet_in_handler(self, ev):
        msg = ev.msg
        dp = msg.datapath
        ofp, parser = dp.ofproto, dp.ofproto_parser
        in_port = msg.match['in_port']
        pkt = packet.Packet(msg.data)
        eth = pkt.get_protocols(ethernet.ethernet)[0]
        if eth.ethertype == ether_types.ETH_TYPE_LLDP:
            return
        dst, src = eth.dst, eth.src
        dpid = dp.id
        self.mac_to_port.setdefault(dpid, {})
        self.mac_to_port[dpid][src] = in_port
        out_port = self.mac_to_port[dpid].get(dst, ofp.OFPP_FLOOD)
        acciones = [parser.OFPActionOutput(out_port)]
        if out_port != ofp.OFPP_FLOOD:
            match = parser.OFPMatch(in_port=in_port, eth_dst=dst, eth_src=src)
            self._add_flow(dp, 1, match, acciones)
        data = msg.data if msg.buffer_id == ofp.OFP_NO_BUFFER else None
        dp.send_msg(parser.OFPPacketOut(
            datapath=dp, buffer_id=msg.buffer_id, in_port=in_port,
            actions=acciones, data=data))

    # --- registro de datapaths para el sondeo de stats ---
    @set_ev_cls(ofp_event.EventOFPStateChange, [MAIN_DISPATCHER, DEAD_DISPATCHER])
    def _state_change(self, ev):
        dp = ev.datapath
        if ev.state == MAIN_DISPATCHER:
            self.datapaths[dp.id] = dp
        elif ev.state == DEAD_DISPATCHER and dp.id in self.datapaths:
            del self.datapaths[dp.id]

    def _sondear(self):
        while True:
            for dp in list(self.datapaths.values()):
                parser = dp.ofproto_parser
                dp.send_msg(parser.OFPFlowStatsRequest(dp))
            hub.sleep(INTERVALO_SONDEO)

    @set_ev_cls(ofp_event.EventOFPFlowStatsReply, MAIN_DISPATCHER)
    def _flow_stats_reply(self, ev):
        ts = time.time()
        registros = []
        for st in ev.msg.body:
            if st.priority == 0:
                continue
            registros.append({
                "t": ts, "dpid": ev.msg.datapath.id,
                "prioridad": st.priority,
                "paquetes": st.packet_count, "bytes": st.byte_count,
                "duracion_s": st.duration_sec,
                "match": {k: str(v) for k, v in st.match.items()},
            })
        if registros:
            with open(SALIDA_STATS, "a") as f:
                for r in registros:
                    f.write(json.dumps(r) + "\n")
