"""
Telemetry: a small SQLite record of every AI call Mira makes.

Why: with several AIs behind one ladder you cannot tell by looking which one is
working, how fast it is, or whether a key has quietly stopped working. This keeps the
facts (never the text of what you asked): which AI, for which job, how long it took,
whether it worked, and why not. Three things use it:

  * the Usage table on the Health page (calls, success rate and speed per AI),
  * the "Smart" order, which tries the fastest, most reliable AI first (score()),
  * the Doctor, which warns when an AI has been failing.

Everything here is best-effort: a broken database must never break an AI call, so every
public function swallows its own errors.
"""
from __future__ import annotations

import sqlite3
import threading
import time
from pathlib import Path

DB_PATH = Path.home() / ".mira" / "telemetry.db"
KEEP_DAYS = 90
_lock = threading.Lock()
_ready: set[str] = set()

_SCHEMA = """
CREATE TABLE IF NOT EXISTS calls (
    ts REAL NOT NULL, rung TEXT NOT NULL, label TEXT, kind TEXT, tier TEXT, purpose TEXT,
    ok INTEGER NOT NULL, ms INTEGER, chars_in INTEGER, chars_out INTEGER, err TEXT);
CREATE INDEX IF NOT EXISTS calls_ts ON calls(ts);
CREATE INDEX IF NOT EXISTS calls_rung ON calls(rung, ts);
CREATE TABLE IF NOT EXISTS redactions (ts REAL NOT NULL, label TEXT NOT NULL, n INTEGER NOT NULL);
"""


def _connect() -> sqlite3.Connection:
    path = str(DB_PATH)
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path, timeout=5, check_same_thread=False)
    if path not in _ready:
        con.executescript(_SCHEMA)
        con.execute("DELETE FROM calls WHERE ts < ?", (time.time() - KEEP_DAYS * 86400,))
        con.execute("DELETE FROM redactions WHERE ts < ?", (time.time() - KEEP_DAYS * 86400,))
        con.commit()
        _ready.add(path)
    return con


def record(rung: str, label: str, kind: str, tier: str, purpose: str, ok: bool, ms: int,
           chars_in: int = 0, chars_out: int = 0, err: str = "") -> None:
    try:
        with _lock:
            con = _connect()
            con.execute("INSERT INTO calls VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                        (time.time(), rung, label, kind, tier, purpose, 1 if ok else 0,
                         int(ms), int(chars_in), int(chars_out), (err or "")[:200]))
            con.commit()
            con.close()
    except Exception:
        pass


def record_redactions(counts: dict) -> None:
    """Only the KIND and NUMBER of things hidden is kept, never the hidden text."""
    if not counts:
        return
    try:
        with _lock:
            con = _connect()
            now = time.time()
            con.executemany("INSERT INTO redactions VALUES (?,?,?)",
                            [(now, k, int(v)) for k, v in counts.items() if v])
            con.commit()
            con.close()
    except Exception:
        pass


def summary(days: int = 7) -> list[dict]:
    """One row per AI over the last `days` days: calls, ok, success %, average ms, last used.
    Health probes are not counted as work."""
    try:
        with _lock:
            con = _connect()
            rows = con.execute(
                "SELECT rung, MAX(label), MAX(kind), COUNT(*), SUM(ok), "
                "AVG(CASE WHEN ok=1 THEN ms END), MAX(ts), "
                "(SELECT err FROM calls c2 WHERE c2.rung = c.rung AND c2.ok = 0 "
                "   AND c2.purpose != 'probe' ORDER BY ts DESC LIMIT 1) "
                "FROM calls c WHERE ts > ? AND purpose != 'probe' GROUP BY rung ORDER BY COUNT(*) DESC",
                (time.time() - days * 86400,)).fetchall()
            con.close()
    except Exception:
        return []
    return [{"rung": r[0], "label": r[1] or r[0], "kind": r[2] or "", "calls": r[3], "ok": r[4] or 0,
             "fail": r[3] - (r[4] or 0), "success": (r[4] or 0) / r[3] if r[3] else 0.0,
             "avg_ms": int(r[5]) if r[5] else 0, "last_ts": r[6], "last_err": r[7] or ""} for r in rows]


def daily(days: int = 7) -> list[dict]:
    """Calls per day, oldest first (for a small chart): [{day: 'YYYY-MM-DD', calls, ok}]."""
    try:
        with _lock:
            con = _connect()
            rows = con.execute(
                "SELECT date(ts, 'unixepoch', 'localtime'), COUNT(*), SUM(ok) FROM calls "
                "WHERE ts > ? AND purpose != 'probe' GROUP BY 1 ORDER BY 1",
                (time.time() - days * 86400,)).fetchall()
            con.close()
        return [{"day": d, "calls": n, "ok": o or 0} for d, n, o in rows]
    except Exception:
        return []


def redaction_summary(days: int = 7) -> dict:
    try:
        with _lock:
            con = _connect()
            rows = con.execute("SELECT label, SUM(n) FROM redactions WHERE ts > ? GROUP BY label",
                               (time.time() - days * 86400,)).fetchall()
            con.close()
        return {k: int(v) for k, v in rows}
    except Exception:
        return {}


def recent_failures(hours: int = 24, min_count: int = 3) -> list[dict]:
    """AIs that failed at least `min_count` times lately and have not succeeded since their last failure."""
    out = []
    for r in summary(days=max(1, hours // 24 or 1)):
        if r["fail"] >= min_count and r["success"] < 0.5:
            out.append(r)
    return out


def score(rung: str, window: int = 40) -> tuple[int, float]:
    """(number of recent calls, score 0..1) for the Smart order. Score = reliability, discounted by
    slowness. Few samples give a neutral 0.5 so a new AI still gets tried."""
    try:
        with _lock:
            con = _connect()
            rows = con.execute("SELECT ok, ms FROM calls WHERE rung = ? AND purpose != 'probe' "
                               "ORDER BY ts DESC LIMIT ?", (rung, window)).fetchall()
            con.close()
    except Exception:
        return 0, 0.5
    n = len(rows)
    if n < 3:
        return n, 0.5
    rel = (sum(o for o, _ in rows) + 1) / (n + 2)               # Laplace-smoothed success rate
    oks = [m for o, m in rows if o and m]
    avg = sum(oks) / len(oks) if oks else 4000
    return n, rel / (1 + avg / 3000.0)


def last_calls() -> dict:
    """{rung: {ok, ts, ms, err}} for the most recent real (non-probe) call of each AI. This is what lets
    the Dashboard say 'working' right after Mira starts, from yesterday's calls."""
    try:
        with _lock:
            con = _connect()
            rows = con.execute(
                "SELECT rung, ok, ts, ms, err FROM calls c WHERE purpose != 'probe' AND ts = "
                "(SELECT MAX(ts) FROM calls c2 WHERE c2.rung = c.rung AND c2.purpose != 'probe')").fetchall()
            con.close()
        return {r[0]: {"ok": bool(r[1]), "ts": r[2], "ms": r[3] or 0, "err": r[4] or ""} for r in rows}
    except Exception:
        return {}


def recent_errors(n: int = 100) -> list[dict]:
    """The latest failed calls, newest first: [{ts, label, purpose, err}] (probes included, marked)."""
    try:
        with _lock:
            con = _connect()
            rows = con.execute("SELECT ts, label, purpose, err FROM calls WHERE ok = 0 "
                               "ORDER BY ts DESC LIMIT ?", (int(n),)).fetchall()
            con.close()
        return [{"ts": r[0], "label": r[1] or "?", "purpose": r[2] or "", "err": r[3] or ""} for r in rows]
    except Exception:
        return []


def calls_today() -> int:
    try:
        with _lock:
            con = _connect()
            n = con.execute("SELECT COUNT(*) FROM calls WHERE ts > ? AND purpose != 'probe'",
                            (time.time() - 86400,)).fetchone()[0]
            con.close()
        return int(n)
    except Exception:
        return 0


def clear() -> None:
    try:
        with _lock:
            con = _connect()
            con.execute("DELETE FROM calls")
            con.execute("DELETE FROM redactions")
            con.commit()
            con.close()
    except Exception:
        pass
