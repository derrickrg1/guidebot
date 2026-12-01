"""Updates the search index on its own after documents are approved (Derrick, 2026-12-01: "it does that automatically
when a document is approved, or at least that session if approving multiple").

Each approval (re)starts a quiet timer; when DELAY seconds pass with no new approval, one index update runs for the
whole batch, inside the server (sync_index takes the indexer's lock, so an Update index click at the same time waits
its turn). The admin Index tab shows what's pending and how the last run went.
"""
import threading
import time

DELAY = 120   # seconds of no new approvals before the batch is indexed

_lock = threading.Lock()
_timer: threading.Timer | None = None
_state = {"pending": [], "due": None, "running": False, "last": None}


def _job(log):   # replaced by the server: sync_index + reset the retriever
    raise RuntimeError("auto_index.job not set")


job = _job


def schedule(what: str, delay: float | None = None) -> dict:
    """An approval happened; index once the approvals stop for `delay` seconds."""
    global _timer
    delay = DELAY if delay is None else delay
    with _lock:
        if _timer:
            _timer.cancel()
        if what not in _state["pending"]:
            _state["pending"].append(what)
        _state["due"] = time.time() + delay
        _timer = threading.Timer(delay, _run)
        _timer.daemon = True
        _timer.start()
        return status()


def _run():
    global _timer
    with _lock:
        batch, _state["pending"], _state["due"], _timer = _state["pending"], [], None, None
        _state["running"] = True
    lines, err = [], None
    try:
        job(lines.append)
    except Exception as e:   # the next approval or a manual Update index tries again
        err = str(e)
    with _lock:
        _state["running"] = False
        _state["last"] = {"at": time.time(), "docs": batch, "error": err,
                          "log": [ln for ln in lines if "exact copy of" not in ln]}


def status() -> dict:
    return {k: (list(v) if isinstance(v, list) else v) for k, v in _state.items()}
