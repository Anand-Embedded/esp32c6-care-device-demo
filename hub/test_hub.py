import http.server
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from hub.eventq import EventQueue  # noqa: E402
from hub import uplink, bridge  # noqa: E402


class Tmp(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.dir.name, 'events.db')
        self.q = EventQueue(self.path)

    def tearDown(self):
        self.q.close()
        self.dir.cleanup()


class Server:
    """Fake device API: scripted statuses, records what arrived."""
    def __init__(self, script):
        self.script, self.got = list(script), []

    def post(self, idem, device, body):
        status = self.script.pop(0) if self.script else 200
        if status != -1:
            self.got.append((idem, device, json.loads(body), status))
        return status

    def delivered(self):
        seen, out = set(), []
        for idem, _, body, status in self.got:
            if 200 <= status < 300 and idem not in seen:
                seen.add(idem)
                out.append(body)
        return out


class Queue(Tmp):
    def test_order_and_persistence(self):
        for i in range(5):
            self.q.put('dev%d' % (i % 2), {'n': i})
        self.q.close()
        self.q = EventQueue(self.path)
        self.assertEqual([json.loads(r[3])['n'] for r in self.q.pending()], [0, 1, 2, 3, 4])

    def test_duplicate_key_ignored(self):
        self.q.put('tag', {'n': 1}, idem='k1')
        self.q.put('tag', {'n': 2}, idem='k1')
        self.assertEqual(self.q.count(), 1)
        self.assertEqual(json.loads(self.q.pending()[0][3]), {'n': 1})

    def test_prune_keeps_pending_and_dead(self):
        self.q.put('a', {}, now=100)
        self.q.put('b', {}, now=100)
        self.q.put('c', {}, now=100)
        rows = self.q.pending()
        self.q.mark_sent(rows[0][0])
        self.q.mark_dead(rows[1][0])
        self.q.prune(10, now=1000)
        self.assertEqual((self.q.count('sent'), self.q.count('dead'), self.q.count()), (0, 1, 1))

    def test_wal_and_sync(self):
        self.assertEqual(self.q.db.execute('PRAGMA journal_mode').fetchone()[0], 'wal')
        self.assertEqual(self.q.db.execute('PRAGMA synchronous').fetchone()[0], 2)   # FULL


class Uplink(Tmp):
    def test_network_drop_keeps_order(self):
        for i in range(4):
            self.q.put('sentinel', {'n': i})
        srv = Server([200, -1, -1, 503])            # one sent, then the link goes
        self.assertFalse(uplink.deliver(self.q, srv.post))
        self.assertFalse(uplink.deliver(self.q, srv.post))
        self.assertFalse(uplink.deliver(self.q, srv.post))
        self.assertEqual(self.q.count(), 3)
        self.assertTrue(uplink.deliver(self.q, srv.post))
        self.assertEqual([b['n'] for b in srv.delivered()], [0, 1, 2, 3])
        self.assertEqual(self.q.count(), 0)

    def test_backoff_restarts_after_success(self):
        self.q.put('x', {})
        slept, statuses = [], [-1, -1, -1, 200, -1]

        def post(idem, device, body):
            s = statuses.pop(0)
            if s == 200:
                self.q.put('x', {'n': 2})          # next event arrives while we are sending
            return s
        uplink.run(self.q, post, sleep=slept.append, loops=5)
        self.assertGreaterEqual(slept[2], 4.0)
        self.assertEqual(slept[3], 2.0)
        self.assertLessEqual(slept[4], 2.0)          # first failure after a success: short wait

    def test_bad_event_does_not_block(self):
        for i in range(3):
            self.q.put('pulse', {'n': i})
        srv = Server([200, 400, 200])
        self.assertTrue(uplink.deliver(self.q, srv.post))
        self.assertEqual(self.q.count('dead'), 1)
        self.assertEqual([b['n'] for b in srv.delivered()], [0, 2])

    def test_retryable_4xx_and_409(self):
        self.q.put('tag', {'n': 0})
        self.q.put('tag', {'n': 1})
        srv = Server([429])
        self.assertFalse(uplink.deliver(self.q, srv.post))
        self.assertEqual(self.q.count(), 2)
        srv = Server([409, 200])                    # API already had n=0
        self.assertTrue(uplink.deliver(self.q, srv.post))
        self.assertEqual(self.q.count('sent'), 2)

    def test_crash_after_server_got_it(self):
        """Killed between the POST and mark_sent: resent with the same key, API dedupes."""
        self.q.put('tag', {'help': 1})
        got = []

        def post_then_die(idem, device, body):
            got.append(idem)
            raise KeyboardInterrupt
        with self.assertRaises(KeyboardInterrupt):
            uplink.deliver(self.q, post_then_die)
        self.q.close()
        self.q = EventQueue(self.path)
        srv = Server([200])
        self.assertTrue(uplink.deliver(self.q, srv.post))
        self.assertEqual(srv.got[0][0], got[0])
        self.assertEqual(self.q.count(), 0)

    def test_backoff(self):
        self.assertEqual(uplink.next_delay(1, rnd=lambda: 1.0), 2.0)
        self.assertEqual(uplink.next_delay(3, rnd=lambda: 1.0), 8.0)
        self.assertEqual(uplink.next_delay(3, rnd=lambda: 0.0), 4.0)
        self.assertEqual(uplink.next_delay(20, rnd=lambda: 1.0), 300.0)

    def test_run_backs_off_then_recovers(self):
        self.q.put('x', {})
        slept = []
        srv = Server([-1, -1, 200])
        uplink.run(self.q, srv.post, sleep=slept.append, loops=3)
        self.assertEqual(len(slept), 3)
        self.assertTrue(1.0 <= slept[0] <= 2.0 and 2.0 <= slept[1] <= 4.0)
        self.assertEqual(slept[2], 2.0)             # idle poll after success
        self.assertEqual(self.q.count(), 0)


class HttpApi(Tmp):
    """Real http_post against a local fake API (plain HTTP; TLS is urllib's job)."""
    def test_headers_and_statuses(self):
        seen = []
        statuses = [503, 201]

        class H(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                n = int(self.headers['Content-Length'])
                seen.append((self.headers['Idempotency-Key'], self.headers['Authorization'],
                             json.loads(self.rfile.read(n))))
                self.send_response(statuses.pop(0))
                self.end_headers()

            def log_message(self, *a):
                pass

        srv = http.server.HTTPServer(('127.0.0.1', 0), H)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            post = uplink.http_post('http://127.0.0.1:%d/events' % srv.server_port, 'tok')
            self.q.put('sentinel', {'fall': True}, idem='abc')
            self.assertFalse(uplink.deliver(self.q, post))
            self.assertTrue(uplink.deliver(self.q, post))
            self.assertEqual(seen[0], ('abc', 'Bearer tok', {'fall': True}))
            self.assertEqual(seen[1][0], 'abc')
            dead = uplink.http_post('http://127.0.0.1:1/events', 'tok', timeout=2)
            self.assertEqual(dead('k', 'd', '{}'), -1)
        finally:
            srv.shutdown()
            srv.server_close()


class KillDashNine(unittest.TestCase):
    """A writer killed mid-stream leaves a consistent DB with every committed event."""
    def test_kill_during_writes(self):
        with tempfile.TemporaryDirectory() as d:
            db = os.path.join(d, 'e.db')
            code = ('import sys; sys.path.insert(0, %r)\n'
                    'from hub.eventq import EventQueue\n'
                    'q = EventQueue(%r)\n'
                    'i = 0\n'
                    'while True:\n'
                    '    q.put("tag", {"n": i}); i += 1\n'
                    '    print(i, flush=True)\n') % (str(ROOT), db)
            p = subprocess.Popen([sys.executable, '-c', code], stdout=subprocess.PIPE, text=True)
            last = 0
            deadline = time.time() + 20
            while last < 30 and time.time() < deadline:
                last = int(p.stdout.readline())
            p.kill()                                # TerminateProcess / SIGKILL
            p.wait()
            p.stdout.close()
            con = sqlite3.connect(db)
            self.assertEqual(con.execute('PRAGMA integrity_check').fetchone()[0], 'ok')
            ns = [json.loads(b)['n'] for (b,) in con.execute('SELECT body FROM events ORDER BY seq')]
            con.close()
            self.assertGreaterEqual(len(ns), last)  # everything acknowledged is there
            self.assertEqual(ns, list(range(len(ns))))


def pkt(kind, frm, pid, payload, ts=1000):
    return 'msh/ANZ/2/json/LongFast/!gw000001 ' + json.dumps(
        {'from': frm, 'id': pid, 'type': kind, 'payload': payload, 'sender': '!gw000001', 'timestamp': ts})


class Bridge(Tmp):
    def test_help_with_position(self):
        b = bridge.Bridge(self.q)
        self.assertIsNone(b.line(pkt('position', 0xA1B2C3D4, 1, {'latitude_i': -279876543, 'longitude_i': 1534123456})))
        ev = b.line(pkt('text', 0xA1B2C3D4, 2, {'text': ' help '}, ts=1010))
        self.assertEqual(ev, {'type': 'help', 'tag': '!a1b2c3d4', 'at': 1010,
                              'lat': -27.9876543, 'lon': 153.4123456, 'pos_at': 1000})
        self.assertEqual(self.q.count(), 1)

    def test_help_without_position(self):
        ev = bridge.Bridge(self.q).line(pkt('text', 5, 9, {'text': 'SOS'}))
        self.assertEqual(ev, {'type': 'help', 'tag': '!00000005', 'at': 1000})

    def test_same_packet_two_gateways(self):
        b = bridge.Bridge(self.q)
        b.line(pkt('text', 7, 42, {'text': 'HELP'}))
        b.line(pkt('text', 7, 42, {'text': 'HELP'}).replace('!gw000001', '!gw000002'))
        b.line(pkt('text', 7, 43, {'text': 'HELP'}))
        self.assertEqual(self.q.count(), 2)

    def test_ignored(self):
        b = bridge.Bridge(self.q)
        help_pkt = pkt('text', 1, 1, {'text': 'HELP'}).split(' ', 1)[1]
        for raw in ['msh/ANZ/2/e/LongFast/!gw ' + help_pkt, pkt('text', 1, 1, {'text': 'hello'}),
                    'msh/ANZ/2/json/x not-json', 'msh/ANZ/2/json/x {"type":"text"}',
                    pkt('position', 1, 2, {'altitude': 5}), pkt('position', 1, 3, {'latitude_i': 1}),
                    pkt('text', 1.5, 4, {'text': 'HELP'}), pkt('text', 1, 5, 'HELP'), '']:
            self.assertIsNone(b.line(raw), raw)
        self.assertEqual(self.q.count(), 0)
        self.assertEqual(b.pos, {})

    def test_ack_packet(self):
        self.assertEqual(bridge.ack_packet(0x10, 0xA1), {'from': 16, 'to': 161, 'channel': 0,
                                                       'type': 'sendtext', 'payload': 'Help is coming'})


if __name__ == '__main__':
    unittest.main()
