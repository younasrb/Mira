"""Offline tests for the coder plugin (no AI, no network): python -m unittest discover -s tests

A scripted fake model drives the real agent loop. Your config/api_keys.json and
~/.mira are NOT touched (they are backed up / redirected for the run).
"""
import json
import pathlib
import shutil
import sys
import tempfile
import threading
import unittest

REPO = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))


class CoderOffline(unittest.TestCase):
    def test_everything(self):
        cfg_file = REPO / "config" / "api_keys.json"
        saved = cfg_file.read_bytes() if cfg_file.exists() else None
        W = pathlib.Path(tempfile.mkdtemp(prefix="mira_test_"))
        failures = []
        try:
            from core import gemini, confirm, undo
            import plugins.coder as coder
            coder.BACKUP_ROOT = W / "_backups"
            coder.SESSION_DIR = W / "_sessions"
            coder.PROJECTS_FILE = W / "_projects.json"
            cfg_file.parent.mkdir(exist_ok=True)

            def setcfg(proj, steps="25"):
                coder.PROJECTS_FILE.unlink(missing_ok=True)      # each check starts with no remembered project
                cfg_file.write_text(json.dumps({"gemini_api_key": "x" * 30, "plugin_config": {
                    "coder": {"project_folder": str(proj), "max_steps": steps, "coder_style": "agent"}}}))
            real_text = gemini.text
            prompts = []

            def script(items):
                it = iter(items)

                def fake(contents, **kw):
                    prompts.append(contents)
                    x = next(it)
                    return x if isinstance(x, str) else json.dumps(x)
                gemini.text = fake

            def mkproj(name, files):
                d = W / name
                d.mkdir()
                for k, v in files.items():
                    (d / k).parent.mkdir(parents=True, exist_ok=True)
                    (d / k).write_text(v)
                return d

            def ok(name, cond):
                if not cond:
                    failures.append(name)

            def _body():

                # 1. plan -> batched work -> auto review -> finish; diff summary; one undo reverts everything
                p = mkproj("p1", {"calc.py":"def add(a, b):\n    return a - b\n\ndef sub(a, b):\n    return a - b\n","test_calc.py":"import unittest\nfrom calc import add, sub\nclass T(unittest.TestCase):\n    def test(self):\n        self.assertEqual(add(2,3),5); self.assertEqual(sub(5,3),2)\nif __name__ == '__main__':\n    unittest.main()\n"}); setcfg(p)
                prompts.clear()
                script([
                 {"actions":[{"tool":"plan","args":{"steps":["fix add","run tests"]}},{"tool":"read_symbol","args":{"path":"calc.py","name":"add"}}]},
                 {"actions":[{"tool":"edit_file","args":{"path":"calc.py","old":"def add(a, b):\n    return a - b","new":"def add(a, b):\n    return a + b"}},{"tool":"write_file","args":{"path":"NOTES.txt","content":"fixed\n"}},{"tool":"run_command","args":{"command":"python -m unittest -q"}}]},
                 {"tool":"finish","args":{"summary":"Fixed add."}},                    # -> review is injected, not accepted yet
                 {"tool":"finish","args":{"summary":"Fixed add; tests pass."}},
                ])
                out = coder.run({"task":"fix the add bug"})
                print("   ", out)
                ok("1 plan shown in later prompt", "YOUR PLAN" in prompts[1] and "fix add" in prompts[1])
                ok("1 review injected with diff after first finish", "REVIEW (automatic)" in prompts[3] and "+    return a + b" in prompts[3])
                ok("1 model calls == 4", len(prompts) == 4)
                ok("1 summary has +/- stats", "calc.py (+1 -1)" in out and "NOTES.txt (+1 -0)" in out)
                undo.undo_last()
                ok("1 ONE undo reverts all files", (p/"calc.py").read_text().count("a - b") == 2 and not (p/"NOTES.txt").exists())

                # 2. ask_user -> answer by voice -> resumes the same task
                p = mkproj("p2", {"app.py":"print('hi')\n"}); setcfg(p); prompts.clear()
                script([{"tool":"ask_user","args":{"question":"Google login or email login?"}}])
                out = coder.run({"task":"add login"})
                ok("2 asks the question", "Google login or email login?" in out)
                script([{"tool":"write_file","args":{"path":"login.py","content":"# email login\n"}},{"tool":"finish","args":{"summary":"Added email login."}},{"tool":"finish","args":{"summary":"Added email login."}}])
                out = coder.run({"task":"email login please"})
                ok("2 resumed (old task + answer in prompt)", "add login" in prompts[-3] and "The user answered: email login please" in prompts[-3])
                ok("2 finished", "Added email login." in out and (p/"login.py").exists())
                ok("2 session cleared", not coder._session_file(p).exists())

                # 3. ran out of steps -> 'continue' picks up, new task flag starts fresh
                p = mkproj("p3", {"a.py":"x=1\n"}); setcfg(p, "3"); prompts.clear()
                script([{"tool":"list_files","args":{}}]*3)
                out = coder.run({"task":"big refactor"})
                ok("3 out-of-steps message offers continue", "Say continue" in out)
                setcfg(p, "25"); script([{"tool":"finish","args":{"summary":"done after resume"}}])
                out = coder.run({"task":"continue"})
                ok("3 resume uses old task", "big refactor" in prompts[-1] and "done after resume" in out)
                script([{"tool":"list_files","args":{}}]*3); setcfg(p, "3"); coder.run({"task":"first thing"})
                script([{"tool":"finish","args":{"summary":"fresh"}}]); setcfg(p, "25")
                coder.run({"task":"something else entirely","is_new_task":True})
                ok("3 is_new_task ignores saved session", "first thing" not in prompts[-1] and "something else entirely" in prompts[-1])

                # 4. bad JSON repair
                cases = {
                 "raw newline in string": '{"tool":"write_file","args":{"path":"a.py","content":"x = 1\ny = 2\n"}}',
                 "trailing comma": '{"tool":"list_files","args":{"path":".",},}',
                 "fenced + prose": 'Sure! Here you go:\n```json\n{"tool":"finish","args":{"summary":"ok"}}\n```\nHope that helps',
                 "two objects glued": '{"tool":"list_files","args":{}}\n{"tool":"read_file","args":{"path":"a.py"}}',
                 "actions list": '{"actions":[{"tool":"list_files"},{"tool":"search","args":{"pattern":"x"}}]}',
                }
                for k, v in cases.items():
                    r = coder._parse_actions(v); ok(f"4 repair: {k}", bool(r))
                ok("4 garbage -> None", coder._parse_actions("I cannot do that") is None)
                ok("4 raw newline content preserved", coder._parse_actions(cases["raw newline in string"])[0]["args"]["content"] == "x = 1\ny = 2\n")

                # 5. repo map for a big project
                big = {f"pkg/m{i}.py": f'"""Module {i} does thing {i}."""\nclass C{i}:\n    def run(self): pass\ndef helper_{i}(): pass\n' for i in range(45)}
                p = mkproj("p5", big); setcfg(p); prompts.clear(); script([{"tool":"finish","args":{"summary":"x"}}])
                coder.run({"task":"explain helper_7"})
                ok("5 repo map in prompt", "Repo map" in prompts[0] and "C7(run), helper_7" in prompts[0] and "Module 7 does thing 7" in prompts[0])
                ok("5 BM25 retrieval put the named function in the prompt", "LIKELY RELEVANT CODE" in prompts[0] and "def helper_7" in prompts[0])

                # 6. search_web tool
                import actions.web_search as ws
                ws._search = lambda q: f"RESULT for {q}: use X"
                p = mkproj("p6", {"a.py":"x=1\n"}); setcfg(p); prompts.clear()
                script([{"tool":"search_web","args":{"query":"ModuleNotFoundError foo"}},{"tool":"finish","args":{"summary":"found"}}])
                coder.run({"task":"why does import foo fail"})
                ok("6 web result reached the model", "RESULT for ModuleNotFoundError foo" in prompts[-1])

                # 7. safety still holds
                p = mkproj("p7", {".env":"SECRET=1\n","a.py":"x=1\n"}); setcfg(p); prompts.clear()
                script([{"actions":[{"tool":"read_file","args":{"path":".env"}}]},{"tool":"run_command","args":{"command":"rm -rf /"}},{"tool":"read_file","args":{"path":"../x"}},{"tool":"finish","args":{"summary":"s"}}])
                coder.run({"task":"look around"})
                last = prompts[-1]
                ok("7 secrets/destructive/outside refused", "never sent to the model" in last and "destructive" in last and "outside the project" in last)

                # 8. commands that need approval: approved one runs, declined one does not
                p = mkproj("p8", {"main.py": "print('hello from main')\n"}); setcfg(p); prompts.clear()
                decisions = iter([True, False])
                confirm.bind(lambda t, d: threading.Timer(0.6, lambda: confirm.resolve(next(decisions))).start(), lambda: None, lambda *_: None)
                script([{"tool": "run_command", "args": {"command": "python main.py"}},
                        {"tool": "run_command", "args": {"command": "pip install requests"}},
                        {"tool": "finish", "args": {"summary": "s"}}])
                coder.run({"task": "run it"})
                ok("8 approved command ran", "hello from main" in prompts[1])
                ok("8 declined command did not run", "declined" in prompts[2])

                # 9. the path is remembered: said once, then never again
                pa = mkproj("WebApp", {"a.py": "x = 1\n"}); pb = mkproj("Other", {"b.py": "y = 1\n"})
                setcfg("")                                   # no default folder at all
                script([{"tool": "finish", "args": {"summary": "s"}}])
                r1 = coder.run({"task": "look", "project_path": str(pa)})
                ok("9 first call with a path works", "in WebApp" in r1)
                script([{"tool": "finish", "args": {"summary": "s"}}])
                r2 = coder.run({"task": "look again", "is_new_task": True})          # no path this time
                ok("9 no path -> last project", "in WebApp" in r2)
                script([{"tool": "finish", "args": {"summary": "s"}}])
                coder.run({"task": "x", "project_path": str(pb), "is_new_task": True})
                script([{"tool": "finish", "args": {"summary": "s"}}])
                r3 = coder.run({"task": "back", "project_path": "webapp", "is_new_task": True})   # by name
                ok("9 name of an earlier project works", "in WebApp" in r3)
                script([{"tool": "finish", "args": {"summary": "s"}}])
                r4 = coder.run({"task": "again", "is_new_task": True})
                ok("9 last project updated to the newest", "in WebApp" in r4)
                coder.PROJECTS_FILE.unlink()
                setcfg("")
                ok("9 nothing known -> asks once", "once" in coder.run({"task": "z", "is_new_task": True}))

            try:
                _body()
            finally:
                gemini.text = real_text
        finally:
            if saved is None:
                cfg_file.unlink(missing_ok=True)
            else:
                cfg_file.write_bytes(saved)
            shutil.rmtree(W, ignore_errors=True)
        self.assertEqual(failures, [], f"failed checks: {failures}")


if __name__ == "__main__":
    unittest.main()
