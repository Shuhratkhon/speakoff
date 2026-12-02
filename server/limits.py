"""Simple in-memory limits against guessing (sign-in, codes). One server process, so memory is enough;
the counts start again after a restart (critical launch fix, 2026-12-01)."""
import threading
import time

_HITS = {}
_LOCK = threading.Lock()


def _recent(key, window):
    now = time.time()
    hits = [t for t in _HITS.get(key, []) if now - t < window]
    _HITS[key] = hits
    return hits


def blocked(key, limit, window):
    """Seconds to wait if `key` already had `limit` events in the last `window` seconds, else 0."""
    with _LOCK:
        hits = _recent(key, window)
        return int(window - (time.time() - hits[0])) + 1 if len(hits) >= limit else 0


def hit(key):
    with _LOCK:
        _HITS.setdefault(key, []).append(time.time())


def clear(key):
    with _LOCK:
        _HITS.pop(key, None)
