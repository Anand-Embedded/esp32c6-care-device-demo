"""Store-and-forward event queue for the hub.

Events are written to SQLite (WAL, synchronous=FULL) before anything else
happens, so a power cut or kill -9 never loses an accepted event. Delivery is
at-least-once: an event is marked sent only after the API said 2xx, and each
event carries an idempotency key so the API can drop the repeat.
"""
import json
import sqlite3
import time
import uuid

SCHEMA = """
CREATE TABLE IF NOT EXISTS events (
    seq      INTEGER PRIMARY KEY AUTOINCREMENT,
    idem     TEXT NOT NULL UNIQUE,
    device   TEXT NOT NULL,
    body     TEXT NOT NULL,
    created  REAL NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 0,
    state    TEXT NOT NULL DEFAULT 'pending'   -- pending | sent | dead
);
CREATE INDEX IF NOT EXISTS events_pending ON events(state, seq);
"""


class EventQueue:
    def __init__(self, path):
        self.db = sqlite3.connect(path, isolation_level=None, timeout=30)
        self.db.execute('PRAGMA journal_mode=WAL')
        self.db.execute('PRAGMA synchronous=FULL')
        self.db.executescript(SCHEMA)

    def close(self):
        self.db.close()

    def put(self, device, body, idem=None, now=None):
        """Store an event. Returns its idempotency key; a repeat key is ignored."""
        idem = idem or uuid.uuid4().hex
        self.db.execute('INSERT OR IGNORE INTO events(idem, device, body, created) VALUES (?,?,?,?)',
                        (idem, device, json.dumps(body, separators=(',', ':')), now or time.time()))
        return idem

    def pending(self, limit=50):
        """Oldest first. Uplink stops at the first failure, so per-device order holds."""
        return self.db.execute("SELECT seq, idem, device, body FROM events WHERE state='pending' "
                               'ORDER BY seq LIMIT ?', (limit,)).fetchall()

    def _set(self, seq, state):
        self.db.execute('UPDATE events SET state=?, attempts=attempts+1 WHERE seq=?', (state, seq))

    def mark_sent(self, seq):
        self._set(seq, 'sent')

    def mark_dead(self, seq):
        self._set(seq, 'dead')

    def count(self, state='pending'):
        return self.db.execute('SELECT COUNT(*) FROM events WHERE state=?', (state,)).fetchone()[0]

    def prune(self, older_than_s, now=None):
        """Drop delivered events; dead ones stay for a person to look at."""
        cut = (now or time.time()) - older_than_s
        self.db.execute("DELETE FROM events WHERE state='sent' AND created < ?", (cut,))
