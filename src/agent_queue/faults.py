from __future__ import annotations
import os
import time
from .model import Retryable, Terminal

POINTS = {
    'after_claim': {'crash','pause','retry','invalid','db_disconnect'},
    'before_complete': {'crash','pause','retry','invalid','db_disconnect'},
    'after_prepare': {'crash','pause','db_disconnect'},
    'remote_response': {'lose_response'},
    'after_remote': {'crash','pause','db_disconnect'},
    'after_confirm': {'crash'},
}


def validate_fault(point,action,remaining):
    if action not in POINTS.get(point,set()) or not 1<=remaining<=20:
        raise ValueError('invalid fault point/action/count')


def apply(action, heartbeat, lease_seconds):
    if action=='crash':
        # Abrupt exit: no cleanup, no final acknowledgement, no finally blocks.
        os._exit(73)
    if action in ('pause','db_disconnect'):
        # Simulated process pause or loss of the queue connection. No heartbeat
        # or task DB traffic occurs during this window. Not a real network cut.
        heartbeat.stop()
        time.sleep(lease_seconds*2+1)
    elif action=='retry':
        raise Retryable('injected HTTP 429',delay=1)
    elif action=='invalid':
        raise Terminal('injected invalid agent output')
