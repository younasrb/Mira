"""
Doctor: is Mira set up properly, and if not, what exactly is wrong and where do I fix it?

Each check returns one result:
    {"id", "title", "status": "ok" | "warn" | "fail", "message", "fix": {...} | None}
and `fix` says where the user goes to repair it, so the Health page can show a button:
    {"label": "Add a key", "page": "ai"}                 open that page of the Settings panel
    {"label": "AI providers", "form": "ai_providers"}     open that settings form
    {"label": "Test all AIs", "action": "check_ais"}      run something

Checks are quick and offline by default. `live=True` also tests the network and every AI.
Nothing here changes any setting. It only looks, then points.

Also runnable without the app:   python tools/doctor.py
"""
from __future__ import annotations

import json
import os
import shutil
import socket
import sys
import time
from pathlib import Path

if getattr(sys, "frozen", False):
    BASE = Path(sys.executable).parent
else:
    BASE = Path(__file__).resolve().parent.parent
KEY_FILE = BASE / "config" / "api_keys.json"
MIRA_HOME = Path.home() / ".mira"


def _res(id_, title, status, message, fix=None):
    return {"id": id_, "title": title, "status": status, "message": message, "fix": fix}


def _config() -> dict:
    try:
        d = json.loads(KEY_FILE.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


# ── individual checks ────────────────────────────────────────────────────────
def check_python():
    v = sys.version_info
    s = f"{v.major}.{v.minor}.{v.micro}"
    if (v.major, v.minor) >= (3, 10):
        return _res("python", "Python", "ok", s)
    return _res("python", "Python", "fail", f"{s}: Mira needs 3.10 or newer")


def check_packages():
    """Every line of requirements.txt that applies to this OS is installed."""
    from importlib import metadata
    req = BASE / "requirements.txt"
    if not req.exists():
        return _res("packages", "Packages", "warn", "requirements.txt not found")
    missing = []
    for line in req.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.split("#")[0].strip()
        if not line:
            continue
        name, _, marker = line.partition(";")
        if "sys_platform" in marker:
            want = "win32" if "win32" in marker else "darwin" if "darwin" in marker else "linux" if "linux" in marker else ""
            neg = "!=" in marker
            if want and ((sys.platform.startswith(want)) == neg):
                continue
        pkg = name.strip().split("[")[0]
        for sep in ("==", ">=", "<=", "~=", ">", "<", " "):
            pkg = pkg.split(sep)[0]
        if not pkg:
            continue
        try:
            metadata.version(pkg)
        except Exception:
            missing.append(pkg)
    if missing:
        return _res("packages", "Packages", "warn",
                    "not installed: " + ", ".join(missing[:6]) + ("..." if len(missing) > 6 else "") +
                    ". Run: python setup.py", None)
    return _res("packages", "Packages", "ok", "everything in requirements.txt is installed")


def check_gemini_key():
    key = str(_config().get("gemini_api_key") or "").strip()
    if len(key) >= 20:
        return _res("gemini_key", "Gemini key", "ok", "a key is saved")
    return _res("gemini_key", "Gemini key", "fail", "no Gemini key: the voice chat cannot start",
                {"label": "Add the key", "action": "setup"})


def check_backup_ais():
    from core import providers
    try:
        names = [n for n in providers._providers()]
    except Exception:
        names = []
    if names:
        return _res("backup_ais", "Backup AIs", "ok", f"{len(names)} set up: {', '.join(names[:5])}")
    return _res("backup_ais", "Backup AIs", "warn",
                "none yet: if Gemini's free limit ends, side tasks (coding, summaries) stop",
                {"label": "Add one", "form": "ai_providers"})


def check_ai_failures():
    from core import telemetry
    bad = telemetry.recent_failures(hours=24, min_count=3)
    if not bad:
        return _res("ai_failures", "AI reliability", "ok", "no AI has been failing lately")
    worst = bad[0]
    return _res("ai_failures", "AI reliability", "warn",
                f"{worst['label']} failed {worst['fail']} of {worst['calls']} calls this week"
                + (f" ({worst['last_err'][:60]})" if worst["last_err"] else ""),
                {"label": "Test all AIs", "action": "check_ais"})


def check_coder():
    cfg = (_config().get("plugin_config") or {}).get("coder") or {}
    folder = str(cfg.get("project_folder") or "").strip()
    last = ""
    try:
        last = str(json.loads((MIRA_HOME / "projects.json").read_text(encoding="utf-8")).get("last", ""))
    except Exception:
        pass
    for f in (last, folder):
        if f and Path(f).is_dir():
            return _res("coder", "Coder", "ok", f"works in {Path(f).name}")
    if folder:
        return _res("coder", "Coder", "warn", f"the project folder {folder} does not exist",
                    {"label": "Fix the folder", "form": "coder"})
    return _res("coder", "Coder", "warn", "no project folder yet (say a project once and she remembers it)",
                {"label": "Set a folder", "form": "coder"})


def check_wake_word():
    try:
        from core import wake_word
        if wake_word.is_ready():
            return _res("wake_word", "Wake word", "ok", "the model is downloaded")
        return _res("wake_word", "Wake word", "warn", "not downloaded yet (hands-free listening is off)",
                    {"label": "Open voice settings", "page": "voice"})
    except Exception as e:
        return _res("wake_word", "Wake word", "warn", f"could not check ({type(e).__name__})",
                    {"label": "Open voice settings", "page": "voice"})


def check_audio():
    try:
        import sounddevice as sd
        devs = sd.query_devices()
        ins = sum(1 for d in devs if d.get("max_input_channels", 0) > 0)
        outs = sum(1 for d in devs if d.get("max_output_channels", 0) > 0)
    except Exception as e:
        return _res("audio", "Audio devices", "warn", f"could not read devices ({type(e).__name__})",
                    {"label": "Audio devices", "page": "voice"})
    if ins and outs:
        return _res("audio", "Audio devices", "ok", f"{ins} microphone(s), {outs} speaker(s)")
    return _res("audio", "Audio devices", "fail",
                "no microphone found" if not ins else "no speaker found",
                {"label": "Audio devices", "page": "voice"})


def check_plugins(registry=None):
    if registry is None:
        return _res("plugins", "Plugins", "ok", "not checked here")
    n = len(getattr(registry, "_plugins", {}) or {})
    return _res("plugins", "Plugins", "ok", f"{n} loaded")


def check_disk():
    try:
        free = shutil.disk_usage(Path.home()).free / 1e9
    except Exception:
        return _res("disk", "Disk space", "ok", "not checked")
    if free < 1:
        return _res("disk", "Disk space", "fail", f"only {free:.1f} GB free")
    if free < 5:
        return _res("disk", "Disk space", "warn", f"{free:.1f} GB free")
    return _res("disk", "Disk space", "ok", f"{free:.0f} GB free")


def check_mira_home():
    """~/.mira (backups, logs, usage history) should not quietly grow without limit."""
    if not MIRA_HOME.exists():
        return _res("home", "History size", "ok", "nothing stored yet")
    total = 0
    for dp, _, fn in os.walk(MIRA_HOME):
        for f in fn:
            try:
                total += os.path.getsize(os.path.join(dp, f))
            except OSError:
                pass
    mb = total / 1e6
    if mb > 500:
        return _res("home", "History size", "warn", f"{mb:.0f} MB of backups and logs in {MIRA_HOME}")
    return _res("home", "History size", "ok", f"{mb:.0f} MB")


def check_key_file():
    if not KEY_FILE.exists():
        return _res("keyfile", "Key file", "ok", "no keys saved yet")
    if os.name == "posix":
        mode = KEY_FILE.stat().st_mode & 0o077
        if mode:
            return _res("keyfile", "Key file", "warn",
                        "api_keys.json can be read by other users of this computer (run: chmod 600 config/api_keys.json)")
    return _res("keyfile", "Key file", "ok",
                "keys are stored in plain text in config/api_keys.json: never send that file to anyone")


def check_privacy():
    from core import guard, telemetry
    gs = guard.settings()
    red = telemetry.redaction_summary()
    if gs["private_mode"]:
        return _res("privacy", "Privacy", "ok", "private mode: side tasks only use AIs on this PC")
    if not gs["hide_secrets"]:
        return _res("privacy", "Privacy", "warn", "secrets are NOT hidden before text goes to a cloud AI",
                    {"label": "Turn it on", "form": "ai_providers"})
    n = sum(red.values())
    return _res("privacy", "Privacy", "ok", "passwords and keys are hidden before text goes to a cloud AI"
                + (f" ({n} hidden this week)" if n else ""))


def check_scheduler():
    from core import scheduler
    try:
        rows = scheduler.table()
    except Exception as e:
        return _res("scheduler", "Schedule", "warn", f"could not read the task list ({type(e).__name__})")
    if not rows:
        return _res("scheduler", "Schedule", "ok", "no tasks (say \"every day at 8, remind me to...\")",
                    {"label": "Add one", "page": "schedule"})
    bad = [r for r in rows if r.get("last_status") == "problem" and r["enabled"]]
    if bad:
        return _res("scheduler", "Schedule", "warn",
                    f"'{bad[0]['name']}' last run had a problem: {bad[0]['last_result'][:70]}",
                    {"label": "Open the list", "page": "schedule"})
    return _res("scheduler", "Schedule", "ok", f"{sum(r['enabled'] for r in rows)} active task(s)")


def check_internet():
    t0 = time.time()
    try:
        with socket.create_connection(("generativelanguage.googleapis.com", 443), timeout=4):
            pass
        return _res("internet", "Internet", "ok", f"reaches Google ({int((time.time() - t0) * 1000)} ms)")
    except Exception as e:
        return _res("internet", "Internet", "fail", f"cannot reach Google: {type(e).__name__}")


_QUICK = [check_python, check_packages, check_gemini_key, check_backup_ais, check_ai_failures,
          check_coder, check_scheduler, check_wake_word, check_audio, check_disk, check_mira_home,
          check_key_file, check_privacy]


def run_checks(live: bool = False, registry=None) -> list[dict]:
    """All checks. live=True also tests the network and every AI (a few seconds)."""
    out = []
    for fn in _QUICK:
        try:
            out.append(fn())
        except Exception as e:                     # a broken check must never hide the others
            out.append(_res(fn.__name__.replace("check_", ""), fn.__name__.replace("check_", "").title(),
                            "warn", f"the check itself failed: {type(e).__name__}: {str(e)[:80]}"))
    if registry is not None:
        out.append(check_plugins(registry))
    if live:
        out.append(check_internet())
        try:
            from core import gemini
            res = gemini.check_all()
            dead = [r for r in res if r["state"] == "dead"]
            lim = [r for r in res if r["state"] == "limited"]
            alive = len(res) - len(dead) - len(lim)
            msg = f"{alive} of {len(res)} AIs answered"
            if lim:
                msg += "; limit reached: " + ", ".join(r["label"] for r in lim)
            if dead:
                msg += "; dead: " + ", ".join(f"{r['label']} ({r['detail'][:40]})" for r in dead)
            status = "ok" if not dead and not lim else ("warn" if alive else "fail")
            out.append(_res("ais_live", "AIs (live test)", status, msg,
                            {"label": "Open the list", "action": "ai_status"} if status != "ok" else None))
        except Exception as e:
            out.append(_res("ais_live", "AIs (live test)", "warn", f"could not test: {type(e).__name__}"))
    return out


def summary(results: list[dict]) -> tuple[int, int, int]:
    return (sum(r["status"] == "ok" for r in results),
            sum(r["status"] == "warn" for r in results),
            sum(r["status"] == "fail" for r in results))
