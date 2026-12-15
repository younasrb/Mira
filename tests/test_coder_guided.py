"""Offline tests for the GUIDED coder style (the one made for small models).

No AI and no network: a scripted fake model answers, the real pipeline does everything
else (retrieval, edit parsing, fuzzy apply, running real unittest runs, fallback).
    python -m unittest discover -s tests
"""
import json
import pathlib
import shutil
import subprocess
import sys
import tempfile
import unittest

REPO = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "tools"))


def block(path, old, new):
    return f"FILE: {path}\n<<<<<<< SEARCH\n{old}\n=======\n{new}\n>>>>>>> REPLACE\n"


class Guided(unittest.TestCase):
    def setUp(self):
        self.cfg_file = REPO / "config" / "api_keys.json"
        self.saved = self.cfg_file.read_bytes() if self.cfg_file.exists() else None
        self.W = pathlib.Path(tempfile.mkdtemp(prefix="mira_guided_"))
        from core import gemini
        import plugins.coder as coder
        self.gemini, self.coder = gemini, coder
        self.real_text = gemini.text
        coder.BACKUP_ROOT, coder.SESSION_DIR = self.W / "_b", self.W / "_s"
        coder.PROJECTS_FILE, coder.LOG_DIR = self.W / "_p.json", self.W / "_logs"
        self.cfg_file.parent.mkdir(exist_ok=True)
        self.cfg_file.write_text(json.dumps({"gemini_api_key": "x" * 30, "plugin_config": {"coder": {}}}))
        self.prompts = []

    def tearDown(self):
        self.gemini.text = self.real_text
        if self.saved is None:
            self.cfg_file.unlink(missing_ok=True)
        else:
            self.cfg_file.write_bytes(self.saved)
        shutil.rmtree(self.W, ignore_errors=True)

    # helpers
    def script(self, replies):
        it = iter(replies)

        def fake(contents, **kw):
            self.prompts.append(contents)
            x = next(it)
            return x if isinstance(x, str) else json.dumps(x)
        self.gemini.text = fake

    def proj(self, name, files):
        d = self.W / name
        for k, v in files.items():
            (d / k).parent.mkdir(parents=True, exist_ok=True)
            (d / k).write_bytes(v if isinstance(v, bytes) else v.encode())
        return d

    def run_task(self, d, task, **extra):
        return self.coder.run({"task": task, "project_path": str(d), "is_new_task": True, **extra})

    CALC = {"calc.py": "def add(a, b):\n    return a - b\n\ndef mul(a, b):\n    return a * b\n",
            "test_calc.py": "import unittest\nfrom calc import add\nclass T(unittest.TestCase):\n    def test(self):\n        self.assertEqual(add(2, 3), 5)\nif __name__ == '__main__':\n    unittest.main()\n"}

    # tests
    def test_fix_in_one_call_with_local_context(self):
        d = self.proj("p", self.CALC)
        self.script([block("calc.py", "    return a - b", "    return a + b") + "SUMMARY: add now adds"])
        out = self.run_task(d, "add() gives wrong answers, fix it")
        self.assertEqual(len(self.prompts), 1)
        self.assertIn("RELEVANT CODE", self.prompts[0])
        self.assertIn("def add(a, b)", self.prompts[0])                  # found by Python, not by the model
        self.assertIn("TEST RESULT BEFORE", self.prompts[0])             # the failing test was run first, locally
        self.assertIn("The tests pass", out)
        self.assertIn("a + b", (d / "calc.py").read_text())

    def test_imperfect_copy_still_applies(self):
        d = self.proj("p", self.CALC)
        self.script([block("calc.py", "return a - b  ", "    return a + b")])            # indentation lost + trailing spaces
        out = self.run_task(d, "fix add")
        self.assertIn("The tests pass", out)
        self.assertEqual((d / "calc.py").read_text().splitlines()[1], "    return a + b")

    def test_wrong_search_gets_closest_lines_then_succeeds(self):
        d = self.proj("p", self.CALC)
        self.script([block("calc.py", "    return a minus b\n    done", "x"),
                     block("calc.py", "    return a - b", "    return a + b")])
        out = self.run_task(d, "fix add")
        self.assertEqual(len(self.prompts), 2)
        self.assertIn("closest lines", self.prompts[1])
        self.assertIn("The tests pass", out)

    def test_need_a_file_does_not_cost_a_round(self):
        d = self.proj("p", dict(self.CALC, **{"helpers.py": "SECRET_CONSTANT = 42\n"}))
        self.script(["NEED: helpers.py", block("calc.py", "    return a - b", "    return a + b")])
        self.run_task(d, "fix add")
        self.assertIn("SECRET_CONSTANT", self.prompts[1])

    def test_prose_answer_is_asked_again_in_the_format(self):
        d = self.proj("p", self.CALC)
        self.script(["I think the bug is in add().", block("calc.py", "    return a - b", "    return a + b")])
        out = self.run_task(d, "fix add")
        self.assertIn("ONLY in that format", self.prompts[1])
        self.assertIn("The tests pass", out)

    def test_repair_round_sees_the_new_failure(self):
        d = self.proj("p", self.CALC)
        self.script([block("calc.py", "    return a - b", "    return a * b"),            # still wrong
                     block("calc.py", "    return a * b\n\ndef mul", "    return a + b\n\ndef mul")])
        out = self.run_task(d, "fix add")
        self.assertIn("TEST RESULT AFTER YOUR LAST ATTEMPT", self.prompts[1])
        self.assertIn("The tests pass", out)

    def test_falls_back_to_the_agent_and_guided_only_gives_up_honestly(self):
        d = self.proj("p", self.CALC)
        junk = "I am not sure what to do."
        self.script([junk, junk, junk,                                                       # 3 guided rounds fail
                     {"tool": "edit_file", "args": {"path": "calc.py", "old": "return a - b", "new": "return a + b"}},
                     {"tool": "run_command", "args": {"command": "python -m unittest -q"}},
                     {"tool": "finish", "args": {"summary": "Fixed add."}}, {"tool": "finish", "args": {"summary": "Fixed add."}}])
        out = self.run_task(d, "fix add")
        self.assertIn("Fixed add", out)
        self.assertIn("GUIDED ATTEMPTS", self.prompts[3])
        d2 = self.proj("p2", self.CALC)
        self.script([junk, junk, junk])
        out = self.run_task(d2, "fix add", style="guided")
        self.assertIn("could not finish", out)

    def test_questions_go_straight_to_the_agent(self):
        d = self.proj("p", self.CALC)
        self.script([{"tool": "finish", "args": {"summary": "add subtracts."}}])
        out = self.run_task(d, "explain what add does")
        self.assertIn("add subtracts", out)
        self.assertNotIn("FILE / SEARCH / REPLACE", self.prompts[0].split("Reply with")[-1])

    def test_new_function_without_tests_checks_syntax(self):
        d = self.proj("p", {"util.py": "def one():\n    return 1\n"})
        self.script([block("util.py", "def one():\n    return 1", "def one():\n    return 1\n\ndef two():\n    return 2") + "SUMMARY: added two()"])
        out = self.run_task(d, "add a function two that returns 2")
        self.assertIn("no tests", out)
        self.assertIn("create ONE small unittest file", self.prompts[0])

    def test_windows_line_endings_survive(self):
        d = self.proj("p", {"calc.py": b"def add(a, b):\r\n    return a - b\r\n",
                            "test_calc.py": self.CALC["test_calc.py"]})
        self.script([block("calc.py", "    return a - b", "    return a + b")])
        self.run_task(d, "fix add")
        raw = (d / "calc.py").read_bytes()
        self.assertIn(b"\r\n", raw)
        self.assertNotIn(b"\n", raw.replace(b"\r\n", b""))
        self.assertIn(b"a + b", raw)

    def test_one_undo_reverts_a_guided_task(self):
        from core import undo
        d = self.proj("p", self.CALC)
        self.script([block("calc.py", "    return a - b", "    return a + b")])
        self.run_task(d, "fix add")
        undo.undo_last()
        self.assertIn("a - b", (d / "calc.py").read_text())

    def test_every_eval_task_solves_in_one_call_even_with_a_sloppy_copy(self):
        from coder_tasks import TASKS
        failed = []
        for sloppy in (False, True):
            for t in TASKS:
                d = self.proj(("s_" if sloppy else "e_") + t["id"], t["files"])
                blocks = ""
                for rel, new in t["solution"].items():
                    old = t["files"].get(rel, "")
                    if sloppy and old:
                        old = "\n".join(l.strip() + "  " for l in old.strip().splitlines())
                    blocks += block(rel, old.rstrip("\n"), new.rstrip("\n"))
                self.prompts.clear()
                self.script([blocks + "SUMMARY: done"])
                self.run_task(d, t["task"])
                r = subprocess.run([sys.executable, "-m", "unittest", "-q"], cwd=d, capture_output=True,
                                   env={**__import__("os").environ, "PYTHONDONTWRITEBYTECODE": "1"})
                if r.returncode != 0 or len(self.prompts) != 1:
                    failed.append(f"{t['id']} sloppy={sloppy} calls={len(self.prompts)}")
        self.assertEqual(failed, [])


if __name__ == "__main__":
    unittest.main()
