"""Check Mira's setup from the command line (no window needed).

    python tools/doctor.py          quick checks (offline)
    python tools/doctor.py --live   also test the internet and every AI
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from core import doctor  # noqa: E402

ICON = {"ok": "OK  ", "warn": "WARN", "fail": "FAIL"}

if __name__ == "__main__":
    results = doctor.run_checks(live="--live" in sys.argv)
    for r in results:
        fix = f"   -> {r['fix']['label']}" if r.get("fix") else ""
        print(f"[{ICON[r['status']]}] {r['title']:<18} {r['message']}{fix}")
    ok, warn, fail = doctor.summary(results)
    print(f"\n{ok} ok, {warn} to look at, {fail} to fix")
    sys.exit(1 if fail else 0)
