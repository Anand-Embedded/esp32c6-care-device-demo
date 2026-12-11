"""Meshtastic -> event queue bridge.

The hub's LoRa gateway publishes Meshtastic packets as JSON over MQTT
(channel "JSON output" on). mosquitto_sub feeds us one "topic payload" line
per packet:

    mosquitto_sub -v -t 'msh/+/2/json/#' | python3 -m hub.bridge /var/lib/care/events.db

A text "HELP" from a Tag becomes a help event with the Tag's last known
position. The same packet heard by two gateways has the same (from, id), so
it is queued once.
"""
import json
import sys
import time

from hub.eventq import EventQueue

HELP_WORDS = {'HELP', 'SOS'}


class Bridge:
    def __init__(self, q):
        self.q = q
        self.pos = {}           # node -> (lat, lon, time)

    def line(self, raw):
        """Handle one 'topic payload' line. Returns the queued event or None."""
        topic, _, payload = raw.strip().partition(' ')
        if '/json/' not in topic:
            return None
        try:
            pkt = json.loads(payload)
            node = '!%08x' % pkt['from']       # 'sender' is the gateway, 'from' is the Tag
            kind, data = pkt['type'], pkt.get('payload') or {}
        except (ValueError, KeyError, TypeError):
            return None

        if kind == 'position' and isinstance(data, dict) and {'latitude_i', 'longitude_i'} <= data.keys():
            self.pos[node] = (data['latitude_i'] / 1e7, data['longitude_i'] / 1e7,
                              pkt.get('timestamp', time.time()))
            return None
        if kind == 'text' and isinstance(data, dict) and str(data.get('text', '')).strip().upper() in HELP_WORDS:
            ev = {'type': 'help', 'tag': node, 'at': pkt.get('timestamp', time.time())}
            if node in self.pos:
                ev['lat'], ev['lon'], ev['pos_at'] = self.pos[node]
            self.q.put(node, ev, idem='mesh-%s-%s' % (pkt['from'], pkt.get('id')))
            return ev
        return None


def ack_packet(gateway, node, text='Help is coming'):
    """Downlink to the Tag when a care worker picks the call up (publish to msh/<region>/2/json/mqtt/)."""
    return {'from': gateway, 'to': node, 'channel': 0, 'type': 'sendtext', 'payload': text}


if __name__ == '__main__':
    b = Bridge(EventQueue(sys.argv[1]))
    for raw in sys.stdin:
        b.line(raw)
