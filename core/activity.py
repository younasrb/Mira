"""A short in-memory record of what Mira has been doing (the lines shown in her activity feed), so the
Logs page in Settings can show a longer, filterable copy. Never written to disk."""
from __future__ import annotations

import threading
import time
from collections import deque

_buf: deque = deque(maxlen=500)
_lock = threading.Lock()


def record(text: str) -> None:
    """Remember one activity line. Never raises: logging must not break whatever is being logged."""
    try:
        with _lock:
            _buf.append({"ts": time.time(), "t": time.strftime("%H:%M:%S"), "text": str(text)[:600]})
    except Exception:
        pass


def tail(n: int = 300) -> list[dict]:
    """The newest `n` lines, oldest first: [{ts, t, text}]."""
    with _lock:
        items = list(_buf)
    return items[-int(n):] if n else items
