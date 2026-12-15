"""
Presets: one click sets Mira up for a purpose.

Each preset is a short plan made of two kinds of steps:
    config   change a few settings (privacy, which AI goes first, the coder's folder...)
    job      add a scheduled task (a daily digest, nightly tests, a folder watcher...)
Nothing happens until you press Apply, and Apply first SHOWS the plan ("This will set... This will
schedule..."). Applying twice replaces the earlier tasks instead of duplicating them, and Revert puts
the old settings back and removes the tasks the preset added.

    morning briefing   a spoken digest every day (weather, your topics, today's tasks)
    research           faster, steadier AI order + an optional weekly research on a topic
    code assistant     the coder's project folder, and tests run for you every evening
    private            nothing leaves this PC: only local AIs, and personal data hidden
    free and fast      Smart order, secrets hidden, a reminder to add more free AIs
    folder watcher     tells you when something new lands in a folder (e.g. Downloads)

Applied presets are remembered in ~/.mira/presets.json.
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path

STATE = Path.home() / ".mira" / "presets.json"
AI = "ai_providers"
CODER = "coder"


def _inp(key, label, placeholder="", required=False, default=""):
    return {"key": key, "label": label, "placeholder": placeholder, "required": required, "default": default}


def _cfg(ns, **values):
    return {"type": "config", "ns": ns, "values": values}


def _job(**kw):
    return dict(kw, type="job")


# ── what each preset does ────────────────────────────────────────────────────
def _plan_briefing(i):
    city, topics = i.get("city", "").strip(), i.get("topics", "").strip()
    if not city and not topics:
        raise ValueError("Give at least a city or one topic, or the briefing would have nothing to say.")
    params = {k: v for k, v in (("city", city), ("topics", topics)) if v}
    return [_job(kind="agent", agent="digest", text="", when=f"every day at {i.get('time') or '8am'}",
                 name="Morning briefing", params=params,
                 say=f"Schedule a spoken briefing every day at {i.get('time') or '8am'}"
                     + (f" for {city}" if city else "") + (f" with news on {topics}" if topics else ""))]


def _plan_research(i):
    steps = [_cfg(AI, order="Smart: the fastest and most reliable first", hide_secrets=True)]
    if i.get("topic", "").strip():
        steps.append(_job(kind="agent", agent="research", text=i["topic"].strip(), when="every Monday at 9am",
                          name=f"Weekly research: {i['topic'].strip()[:30]}",
                          say=f"Schedule a cited research report on '{i['topic'].strip()}' every Monday at 9am"))
    return steps


def _plan_code(i):
    folder = Path(i.get("project", "").strip()).expanduser()
    if not folder.is_dir():
        raise ValueError("That project folder does not exist.")
    values = {"project_folder": str(folder), "coder_style": "auto"}
    if i.get("coder_ai", "").strip():
        values["coder_ai"] = i["coder_ai"].strip()
    steps = [_cfg(CODER, **values)]
    if (i.get("nightly_tests") or "yes").lower().startswith("y"):
        steps.append(_job(kind="tests", text="", project=str(folder), when=f"every day at {i.get('time') or '6pm'}",
                          name=f"Tests: {folder.name}", say=f"Run {folder.name}'s tests every day at {i.get('time') or '6pm'} "
                                                           "(she speaks up only if something fails)"))
    return steps


def _plan_private(i):
    values = {"private_mode": True, "hide_secrets": True, "hide_pii": True}
    if i.get("ollama_model", "").strip():
        values["ollama_fast"] = i["ollama_model"].strip()
    return [_cfg(AI, **values)]


def _plan_free(i):
    return [_cfg(AI, order="Smart: the fastest and most reliable first", hide_secrets=True, private_mode=False)]


def _plan_folder(i):
    folder = Path(i.get("folder", "").strip() or "~/Downloads").expanduser()
    if not folder.is_dir():
        raise ValueError("That folder does not exist.")
    mins = max(10, int(i.get("minutes") or 10)) if str(i.get("minutes") or "10").isdigit() else 10
    return [_job(kind="agent", agent="watch", text=str(folder), when=f"every {mins} minutes",
                 name=f"Watch {folder.name}", say=f"Check {folder} every {mins} minutes and tell you when something is new, "
                                                  "changed or removed")]


PRESETS = [
    {"id": "daily_briefing", "title": "Morning briefing", "icon": "☀",
     "description": "A spoken briefing every day: the weather, news on your topics and today's tasks.",
     "inputs": [_inp("city", "Your city (for the weather)", "Karachi"), _inp("topics", "News topics, comma separated", "AI, cricket"),
                _inp("time", "What time", "8am", default="8am")], "plan": _plan_briefing},
    {"id": "research", "title": "Research assistant", "icon": "🔎",
     "description": "Faster, steadier AI choice for research, and optionally a weekly cited report on a topic.",
     "inputs": [_inp("topic", "A topic to research every Monday (optional)", "solid-state batteries")], "plan": _plan_research},
    {"id": "code_assistant", "title": "Code assistant", "icon": "💻",
     "description": "Sets the coder's project folder and runs its tests for you every evening.",
     "inputs": [_inp("project", "Project folder", r"C:\Users\you\Projects\MyApp", required=True),
                _inp("coder_ai", "Preferred AI for coding (optional)", "nvidia  or  groq:model-id"),
                _inp("nightly_tests", "Run the tests every day? (yes/no)", "yes", default="yes"),
                _inp("time", "What time", "6pm", default="6pm")], "plan": _plan_code},
    {"id": "private", "title": "Private mode", "icon": "🔒",
     "description": "Nothing leaves this PC: only AIs on your computer, and personal data is hidden.",
     "inputs": [_inp("ollama_model", "Your Ollama model (optional)", "the name from `ollama list`")], "plan": _plan_private},
    {"id": "free_fast", "title": "Free and fast", "icon": "⚡",
     "description": "Smart order (the fastest, most reliable free AI first) with secrets hidden.",
     "inputs": [], "plan": _plan_free},
    {"id": "folder_watcher", "title": "Folder watcher", "icon": "📁",
     "description": "Tells you when something new arrives in a folder, like Downloads.",
     "inputs": [_inp("folder", "Folder", "~/Downloads", default="~/Downloads"), _inp("minutes", "Check every (minutes)", "10", default="10")],
     "plan": _plan_folder},
]


# ── plan, preview, apply, revert ─────────────────────────────────────────────
def get(preset_id: str):
    return next((p for p in PRESETS if p["id"] == preset_id), None)


def _state() -> dict:
    try:
        d = json.loads(STATE.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def _save_state(d: dict) -> None:
    STATE.parent.mkdir(parents=True, exist_ok=True)
    tmp = STATE.with_suffix(".tmp")
    tmp.write_text(json.dumps(d, indent=1), encoding="utf-8")
    os.replace(tmp, STATE)


def applied() -> dict:
    """{preset id: {"at": iso time}} for every preset that is currently applied."""
    return {k: {"at": v.get("at", "")} for k, v in _state().items()}


def _describe_config(step: dict) -> str:
    nice = {"order": "which AI goes first", "hide_secrets": "hide passwords and keys", "hide_pii": "hide personal data",
            "private_mode": "private mode", "project_folder": "the coder's project folder", "coder_style": "how the coder works",
            "coder_ai": "preferred AI for coding", "ollama_fast": "the Ollama model"}
    return "Set " + ", ".join(f"{nice.get(k, k)} = {v}" for k, v in step["values"].items())


def preview(preset_id: str, inputs: dict | None = None) -> dict:
    """What Apply would do, without doing it. -> {"ok", "lines": [...], "warnings": [...], "error": ""}"""
    p = get(preset_id)
    if not p:
        return {"ok": False, "lines": [], "warnings": [], "error": "unknown preset"}
    inputs = _with_defaults(p, inputs)
    for f in p["inputs"]:
        if f["required"] and not str(inputs.get(f["key"], "")).strip():
            return {"ok": False, "lines": [], "warnings": [], "error": f"{f['label']} is required."}
    try:
        steps = p["plan"](inputs)
    except Exception as e:
        return {"ok": False, "lines": [], "warnings": [], "error": str(e)}
    from core import scheduler
    lines, warnings = [], []
    for s in steps:
        if s["type"] == "config":
            lines.append(_describe_config(s))
        else:
            if scheduler.parse_schedule(s["when"]) is None:
                return {"ok": False, "lines": [], "warnings": [], "error": f"I did not understand the time '{s['when']}'."}
            lines.append(s["say"])
    if preset_id == "private":
        try:
            from core import providers
            if not any(n in providers.LOCAL for n in providers._providers()) and not inputs.get("ollama_model", "").strip():
                warnings.append("No AI on this PC is set up yet. Add Ollama or LM Studio (AI providers), otherwise "
                                "summaries and coding will say they cannot run.")
        except Exception:
            pass
    if preset_id == "free_fast":
        try:
            from core import providers
            n = len(providers._providers())
            if n < 2:
                warnings.append(f"You have {n} backup AI set up. Smart order works best with 2 or more (add free keys in AI providers).")
        except Exception:
            pass
    return {"ok": True, "lines": lines, "warnings": warnings, "error": ""}


def _with_defaults(p: dict, inputs: dict | None) -> dict:
    out = {f["key"]: f["default"] for f in p["inputs"] if f["default"]}
    out.update({k: str(v) for k, v in (inputs or {}).items() if str(v).strip()})
    return out


def _unset(ns: str, key: str) -> None:
    from memory import config_manager as cm
    try:
        data = json.loads(cm.CONFIG_FILE.read_text(encoding="utf-8"))
        data.get("plugin_config", {}).get(ns, {}).pop(key, None)
        cm.CONFIG_FILE.write_text(json.dumps(data, indent=4), encoding="utf-8")
    except Exception:
        pass


def apply(preset_id: str, inputs: dict | None = None) -> dict:
    """Do it. -> {"ok", "lines": [what was done], "errors": [...]}. Re-applying replaces what it added before."""
    from core import scheduler
    from memory import config_manager as cm
    pv = preview(preset_id, inputs)
    if not pv["ok"]:
        return {"ok": False, "lines": [], "errors": [pv["error"]]}
    p = get(preset_id)
    inputs = _with_defaults(p, inputs)
    steps = p["plan"](inputs)
    if preset_id in _state():                                  # applying again: start from the original settings
        revert(preset_id)
    before, made, done, errors = {}, [], [], []
    for s in steps:
        if s["type"] == "config":
            cur = cm.get_plugin_config(s["ns"])
            before.setdefault(s["ns"], {}).update({k: cur.get(k, None) for k in s["values"]})
            cm.save_plugin_config(s["ns"], s["values"])
            done.append(_describe_config(s))
        else:
            job, err = scheduler.add_job(s["kind"], s.get("text", ""), s["when"], name=s.get("name", ""),
                                         project=s.get("project", ""), agent=s.get("agent", ""),
                                         params=s.get("params"), extra={"preset": preset_id})
            if job:
                made.append(job["id"])
                done.append(s["say"])
            else:
                errors.append(f"{s.get('name', s['kind'])}: {err}")
    st = _state()
    st[preset_id] = {"at": time.strftime("%Y-%m-%dT%H:%M:%S"), "before": before, "jobs": made}
    _save_state(st)
    return {"ok": not errors, "lines": done, "errors": errors}


def revert(preset_id: str) -> dict:
    """Put the old settings back and remove the tasks this preset added."""
    from core import scheduler
    from memory import config_manager as cm
    st = _state()
    rec = st.get(preset_id)
    if not rec:
        return {"ok": False, "lines": [], "errors": ["That preset is not applied."]}
    lines = []
    for ns, old in (rec.get("before") or {}).items():
        restore = {k: v for k, v in old.items() if v is not None}
        if restore:
            cm.save_plugin_config(ns, restore)
        for k, v in old.items():
            if v is None:
                _unset(ns, k)
        lines.append(f"Restored {len(old)} setting(s) in {ns}")
    for job in scheduler.list_jobs():
        if job.get("preset") == preset_id or job["id"] in rec.get("jobs", []):
            scheduler.remove_job(job["id"])
            lines.append(f"Removed the task '{job['name']}'")
    st.pop(preset_id, None)
    _save_state(st)
    return {"ok": True, "lines": lines, "errors": []}
