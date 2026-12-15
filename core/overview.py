"""
What the Dashboard, Get started and Logs pages in Settings show. Plain functions, no window code,
so they can be tested and so the pages stay thin.

    ai_summary()         how many AIs are working right now, which answered last, calls today
    row_view(row)        one AI's state in words: (state, headline, detail)
    attention(results)   the few things that most need fixing (from the Doctor)
    coming_up()          the next scheduled tasks
    log_lines(kind,...)  the Logs page: activity, AI errors, coder traces, scheduled tasks
"""
from __future__ import annotations

import json
import time
from pathlib import Path

LOG_DIR = Path.home() / ".mira" / "logs"


def row_view(row: dict) -> tuple[str, str, str]:
    """(state, headline, detail) for one AI row of gemini.status(). state: alive / limited / dead / unknown."""
    pr = row.get("probe")
    fresh = bool(pr) and time.time() - pr.get("ts", 0) < 900
    if row["state"] == "cooling":
        reason, wait = row.get("reason", ""), row.get("wait", 0)
        if "quota" in reason or "limit" in reason:
            return "limited", "Limit reached", f"back in about {wait}s"
        if "reject" in reason or "key" in reason or "model id" in reason:
            raw = ((pr or {}).get("detail") or row.get("last_err") or "").lower()
            nice = ("model id not found: fix it under AI providers" if ("404" in raw or "not found" in raw or "not_found" in raw)
                    else "the key was rejected: check it under AI providers")
            return "dead", "Rejected", nice
        return "dead", "Not answering", f"{reason or 'no reply'}; trying again in {wait}s"
    if fresh:
        if pr["state"] == "alive":
            return "alive", "Working", f"replied in {pr['ms']} ms"
        if pr["state"] == "limited":
            return "limited", "Limit reached", pr["detail"][:90]
        d = pr["detail"].lower()
        nice = ("the key was rejected: check it under AI providers" if ("401" in d or "rejected" in d)
                else "model id not found: fix it under AI providers" if ("404" in d or "not found" in d or "not_found" in d)
                else pr["detail"][:90])
        return "dead", "Dead", nice
    if row.get("ok"):
        return "alive", "Working", f"last answer took {row.get('ms', 0)} ms"
    h = row.get("hist")                      # how it did in an earlier session (from the usage history)
    if h:
        age = time.time() - h["ts"]
        ago = f"{int(age // 3600)} h ago" if age >= 3600 else f"{max(1, int(age // 60))} min ago"
        if h["ok"] and age < 86400:
            return "alive", "Working", f"last answered {ago} ({h['ms']} ms)"
        if not h["ok"] and age < 3600:
            return "dead", "Failed lately", f"{ago}: {h['err'][:70] or 'no reply'}"
    return "unknown", "Not checked yet", "press Check all now"


def ai_summary() -> dict:
    from core import gemini, telemetry
    st = gemini.status()
    hist = telemetry.last_calls()
    rows = []
    for r in st["rows"]:
        state, head, detail = row_view(dict(r, hist=hist.get(r["rung"])))
        rows.append({"label": r["label"], "kind": r["kind"], "state": state, "headline": head, "detail": detail,
                     "ok": r["ok"], "fail": r["fail"]})
    working = sum(1 for r in rows if r["state"] == "alive")
    order = {"dead": 0, "limited": 1, "unknown": 2, "alive": 3}
    return {"working": working, "total": len(rows), "last": st["last_label"], "last_kind": st["last_kind"],
            "age": st["age"], "calls_today": telemetry.calls_today(),
            "rows": sorted(rows, key=lambda r: order[r["state"]])}


def attention(results: list, limit: int = 4) -> list:
    """The Doctor's results that need action, worst first."""
    rank = {"fail": 0, "warn": 1}
    return sorted((r for r in results if r["status"] in rank), key=lambda r: rank[r["status"]])[:limit]


def coming_up(n: int = 4) -> list:
    from core import scheduler
    rows = [r for r in scheduler.table() if r["enabled"] and r["next_text"] not in ("done", "paused")]
    rows.sort(key=lambda r: r.get("next_run") or "9")
    return [{"name": r["name"], "when": r["when"], "next": r["next_text"], "kind": r["kind"]} for r in rows[:n]]


# ── the Logs page ────────────────────────────────────────────────────────────
def activity_lines(n: int = 300) -> list[str]:
    from core import activity
    return [f"{r['t']}  {r['text']}" for r in activity.tail(n)]


def ai_error_lines(n: int = 150) -> list[str]:
    from core import telemetry
    out = []
    for r in telemetry.recent_errors(n):
        when = time.strftime("%d %b %H:%M:%S", time.localtime(r["ts"]))
        kind = " (health check)" if r["purpose"] == "probe" else f" ({r['purpose']})" if r["purpose"] else ""
        out.append(f"{when}  {r['label']}{kind}: {r['err'] or 'failed'}")
    return out or ["No AI has failed lately."]


def coder_lines(n: int = 150) -> list[str]:
    """Short summaries of the coder's traces. The prompts and replies (which can hold your code) are not shown."""
    out = []
    files = sorted(LOG_DIR.glob("coder_*.jsonl"))[-2:] if LOG_DIR.is_dir() else []
    for f in files:
        try:
            for line in f.read_text(encoding="utf-8", errors="replace").splitlines()[-n:]:
                rec = json.loads(line)
                skip = ("t", "kind", "prompt", "reply", "chars")
                bits = []
                for k, v in rec.items():
                    if k in skip:
                        continue
                    v = str(v).replace("\n", " ")
                    bits.append(f"{k}={v[:90]}")
                out.append(f"{rec.get('t', '')[5:19].replace('T', ' ')}  {rec.get('kind', '')}: " + "  ".join(bits))
        except Exception:
            continue
    return out[-n:] or ["The coder has not run yet."]


def schedule_lines() -> list[str]:
    from core import scheduler
    out = []
    for r in scheduler.table():
        last = (r.get("last_run") or "never")[:16].replace("T", " ")
        out.append(f"{r['name']}  [{r['when']}]  last: {last}  {r.get('last_status') or '-'}  "
                   f"{(r.get('last_result') or '')[:140]}")
    return out or ["No scheduled tasks."]


KINDS = {"activity": activity_lines, "errors": ai_error_lines, "coder": coder_lines, "schedule": lambda n=0: schedule_lines()}


def log_lines(kind: str, n: int = 200, filt: str = "") -> list[str]:
    """Lines for the Logs page; `filt` keeps only lines containing it (case-insensitive)."""
    lines = (KINDS.get(kind) or activity_lines)(n)
    f = (filt or "").strip().lower()
    return [l for l in lines if f in l.lower()] if f else lines
