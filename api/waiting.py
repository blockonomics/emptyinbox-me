"""Holding a request open until something happens."""
import os
import threading
import time
from collections import Counter

from flask import has_request_context, request

from auth import client_ip, subnet_key
from config import db
from constants import (MAX_PAYMENT_WAITERS, MAX_WAITERS, MAX_WAITERS_PER_KEY,
                       MAX_WAITERS_PER_NETWORK)

POLL_SECONDS = 0.5

_lock = threading.Lock()
_waiting = Counter()


def threaded():
    """Whether other requests are served while one is held. See gunicorn.conf.py."""
    return os.getenv('THREADED_SERVER') == '1'


def wait_until(check, seconds, key, payment=False):
    """check() until it returns something truthy or `seconds` pass; the last
    result either way. With too many requests already waiting it is checked
    once, and the response says so in Retry-After: see `skipped`."""
    result = check()
    if result or seconds <= 0:
        return result
    pool = 'payment' if payment else 'mail'
    network = subnet_key(client_ip()) if has_request_context() else ''
    limits = {(pool,): MAX_PAYMENT_WAITERS if payment else MAX_WAITERS,
              (pool, 'key', key): MAX_WAITERS_PER_KEY,
              (pool, 'network', network): MAX_WAITERS_PER_NETWORK}
    with _lock:
        if not threaded() or any(_waiting[k] >= most for k, most in limits.items()):
            if has_request_context():
                # Not on `g`: auth_required gives its routes one of their own.
                request.environ['wait_skipped'] = True
            return result
        _waiting.update(limits.keys())
    try:
        deadline = time.monotonic() + seconds
        while not result and time.monotonic() < deadline:
            # Return the connection while asleep, or waiters drain the pool.
            db.session.remove()
            time.sleep(POLL_SECONDS)
            result = check()
        return result
    finally:
        with _lock:
            for k in limits:
                _waiting[k] -= 1
                if not _waiting[k]:
                    del _waiting[k]


def skipped():
    """Whether this request asked to wait and was answered at once instead."""
    return 'wait_skipped' in request.environ
