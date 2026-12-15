"""
Coder -- Mira works inside an existing project like a coding assistant.

    "Mira, in my WebApp project, fix the login bug and run the tests."

It reads and searches the project, edits files, runs tests/builds, reads the
errors and fixes them, until the task is done. It thinks with the same model
ladder as everything else (core/gemini.py: Gemini first, then your backup
providers), so it keeps working when Gemini hits its free limit.

Saving API calls (Python does the work, the model only decides)
    * Several actions per model reply (batching), so one answer can read three
      files or edit-then-test instead of costing three calls.
    * Syntax of every edited .py file is checked locally, instantly.
    * outline / read_symbol let it read one function instead of a whole file.
    * The task's file/function names are searched locally BEFORE the first call,
      and for "fix / bug / test" tasks the tests are run locally first, so the
      model starts with the failing output already in front of it.
    * Long test/build output is shrunk locally to the lines that matter.
    * Commands use the project's own .venv Python when it has one.

Made for SMALL models too ("guided" style, the default)
    Small models are bad at exploring a project and at writing exact JSON with code in it.
    So Python does that part: it finds the relevant functions itself (BM25 ranking and the
    lines a failing test points at), asks the model for ONE thing (a plain SEARCH/REPLACE
    edit, no JSON), applies it even when the copy is imperfect (indentation, a mistyped
    line), runs the project's tests, and sends back only what failed. Up to 3 rounds. If
    that does not finish, the step-by-step agent below takes over. Typical cost: 1-3 AI
    calls per task instead of 10+.

Working like a careful engineer
    * It writes a short PLAN first, and can ASK YOU a question when something is
      unclear (answer it by voice and it carries on from where it stopped).
    * Before it says "done" it reviews its own diff and re-runs the tests.
    * One "undo" reverts the whole task. A summary shows what changed (+/- lines).
    * A repo map (what each file defines) is given to the model for big projects.
    * It can look an error message up on the web.
    * A reply with bad JSON (raw newlines, trailing commas, extra text) is repaired
      locally instead of wasting an API call.

Safety
    * Everything stays inside the project folder.
    * Every file it changes is backed up first (in ~/.mira/backups, not in your project),
      and "undo" restores it. Say "stop" and it stops after the current step.
    * .env files, private keys and Mira's own api_keys.json are never read, so
      they are never sent to a cloud model.
    * Read-only / test / build commands run by themselves. Anything else
      (installs, running scripts, git changes) waits for CONFIRM on the HUD,
      unless you turn on "Run commands without asking".
    * Obviously destructive commands are always refused.

Setup: Settings & Controls -> PLUGIN SETTINGS -> "Coder" -> set the project
folder (or just say the folder in your request).
"""
from __future__ import annotations

import ast
import difflib
import fnmatch
import json
import os
import re
import shutil
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

NS = "coder"
LOG_DIR = Path.home() / ".mira" / "logs"          # what each task did, for debugging
SKIP_DIRS = {".git", "node_modules", ".venv", "venv", "__pycache__", "dist", "build",
             ".mira_backups", ".idea", ".vscode", ".next", "target", ".pytest_cache"}
SECRET_GLOBS = [".env", ".env.*", "*.pem", "*.key", "*.pfx", "id_rsa*", "api_keys.json",
                "*.keystore", "credentials*.json"]
BACKUP_ROOT = Path.home() / ".mira" / "backups"     # kept out of the project (and out of git)
MAX_OBS = 6000          # characters of any tool result shown to the model
MAX_FILE_READ = 400     # lines per read_file call
CMD_TIMEOUT = 120

BLOCKED_CMD = [
    r"\brm\s+-[a-z]*r[a-z]*\s", r"\brm\s+-rf", r"\bdel\s+/[sqf]", r"\brd\s+/s", r"\brmdir\s+/s",
    r"\bformat\s+[a-z]:", r"\bshutdown\b", r"\bmkfs\b", r"\bdiskpart\b", r"\bsudo\b",
    r"git\s+push\b.*(--force|\s-f\b)", r"curl[^|]*\|\s*(sh|bash|powershell)",
    r"\bwget[^|]*\|\s*(sh|bash)", r"\breg\s+(add|delete)\b", r"Remove-Item\b.*-Recurse",
    r":\(\)\s*\{",
]
AUTO_CMD = [
    r"^git\s+(status|diff|log|show|rev-parse)\b",
    r"^git\s+branch(\s+(-a|-r|-v|-vv|--list|--show-current))*\s*$",
    r"^(python|py)\s+-m\s+(pytest|unittest|compileall|py_compile|flake8|ruff|mypy|black\s+--check)\b",
    r"^pytest\b", r"^(ruff|flake8|mypy)\b",
    r"^npm\s+(test|run\s+(test|lint|build|typecheck))\b", r"^pnpm\s+(test|lint|build)\b",
    r"^yarn\s+(test|lint|build)\b", r"^tsc\b",
    r"^cargo\s+(test|check|build|clippy)\b", r"^go\s+(test|build|vet)\b",
    r"^dotnet\s+(test|build)\b", r"^mvn\s+(-q\s+)?(test|compile)\b", r"^gradle\s+(test|build)\b",
    r"^(dir|ls|type|cat|tree|where|which)\b",
]
_META = re.compile(r"[&|;<>`]|\$\(")


_ERR = re.compile(r"(error|fail|exception|traceback|assert|denied|not found)", re.I)


def _compact(text: str, limit: int = 3500) -> str:
    """Shrink command output to what a model needs: the last Python traceback,
    or head + error lines + tail. Done locally, so it costs no API call."""
    if len(text) <= limit:
        return text
    i = text.rfind("Traceback (most recent call last)")
    if i != -1 and len(text) - i <= limit - 300:
        return text[:300] + "\n...\n" + text[i:]
    lines = text.splitlines()
    keep = lines[:12] + [l for l in lines[12:-25] if _ERR.search(l)][:40] + lines[-25:]
    return _clip("\n".join(dict.fromkeys(keep)), limit)


def _project_python(root: Path) -> str:
    """The project's own interpreter if it has a venv, else plain `python`."""
    for rel in (".venv/Scripts/python.exe", "venv/Scripts/python.exe",
                ".venv/bin/python", "venv/bin/python"):
        if (root / rel).exists():
            return f'"{root / rel}"'
    return "python" if shutil.which("python") or not sys.executable else f'"{sys.executable}"'


# ── settings form ────────────────────────────────────────────────────────────
def _cfg() -> dict:
    try:
        from memory.config_manager import get_plugin_config
        return get_plugin_config(NS)
    except Exception:
        return {}


def _test(values: dict):
    root, err = _resolve_project("", values.get("project_folder", ""))
    if not root:
        return False, err
    try:
        from core import gemini
        r = gemini.text("Reply with the single word OK", tier=gemini.FAST, timeout_ms=20_000)
    except Exception as e:
        return False, f"Folder OK, but the AI call failed: {e}"
    n = sum(1 for _ in _walk(root))
    return bool(r), (f"Folder OK ({n} files). AI reachable." if r else
                     "Folder OK, but no AI model answered (all limits hit?).")


PLUGIN_SETTINGS = {
    "namespace": NS,
    "title": "Coder",
    "fields": [
        {"key": "project_folder", "label": "Starting project folder (Mira then remembers the last one)", "type": "text",
         "placeholder": r"C:\Users\you\Projects\MyApp"},
        {"key": "coder_ai", "label": "Preferred AI for coding (optional)", "type": "text",
         "placeholder": "e.g.  nvidia   or   groq:model-id   or   gemini:gemini-2.5-pro"},
        {"type": "note", "label": "Coding is where a bigger model helps most. Name a backup provider "
                                  "you added (optionally with a model id) and it is tried first for coding only; "
                                  "the others stay behind it. Blank = automatic."},
        {"key": "coder_style", "label": "How she works", "type": "choice",
         "options": ["auto", "guided", "agent"], "default": "auto"},
        {"type": "note", "label": "auto: guided first (best for small models, few AI calls), the step-by-step "
                                  "agent as backup. guided: only the first. agent: only the second."},
        {"key": "max_steps", "label": "Max steps per task (agent)", "type": "text", "default": "25"},
        {"key": "auto_run", "label": "Run commands without asking (risky)", "type": "toggle",
         "default": False},
    ],
    "action": {"label": "TEST FOLDER + AI", "run": _test},
}

PLUGIN = {
    "name": "code_task",
    "description": (
        "THE tool for coding in an EXISTING project folder, like a coding assistant: reads the "
        "code, edits files, runs and fixes tests. Use it whenever the user asks to fix a bug, add "
        "a feature, refactor, debug, explain or test code in their project (even without naming a "
        "folder: it remembers the last project). For a brand-new project from scratch "
        "use dev_agent; for one standalone file use code_helper. It may ask the user a question; pass the user's answer as `task` (or 'continue') with is_new_task false. Takes a few minutes for big tasks."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "task": {"type": "STRING", "description": "What to do, in plain words"},
            "project_path": {"type": "STRING",
                             "description": "Project folder: a full path, or the name of a project used before. "
                                            "Leave EMPTY to keep working in the last project; Mira remembers it."},
            "is_new_task": {"type": "BOOLEAN",
                            "description": "Leave false when answering a question Mira asked, or saying "
                                           "continue. True only for a completely different request."},
        },
        "required": ["task"],
    },
    "behavior": "NON_BLOCKING",
}


# ── project + path safety ────────────────────────────────────────────────────
PROJECTS_FILE = Path.home() / ".mira" / "projects.json"     # remembers where you worked


def _load_projects() -> dict:
    try:
        d = json.loads(PROJECTS_FILE.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def _remember_project(root: Path) -> None:
    """Keep the last project and the 10 most recent, so nobody has to repeat the path."""
    try:
        d = _load_projects()
        recent = [r for r in d.get("recent", []) if r != str(root)]
        d.update(last=str(root), recent=([str(root)] + recent)[:10])
        PROJECTS_FILE.parent.mkdir(parents=True, exist_ok=True)
        PROJECTS_FILE.write_text(json.dumps(d), encoding="utf-8")
    except Exception:
        pass


def _resolve_project(given: str, default: str):
    """Which folder to work in. Order: what you just said (a path, or the name of a
    project you worked on before), then the LAST project used, then the default
    from Plugin Settings. So the path only has to be said once."""
    home, mem = Path.home(), _load_projects()
    given = (given or "").strip().strip('"')
    if given:
        options = [Path(given).expanduser()]
        for r in mem.get("recent", []):                       # "WebApp" -> the folder used before
            if Path(r).name.lower() == given.lower():
                options.insert(0, Path(r))
        if not Path(given).is_absolute():
            options += [home / "Desktop" / given, home / "Documents" / given, home / given,
                        home / "Projects" / given]
        for o in options:
            if o.is_dir():
                return o.resolve(), ""
        return None, f"I could not find the folder '{given}'. Say its full path once and I will remember it."
    for cand in (mem.get("last", ""), (default or "").strip().strip('"')):
        if cand and Path(cand).expanduser().is_dir():
            return Path(cand).expanduser().resolve(), ""
    return None, ("Tell me which project folder to work in, once. I will remember it "
                  "(or set a default in Plugin Settings).")


def _walk(root: Path):
    for dp, dn, fn in os.walk(root):
        dn[:] = [d for d in dn if d not in SKIP_DIRS]
        for f in fn:
            yield Path(dp) / f


def _is_secret(p: Path) -> bool:
    return any(fnmatch.fnmatch(p.name.lower(), g) for g in SECRET_GLOBS)


def _safe(root: Path, rel: str) -> Path:
    full = (root / (rel or ".")).resolve()
    if full != root and root not in full.parents:
        raise PermissionError("that path is outside the project folder")
    return full


def _clip(s: str, n: int = MAX_OBS) -> str:
    return s if len(s) <= n else s[:n] + f"\n...[cut, {len(s) - n} more characters]"


def _read_nl(p: Path):
    """(text with \\n newlines, the file's own newline). Without this, editing a Windows (CRLF)
    file rewrote it with different line endings and every line showed up as changed."""
    raw = p.read_bytes().decode("utf-8", errors="replace")
    nl = "\r\n" if "\r\n" in raw else "\n"
    return raw.replace("\r\n", "\n"), nl


def _write_nl(p: Path, text: str, nl: str = "\n") -> None:
    p.write_bytes(text.replace("\r\n", "\n").replace("\n", nl).encode("utf-8"))


def _trace(kind: str, **data) -> None:
    """One JSON line per event in ~/.mira/logs/coder_<date>.jsonl: lets someone see exactly what
    the model was asked, what it answered and what happened (cut to keep the file small)."""
    try:
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        rec = {"t": datetime.now().isoformat(timespec="seconds"), "kind": kind}
        rec.update({k: (v[:3500] + f"...[+{len(v) - 3500}]" if isinstance(v, str) and len(v) > 3500 else v)
                    for k, v in data.items()})
        with open(LOG_DIR / f"coder_{datetime.now():%Y%m%d}.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except Exception:
        pass


# ── tools ────────────────────────────────────────────────────────────────────
class Session:
    def __init__(self, root: Path, auto_run: bool, player):
        self.root, self.auto_run, self.player = root, auto_run, player
        self.changed: dict[str, str] = {}      # rel path -> "new" | "edited"
        self.stamp = time.strftime("%Y%m%d_%H%M%S")
        self.originals: dict[str, bytes | None] = {}   # file as it was before this task
        self._undo_registered = False
        self.plan: list[str] = []
        self.question = ""
        self.dirty = False                     # edited since the last test/build run
        self.reviewed = False
        self.last_test_passed = None           # True/False after a test run, None = unknown/edited since
        self.manifest: dict[str, bool] = {}    # rel path -> existed before (for undo after a restart)

    def log(self, msg: str):
        print(f"[Coder] {msg}")
        if self.player:
            try:
                self.player.write_log(f"MIRA: {msg}")
            except Exception:
                pass

    # -- reading
    def list_files(self, path: str = ".", **_):
        base = _safe(self.root, path)
        rows = [str(p.relative_to(self.root)) for p in _walk(base) if not _is_secret(p)]
        rows.sort()
        more = f"\n...and {len(rows) - 300} more" if len(rows) > 300 else ""
        return "\n".join(rows[:300]) + more or "(empty)"

    def read_file(self, path: str, start: int = 1, end: int = 0, **_):
        p = _safe(self.root, path)
        if _is_secret(p):
            return "Refused: this file may hold secrets and is never sent to the model."
        if not p.is_file():
            return f"No such file: {path}"
        lines = p.read_text(encoding="utf-8", errors="replace").splitlines()
        s = max(1, int(start or 1))
        e = int(end) if end else min(len(lines), s + MAX_FILE_READ - 1)
        e = min(e, s + MAX_FILE_READ - 1, len(lines))
        body = "\n".join(f"{i}: {l}" for i, l in enumerate(lines[s - 1:e], s))
        tail = f"\n[lines {s}-{e} of {len(lines)}]"
        return _clip(body) + tail

    def search(self, pattern: str, path: str = ".", **_):
        rx = re.compile(pattern)
        hits = []
        for fp in _walk(_safe(self.root, path)):
            if _is_secret(fp):
                continue
            try:
                for i, line in enumerate(fp.read_text(encoding="utf-8").splitlines(), 1):
                    if rx.search(line):
                        hits.append(f"{fp.relative_to(self.root)}:{i}: {line.strip()[:160]}")
            except Exception:
                continue
            if len(hits) >= 120:
                break
        return _clip("\n".join(hits)) or "No matches."

    def _symbols(self, src: str):
        tree = ast.parse(src)
        out = []

        def visit(nodes, prefix, depth):
            for n in nodes:
                if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    args = ", ".join(a.arg for a in n.args.args)
                    out.append((prefix + n.name, f"{'  ' * depth}def {n.name}({args})", n))
                elif isinstance(n, ast.ClassDef):
                    out.append((prefix + n.name, f"{'  ' * depth}class {n.name}", n))
                    visit(n.body, prefix + n.name + ".", depth + 1)
        visit(tree.body, "", 0)
        return out

    def outline(self, path: str, **_):
        """Names + line numbers of a Python file's classes/functions (cheap)."""
        p = _safe(self.root, path)
        if _is_secret(p) or not p.is_file():
            return "Refused or missing."
        if p.suffix != ".py":
            return "outline only works for .py files; use read_file."
        try:
            syms = self._symbols(p.read_text(encoding="utf-8"))
        except SyntaxError as e:
            return f"Cannot outline, syntax error at line {e.lineno}: {e.msg}"
        return "\n".join(f"{label}  L{n.lineno}-{n.end_lineno}" for _, label, n in syms) or "(no functions or classes)"

    def read_symbol(self, path: str, name: str, **_):
        """Read just one function/class ('func' or 'Class.method')."""
        p = _safe(self.root, path)
        if _is_secret(p) or not p.is_file():
            return "Refused or missing."
        src = p.read_text(encoding="utf-8")
        try:
            syms = self._symbols(src)
        except SyntaxError as e:
            return f"Syntax error at line {e.lineno}: {e.msg}. Use read_file."
        for full, _, n in syms:
            if full == name or full.endswith("." + name):
                start = min([n.lineno] + [d.lineno for d in n.decorator_list])
                lines = src.splitlines()[start - 1:n.end_lineno]
                return _clip("\n".join(f"{start + i}: {l}" for i, l in enumerate(lines)))
        return f"No function or class named '{name}' in {path}. Try outline."

    @staticmethod
    def _syntax_note(p: Path, content: str) -> str:
        """Local, instant check after writing a .py file (no API call)."""
        if p.suffix != ".py":
            return ""
        try:
            ast.parse(content)
        except SyntaxError as e:
            return f" SYNTAX ERROR at line {e.lineno}: {e.msg}. Fix it now."
        from core import coder_tools as ct
        issues = ct.lint_python(content)
        if issues:
            return " Syntax OK, but LINT: " + "; ".join(issues) + ". Fix it (usually a missing import or a typo)."
        return " Syntax OK."

    # -- writing (always backed up, always undoable)
    def _backup_and_undo(self, p: Path, rel: str):
        """Remember the file as it was (first change only) and register ONE undo
        that puts every file this task touched back."""
        existed = p.exists()
        if rel not in self.originals:
            old = p.read_bytes() if existed else None
            self.originals[rel] = old
            if existed:
                bdir = BACKUP_ROOT / self.root.name / self.stamp / Path(rel).parent
                bdir.mkdir(parents=True, exist_ok=True)
                (bdir / Path(rel).name).write_bytes(old)
        if not self._undo_registered:
            self._undo_registered = True
            from core.undo import push_undo

            def _undo_all():
                n = 0
                for r, data in self.originals.items():
                    fp = self.root / r
                    if data is None:
                        fp.unlink(missing_ok=True)
                    else:
                        fp.parent.mkdir(parents=True, exist_ok=True)
                        fp.write_bytes(data)
                    n += 1
                return f"Restored {n} file(s) from the coding task."
            push_undo("whole coding task", _undo_all)
        self.dirty = True
        self.last_test_passed = None
        self.manifest.setdefault(rel, existed)
        try:                                   # lets "undo the coding task" work even after a restart
            from core import coder_tools as _ct
            _ct.write_manifest(BACKUP_ROOT / self.root.name / self.stamp, self.root, self.manifest)
        except Exception:
            pass
        return existed

    # -- what changed
    def diff_stats(self) -> list[tuple[str, int, int, str]]:
        out = []
        for rel, old in self.originals.items():
            fp = self.root / rel
            new = fp.read_bytes() if fp.exists() else None
            if old == new:
                continue
            a = (old or b"").decode("utf-8", "replace").splitlines()
            b = (new or b"").decode("utf-8", "replace").splitlines()
            d = list(difflib.unified_diff(a, b, f"a/{rel}", f"b/{rel}", lineterm="", n=2))
            add = sum(1 for l in d if l.startswith("+") and not l.startswith("+++"))
            rem = sum(1 for l in d if l.startswith("-") and not l.startswith("---"))
            out.append((rel, add, rem, "\n".join(d)))
        return out

    def save_diff(self) -> str:
        """Write the whole task as one diff next to its backups; returns the path (or '')."""
        try:
            stats = self.diff_stats()
            if not stats:
                return ""
            f = BACKUP_ROOT / self.root.name / self.stamp / "changes.diff"
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text("\n\n".join(d for *_, d in stats) + "\n", encoding="utf-8")
            return str(f)
        except Exception:
            return ""

    def summary_line(self) -> str:
        st = self.diff_stats()
        return ", ".join(f"{r} (+{a} -{d})" for r, a, d, _ in st[:8]) or "no files"

    # -- planning, asking, web
    def plan_(self, steps=None, **_):
        self.plan = [str(x)[:140] for x in (steps or [])][:10]
        return "Plan saved: " + " | ".join(self.plan) if self.plan else "Give a list of steps."

    def ask_user(self, question: str = "", **_):
        self.question = str(question).strip()[:400]
        return "Question sent to the user."

    def search_web(self, query: str = "", **_):
        """Look an error message or API up on the web (Gemini grounding, then DuckDuckGo)."""
        if not query.strip():
            return "Give a query."
        from actions import web_search as ws
        return _clip(str(ws._search(query.strip()[:200])), 2500)

    def write_file(self, path: str, content: str, **_):
        p = _safe(self.root, path)
        rel = str(p.relative_to(self.root))
        if _is_secret(p):
            return "Refused: I do not write secrets/keys files."
        nl = _read_nl(p)[1] if p.exists() else "\n"
        existed = self._backup_and_undo(p, rel)
        p.parent.mkdir(parents=True, exist_ok=True)
        _write_nl(p, content, nl)
        self.changed[rel] = "edited" if existed else "new"
        self.log(f"{'rewrote' if existed else 'created'} {rel}")
        return f"{rel} written ({len(content.splitlines())} lines)." + self._syntax_note(p, content)

    def edit_file(self, path: str, old: str, new: str, **_):
        p = _safe(self.root, path)
        rel = str(p.relative_to(self.root))
        if _is_secret(p):
            return "Refused: I do not edit secrets/keys files."
        if not p.is_file():
            return f"No such file: {path}"
        from core import coder_tools as ct
        text, nl = _read_nl(p)
        old = ct.strip_line_numbers(old.replace("\r\n", "\n"))
        new = ct.strip_line_numbers(new.replace("\r\n", "\n"))
        updated, how, msg = ct.apply_edit(text, old, new)
        if updated is None:
            return "Edit refused: " + msg
        self._backup_and_undo(p, rel)
        _write_nl(p, updated, nl)
        self.changed.setdefault(rel, "edited")
        self.log(f"edited {rel} ({how} match)")
        return f"{rel} edited ({how} match)." + self._syntax_note(p, updated)

    def apply_block(self, path: str, old: str, new: str):
        """One SEARCH/REPLACE block from the guided style. Returns (applied, message)."""
        from core import coder_tools as ct
        try:
            p = _safe(self.root, path.strip().lstrip("./\\") if not Path(path).is_absolute() else path)
        except PermissionError:
            return False, "that path is outside the project"
        rel = str(p.relative_to(self.root))
        if _is_secret(p):
            return False, "refused (secrets/keys file)"
        old = ct.strip_line_numbers(old.replace("\r\n", "\n"))
        new = ct.strip_line_numbers(new.replace("\r\n", "\n"))
        if old.strip() == "":
            if p.exists():
                return False, "the file already exists: copy the exact lines to change in SEARCH"
            self._backup_and_undo(p, rel)
            p.parent.mkdir(parents=True, exist_ok=True)
            _write_nl(p, new if new.endswith("\n") else new + "\n")
            self.changed[rel] = "new"
            self.log(f"created {rel}")
            return True, "created" + self._syntax_note(p, new)
        if not p.is_file():
            return False, "no such file (to make a new one leave SEARCH empty)"
        text, nl = _read_nl(p)
        updated, how, msg = ct.apply_edit(text, old, new)
        if updated is None:
            return False, msg
        self._backup_and_undo(p, rel)
        _write_nl(p, updated, nl)
        self.changed.setdefault(rel, "edited")
        self.log(f"edited {rel} ({how} match)")
        return True, f"({how} match)" + self._syntax_note(p, updated)

    # -- commands
    def classify(self, cmd: str) -> str:
        low = cmd.strip()
        if any(re.search(b, low, re.I) for b in BLOCKED_CMD):
            return "block"
        if not _META.search(low) and any(re.search(a, low, re.I) for a in AUTO_CMD):
            return "auto"
        return "auto" if self.auto_run else "ask"

    def _exec(self, cmd: str) -> str:
        try:
            # No .pyc files: a same-size edit (a - b -> a + b) made within the same second
            # would otherwise run the OLD cached code and make a correct fix look broken.
            env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
            r = subprocess.run(cmd, shell=True, cwd=self.root, capture_output=True, env=env,
                               text=True, timeout=CMD_TIMEOUT, errors="replace")
            return _compact(f"exit code {r.returncode}\n{r.stdout}\n{r.stderr}".strip())
        except subprocess.TimeoutExpired:
            return f"Timed out after {CMD_TIMEOUT}s."

    def run_command(self, command: str, **_):
        kind = self.classify(command)
        if kind == "block":
            return "Refused: this command is destructive and is never run by me."
        command = re.sub(r"^(python|py)(\s)", lambda m: _project_python(self.root) + m.group(2),
                         command.strip(), count=1)
        if re.match(r"^pytest\b", command):
            command = f"{_project_python(self.root)} -m {command}"
        if re.match(r"^pip3?\s", command):          # install into the project's venv, not globally
            command = re.sub(r"^pip3?\s+", f"{_project_python(self.root)} -m pip ", command, count=1)
        self.log(f"running: {command}")
        out = self._exec(command) if kind == "auto" else self._ask_then_run(command)
        if re.search(r"(pytest|unittest|\btest\b|check|compile|build|tsc|lint)", command, re.I):
            self.dirty = False
            m = re.match(r"\s*exit code (-?\d+)", out)
            if m:
                self.last_test_passed = int(m.group(1)) == 0
        return out

    def _ask_then_run(self, command: str) -> str:
        from core import confirm
        box = {"started": False, "out": None}

        def _do():
            box["started"] = True
            box["out"] = self._exec(command)
            return "Command finished."

        t0 = time.monotonic()
        while confirm.pending_title() and time.monotonic() - t0 < 30:
            time.sleep(0.5)                       # another banner is up; wait our turn
        msg = confirm.request("coder-cmd", "Run this command?", f"{command}\n(in {self.root})", _do)
        if msg.startswith(("I cannot", "Could not")):
            return "The user could not be asked, so the command was not run."
        self.log("waiting for your CONFIRM on the screen...")
        t0, gone_at = time.monotonic(), None
        while time.monotonic() - t0 < 110:
            if box["out"] is not None:
                return box["out"]
            if not confirm.pending_title() and not box["started"]:
                gone_at = gone_at or time.monotonic()
                if time.monotonic() - gone_at > 3:
                    return "The user declined (or did not answer), so the command was not run."
            else:
                gone_at = None
            time.sleep(0.3)
        return "No answer from the user in time; the command was not run."


# ── the agent loop ───────────────────────────────────────────────────────────
SYSTEM = """You are Mira's coding agent, working inside ONE project folder on the user's computer.
Each turn you answer with ONE JSON object and nothing else. Either one action:
  {"thought": "<one short sentence>", "tool": "<name>", "args": { ... }}
or up to 5 actions run in order in a single turn (this saves API calls, so batch whenever the steps do
not depend on a reply you have not seen yet, e.g. read 3 files, or edit then run the tests):
  {"actions": [{"tool": "...", "args": {...}}, {"tool": "...", "args": {...}}]}
Tools:
  plan         {"steps": ["step 1", "step 2"]}   (do this first for any task with more than one edit)
  ask_user     {"question": "..."}               (ONLY when you truly cannot choose; the user answers by voice)
  list_files   {"path": "."}
  outline      {"path": "a.py"}                 (Python: classes/functions with line numbers, cheap)
  read_symbol  {"path": "a.py", "name": "Class.method"}   (Python: read just that function)
  read_file    {"path": "src/a.py", "start": 1, "end": 120}
  search       {"pattern": "regex", "path": "."}
  search_web   {"query": "exact error message or API question"}   (use when stuck on an unknown error)
  write_file   {"path": "new_or_whole_file.py", "content": "<entire file>"}
  edit_file    {"path": "a.py", "old": "<exact existing text, unique>", "new": "<replacement>"}
  run_command  {"command": "pytest -q"}
  finish       {"summary": "<2-3 plain sentences for the user: what you did and the result>"}
Rules:
- Look before you change. The prompt already holds a repo map, local search hits and, for bug/test
  tasks, a local test run: use them first. For Python prefer outline + read_symbol over whole files.
- A write/edit of a .py file reports "Syntax OK" or the syntax error: fix errors at once.
- Prefer edit_file for small changes (copy 'old' exactly from read_file output, without line numbers).
  Use write_file only for new files or complete rewrites.
- After changing code, run the project's tests or build (or at least a syntax check) and fix failures.
- Keep changes minimal and in the project's existing style. Do not touch unrelated files.
- Paths are relative to the project folder. Never use '..'.
- If a tool says it refused something, do not retry it; choose another way or finish and say so.
- Before finish you will get an automatic review of your own diff: read it critically.
- Call finish as soon as the task is done or truly blocked. Be honest: if tests still fail, say so.
Output valid JSON only (escape newlines inside strings as \\n)."""


# ── repo map: what each file defines (local, free) ──────────────────────────
_NAMES = re.compile(r"^\s*(?:export\s+)?(?:default\s+)?(?:async\s+)?(?:function\*?|class|interface|"
                    r"struct|fn|func|def|type|enum|public\s+class)\s+([A-Za-z_]\w*)", re.M)
_CODE_EXT = {".py", ".js", ".jsx", ".ts", ".tsx", ".go", ".rs", ".java", ".cs", ".php", ".rb", ".cpp", ".c", ".h"}


def _repo_map(root: Path, files: list[str], limit: int = 7000) -> str:
    rows = []
    for rel in files:
        fp = root / rel
        if fp.suffix not in _CODE_EXT:
            continue
        try:
            src = fp.read_text(encoding="utf-8", errors="replace")
        except Exception:
            continue
        if fp.suffix == ".py":
            try:
                tree = ast.parse(src)
                names = []
                for n in tree.body:
                    if isinstance(n, ast.ClassDef):
                        meths = [m.name for m in n.body if isinstance(m, (ast.FunctionDef, ast.AsyncFunctionDef))][:5]
                        names.append(f"{n.name}({', '.join(meths)})" if meths else n.name)
                    elif isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        names.append(n.name)
                doc = (ast.get_docstring(tree) or "").strip().splitlines()
                tail = f"  # {doc[0][:70]}" if doc else ""
                rows.append(f"{rel}: {', '.join(names[:10]) or '-'}{tail}")
                continue
            except SyntaxError:
                rows.append(f"{rel}: (syntax error)")
                continue
        found = list(dict.fromkeys(_NAMES.findall(src)))[:8]
        rows.append(f"{rel}: {', '.join(found) or '-'}")
    out = "\n".join(rows)
    return out if len(out) <= limit else out[:limit] + "\n...[map cut]"


# ── bad-JSON repair (local, so a sloppy reply does not cost another API call) ─
def _norm(obj):
    if isinstance(obj, dict) and isinstance(obj.get("actions"), list):
        obj = obj["actions"]
    if isinstance(obj, dict):
        obj = [obj]
    if isinstance(obj, list):
        acts = [a for a in obj if isinstance(a, dict) and "tool" in a]
        return acts[:5] or None
    return None


def _parse_actions(raw: str):
    if not raw:
        return None
    i, j = raw.find("{"), raw.rfind("}")
    if i == -1 or j <= i:
        return None
    span = raw[i:j + 1]
    for attempt in (span, re.sub(r",\s*([}\]])", r"\1", span)):
        try:
            got = _norm(json.loads(attempt, strict=False))   # strict=False: raw newlines inside strings
            if got:
                return got
        except Exception:
            pass
    dec, pos, objs = json.JSONDecoder(strict=False), 0, []   # several objects glued together
    while True:
        k = raw.find("{", pos)
        if k == -1:
            break
        try:
            o, end = dec.raw_decode(raw[k:])
            objs.append(o)
            pos = k + end
        except Exception:
            pos = k + 1
    return _norm(objs)


# ── a task that stopped half way (question or step limit) can be resumed ─────
SESSION_DIR = Path.home() / ".mira" / "sessions"
SESSION_TTL = 30 * 60


def _session_file(root: Path) -> Path:
    safe = re.sub(r"[^A-Za-z0-9_.-]", "_", str(root))[-120:]
    return SESSION_DIR / f"{safe}.json"


def _save_session(root: Path, task: str, history: list, plan: list, question: str):
    SESSION_DIR.mkdir(parents=True, exist_ok=True)
    _session_file(root).write_text(json.dumps({
        "ts": time.time(), "task": task, "plan": plan, "question": question,
        "history": [[a, o[:600]] for a, o in history[-20:]]}), encoding="utf-8")


def _load_session(root: Path):
    f = _session_file(root)
    try:
        d = json.loads(f.read_text(encoding="utf-8"))
        if time.time() - d["ts"] < SESSION_TTL:
            return d
    except Exception:
        pass
    return None


def _clear_session(root: Path):
    _session_file(root).unlink(missing_ok=True)


# ── prompt ───────────────────────────────────────────────────────────────────
def _prompt(task: str, tree: str, notes: str, pre: str, plan: list, history: list) -> str:
    parts = [f"TASK: {task}\n", f"PROJECT:\n{tree}\n"]
    if notes:
        parts.append(f"PROJECT NOTES (MIRA.md):\n{notes}\n")
    if pre:
        parts.append(pre)
    if plan:
        parts.append("YOUR PLAN:\n" + "\n".join(f"- {x}" for x in plan) + "\n")
    if history:
        parts.append("WHAT HAS HAPPENED SO FAR:")
        for i, (act, obs) in enumerate(history):
            recent = i >= len(history) - 8
            parts.append(f"[{i + 1}] {act}\n -> {obs if recent else obs[:200]}")
    parts.append("\nReply with the next JSON (one action, or an \"actions\" list).")
    return "\n".join(parts)


def _max_steps(cfg: dict) -> int:
    try:
        return max(3, min(60, int(str(cfg.get("max_steps") or 25))))
    except ValueError:
        return 25


def _prefetch(s: Session, task: str) -> str:
    """Local work before the agent's first model call: run the tests first when the task is about
    a bug, then rank the project's functions against the task (BM25) and the failure output."""
    from core import coder_tools as ct
    out, baseline = [], ""
    cmd = ct.detect_test_command(s.root)
    if cmd and re.search(r"\b(fix|bug|error|fail\w*|test\w*|crash\w*|broken|debug|exception)\b", task, re.I):
        s.log("running the tests first, locally")
        _, baseline = _verify(s, cmd)
        out.append(f"BASELINE TEST RUN (done locally with `{cmd}`):\n{baseline}\n")
    files = sorted(str(p.relative_to(s.root)) for p in _walk(s.root) if not _is_secret(p))
    snippets = ct.retrieve(s.root, files, task, baseline, k=3, budget=4500)
    if snippets:
        out.append("LIKELY RELEVANT CODE (ranked locally against your task; line numbers are for reading):\n"
                   + snippets + "\n")
    return "\n".join(out)


GUIDED_SYSTEM = """You change code. Answer ONLY in this format and write nothing else.

To change an existing file, copy the exact lines to replace, then write the new lines:

FILE: path/to/file.py
<<<<<<< SEARCH
exact existing lines (3 to 8 lines, unique in the file)
=======
the new lines
>>>>>>> REPLACE

To create a new file, leave SEARCH empty:

FILE: path/to/new_file.py
<<<<<<< SEARCH
=======
the whole new file
>>>>>>> REPLACE

If you must see another file before you can answer, write only:  NEED: path/to/file

Finish with one line:  SUMMARY: what you changed, in one sentence.
Rules: keep the file's indentation; do not copy the line numbers; change only what the task needs;
several FILE blocks are fine; no explanations outside this format."""

_WANTS_BASELINE = re.compile(r"\b(fix|bug|error|fail\w*|test\w*|crash\w*|broken|debug|exception|wrong|not working)\b", re.I)
_READONLY = re.compile(r"\b(explain|what|why|how|summari[sz]e|review|where|list|show|describe|tell me)\b", re.I)
_CHANGE = re.compile(r"\b(fix|add|implement|change|rename|create|write|refactor|update|remove|delete|make|build|"
                     r"support|handle|correct|replace|convert|improve|optimi[sz]e)\b", re.I)


def _pick_style(cfg: dict, parameters: dict, task: str) -> str:
    style = str(parameters.get("style") or cfg.get("coder_style") or "auto").lower()
    if style not in ("auto", "guided", "agent"):
        style = "auto"
    if style == "auto":
        # What the sentence STARTS with decides ("explain what add does" is a question even
        # though "add" is also an edit word). Polite openers are skipped.
        words = re.sub(r"^(?:(?:please|mira|hey|ok|okay|can you|could you|would you|kindly|and|now|just|i want you to|i want to|i need you to)\b[\s,]*)+",
                       "", task.strip().lower()).split()
        first = re.sub(r"[^a-z]", "", words[0]) if words else ""
        if first and _READONLY.fullmatch(first):
            return "agent"                   # questions about the code need exploring, not editing
        if first and _CHANGE.fullmatch(first):
            return style
        if _READONLY.search(task) and not _CHANGE.search(task):
            return "agent"
    return style


def _verify(s: Session, cmd: str):
    """Run the project's tests. -> (passed True/False, output). passed is None if it did not run."""
    if cmd.startswith("python -m pytest"):
        probe = subprocess.run(f'{_project_python(s.root)} -c "import pytest"', shell=True,
                               cwd=s.root, capture_output=True, text=True)
        if probe.returncode != 0:
            cmd = "python -m unittest discover -q"
    out = s.run_command(cmd)
    if out.startswith(("Refused", "The user", "No answer")):
        return None, out
    m = re.match(r"\s*exit code (-?\d+)", out)
    return (m is not None and int(m.group(1)) == 0), out


def _guided_prompt(task, tree, notes, snippets, baseline, extra, feedback, add_tests):
    parts = [f"TASK: {task}", f"PROJECT FILES:\n{tree[:3500]}"]
    if notes:
        parts.append(f"PROJECT NOTES:\n{notes[:1500]}")
    if baseline:
        parts.append("TEST RESULT BEFORE ANY CHANGE:\n" + baseline[-2500:])
    if snippets:
        parts.append("RELEVANT CODE (found for you; the numbers are line numbers, do not copy them):\n" + snippets)
    for rel, txt in extra:
        parts.append(f"### {rel} (whole file)\n{txt}")
    if feedback:
        parts.append(feedback)
    if add_tests:
        parts.append("This project has no tests. Also create ONE small unittest file "
                     "(tests/test_<topic>.py) that checks the new behaviour.")
    parts.append("Answer now in the FILE / SEARCH / REPLACE format.")
    return "\n\n".join(parts)


def _guided(s: Session, task: str, tree: str, notes: str, files: list, gemini):
    """Python finds the code and checks the result; the model only writes the edit.
    -> (status, text, calls): status is done / failed / error / stopped."""
    from core import coder_state, coder_tools as ct
    cmd = ct.detect_test_command(s.root)
    base_out, calls = "", 0
    if cmd and _WANTS_BASELINE.search(task):
        s.log("running the tests first, locally")
        _, base_out = _verify(s, cmd)
    add_tests = (not cmd) and any(f.endswith(".py") for f in files) \
        and bool(re.search(r"\b(add|implement|create|write|build)\b", task, re.I))
    last_out, feedback, extra, need_left, last_notes = base_out, "", [], 3, ""

    for rnd in range(1, 4):
        if coder_state.CANCEL.is_set():
            return "stopped", "", calls
        s.log(f"guided round {rnd}: asking the AI for one edit")
        snippets = ct.retrieve(s.root, files, task, last_out)
        while True:
            prompt = _guided_prompt(task, tree, notes, snippets, base_out if rnd == 1 else "",
                                    extra, feedback, add_tests)
            _trace("guided_prompt", round=rnd, chars=len(prompt), prompt=prompt)
            raw = gemini.text(prompt, tier=gemini.CODE,
                              config={"system_instruction": GUIDED_SYSTEM, "temperature": 0.2},
                              timeout_ms=90_000)
            calls += 1
            _trace("guided_reply", round=rnd, reply=raw)
            if not raw:
                return "error", "no AI model answered", calls
            parsed = ct.parse_blocks(raw)
            if parsed["need"] and need_left > 0:        # it asked to see another file
                need_left -= 1
                for rel in parsed["need"][:2]:
                    try:
                        fp = _safe(s.root, rel)
                        if _is_secret(fp) or not fp.is_file():
                            continue
                        text = _read_nl(fp)[0]
                        extra.append((rel, "\n".join(f"{i + 1}: {l}" for i, l in enumerate(text.splitlines()[:300]))))
                    except Exception:
                        continue
                continue
            break
        if not parsed["edits"]:
            feedback = "Your last answer had no FILE / SEARCH / REPLACE block. Answer ONLY in that format."
            last_notes = feedback
            continue
        notes_list, applied, syntax_bad = [], 0, False
        for path, old, new in parsed["edits"][:8]:
            ok, msg = s.apply_block(path, old, new)
            notes_list.append(f"- {path}: " + ("applied " if ok else "FAILED: ") + msg)
            applied += 1 if ok else 0
            syntax_bad = syntax_bad or ("SYNTAX ERROR" in msg) or ((not cmd) and "LINT:" in msg)
        last_notes = "\n".join(notes_list)
        _trace("guided_apply", round=rnd, notes=last_notes)
        if not applied:
            feedback = ("YOUR LAST ATTEMPT:\n" + last_notes +
                        "\nNothing was changed. Copy the lines to replace exactly as they appear in the code above.")
            continue
        if cmd:
            passed, out = _verify(s, cmd)
            last_out = out
        else:
            passed, out = (not syntax_bad), ""
        _trace("guided_verify", round=rnd, passed=passed, output=out[-1500:])
        if passed and not syntax_bad:
            verdict = ("The tests pass." if cmd else
                       "This project has no tests, so I only checked the syntax.")
            return "done", f"{(parsed['summary'] or 'Made the change').rstrip('.')}. {verdict}", calls
        feedback = ("YOUR LAST ATTEMPT:\n" + last_notes + "\nTEST RESULT AFTER YOUR LAST ATTEMPT:\n" +
                    (out[-2500:] if cmd else "a file you edited has a syntax error") +
                    "\nThe code is now changed as you wrote it. Fix what still fails, in the same format.")
    detail = ("GUIDED ATTEMPTS (they did not finish the task):\n" + last_notes +
              ("\nLAST TEST OUTPUT:\n" + last_out[-1500:] if last_out else "") + "\n")
    return "failed", detail, calls


def _test_gate(s: Session):
    """('ok' | 'fail' | 'skip', output). Called when the model says it is done: if the project
    has tests and they have not passed since the last edit, run them here, locally."""
    from core import coder_tools as ct
    cmd = ct.detect_test_command(s.root)
    if not cmd or not s.originals:
        return "skip", ""
    if s.last_test_passed is True:
        return "ok", ""
    passed, out = _verify(s, cmd)
    s.last_test_passed = passed
    if passed is None:
        return "skip", out
    return ("ok" if passed else "fail"), out


def run(parameters: dict, player=None, session_memory=None) -> str:
    from core import coder_state
    if not coder_state.RUNNING.acquire(blocking=False):
        return "Sir, I am already working on a coding task. Say stop to cancel it first."
    coder_state.CANCEL.clear()
    try:
        return _run(parameters or {}, player)
    finally:
        coder_state.RUNNING.release()


def _run(parameters: dict, player=None) -> str:
    from core import coder_state, gemini
    said = str(parameters.get("task", "")).strip()
    if not said:
        return "Sir, tell me what you want me to do in the project."
    cfg = _cfg()
    root, err = _resolve_project(parameters.get("project_path", ""), cfg.get("project_folder", ""))
    if not root:
        return f"Sir, {err}"

    _remember_project(root)
    s = Session(root, bool(cfg.get("auto_run", False)), player)
    files = sorted(str(p.relative_to(root)) for p in _walk(root) if not _is_secret(p))
    if len(files) > 40:
        listing = _repo_map(root, files) or "\n".join(files[:250])
        tree = f"{len(files)} files. Repo map (file: what it defines):\n{listing}"
    else:
        tree = "\n".join(files) + "\n\n" + _repo_map(root, files, 3000)
    notes_p = root / "MIRA.md"
    notes = notes_p.read_text(encoding="utf-8", errors="replace")[:4000] if notes_p.exists() else ""

    # resume a task that was waiting for an answer or ran out of steps
    task, history, resumed = said, [], False
    sess = None if parameters.get("is_new_task") else _load_session(root)
    if sess:
        resumed = True
        task, s.plan = sess["task"], sess.get("plan", [])
        history = [(a, o) for a, o in sess["history"]]
        if sess.get("question"):
            history.append(("ask_user", f"The user answered: {said}"))
        else:
            history.append(("(resume)", f"The user says: {said}. Carry on and finish the task."))
        s.log("resuming the earlier task")
    _clear_session(root)

    s.log(f"working on '{task[:80]}' in {root.name}")
    gemini.set_preferred(gemini.CODE, str(cfg.get("coder_ai") or ""))
    ai_snap = gemini.snapshot()                         # to report which AIs did this task
    style = _pick_style(cfg, parameters, task)
    _trace("task", task=task, style=style, project=str(root), resumed=resumed,
           preferred_ai=str(cfg.get("coder_ai") or ""))
    pre = "" if (resumed or style != "agent") else _prefetch(s, task)
    bad_json, steps, calls, gate_rejections = 0, _max_steps(cfg), 0, 0
    tools = {"plan": s.plan_, "ask_user": s.ask_user, "search_web": s.search_web,
             "list_files": s.list_files, "read_file": s.read_file, "search": s.search,
             "outline": s.outline, "read_symbol": s.read_symbol,
             "write_file": s.write_file, "edit_file": s.edit_file, "run_command": s.run_command}
    started = time.monotonic()

    def _done_text(summary: str) -> str:
        st = s.summary_line()
        diff_file = s.save_diff()
        used = gemini.used_since(ai_snap)
        _trace("task_end", ais_used=used, calls=calls, changed=st)
        s.log(f"finished in {calls} AI call(s) [{used}]. {summary} Changed: {st}." +
              (f" Full diff: {diff_file}" if diff_file else ""))
        _clear_session(root)
        return f"Sir, in {root.name}: {summary}" + (f" Changed: {st}. Say undo to revert the whole task." if s.originals else "")

    def _stopped() -> str:
        _clear_session(root)
        s.save_diff()
        s.log(f"stopped by the user. Changed: {s.summary_line()}.")
        return f"Sir, stopped. Changed: {s.summary_line()}. Say undo to revert."

    if style != "agent" and not resumed:
        status, text, used = _guided(s, task, tree, notes, files, gemini)
        calls += used
        _trace("guided_end", status=status, calls=used)
        if status == "done":
            return _done_text(text)
        if status == "stopped":
            return _stopped()
        if status == "error" or style == "guided":
            _clear_session(root)
            if status == "error":
                from core import providers
                hint = "" if providers.rungs_for("smart") else (
                    " No backup AI is set up: open the gear menu, AI & coding, add a key and press Test.")
                return f"Sir, no AI model answered right now.{hint}"
            return (f"Sir, I could not finish that in {root.name} after 3 tries; the tests still fail. "
                    f"Changed so far: {s.summary_line()}. Say undo to revert, or switch the Coder style "
                    f"to auto so the step-by-step agent can try as well.")
        s.log("the guided attempt did not finish; the step-by-step agent takes over")
        pre = text + "\n" + _prefetch(s, task)

    for step in range(1, steps + 1):
        if coder_state.CANCEL.is_set():
            return _stopped()
        if time.monotonic() - started > 20 * 60:
            break
        calls += 1
        raw = gemini.text(_prompt(task, tree, notes, pre, s.plan, history), tier=gemini.CODE,
                          config={"system_instruction": SYSTEM}, timeout_ms=90_000)
        _trace("agent_reply", step=step, reply=raw)
        acts = _parse_actions(raw)
        if not acts:
            bad_json += 1
            if bad_json >= 3:
                _save_session(root, task, history, s.plan, "")
                from core import providers
                hint = "" if providers.rungs_for("smart") else (
                    " No backup AI is set up: open the gear menu, AI PROVIDERS, add a key and press Test.")
                return ("Sir, no AI model is answering properly right now (limits, outage or bad "
                        "replies). Say continue in a minute and I will pick up." + hint)
            history.append(("(invalid reply)", "Your last reply was not a valid JSON action. "
                                               "Reply with exactly one JSON object."))
            continue
        bad_json = 0

        for action in acts:
            if coder_state.CANCEL.is_set():
                return _stopped()
            name, args = str(action.get("tool")), action.get("args") or {}
            if not isinstance(args, dict):
                args = {}
            if name == "finish":
                summary = str(args.get("summary") or "Done.").strip()
                if s.originals and not s.reviewed:          # automatic self-review, once
                    s.reviewed = True
                    stats = s.diff_stats()
                    diff = _clip("\n\n".join(d for *_, d in stats), 3500)
                    note = ("REVIEW (automatic). Here is your full diff:\n" + diff +
                            "\n\nRead it critically: bugs, leftover debug code, a forgotten file, "
                            "something outside the task."
                            + (" You edited after the last test run, so run the tests again now." if s.dirty else "")
                            + " If it is all correct, call finish again.")
                    history.append(("finish (review first)", note))
                    s.log("reviewing my own changes")
                    break
                state, out = _test_gate(s)             # Python checks; the model's "done" is not enough
                if state == "fail":
                    gate_rejections += 1
                    if gate_rejections <= 2:
                        history.append(("finish (not accepted)",
                                        "NOT ACCEPTED: you said done, but the project's tests fail:\n"
                                        + out[-2500:] + "\nFix this, then call finish again."))
                        s.log("the tests still fail, so I am not accepting 'done' yet")
                        break
                    summary = "I could not get the tests to pass. " + summary
                return _done_text(summary)
            if name == "ask_user":
                q = str(args.get("question") or "I need one detail.").strip()
                _save_session(root, task, history, s.plan, q[:400])
                s.log(f"asking you: {q}")
                return f"Sir, I need to know: {q} Tell me and I will carry on."
            fn = tools.get(name)
            if fn is None:
                history.append((f"{name} {args}", f"Unknown tool. Use one of: {', '.join(tools)}, finish."))
                break
            try:
                obs = str(fn(**args))
            except PermissionError as e:
                obs = f"Refused: {e}"
            except TypeError as e:
                obs = f"Bad arguments: {e}"
            except Exception as e:
                obs = f"Error: {type(e).__name__}: {e}"
            history.append((f"{name} {str(args)[:120]}", obs))
            s.log(f"step {step}: {name}")
            if obs.startswith(("Refused", "Edit refused", "Error", "Bad arguments", "No such")) \
                    or "SYNTAX ERROR" in obs:
                break          # the rest of the batch may depend on this; let the model look

    _save_session(root, task, history, s.plan, "")
    return (f"Sir, I ran out of steps before finishing. Changed so far: {s.summary_line()}. "
            "Say continue and I will pick up from there.")
