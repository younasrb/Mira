"""
Helpers that make SMALL models code well.

A small model is weak at three things: choosing what to look at, producing exact
JSON with code inside it, and copying lines perfectly. So Python does those jobs:

  * retrieve()      finds the relevant functions with BM25 ranking (no AI, no internet),
                    and the exact lines a test traceback points at.
  * parse_blocks()  reads a plain SEARCH/REPLACE answer. No JSON, no escaping, so a
                    small model cannot break it with a stray quote or newline.
  * apply_edit()    applies a block even when the model copied the lines imperfectly
                    (different indentation, trailing spaces, a slightly wrong line),
                    and when it cannot, says which lines are the closest match.

All of it is pure Python with no network, so it is fast, free and testable.
"""
from __future__ import annotations

import ast
import difflib
import math
import os
import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

SKIP_DIRS = {".git", "node_modules", ".venv", "venv", "__pycache__", "dist", "build",
             ".mira_backups", ".idea", ".vscode", ".next", "target", ".pytest_cache"}
CODE_EXT = {".py", ".js", ".jsx", ".ts", ".tsx", ".go", ".rs", ".java", ".cs", ".php", ".rb",
            ".cpp", ".c", ".h", ".kt", ".swift", ".sh", ".html", ".css", ".json", ".md", ".txt", ".toml", ".yml", ".yaml"}
_STOP = set("the a an of to in is it and or for on with this that be as at by from not are was "
            "fix bug add make please can you i my me mira file code function project".split())


# ── retrieval ────────────────────────────────────────────────────────────────
@dataclass
class Chunk:
    path: str
    start: int            # 1-based first line
    end: int
    text: str
    name: str = ""


def tokenize(text: str) -> list[str]:
    out = []
    for word in re.findall(r"[A-Za-z_][A-Za-z0-9_]+", text):      # whole identifiers, digits and _ included
        parts = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", word).replace("_", " ").lower().split()
        out += [p for p in parts if len(p) > 1 and p not in _STOP]
        if len(parts) > 1:
            out.append(word.lower())
    return out


def _py_chunks(rel: str, src: str) -> list[Chunk]:
    tree = ast.parse(src)
    lines = src.splitlines()
    chunks: list[Chunk] = []

    def add(node, prefix=""):
        start = min([node.lineno] + [d.lineno for d in getattr(node, "decorator_list", [])])
        end = min(node.end_lineno, start + 79)
        chunks.append(Chunk(rel, start, end, "\n".join(lines[start - 1:end]), prefix + node.name))

    for n in tree.body:
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
            add(n)
        elif isinstance(n, ast.ClassDef):
            methods = [m for m in n.body if isinstance(m, (ast.FunctionDef, ast.AsyncFunctionDef))]
            if methods:
                for m in methods:
                    add(m, n.name + ".")
            else:
                add(n)
    if not chunks and lines:                       # a script with no functions
        chunks.append(Chunk(rel, 1, min(len(lines), 60), "\n".join(lines[:60]), "(module)"))
    return chunks


def _window_chunks(rel: str, src: str, size: int = 40, step: int = 30) -> list[Chunk]:
    lines = src.splitlines()
    out = []
    for i in range(0, max(1, len(lines)), step):
        seg = lines[i:i + size]
        if seg:
            out.append(Chunk(rel, i + 1, i + len(seg), "\n".join(seg)))
        if i + size >= len(lines):
            break
    return out


def project_chunks(root: Path, files: list[str], max_bytes: int = 400_000) -> list[Chunk]:
    chunks: list[Chunk] = []
    for rel in files:
        fp = root / rel
        if fp.suffix.lower() not in CODE_EXT:
            continue
        try:
            if fp.stat().st_size > max_bytes:
                continue
            src = fp.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        try:
            chunks += _py_chunks(rel, src) if fp.suffix == ".py" else _window_chunks(rel, src)
        except SyntaxError:
            chunks += _window_chunks(rel, src)
    return chunks


def bm25_rank(chunks: list[Chunk], query: str, k: int = 5, k1: float = 1.5, b: float = 0.75) -> list[Chunk]:
    q = Counter(tokenize(query))
    if not chunks or not q:
        return []
    docs = [tokenize(c.path + " " + c.name + " " + c.text) for c in chunks]
    n = len(docs)
    avg = sum(len(d) for d in docs) / n or 1.0
    df: Counter = Counter()
    for d in docs:
        df.update(set(d))
    scored = []
    for c, d in zip(chunks, docs):
        tf = Counter(d)
        score = 0.0
        for term, qw in q.items():
            if term not in tf:
                continue
            idf = math.log(1 + (n - df[term] + 0.5) / (df[term] + 0.5))
            f = tf[term]
            score += idf * (f * (k1 + 1)) / (f + k1 * (1 - b + b * len(d) / avg)) * min(qw, 3)
        # a name that appears in the query is the strongest signal there is
        if c.name and c.name.split(".")[-1].lower() in q:
            score *= 1.6
        if score > 0:
            scored.append((score, c))
    scored.sort(key=lambda x: -x[0])
    return [c for _, c in scored[:k]]


_TB = re.compile(r'File "([^"]+)", line (\d+)')
_PYTEST = re.compile(r"^([\w./\\-]+\.\w+):(\d+):", re.M)


def traceback_hits(output: str, root: Path) -> list[tuple[str, int]]:
    """(relative path, line) pairs mentioned in a traceback / compiler output, in project files only."""
    found, seen = [], set()
    for m in list(_TB.finditer(output)) + list(_PYTEST.finditer(output)):
        raw, line = m.group(1), int(m.group(2))
        try:
            p = Path(raw)
            rel = str((p if p.is_absolute() else root / p).resolve().relative_to(root.resolve()))
        except Exception:
            continue
        if (rel, line) not in seen and (root / rel).is_file():
            seen.add((rel, line))
            found.append((rel, line))
    return found


def retrieve(root: Path, files: list[str], task: str, failing_output: str = "",
             k: int = 4, budget: int = 7000, skip_paths: set | None = None) -> str:
    """The code a small model should see: the lines a failing test points at first, then the
    best BM25 matches for the task. Formatted with line numbers."""
    chunks = project_chunks(root, files)
    picked: list[Chunk] = []

    def overlaps(c: Chunk) -> bool:
        return any(p.path == c.path and not (c.end < p.start or c.start > p.end) for p in picked)

    for rel, line in traceback_hits(failing_output, root):
        for c in chunks:
            if c.path == rel and c.start <= line <= c.end and not overlaps(c):
                picked.append(c)
                break
    for c in bm25_rank(chunks, task + " " + failing_output[-800:], k=k + 3):
        if len(picked) >= k + len([1 for _ in traceback_hits(failing_output, root)][:2]):
            break
        if not overlaps(c):
            picked.append(c)
    out, used = [], 0
    for c in picked:
        body = "\n".join(f"{c.start + i}: {l}" for i, l in enumerate(c.text.splitlines()))
        block = f"### {c.path}  (lines {c.start}-{c.end}){'  ' + c.name if c.name else ''}\n{body}\n"
        if used + len(block) > budget and out:
            break
        out.append(block)
        used += len(block)
    return "\n".join(out)


# ── the answer format: plain SEARCH/REPLACE blocks ───────────────────────────
_BLOCK = re.compile(
    r"(?:^|\n)[ \t]*(?:FILE|File|file|PATH|Path)\s*:\s*[`'\"]?([^\n`'\"]+?)[`'\"]?[ \t]*\n"
    r"(?:[ \t]*```[a-zA-Z0-9_+-]*[ \t]*\n)?"
    r"[ \t]*<{5,9}[ \t]*SEARCH[ \t]*\n(.*?)\n?[ \t]*={5,9}[ \t]*\n(.*?)\n?[ \t]*>{5,9}[ \t]*REPLACE",
    re.S)
_NEED = re.compile(r"^[ \t]*NEED\s*:\s*[`'\"]?([^\n`'\"]+?)[`'\"]?[ \t]*$", re.M)
_SUMMARY = re.compile(r"^[ \t]*SUMMARY\s*:\s*(.+)$", re.M)


def parse_blocks(reply: str) -> dict:
    """{'edits': [(path, old, new)], 'need': [paths], 'summary': str}. Forgiving about code
    fences, a missing blank line, 5-9 marker characters, and quotes around the path."""
    reply = reply or ""
    edits = [(m.group(1).strip(), m.group(2), m.group(3)) for m in _BLOCK.finditer(reply)]
    need = [m.group(1).strip() for m in _NEED.finditer(reply)]
    summ = _SUMMARY.findall(reply)
    return {"edits": edits, "need": need if not edits else [],
            "summary": (summ[-1].strip() if summ else "")}


_NUMBERED = re.compile(r"^\s*\d+:( |$)")


def strip_line_numbers(block: str) -> str:
    """The snippets are shown with line numbers ("12: code"). A small model sometimes copies
    them into SEARCH. If EVERY non-empty line carries one, take them off."""
    lines = block.split("\n")
    real = [l for l in lines if l.strip()]
    if real and all(_NUMBERED.match(l) for l in real):
        return "\n".join(re.sub(r"^\s*\d+: ?", "", l) for l in lines)
    return block


# ── applying an edit even when the copy was imperfect ────────────────────────
def _indent(line: str) -> str:
    return line[:len(line) - len(line.lstrip(" \t"))]


def _reindent(new_lines: list[str], file_first: str, old_first: str) -> list[str]:
    """The model copied the lines at another indentation: move the replacement by the same amount."""
    fi, oi = _indent(file_first), _indent(old_first)
    if fi == oi:
        return new_lines
    first_new = next((l for l in new_lines if l.strip()), "")
    if _indent(first_new) != oi:              # the replacement is already at its own indentation
        return new_lines
    out = []
    for l in new_lines:
        if not l.strip():
            out.append(l)
        elif oi and l.startswith(oi):
            out.append(fi + l[len(oi):])
        elif not oi:
            out.append(fi + l)
        else:
            out.append(l)
    return out


def nearest(text: str, old: str, context: int = 1) -> tuple[float, int, str]:
    """(similarity 0..1, first line number, the file's closest lines) for an edit that did not match."""
    lines, olds = text.split("\n"), [l for l in old.split("\n")]
    n = max(1, len(olds))
    best, at = 0.0, 0
    target = "\n".join(l.strip() for l in olds)
    first = olds[0].strip() if olds else ""
    for i in range(0, max(1, len(lines) - n + 1)):
        if first and difflib.SequenceMatcher(None, lines[i].strip(), first).quick_ratio() < 0.5 and n > 1:
            continue
        win = "\n".join(l.strip() for l in lines[i:i + n])
        r = difflib.SequenceMatcher(None, win, target).ratio()
        if r > best:
            best, at = r, i
    lo, hi = max(0, at - context), min(len(lines), at + n + context)
    return best, at + 1, "\n".join(f"{j + 1}: {lines[j]}" for j in range(lo, hi))


def apply_edit(text: str, old: str, new: str, min_ratio: float = 0.86):
    """Returns (new_text or None, how, message). `how` is 'exact', 'indent', 'fuzzy' or 'failed'.
    Text uses \\n newlines (the caller keeps the file's own style)."""
    if old.strip() == "":
        return None, "failed", "SEARCH is empty but the file exists: copy the lines you want to change."
    n = text.count(old)
    if n == 1:
        return text.replace(old, new, 1), "exact", ""
    if n > 1:
        return None, "failed", (f"The SEARCH lines appear {n} times. Add one or two neighbouring "
                                "lines so they match exactly once.")
    lines, olds = text.split("\n"), old.split("\n")
    while olds and not olds[-1].strip():            # trailing blank lines in the copy do not matter
        olds.pop()
    while olds and not olds[0].strip():
        olds.pop(0)
    if not olds:
        return None, "failed", "SEARCH had no text."
    n_old = len(olds)
    key = [l.strip() for l in olds]
    hits = [i for i in range(0, len(lines) - n_old + 1)
            if [l.strip() for l in lines[i:i + n_old]] == key]
    new_lines = new.split("\n")
    if len(hits) == 1:
        i = hits[0]
        repl = _reindent(new_lines, lines[i], olds[0])
        return "\n".join(lines[:i] + repl + lines[i + n_old:]), "indent", ""
    if len(hits) > 1:
        return None, "failed", ("The SEARCH lines match in several places (ignoring indentation). "
                                "Add neighbouring lines to make them unique.")
    # fuzzy: one slightly wrong line should not sink the edit
    best, at, near = nearest(text, "\n".join(olds), context=0)
    if best >= min_ratio:
        i = at - 1
        repl = _reindent(new_lines, lines[i], olds[0])
        return "\n".join(lines[:i] + repl + lines[i + n_old:]), "fuzzy", ""
    _, _, shown = nearest(text, "\n".join(olds), context=2)
    return None, "failed", ("Those lines are not in the file. The closest lines are:\n" + shown)


# ── which command proves the work ────────────────────────────────────────────
def detect_test_command(root: Path) -> str:
    """The command that runs the project's own tests, or '' if there are none."""
    def has(globs) -> bool:
        for dp, dn, fn in os.walk(root):
            dn[:] = [d for d in dn if d not in SKIP_DIRS]
            if any(any(re.fullmatch(g, f) for g in globs) for f in fn):
                return True
        return False
    if (root / "package.json").exists():
        try:
            import json
            scripts = json.loads((root / "package.json").read_text(encoding="utf-8")).get("scripts", {})
            if "test" in scripts and "no test specified" not in scripts["test"]:
                return "npm test"
        except Exception:
            pass
    if (root / "Cargo.toml").exists():
        return "cargo test"
    if (root / "go.mod").exists():
        return "go test ./..."
    if has([r"test_.*\.py", r".*_test\.py"]) or (root / "tests").is_dir():
        return "python -m pytest -q -x --tb=short"      # coder.py falls back to unittest if pytest is missing
    return ""


# ── a free lint: names that are used but never defined or imported ────────────
def lint_python(src: str) -> list[str]:
    """Catches the classic small-model slip (using json.dumps without `import json`) with no
    extra install. Deliberately conservative: it only reports a name that is not defined,
    imported, assigned or a builtin ANYWHERE in the file, and it stays silent for files that
    use `import *`, exec/eval or globals()."""
    import builtins
    try:
        tree = ast.parse(src)
    except SyntaxError:
        return []
    if re.search(r"(\bexec\s*\(|\beval\s*\(|\bglobals\s*\(|\blocals\s*\(|__import__)", src):
        return []
    known = set(dir(builtins)) | {"__file__", "__name__", "__doc__", "__spec__", "__package__",
                                  "__path__", "__builtins__", "__class__", "__loader__", "WindowsError"}
    loads: list[tuple[str, int]] = []
    for n in ast.walk(tree):
        if isinstance(n, ast.Name):
            (loads.append((n.id, n.lineno)) if isinstance(n.ctx, ast.Load) else known.add(n.id))
        elif isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            known.add(n.name)
        elif isinstance(n, ast.arg):
            known.add(n.arg)
        elif isinstance(n, ast.Import):
            for a in n.names:
                known.add((a.asname or a.name).split(".")[0])
        elif isinstance(n, ast.ImportFrom):
            for a in n.names:
                if a.name == "*":
                    return []
                known.add(a.asname or a.name)
        elif isinstance(n, ast.ExceptHandler) and n.name:
            known.add(n.name)
        elif isinstance(n, (ast.Global, ast.Nonlocal)):
            known.update(n.names)
        elif isinstance(n, (ast.MatchAs, ast.MatchStar)) and getattr(n, "name", None):
            known.add(n.name)
        elif isinstance(n, ast.MatchMapping) and n.rest:
            known.add(n.rest)
    out, seen = [], set()
    for name, line in loads:
        if name not in known and name not in seen:
            seen.add(name)
            out.append(f"name '{name}' is used on line {line} but is never defined or imported")
    return out[:3]


# ── undo that survives a restart ──────────────────────────────────────────────
def write_manifest(folder: Path, root: Path, files: dict) -> None:
    """files: {relative path: True if the file existed before the task (a backup copy is
    in `folder`), False if the task created it}."""
    import json
    from datetime import datetime
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "manifest.json").write_text(json.dumps({
        "root": str(root), "created": datetime.now().isoformat(timespec="seconds"),
        "files": files, "restored": False}), encoding="utf-8")


def restore_latest(backup_root: Path, root: Path):
    """Put back every file the latest not-yet-reverted coding task in `root` changed.
    -> (number of files, folder name) or None when there is nothing to revert."""
    import json
    import shutil
    base = backup_root / root.name
    if not base.is_dir():
        return None
    for folder in sorted((d for d in base.iterdir() if d.is_dir()), reverse=True):
        mf = folder / "manifest.json"
        try:
            m = json.loads(mf.read_text(encoding="utf-8"))
        except Exception:
            continue
        if m.get("restored") or m.get("root") != str(root):
            continue
        n = 0
        for rel, existed in m["files"].items():
            dest = root / rel
            if existed and (folder / rel).is_file():
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(folder / rel, dest)
                n += 1
            elif not existed:
                dest.unlink(missing_ok=True)
                n += 1
        m["restored"] = True
        mf.write_text(json.dumps(m), encoding="utf-8")
        return n, folder.name
    return None
