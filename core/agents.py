"""
Agents: helpers that do a whole job, not one step.

    digest    a spoken daily briefing (today's tasks, news on your topics, the weather)
    research  searches the web in several rounds, reads the best pages, writes a report in which
              every claim carries a source number, and saves it as a file
    watch     keeps an eye on a web page, a folder or a news topic, REMEMBERS what it saw last time
              and only speaks up when something changed
    task      a general helper that thinks, picks one of a few SAFE tools (search, news, read a page,
              read a project file, run project tests), looks at the result and decides the next step

Three ways to use them: on demand (say it, or the Agents page), on a schedule (the scheduler can
run any agent: "every morning give me a digest"), and always-on (a watch agent scheduled every few
minutes, with memory, for as long as Mira is open).

Built for small models: Python runs the plan and the tools, and the model is asked for one small
thing at a time (a list of queries, a report from numbered sources, a final answer). Nothing
here writes outside its own report/state folders, deletes, installs or runs shell commands, so an
agent can run unattended. `task` only reads.
"""
from __future__ import annotations

import difflib
import hashlib
import json
import os
import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

STATE_DIR = Path.home() / ".mira" / "agents"
REPORT_DIR = Path.home() / "Documents" / "Mira" / "Research"


@dataclass
class Result:
    ok: bool
    text: str
    notable: bool = True                 # False = nothing worth interrupting you for (e.g. "no change")
    files: list = field(default_factory=list)


def _progress(ctx: dict, msg: str) -> None:
    fn = (ctx or {}).get("progress")
    if callable(fn):
        try:
            fn(msg)
        except Exception:
            pass


def _list(v) -> list[str]:
    if isinstance(v, (list, tuple)):
        return [str(x).strip() for x in v if str(x).strip()]
    return [x.strip() for x in re.split(r"[;,\n]", str(v or "")) if x.strip()]


def _clean_lines(text: str) -> list[str]:
    out = []
    for l in (text or "").splitlines():
        l = re.sub(r"^\s*(?:[-*•]|\d+[.)])\s*", "", l).strip().strip('"')
        if 3 <= len(l) <= 160 and l.lower() not in [x.lower() for x in out]:
            out.append(l)
    return out


def _slug(text: str, n: int = 40) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return (s[:n].strip("-")) or "report"


def _state_path(key: str) -> Path:
    return STATE_DIR / f"{re.sub(r'[^A-Za-z0-9_.-]', '_', key)[:80]}.json"


def load_state(key: str) -> dict:
    try:
        d = json.loads(_state_path(key).read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def save_state(key: str, data: dict) -> None:
    try:
        STATE_DIR.mkdir(parents=True, exist_ok=True)
        tmp = _state_path(key).with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, _state_path(key))
    except Exception:
        pass


# ── digest ───────────────────────────────────────────────────────────────────
def agent_digest(p: dict, ctx: dict, tools) -> Result:
    city = str(p.get("city") or "").strip()
    topics = _list(p.get("topics"))
    sections = _list(p.get("sections")) or ["schedule", "news", "weather"]
    facts: list[str] = []
    if "schedule" in sections:
        try:
            from core import scheduler
            rows = scheduler.table()
            today = [f"{r['name']} ({r['next_text']})" for r in rows
                     if r["enabled"] and r["next_text"].startswith("today")]
            bad = [f"{r['name']}: {r['last_result'][:80]}" for r in rows
                   if r["enabled"] and r.get("last_status") == "problem"]
            if today:
                facts.append("Tasks scheduled for today: " + "; ".join(today[:6]) + ".")
            if bad:
                facts.append("Tasks whose last run had a problem: " + "; ".join(bad[:3]) + ".")
        except Exception:
            pass
    if "news" in sections:
        for t in topics[:3]:
            _progress(ctx, f"news: {t}")
            items = tools.news(t, 4)
            if items:
                facts.append(f"News about {t}: " + "; ".join(i["title"] for i in items[:4]) + ".")
    if "weather" in sections and city:
        _progress(ctx, f"weather: {city}")
        res = tools.search(f"weather in {city} today", 3)
        if res and res[0].get("snippet"):
            facts.append(f"Weather in {city}: {res[0]['snippet'][:260]}")
    if not facts:
        return Result(False, "There was nothing to put in a briefing yet. Tell me your city and the topics you follow.")
    hour = datetime.now().hour
    greet = "Good morning" if hour < 12 else "Good afternoon" if hour < 18 else "Good evening"
    _progress(ctx, "writing the briefing")
    text = tools.ask(f"Write a friendly spoken briefing for the user, starting with '{greet}, Sir.' "
                     "Use 4 to 7 short sentences and ONLY these facts. Do not invent anything.\n\n" + "\n".join(facts),
                     system="You write short spoken briefings in plain text, no lists.")
    if not text:
        text = f"{greet}, Sir. " + " ".join(facts)
    return Result(True, text.strip()[:1200])


# ── research ─────────────────────────────────────────────────────────────────
_CITE = re.compile(r"\[(\d{1,2})\]")


def _fix_citations(body: str, n_sources: int) -> tuple[str, set]:
    """Drop any [k] that does not point at a real source (a model sometimes invents numbers)."""
    cited = set()

    def one(m):
        k = int(m.group(1))
        if 1 <= k <= n_sources:
            cited.add(k)
            return m.group(0)
        return ""
    return _CITE.sub(one, body), cited


def agent_research(p: dict, ctx: dict, tools) -> Result:
    question = str(p.get("goal") or p.get("question") or "").strip()
    if not question:
        return Result(False, "What should I research?")
    depth = max(2, min(6, int(p.get("depth") or 4)))
    _progress(ctx, "planning the searches")
    raw = tools.ask(f"List {depth} different web search queries, one per line and nothing else, that together "
                    f"would answer this well:\n{question}", system="Reply with only the queries, one per line.")
    queries = _clean_lines(raw)[:depth] or [question]
    sources: list[dict] = []
    seen: set[str] = set()
    for q in queries:
        _progress(ctx, f"searching: {q}")
        for r in tools.search(q, 5):
            key = r.get("url") or (r.get("snippet") or "")[:60]
            if key and key not in seen:
                seen.add(key)
                sources.append(r)
    sources = sources[:12]
    if not sources:
        return Result(False, "I could not find anything on the web for that.")
    pages: dict[int, str] = {}
    for i, s in enumerate(sources[:3]):                       # read the best few pages, not only the snippets
        if s.get("url"):
            _progress(ctx, f"reading: {re.sub(r'^https?://', '', s['url'])[:50]}")
            got = tools.fetch(s["url"], 2500)
            if got.get("ok") and got.get("text"):
                pages[i] = got["text"]
    numbered, used = [], 0
    for i, s in enumerate(sources):
        body = pages.get(i) or s.get("snippet") or ""
        block = f"[{i + 1}] {s.get('title', '')} ({s.get('url') or 'no link'})\n{body[:2500]}"
        if used + len(block) > 14000:
            break
        numbered.append(block)
        used += len(block)
    _progress(ctx, "writing the report")
    report = tools.ask(
        f"Question: {question}\n\nSources:\n" + "\n\n".join(numbered) +
        "\n\nWrite first ONE line starting with SUMMARY: (two sentences that answer the question). Then a short "
        "report in plain markdown with the headings ## Short answer, ## Key points (bullets) and ## What is uncertain. "
        "Use ONLY the sources above. After every claim put its source number in square brackets, like [2]. "
        "Never invent a source or a fact.", system="You write careful, cited research notes.")
    if not report:
        return Result(False, "No AI answered while I was writing the report.")
    m = re.search(r"(?im)^\s*SUMMARY\s*:\s*(.+)$", report)
    summary = m.group(1).strip() if m else ""
    body = re.sub(r"(?im)^\s*SUMMARY\s*:.*$", "", report).strip()
    body, cited = _fix_citations(body, len(sources))
    if not summary:
        summary = " ".join(re.split(r"(?<=[.!?])\s+", re.sub(r"[#*>\[\]\d]", "", body).strip())[:2])[:300]
    summary, _ = _fix_citations(summary, len(sources))
    note = "" if cited else "\n\n> Note: no source numbers were given in this report, so treat it with care.\n"
    src_md = "\n".join(f"{i + 1}. {s.get('title') or 'Source'}" + (f" - {s['url']}" if s.get("url") else "")
                       for i, s in enumerate(sources))
    stamp = datetime.now().strftime("%Y-%m-%d_%H%M")
    md = f"# {question}\n\n*Researched by Mira on {stamp.replace('_', ' ')}*\n\n{body}{note}\n\n## Sources\n\n{src_md}\n"
    path = ""
    try:
        REPORT_DIR.mkdir(parents=True, exist_ok=True)
        f = REPORT_DIR / f"{stamp}_{_slug(question)}.md"
        f.write_text(md, encoding="utf-8")
        path = str(f)
    except Exception:
        pass
    text = summary + (f" The full report with {len(sources)} sources is saved: {path}" if path else "")
    return Result(True, text, files=[path] if path else [])


# ── watch (always-on, with memory) ───────────────────────────────────────────
def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def agent_watch(p: dict, ctx: dict, tools) -> Result:
    target = str(p.get("target") or p.get("goal") or "").strip()
    if not target:
        return Result(False, "What should I watch? Give a web address, a folder, or a news topic.", notable=True)
    key = (ctx or {}).get("job_id") or "watch_" + hashlib.sha1(target.encode()).hexdigest()[:10]
    st = load_state(key)
    first = not st
    if target.startswith(("http://", "https://")):
        _progress(ctx, f"watching the page {target[:50]}")
        got = tools.fetch(target, 20000)
        if not got.get("ok"):
            return Result(False, f"I could not open {target} ({got.get('error')}).", notable=True)
        text = got["text"]
        digest = hashlib.sha1(_norm(text).encode()).hexdigest()
        old = st.get("text", "")
        save_state(key, {"kind": "url", "target": target, "hash": digest, "text": text[:20000]})
        if first:
            return Result(True, f"Now watching {got.get('title') or target}. I will tell you when it changes.", notable=False)
        if digest == st.get("hash"):
            return Result(True, "No change.", notable=False)
        diff = [l for l in difflib.unified_diff(old.splitlines(), text.splitlines(), lineterm="", n=0)
                if l[:1] in "+-" and not l.startswith(("+++", "---"))]
        changed = "\n".join(diff[:40])[:2500]
        said = tools.ask("A web page changed. Here are the changed lines (+ added, - removed). Say in two short "
                         "sentences what changed, in plain words.\n\n" + changed,
                         system="You explain changes briefly.") if changed else ""
        return Result(True, f"{got.get('title') or target} changed. " + (said or f"{len(diff)} lines are different."))
    path = Path(target).expanduser()
    if path.is_dir():
        _progress(ctx, f"watching the folder {path.name}")
        snap = {}
        for dp, dn, fn in os.walk(path):
            dn[:] = [d for d in dn if not d.startswith(".") and d not in ("node_modules", "__pycache__")]
            for f in fn:
                if f.startswith(".") or f.endswith((".tmp", ".part", ".crdownload")):
                    continue
                fp = Path(dp) / f
                try:
                    s = fp.stat()
                    snap[str(fp.relative_to(path))] = [s.st_size, int(s.st_mtime)]
                except OSError:
                    continue
        old = st.get("files") or {}
        save_state(key, {"kind": "folder", "target": target, "files": snap})
        if first:
            return Result(True, f"Now watching the folder {path.name} ({len(snap)} files).", notable=False)
        new = sorted(set(snap) - set(old))
        gone = sorted(set(old) - set(snap))
        mod = sorted(k for k in snap if k in old and snap[k] != old[k])
        if not (new or gone or mod):
            return Result(True, "No change.", notable=False)
        bits = []
        if new:
            bits.append(f"{len(new)} new: " + ", ".join(new[:4]) + ("..." if len(new) > 4 else ""))
        if mod:
            bits.append(f"{len(mod)} changed: " + ", ".join(mod[:3]) + ("..." if len(mod) > 3 else ""))
        if gone:
            bits.append(f"{len(gone)} removed: " + ", ".join(gone[:3]) + ("..." if len(gone) > 3 else ""))
        return Result(True, f"In {path.name}: " + "; ".join(bits) + ".")
    # a news topic
    _progress(ctx, f"watching the news about {target}")
    items = tools.news(target, 8)
    seen = set(st.get("seen") or [])
    keyed = {(i.get("url") or i["title"]): i["title"] for i in items}
    save_state(key, {"kind": "topic", "target": target, "seen": sorted(seen | set(keyed))[-200:]})
    if first:
        return Result(True, f"Now watching the news about {target}. I will tell you about new stories.", notable=False)
    fresh = [t for k, t in keyed.items() if k not in seen]
    if not fresh:
        return Result(True, "No new stories.", notable=False)
    said = tools.ask("These are NEW news headlines. Say in two short sentences what is new.\n\n"
                     + "\n".join(fresh[:6]), system="You summarise headlines briefly.")
    return Result(True, f"New about {target}: " + (said or "; ".join(fresh[:3]) + "."))


# ── task: a careful tool-using helper ────────────────────────────────────────
TASK_SYSTEM = """You help the user by using tools, one step at a time. Reply with EXACTLY one of these two forms and nothing else.

To use a tool:
ACTION: <tool>
INPUT: <text for the tool>

When you know the answer:
FINAL: <the answer, in a few short sentences>

Tools:
  search   INPUT is a web search query (returns titles, links and snippets)
  news     INPUT is a topic (returns recent headlines)
  fetch    INPUT is a web address (returns the text of that page)
  read     INPUT is a file path inside the user's project (returns the file)
  tests    INPUT is empty (runs the project's tests and says if they pass)
  schedule INPUT is empty (lists the user's scheduled tasks)
Only use what you need. If a tool says it refused something, do not try to get around it."""

_STEP_FINAL = re.compile(r"(?is)\bFINAL\s*:\s*(.+)$")
_STEP_ACTION = re.compile(r"(?is)\bACTION\s*:\s*([a-z_]+)\s*(?:\n|\r)+\s*INPUT\s*:\s*(.*)$")


def parse_step(reply: str):
    """('final', text) | ('action', tool, input) | (None,). Forgiving about extra words around it."""
    reply = (reply or "").strip()
    m = _STEP_ACTION.search(reply)
    if m and not re.search(r"(?is)\bFINAL\s*:", reply[:m.start()]):
        return ("action", m.group(1).lower(), m.group(2).strip().splitlines()[0] if m.group(2).strip() else "")
    m = _STEP_FINAL.search(reply)
    if m:
        return ("final", m.group(1).strip())
    return (None,)


def _project_root(p: dict):
    try:
        import importlib
        coder = importlib.import_module("plugins.coder")
        root, err = coder._resolve_project(str(p.get("project") or ""), "")
        return root, coder
    except Exception:
        g = Path(str(p.get("project") or ".")).expanduser()
        return (g.resolve() if g.is_dir() else None), None


def _tool_read(p: dict, path: str) -> str:
    root, coder = _project_root(p)
    if not root:
        return "refused: there is no project folder to read from"
    try:
        full = (root / path).resolve()
        if full != root and root not in full.parents:
            return "refused: that path is outside the project folder"
        if coder is not None and coder._is_secret(full):
            return "refused: that file may hold secrets"
        if not full.is_file():
            return "no such file"
        return full.read_text(encoding="utf-8", errors="replace")[:4000]
    except Exception as e:
        return f"could not read it ({type(e).__name__})"


def agent_task(p: dict, ctx: dict, tools) -> Result:
    goal = str(p.get("goal") or "").strip()
    if not goal:
        return Result(False, "What would you like me to do?")
    history: list[tuple[str, str]] = []
    done: set = set()
    for step in range(1, 7):
        prompt = f"GOAL: {goal}\n\n" + "".join(f"STEP {i + 1}: {a}\nRESULT: {o}\n\n" for i, (a, o) in enumerate(history)) \
            + ("Now give the next ACTION or the FINAL answer." if history else "Give the first ACTION, or the FINAL answer if you already know it.")
        reply = tools.ask(prompt, system=TASK_SYSTEM)
        if not reply:
            return Result(False, "No AI answered.")
        kind = parse_step(reply)
        if kind[0] == "final":
            return Result(True, kind[1][:900])
        if kind[0] is None:
            if not history:                                   # a plain answer straight away is fine
                return Result(True, reply.strip()[:900])
            history.append(("(no valid step)", "Reply with ACTION/INPUT or FINAL."))
            continue
        _, tool, arg = kind
        if (tool, arg) in done:
            history.append((f"{tool} {arg}", "You already did exactly that. Use the result you have, or FINAL."))
            continue
        done.add((tool, arg))
        _progress(ctx, f"step {step}: {tool} {arg[:40]}")
        if tool == "search":
            res = tools.search(arg, 5)
            obs = "\n".join(f"- {r.get('title', '')} ({r.get('url', '')}): {r.get('snippet', '')[:200]}" for r in res) or "no results"
        elif tool == "news":
            res = tools.news(arg, 6)
            obs = "\n".join(f"- {r.get('title', '')} ({r.get('source', '')})" for r in res) or "no stories"
        elif tool == "fetch":
            got = tools.fetch(arg, 3500)
            obs = (f"{got.get('title', '')}\n{got['text']}" if got.get("ok") else f"refused or failed: {got.get('error')}")
        elif tool == "read":
            obs = _tool_read(p, arg)
        elif tool == "tests":
            from core import scheduler
            obs = scheduler._run_tests({"project": str(p.get("project") or "")})[1]
        elif tool == "schedule":
            from core import scheduler
            rows = scheduler.table()
            obs = "; ".join(f"{r['name']} ({r['when']}, next {r['next_text']})" for r in rows) or "no scheduled tasks"
        else:
            obs = "unknown tool; use one of: search, news, fetch, read, tests, schedule"
        history.append((f"{tool} {arg}", obs[:1500]))
    # out of steps: ask for the best answer so far
    last = tools.ask(f"GOAL: {goal}\n\n" + "".join(f"RESULT: {o}\n" for _, o in history) +
                     "\nGive the best FINAL answer you can from this.", system=TASK_SYSTEM)
    m = _STEP_FINAL.search(last or "")
    return Result(True, (m.group(1) if m else (last or "I could not finish that.")).strip()[:900])


# ── the registry ─────────────────────────────────────────────────────────────
AGENTS = {
    "digest": {"title": "Daily digest", "fn": agent_digest, "min_minutes": 60,
               "description": "A spoken briefing: today's tasks, news on your topics and the weather.",
               "modes": ("on demand", "schedule"), "needs_goal": False,
               "hint": "Optional: a city and topics, e.g.  Karachi | AI, cricket"},
    "research": {"title": "Deep research", "fn": agent_research, "min_minutes": 60,
                 "description": "Searches the web in several rounds, reads the best pages, writes a cited report and saves it.",
                 "modes": ("on demand", "schedule"), "needs_goal": True,
                 "hint": "The question, e.g.  How do solid-state batteries work?"},
    "watch": {"title": "Watcher", "fn": agent_watch, "min_minutes": 10,
              "description": "Watches a web page, a folder or a news topic, remembers what it saw and speaks up only on a change.",
              "modes": ("always on", "on demand", "schedule"), "needs_goal": True,
              "hint": "A web address, a folder path, or a news topic"},
    "task": {"title": "Task helper", "fn": agent_task, "min_minutes": 30,
             "description": "Thinks, picks a safe tool (search, news, read a page, read a project file, run tests), looks, and decides the next step.",
             "modes": ("on demand", "schedule"), "needs_goal": True,
             "hint": "What to find out or check, e.g.  Are my project tests passing?"},
}


def split_input(name: str, text: str) -> tuple[str, dict]:
    """The one line a person types -> (goal, params). For the digest: 'Karachi | AI, cricket'."""
    text = (text or "").strip()
    if (name or "").lower() == "digest":
        city, _, topics = text.partition("|")
        return "", {k: v.strip() for k, v in (("city", city), ("topics", topics)) if v.strip()}
    return text, {}


def run_agent(name: str, params: dict | None = None, ctx: dict | None = None, tools=None) -> Result:
    """Run one agent. Never raises: a problem comes back as Result(ok=False, ...)."""
    spec = AGENTS.get((name or "").lower())
    if not spec:
        return Result(False, f"There is no agent called '{name}'. I have: {', '.join(AGENTS)}.")
    if tools is None:
        from core.agent_tools import Tools
        tools = Tools
    try:
        return spec["fn"](dict(params or {}), dict(ctx or {}), tools)
    except Exception as e:
        return Result(False, f"The {spec['title']} agent hit a problem: {type(e).__name__}: {str(e)[:100]}")
