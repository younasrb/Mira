"""Measure how good Mira's coder really is, and whether a change made it better.

    python tools/eval_coder.py --validate     # no AI: proves every task is fair
    python tools/eval_coder.py                # all 15 tasks with your real models
    python tools/eval_coder.py --only top_n   # one task
    python tools/eval_coder.py --limit 5      # first five
    python tools/eval_coder.py --style guided # or: agent / auto  (compare the two ways of working)

It prints, per task, PASS/FAIL, AI calls used and seconds, then the pass rate.
Run it before and after a change; if the number drops, the change was not an
improvement. Uses only the Python standard library. Tasks live in coder_tasks.py.
"""
import argparse
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from coder_tasks import TASKS  # noqa: E402


def _write(d: Path, files: dict):
    for rel, txt in files.items():
        (d / rel).parent.mkdir(parents=True, exist_ok=True)
        (d / rel).write_text(txt, encoding="utf-8")


def _tests_pass(d: Path) -> bool:
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")   # no stale .pyc after a same-size edit
    r = subprocess.run([sys.executable, "-m", "unittest", "-q"], cwd=d, env=env,
                       capture_output=True, text=True, timeout=60)
    return r.returncode == 0


def validate() -> int:
    bad = 0
    for t in TASKS:
        d = Path(tempfile.mkdtemp(prefix=f"mira_eval_{t['id']}_"))
        try:
            _write(d, t["files"])
            before = _tests_pass(d)
            _write(d, t["solution"])
            after = _tests_pass(d)
            ok = (not before) and after
            bad += 0 if ok else 1
            print(f"{'ok ' if ok else 'BAD'} {t['id']:20} fails-before={not before} passes-after={after}")
        finally:
            shutil.rmtree(d, ignore_errors=True)
    print(f"\n{len(TASKS) - bad}/{len(TASKS)} tasks are valid")
    return 1 if bad else 0


def evaluate(only, limit, style=None) -> int:
    from core import gemini
    import plugins.coder as coder
    calls = {"n": 0}
    real_text = gemini.text

    def counting(*a, **kw):
        calls["n"] += 1
        return real_text(*a, **kw)
    gemini.text = counting

    tasks = [t for t in TASKS if not only or t["id"] == only][: limit or None]
    passed = 0
    for t in tasks:
        d = Path(tempfile.mkdtemp(prefix=f"mira_eval_{t['id']}_"))
        calls["n"] = 0
        t0 = time.time()
        try:
            _write(d, t["files"])
            coder._clear_session(d.resolve())
            msg = coder.run({"task": t["task"], "project_path": str(d), "is_new_task": True,
                             **({"style": style} if style else {})})
            ok = _tests_pass(d)
            passed += ok
            print(f"{'PASS' if ok else 'FAIL'} {t['id']:20} {calls['n']:2d} AI calls {time.time() - t0:5.1f}s"
                  + ("" if ok else f"   | {msg[:90]}"))
        except Exception as e:                                   # noqa: BLE001
            print(f"ERR  {t['id']:20} {type(e).__name__}: {e}")
        finally:
            shutil.rmtree(d, ignore_errors=True)
    print(f"\npass rate: {passed}/{len(tasks)}   (style: {style or 'from settings'})")
    return 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--validate", action="store_true")
    ap.add_argument("--only")
    ap.add_argument("--limit", type=int)
    ap.add_argument("--style", choices=["auto", "guided", "agent"])
    a = ap.parse_args()
    sys.exit(validate() if a.validate else evaluate(a.only, a.limit, a.style))
