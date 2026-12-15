"""Offline tests for: preferred coding AI, the "done" gate, forgiving agent edits,
free lint, and undo that survives a restart.   python -m unittest discover -s tests"""
import json
import pathlib
import shutil
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer

REPO = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

CALC = {"calc.py": "def add(a, b):\n    return a - b\n",
        "test_calc.py": "import unittest\nfrom calc import add\nclass T(unittest.TestCase):\n    def test(self):\n        self.assertEqual(add(2, 3), 5)\nif __name__ == '__main__':\n    unittest.main()\n"}


def block(path, old, new):
    return f"FILE: {path}\n<<<<<<< SEARCH\n{old}\n=======\n{new}\n>>>>>>> REPLACE\n"


class Base(unittest.TestCase):
    def setUp(self):
        self.cfg_file = REPO / "config" / "api_keys.json"
        self.saved = self.cfg_file.read_bytes() if self.cfg_file.exists() else None
        self.W = pathlib.Path(tempfile.mkdtemp(prefix="mira_extras_"))
        from core import gemini
        import plugins.coder as coder
        import plugins.coder_undo as cundo
        self.gemini, self.coder, self.cundo = gemini, coder, cundo
        self.real_text = gemini.text
        coder.BACKUP_ROOT = cundo.BACKUP_ROOT = self.W / "_b"
        coder.PROJECTS_FILE = cundo.PROJECTS_FILE = self.W / "_p.json"
        coder.SESSION_DIR, coder.LOG_DIR = self.W / "_s", self.W / "_logs"
        self.cfg_file.parent.mkdir(exist_ok=True)
        self.setcfg({})
        self.prompts = []

    def tearDown(self):
        self.gemini.set_preferred(self.gemini.CODE, "")
        self.gemini.text = self.real_text
        if self.saved is None:
            self.cfg_file.unlink(missing_ok=True)
        else:
            self.cfg_file.write_bytes(self.saved)
        shutil.rmtree(self.W, ignore_errors=True)

    def setcfg(self, coder_cfg, providers=None):
        pc = {"coder": coder_cfg}
        if providers:
            pc["ai_providers"] = providers
        self.cfg_file.write_text(json.dumps({"gemini_api_key": "x" * 30, "plugin_config": pc}))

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
            (d / k).write_text(v)
        return d

    def run_task(self, d, task, **extra):
        return self.coder.run({"task": task, "project_path": str(d), "is_new_task": True, **extra})


class PreferredAI(Base):
    def test_preferred_provider_and_model_for_coding_only(self):
        posts = []

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                b = json.loads(self.rfile.read(int(self.headers.get("content-length", 0))))
                posts.append((self.server.server_port, b["model"]))
                self.send_response(200)
                self.send_header("content-type", "application/json")
                self.end_headers()
                self.wfile.write(json.dumps({"choices": [{"message": {"content": "OK " + b["model"]}}]}).encode())
        servers = []
        for port in (9801, 9802):
            srv = HTTPServer(("127.0.0.1", port), H)
            threading.Thread(target=srv.serve_forever, daemon=True).start()
            servers.append(srv)
        try:
            self.setcfg({}, {"custom_name": "small", "custom_url": "http://127.0.0.1:9801/v1", "custom_key": "k", "custom_fast": "small-8b",
                             "custom2_name": "big", "custom2_url": "http://127.0.0.1:9802/v1", "custom2_key": "k", "custom2_fast": "big-70b"})
            g = self.gemini
            saved = dict(g._LADDERS)
            g._LADDERS[g.CODE] = g._LADDERS[g.FAST] = ()
            try:
                self.assertEqual(g._ladder_for(g.CODE)[0], "@small")
                g.set_preferred(g.CODE, "big")
                self.assertEqual(g._ladder_for(g.CODE)[:2], ("@big", "@small"))
                self.assertEqual(g._ladder_for(g.FAST)[0], "@small")           # other tiers untouched
                self.assertEqual(g.text("x", tier=g.CODE), "OK big-70b")
                g.set_preferred(g.CODE, "big:bigger-405b")
                self.assertEqual(g.text("x", tier=g.CODE), "OK bigger-405b")
                self.assertEqual(g.text("x", tier=g.FAST), "OK small-8b")      # override is for coding only
                g.set_preferred(g.CODE, "nonexistent")
                self.assertEqual(g._ladder_for(g.CODE)[0], "@small")
                g.set_preferred(g.CODE, "gemini:gemini-2.5-pro")
                self.assertEqual(g._ladder_for(g.CODE)[0], "gemini-2.5-pro")
            finally:
                g._LADDERS.update(saved)
        finally:
            for s in servers:
                s.shutdown()
                s.server_close()


class DoneGate(Base):
    def test_done_is_not_accepted_while_tests_fail(self):
        d = self.proj("p", CALC)
        self.setcfg({"coder_style": "agent"})
        wrong = {"tool": "edit_file", "args": {"path": "calc.py", "old": "return a - b", "new": "return a * b"}}
        right = {"tool": "edit_file", "args": {"path": "calc.py", "old": "return a * b", "new": "return a + b"}}
        fin = {"tool": "finish", "args": {"summary": "Fixed add."}}
        self.script([wrong, fin, fin, right, fin])          # finish #1 -> review, finish #2 -> gate fails
        out = self.run_task(d, "fix add")
        self.assertEqual(len(self.prompts), 5)
        self.assertIn("NOT ACCEPTED", self.prompts[3])
        self.assertIn("tests fail", self.prompts[3])
        self.assertIn("Fixed add", out)
        self.assertIn("a + b", (d / "calc.py").read_text())

    def test_after_two_rejections_it_is_honest(self):
        d = self.proj("p", CALC)
        self.setcfg({"coder_style": "agent"})
        wrong = {"tool": "edit_file", "args": {"path": "calc.py", "old": "return a - b", "new": "return a * b"}}
        fin = {"tool": "finish", "args": {"summary": "All good."}}
        self.script([wrong, fin, fin, fin, fin])
        out = self.run_task(d, "fix add")
        self.assertIn("could not get the tests to pass", out)


class ForgivingAgentEdits(Base):
    def test_agent_edit_tolerates_lost_indentation_and_shows_closest_lines(self):
        d = self.proj("p", {"m.py": "def f(x):\n    y = x + 1\n    return y\n"})
        s = self.coder.Session(d.resolve(), False, None)
        self.assertIn("indent match", s.edit_file("m.py", "y = x + 1\nreturn y", "    y = x + 2\n    return y"))
        self.assertIn("x + 2", (d / "m.py").read_text())
        bad = s.edit_file("m.py", "    totally = different\n    stuff here", "x")
        self.assertTrue(bad.startswith("Edit refused:") and "closest lines" in bad)


class FreeLint(Base):
    def test_missing_import_is_reported_and_clean_code_is_not(self):
        d = self.proj("p", {"a.py": "x = 1\n"})
        s = self.coder.Session(d.resolve(), False, None)
        self.assertIn("LINT", s.write_file("b.py", "def f(x):\n    return json.dumps(x)\n"))
        self.assertNotIn("LINT", s.write_file("c.py", "import json\n\ndef f(x):\n    return json.dumps(x)\n"))

    def test_repo_itself_is_lint_clean(self):                # guards against false positives AND real slips
        from core import coder_tools as ct
        bad = []
        for f in REPO.rglob("*.py"):
            if ".git" in f.parts:
                continue
            r = ct.lint_python(f.read_text(encoding="utf-8", errors="replace"))
            if r:
                bad.append((str(f.relative_to(REPO)), r[0]))
        self.assertEqual(bad, [])

    def test_guided_without_tests_does_not_call_a_missing_import_done(self):
        d = self.proj("p", {"util.py": "def one():\n    return 1\n"})
        self.script([block("util.py", "def one():\n    return 1", "def one():\n    return json.dumps(1)"),
                     block("util.py", "def one():\n    return json.dumps(1)", "import json\n\ndef one():\n    return json.dumps(1)")])
        out = self.run_task(d, "make one() return json text", style="guided")
        self.assertIn("LINT", self.prompts[1])
        self.assertIn("import json", (d / "util.py").read_text())
        self.assertIn("syntax", out)


class UndoSurvivesRestart(Base):
    def test_whole_task_can_be_reverted_later_and_a_diff_is_saved(self):
        d = self.proj("p", CALC)
        self.script([block("calc.py", "    return a - b", "    return a + b") +
                     block("notes.txt", "", "hello") + "SUMMARY: fixed"])
        self.run_task(d, "fix add and add a notes file")
        self.assertIn("a + b", (d / "calc.py").read_text())
        self.assertTrue((d / "notes.txt").exists())
        diffs = list(self.coder.BACKUP_ROOT.rglob("changes.diff"))
        self.assertEqual(len(diffs), 1)
        self.assertIn("+    return a + b", diffs[0].read_text())
        # "restart": nothing in memory is used; only what is on disk
        out = self.cundo.run({"project_path": str(d)})
        self.assertIn("2 file", out)
        self.assertIn("a - b", (d / "calc.py").read_text())
        self.assertFalse((d / "notes.txt").exists())
        self.assertIn("no coding task", self.cundo.run({"project_path": str(d)}))      # nothing left
        # with no path it uses the last project
        self.script([block("calc.py", "    return a - b", "    return a + b")])
        self.run_task(d, "fix add")
        self.assertIn("1 file", self.cundo.run({}))


if __name__ == "__main__":
    unittest.main()
