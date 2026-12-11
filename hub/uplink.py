"""Uplink worker: drains the event queue to the device API.

    python3 -m hub.uplink /var/lib/care/events.db
Env: CARE_API_URL, CARE_HUB_TOKEN
"""
import json
import os
import random
import sys
import time
import urllib.error
import urllib.request

from hub.eventq import EventQueue

RETRY = {408, 425, 429}         # 4xx that are worth retrying
BACKOFF_MAX = 300.0


def http_post(url, token, timeout=10):
    """Returns post(event) -> HTTP status, or -1 when the network is down."""
    def post(idem, device, body):
        req = urllib.request.Request(url, data=body.encode(), method='POST', headers={
            'Content-Type': 'application/json',
            'Authorization': 'Bearer ' + token,
            'Idempotency-Key': idem,
            'X-Device': device})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.status
        except urllib.error.HTTPError as e:
            return e.code
        except (urllib.error.URLError, OSError):
            return -1
    return post


def deliver(q, post):
    """Send pending events in order. Returns True when everything went, False to back off."""
    for seq, idem, device, body in q.pending():
        status = post(idem, device, body)
        if 200 <= status < 300 or status == 409:     # 409: API already has this key
            q.mark_sent(seq)
        elif 400 <= status < 500 and status not in RETRY:
            q.mark_dead(seq)                         # the event itself is bad, don't block the rest
        else:
            return False
    return True


def next_delay(failures, rnd=random.random):
    """Exponential backoff with jitter: 2, 4, 8 ... up to 5 minutes."""
    return min(BACKOFF_MAX, 2.0 ** failures) * (0.5 + rnd() / 2)


def run(q, post, sleep=time.sleep, idle=2.0, loops=None):
    failures = 0
    while loops is None or loops > 0:
        if deliver(q, post):
            failures = 0
            sleep(idle)
        else:
            failures += 1
            sleep(next_delay(failures))
        if loops is not None:
            loops -= 1


if __name__ == '__main__':
    run(EventQueue(sys.argv[1]), http_post(os.environ['CARE_API_URL'] + '/events', os.environ['CARE_HUB_TOKEN']))
