"""
Scheduler: "every day at 8, ...", "every Monday, ...", "in 10 minutes, ...".

What it adds on top of the Reminder tool: the Reminder tool sets ONE alarm in the operating
system. This one keeps a list of tasks that repeat, and a task can DO something when its
time comes, not only show a message:

    remind   show / say a message
    ask      ask an AI a question (optionally with a fresh web search) and tell you the answer
    tests    run your project's tests and tell you if something broke
    agent    run an agent (core/agents.py): a daily digest, deep research, a watcher that remembers
             what it saw and only speaks when something changed, or the task helper

While Mira is open a background thread checks the list every 20 seconds (poll()). If Mira was
closed at the time, the task runs once when she starts again, provided it was due within the last
12 hours (a daily 8 AM task is not run at midnight for a missed morning; it just waits for 8 AM).

Storage is one readable file, ~/.mira/schedule.json. Times are the computer's local time.

Guard rails: at most 50 tasks; "every N minutes" is at least 5; an `ask` task that uses the AI
repeats at most every 15 minutes (so a task can never eat the whole free quota); a task that
fails is reported, never retried in a loop.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import threading
import uuid
from datetime import datetime, timedelta
from pathlib import Path

STORE = Path.home() / ".mira" / "schedule.json"
MAX_JOBS = 50
MIN_EVERY_MIN = 5
MIN_ASK_EVERY_MIN = 15
CATCH_UP_HOURS = 12
KINDS = ("remind", "ask", "tests", "agent")
_lock = threading.RLock()

_DAYNAMES = {
    "mon": 0, "monday": 0, "tue": 1, "tues": 1, "tuesday": 1, "wed": 2, "wednesday": 2,
    "thu": 3, "thur": 3, "thurs": 3, "thursday": 3, "fri": 4, "friday": 4,
    "sat": 5, "saturday": 5, "sun": 6, "sunday": 6,
    # Roman Urdu, as people say it
    "somwar": 0, "peer": 0, "mangal": 1, "budh": 2, "jumerat": 3, "jumeraat": 3,
    "juma": 4, "jumma": 4, "hafta": 5, "sanichar": 5, "itwar": 6, "itwaar": 6, "etwar": 6,
}
_DAY_SHORT = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]


# ── reading what people say ──────────────────────────────────────────────────
def _normalise(text: str) -> str:
    t = " " + text.lower().strip() + " "
    for a, b in ((" har roz ", " daily "), (" rozana ", " daily "), (" roz ", " daily "),
                 (" subah ", " morning "), (" shaam ", " evening "), (" raat ", " night "),
                 (" dopahar ", " noon "), (" baje ", " "), (" ko ", " "), (" mein ", " in "),
                 (" minute ", " minutes "), (" ghante ", " hours "), (" ghanta ", " hours "),
                 (" din ", " days ")):
        t = t.replace(a, b)
    return re.sub(r"\s+", " ", t).strip()


def _parse_time(t: str):
    """'8am', '8:30 pm', '20:30', 'noon', '8' -> (hour, minute) or None."""
    if re.search(r"\bnoon\b", t):
        return 12, 0
    if re.search(r"\bmidnight\b", t):
        return 0, 0
    m = re.search(r"\b(\d{1,2})(?::(\d{2}))?\s*(am|pm|a\.m\.|p\.m\.)?(?!\d)", t)
    if not m:
        return None
    h, mi, ap = int(m.group(1)), int(m.group(2) or 0), (m.group(3) or "").replace(".", "")
    if ap == "pm" and h < 12:
        h += 12
    if ap == "am" and h == 12:
        h = 0
    if h > 23 or mi > 59:
        return None
    return h, mi


def _time_in(t: str, default=None):
    """The time of day in `t`. Returns default if none is mentioned, or False if one is mentioned
    but cannot be read ('at 25:00')."""
    part = t
    m = re.search(r"\bat\s+(.+)$", t)
    if m:
        part = m.group(1)
    got = _parse_time(part)
    if got:
        h, mi = got
        explicit = re.search(r"(am|pm|a\.m\.|p\.m\.)\b|noon|midnight|\d:\d\d", part)
        if h < 12 and not explicit and re.search(r"\b(evening|night)\b", t):
            h += 12                                  # "shaam 6 baje" = 18:00
        return h, mi
    if m or re.search(r"\d", part):
        return False if (m and not any(w in t for w in ("morning", "evening", "night", "noon"))) else _name_time(t, default)
    return _name_time(t, default)


def _name_time(t: str, default):
    if "morning" in t:
        return 8, 0
    if "evening" in t:
        return 19, 0
    if "night" in t:
        return 21, 0
    if "noon" in t:
        return 12, 0
    return default


def parse_schedule(text: str, now: datetime | None = None):
    """Turn what a person says into a schedule dict, or None if it cannot be understood.

        {"type": "once",   "at": "2026-10-12T09:00:00"}
        {"type": "daily",  "time": "08:00"}
        {"type": "weekly", "days": [0, 2], "time": "18:30"}
        {"type": "every",  "minutes": 30}
    """
    now = now or datetime.now()
    t = _normalise(text or "")
    if not t:
        return None
    m = re.search(r"(\d{4})-(\d{2})-(\d{2})[ t]+(\d{1,2}):(\d{2})", t)
    if m:
        try:
            return {"type": "once", "at": datetime(*(int(x) for x in m.groups())).isoformat()}
        except ValueError:
            return None
    t = re.sub(r"^(\d+)\s*(minutes?|mins?|hours?|hrs?|days?) in$", r"in \1 \2", t)      # Urdu: "10 minute mein"
    m = re.match(r"^in (\d+)\s*(minutes?|mins?|hours?|hrs?|days?)$", t)
    if m:
        n, u = int(m.group(1)), m.group(2)
        delta = timedelta(minutes=n) if u.startswith("m") else timedelta(hours=n) if u.startswith("h") else timedelta(days=n)
        return {"type": "once", "at": (now + delta).replace(microsecond=0).isoformat()}
    m = re.search(r"\bevery (\d+)\s*(minutes?|mins?|hours?|hrs?)\b", t)
    if m:
        n = int(m.group(1)) * (1 if m.group(2).startswith("m") else 60)
        return {"type": "every", "minutes": max(1, n)} if n >= 1 else None
    if re.search(r"\bevery (hour|half hour)\b", t):
        return {"type": "every", "minutes": 30 if "half" in t else 60}
    words = re.findall(r"[a-z]+", t)
    days = sorted({_DAYNAMES[w] for w in words if w in _DAYNAMES})
    if re.search(r"\bweekdays?\b", t):
        days = [0, 1, 2, 3, 4]
    elif re.search(r"\bweekends?\b", t):
        days = [5, 6]
    if days and re.search(r"\b(every|weekly|each|on)\b|\bweek(days?|ends?)\b|^(" + "|".join(_DAYNAMES) + r")\b", t):
        hm = _time_in(t, (9, 0))
        if hm is False:
            return None
        return {"type": "weekly", "days": days, "time": f"{hm[0]:02d}:{hm[1]:02d}"}
    if re.search(r"\b(daily|every day|each day|everyday|every (morning|evening|night|noon))\b", t):
        hm = _time_in(t, (9, 0))
        if hm is False:
            return None
        return {"type": "daily", "time": f"{hm[0]:02d}:{hm[1]:02d}"}
    hm = _time_in(t)
    if hm and hm is not False and re.search(r"\b(tomorrow|today|tonight|at)\b|^\d", t):
        day = now.date() + timedelta(days=1 if "tomorrow" in t else 0)
        at = datetime(day.year, day.month, day.day, hm[0], hm[1])
        if at <= now and "tomorrow" not in t and "today" not in t:
            at += timedelta(days=1)                      # "at 8" said at 9 PM means tomorrow 8
        return {"type": "once", "at": at.isoformat()}
    return None


def describe(s: dict) -> str:
    """Human words for a schedule."""
    try:
        if s["type"] == "daily":
            return f"every day at {s['time']}"
        if s["type"] == "weekly":
            ds = [_DAY_SHORT[d] for d in s["days"]]
            if s["days"] == [0, 1, 2, 3, 4]:
                return f"every weekday at {s['time']}"
            return f"every {', '.join(ds)} at {s['time']}"
        if s["type"] == "every":
            n = s["minutes"]
            return f"every {n // 60} hour(s)" if n % 60 == 0 and n >= 60 else f"every {n} minutes"
        if s["type"] == "once":
            return "once, " + datetime.fromisoformat(s["at"]).strftime("%a %d %b at %H:%M")
    except Exception:
        pass
    return "?"


def next_run(s: dict, after: datetime, last_run: datetime | None = None):
    """The next moment strictly after `after` when the schedule fires (None: it never fires again)."""
    if s["type"] == "once":
        at = datetime.fromisoformat(s["at"])
        return at if (last_run is None) else None
    if s["type"] == "every":
        base = last_run or after
        return base + timedelta(minutes=s["minutes"])
    h, m = (int(x) for x in s["time"].split(":"))
    if s["type"] == "daily":
        c = after.replace(hour=h, minute=m, second=0, microsecond=0)
        return c if c > after else c + timedelta(days=1)
    if s["type"] == "weekly":
        for add in range(0, 9):
            d = after + timedelta(days=add)
            c = d.replace(hour=h, minute=m, second=0, microsecond=0)
            if c > after and c.weekday() in s["days"]:
                return c
    return None


def _when_text(dt: datetime | None, now: datetime) -> str:
    if dt is None:
        return "-"
    if dt.date() == now.date():
        return f"today {dt:%H:%M}"
    if dt.date() == (now + timedelta(days=1)).date():
        return f"tomorrow {dt:%H:%M}"
    return dt.strftime("%a %d %b %H:%M")


# ── the stored list ──────────────────────────────────────────────────────────
def _load() -> list:
    try:
        d = json.loads(STORE.read_text(encoding="utf-8"))
        return d if isinstance(d, list) else []
    except Exception:
        return []


def _save(jobs: list) -> None:
    STORE.parent.mkdir(parents=True, exist_ok=True)
    tmp = STORE.with_suffix(".tmp")
    tmp.write_text(json.dumps(jobs, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, STORE)                       # a crash never leaves a half-written file


def list_jobs() -> list:
    with _lock:
        return _load()


def add_job(kind: str, text: str, when: str, name: str = "", project: str = "",
            web: bool = False, speak: str = "", now: datetime | None = None,
            agent: str = "", params: dict | None = None, extra: dict | None = None):
    """-> (job, "") on success or (None, why not). `when` is plain words ('every day at 8am')."""
    now = now or datetime.now()
    kind = (kind or "remind").lower()
    if kind not in KINDS:
        return None, f"I can schedule: {', '.join(KINDS)}."
    spec = None
    if kind == "agent":
        from core import agents
        spec = agents.AGENTS.get((agent or "").lower())
        if not spec:
            return None, f"Which agent? I have: {', '.join(agents.AGENTS)}."
        if spec["needs_goal"] and not (text or "").strip():
            return None, {"research": "What should I research?", "watch": "What should I watch? A web address, a folder or a topic.",
                          "task": "What should the helper do?"}.get(agent.lower(), "What is the goal?")
    elif kind != "tests" and not (text or "").strip():
        return None, "What should I " + ("say" if kind == "remind" else "ask") + " at that time?"
    sched = parse_schedule(when, now)
    if sched is None:
        return None, ("I did not understand the time. Try: 'every day at 8am', 'every Monday 9:30', "
                      "'every 2 hours' or 'in 10 minutes'.")
    if sched["type"] == "every" and sched["minutes"] < MIN_EVERY_MIN:
        return None, f"The shortest repeat is every {MIN_EVERY_MIN} minutes."
    if kind == "ask" and sched["type"] == "every" and sched["minutes"] < MIN_ASK_EVERY_MIN:
        return None, f"A task that asks the AI can repeat at most every {MIN_ASK_EVERY_MIN} minutes."
    if spec and sched["type"] == "every" and sched["minutes"] < spec["min_minutes"]:
        return None, f"The {spec['title']} can repeat at most every {spec['min_minutes']} minutes."
    first = next_run(sched, now - timedelta(seconds=1) if sched["type"] == "once" else now)
    if first is None or (sched["type"] == "once" and first <= now - timedelta(seconds=1)):
        return None, "That time has already passed."
    with _lock:
        jobs = _load()
        if len(jobs) >= MAX_JOBS:
            return None, f"There are already {MAX_JOBS} tasks. Remove one first."
        label = (name or "").strip() or {"remind": (text or "")[:40], "ask": (text or "")[:40],
                                         "tests": "Run my tests",
                                         "agent": f"{spec['title']}: {(text or '')[:30]}".rstrip(": ") if spec else ""}[kind]
        job = {"id": uuid.uuid4().hex[:6], "name": label, "kind": kind, "text": (text or "").strip(),
               "project": (project or "").strip(), "web": bool(web), "schedule": sched,
               "agent": (agent or "").lower() if kind == "agent" else "", "params": dict(params or {}),
               "speak": speak or ("problems" if kind == "tests" else
                                  "changes" if (kind == "agent" and (agent or "").lower() == "watch") else "always"),
               "enabled": True, "created": now.isoformat(timespec="seconds"),
               "next_run": first.isoformat(timespec="seconds"), "last_run": None,
               "last_status": "", "last_result": ""}
        if extra:
            job.update({k: v for k, v in extra.items() if k not in job})      # e.g. {"preset": "daily_briefing"}
        jobs.append(job)
        _save(jobs)
    return job, ""


def _find(jobs: list, key: str):
    key = (key or "").strip().lower()
    for j in jobs:
        if j["id"] == key:
            return j
    hits = [j for j in jobs if key and key in j["name"].lower()]
    return hits[0] if len(hits) == 1 else None


def remove_job(key: str) -> str:
    with _lock:
        jobs = _load()
        j = _find(jobs, key)
        if not j:
            return ""
        _save([x for x in jobs if x["id"] != j["id"]])
        return j["name"]


def set_enabled(key: str, enabled: bool, now: datetime | None = None) -> str:
    now = now or datetime.now()
    with _lock:
        jobs = _load()
        j = _find(jobs, key)
        if not j:
            return ""
        j["enabled"] = bool(enabled)
        if enabled:
            nr = next_run(j["schedule"], now, None if j["schedule"]["type"] == "once" and not j["last_run"] else
                          datetime.fromisoformat(j["last_run"]) if j["last_run"] else None)
            j["next_run"] = nr.isoformat(timespec="seconds") if nr else None
        _save(jobs)
        return j["name"]


def table(now: datetime | None = None) -> list:
    """Rows for a screen or a spoken list."""
    now = now or datetime.now()
    out = []
    for j in list_jobs():
        nr = datetime.fromisoformat(j["next_run"]) if j.get("next_run") else None
        text = "done" if nr is None else "paused" if not j["enabled"] else _when_text(nr, now)
        out.append({**j, "when": describe(j["schedule"]), "next_text": text})
    return out


# ── doing the work ───────────────────────────────────────────────────────────
def _run_ask(job: dict):
    if job.get("web"):
        from actions import web_search
        out = str(web_search._search(job["text"]))[:900]
        return (True, out) if out.strip() else (False, "the web search found nothing")
    from core import gemini
    out = gemini.text(job["text"], tier=gemini.FAST, timeout_ms=60_000,
                      config={"system_instruction": "Answer in at most 3 short sentences, plain text, no lists."})
    return (True, out[:900]) if out else (False, "no AI answered (all of them are busy or down)")


def _run_tests(job: dict):
    from core import coder_tools as ct
    root = None
    try:
        import importlib
        coder = importlib.import_module("plugins.coder")
        root, err = coder._resolve_project(job.get("project", ""), "")
        compact, py = coder._compact, coder._project_python
    except Exception:
        compact, py = (lambda s: s[-1500:]), (lambda r: "python")
        p = Path(job.get("project", "") or ".").expanduser()
        root = p.resolve() if p.is_dir() else None
        err = "no project folder"
    if not root:
        return False, f"no project folder to test ({err})"
    cmd = ct.detect_test_command(root)
    if not cmd:
        return False, f"{root.name}: no tests found"
    if cmd.startswith("python -m pytest"):
        probe = subprocess.run(f'{py(root)} -c "import pytest"', shell=True, cwd=root, capture_output=True)
        cmd = (cmd if probe.returncode == 0 else "python -m unittest discover -q").replace("python", py(root), 1)
    elif cmd.startswith("python"):
        cmd = cmd.replace("python", py(root), 1)
    try:
        r = subprocess.run(cmd, shell=True, cwd=root, capture_output=True, text=True, errors="replace",
                           timeout=300, env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"))
    except subprocess.TimeoutExpired:
        return False, f"{root.name}: the tests did not finish in 5 minutes"
    tail = compact(f"{r.stdout}\n{r.stderr}".strip())
    if r.returncode == 0:
        return True, f"{root.name}: the tests pass"
    return False, f"{root.name}: the tests FAIL. " + " ".join(tail.strip().splitlines()[-6:])[:500]


def _run_agent(job: dict):
    from core import agents
    params = dict(job.get("params") or {})
    params.setdefault("goal", job.get("text", ""))
    params.setdefault("target", job.get("text", ""))
    if job.get("project"):
        params.setdefault("project", job["project"])
    res = agents.run_agent(job.get("agent", ""), params, {"job_id": job["id"]})
    return res.ok, res.text, res.notable


def _run(job: dict):
    """-> (ok, text, notable). Never raises. `notable` False means nothing worth interrupting you for."""
    try:
        if job["kind"] == "remind":
            return True, job["text"], True
        if job["kind"] == "ask":
            return (*_run_ask(job), True)
        if job["kind"] == "tests":
            return (*_run_tests(job), True)
        if job["kind"] == "agent":
            return _run_agent(job)
        return False, "unknown kind of task", True
    except Exception as e:
        return False, f"{type(e).__name__}: {str(e)[:120]}", True


def run_job(job: dict):
    """-> (ok, text). Never raises."""
    ok, text, _ = _run(job)
    return ok, text


def _record(job_id: str, ok: bool, text: str, now: datetime, advance: bool, missed: bool = False):
    with _lock:
        jobs = _load()
        for j in jobs:
            if j["id"] != job_id:
                continue
            j["last_run"] = now.isoformat(timespec="seconds")
            j["last_status"] = "missed" if missed else ("ok" if ok else "problem")
            j["last_result"] = text[:300]
            if advance:
                sched = j["schedule"]
                nr = next_run(sched, now, now)
                j["next_run"] = nr.isoformat(timespec="seconds") if nr else None
                if nr is None:
                    j["enabled"] = False             # a one-time task is done
        _save(jobs)


def due_jobs(now: datetime | None = None) -> list:
    now = now or datetime.now()
    return [j for j in list_jobs() if j["enabled"] and j.get("next_run")
            and datetime.fromisoformat(j["next_run"]) <= now]


def poll(deliver, now: datetime | None = None) -> list:
    """Run everything that is due and hand each result to deliver(job, text, ok).
    Called every 20 seconds by the app. Returns [(name, ok, text)]."""
    now = now or datetime.now()
    done = []
    for j in due_jobs(now):
        late = now - datetime.fromisoformat(j["next_run"])
        sched = j["schedule"]
        if sched["type"] != "every" and late > timedelta(hours=CATCH_UP_HOURS):
            # Mira was closed for too long: do not run a stale task, just move to the next time.
            _record(j["id"], True, f"skipped: Mira was closed at {j['next_run'][11:16]}", now, True, missed=True)
            continue
        ok, text, notable = _run(j)
        _record(j["id"], ok, text, now, True)
        try:
            deliver(dict(j, notable=notable), text, ok)
        except Exception:
            pass
        done.append((j["name"], ok, text))
    return done


def run_now(key: str, deliver=None, now: datetime | None = None):
    """Run one task right now without touching its schedule. -> (name, ok, text) or None."""
    now = now or datetime.now()
    with _lock:
        j = _find(_load(), key)
    if not j:
        return None
    ok, text, notable = _run(j)
    _record(j["id"], ok, text, now, False)
    if deliver:
        try:
            deliver(dict(j, notable=True), text, ok)
        except Exception:
            pass
    return j["name"], ok, text


def should_speak(job: dict, ok: bool) -> bool:
    mode = job.get("speak", "always")
    if mode == "changes":                          # a watcher: only when something changed (or it broke)
        return (not ok) or bool(job.get("notable", True))
    return mode == "always" or (mode == "problems" and not ok)


# ── wiring into the app ──────────────────────────────────────────────────────
def make_deliverer(log, speak, is_speaking=lambda: False, notify=None):
    """How a finished task reaches you: always written to the activity log and shown as a desktop
    notification; also spoken when Mira is connected and not already talking, unless the task is
    set to stay quiet (a passing test run does by default)."""
    def deliver(job: dict, text: str, ok: bool) -> None:
        log(f"SYS: {'⏰' if ok else '⚠'} {job['name']}: {text}")
        if notify:
            try:
                notify("Mira: " + job["name"], text[:200])
            except Exception:
                pass
        if should_speak(job, ok) and not is_speaking():
            try:
                speak(f"[Scheduled task '{job['name']}'] Tell the user this, briefly and naturally: {text[:400]}")
            except Exception:
                pass
    return deliver


def desktop_notify(title: str, message: str) -> None:
    """Best-effort desktop notification (plyer, as the Reminder tool uses); silent if unavailable."""
    try:
        from plyer import notification
        notification.notify(title=title, message=message, timeout=10)
    except Exception:
        pass


def start(deliver, interval: float = 20.0, first_delay: float = 20.0):
    """Start the background thread that runs due tasks. -> (thread, stop_event)."""
    import time as _t
    stop = threading.Event()

    def loop():
        if stop.wait(first_delay):                 # let the app finish starting; a missed task then runs once
            return
        while not stop.is_set():
            try:
                poll(deliver)
            except Exception as e:                 # the loop must never die
                print(f"[Scheduler] {type(e).__name__}: {e}")
            stop.wait(interval)
    th = threading.Thread(target=loop, daemon=True, name="mira-scheduler")
    th.start()
    return th, stop
