"""Holding a request open until something happens."""
import threading
import time
from collections import Counter

from config import db
from constants import MAX_WAITERS, MAX_WAITERS_PER_KEY

POLL_SECONDS = 0.5

_lock = threading.Lock()
_waiting = Counter()


def wait_until(check, seconds, key):
    """check() until it returns something truthy or `seconds` pass; the last
    result either way. With too many requests already waiting it is checked
    once, so a caller must be ready for an early empty answer."""
    result = check()
    if result or seconds <= 0:
        return result
    with _lock:
        if _waiting.total() >= MAX_WAITERS or _waiting[key] >= MAX_WAITERS_PER_KEY:
            return result
        _waiting[key] += 1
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
            _waiting[key] -= 1
            if not _waiting[key]:
                del _waiting[key]
