"""Offline tests for the agents (digest, research, watch, task), the safe tools they use, the
scheduler's agent kind and the voice tool. A scripted fake toolbox stands in for the web and the AI.
    python -m unittest discover -s tests"""
import http.server
import json
import pathlib
import sys
import tempfile
import threading
import unittest
from datetime import datetime, timedelta

REPO = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))


class FakeTools:
    """The same four methods as core.agent_tools.Tools, but scripted and recording."""

    def __init__(self, ask=None, search=None, news=None, fetch=None):
        self._ask, self._search, self._news, self._fetch = ask, search, news, fetch
        self.asked, self.searched, self.newsed, self.fetched = [], [], [], []

    def ask(self, prompt, system="", timeout_ms=0):
        self.asked.append((prompt, system))
        r = self._ask(prompt) if callable(self._ask) else (self._ask or "")
        return r

    def search(self, q, n=6):
        self.searched.append(q)
        return self._search(q) if callable(self._search) else list(self._search or [])

    def news(self, q, n=6):
        self.newsed.append(q)
        return self._news(q) if callable(self._news) else list(self._news or [])

    def fetch(self, url, max_chars=6000):
        self.fetched.append(url)
        if callable(self._fetch):
            return self._fetch(url)
        return {"ok": False, "url": url, "title": "", "text": "", "error": "no network in tests"}


class Base(unittest.TestCase):
    def setUp(self):
        from core import agents, scheduler
        self.a, self.s = agents, scheduler
        self.keep = (agents.STATE_DIR, agents.REPORT_DIR, scheduler.STORE)
        tmp = pathlib.Path(tempfile.mkdtemp())
        agents.STATE_DIR, agents.REPORT_DIR = tmp / "state", tmp / "reports"
        scheduler.STORE = tmp / "schedule.json"
        self.tmp = tmp

    def tearDown(self):
        self.a.STATE_DIR, self.a.REPORT_DIR, self.s.STORE = self.keep


class Digest(Base):
    def test_uses_tasks_news_and_weather_and_nothing_else(self):
        self.s.add_job("remind", "stretch", "every day at 11pm", name="Stretch", now=datetime.now() - timedelta(minutes=1))
        t = FakeTools(ask="Good morning, Sir. Here is your day.",
                      news=lambda q: [{"title": f"{q} headline one"}, {"title": f"{q} headline two"}],
                      search=[{"title": "w", "url": "", "snippet": "Sunny, 31 C"}])
        r = self.a.run_agent("digest", {"city": "Karachi", "topics": "AI, cricket"}, tools=t)
        self.assertTrue(r.ok)
        self.assertEqual(t.newsed, ["AI", "cricket"])
        self.assertEqual(t.searched, ["weather in Karachi today"])
        prompt = t.asked[0][0]
        self.assertIn("News about AI: AI headline one", prompt)
        self.assertIn("Weather in Karachi: Sunny, 31 C", prompt)
        self.assertIn("ONLY these facts", prompt)

    def test_nothing_to_say_and_ai_down(self):
        self.assertFalse(self.a.run_agent("digest", {}, tools=FakeTools()).ok)
        t = FakeTools(ask="", news=[{"title": "Big news"}])
        r = self.a.run_agent("digest", {"topics": "x"}, tools=t)
        self.assertTrue(r.ok)
        self.assertIn("Big news", r.text)                      # the facts still reach the user without the AI


class Research(Base):
    def _tools(self, report, **kw):
        def ask(prompt):
            if prompt.startswith("List"):
                return "1. solid state battery basics\n- solid state battery basics\n* how solid electrolytes work\n3) safety"
            return report
        srcs = {"solid state battery basics": [{"title": "A", "url": "https://a.test/x", "snippet": "sa"},
                                              {"title": "B", "url": "https://b.test/y", "snippet": "sb"}],
                "how solid electrolytes work": [{"title": "B again", "url": "https://b.test/y", "snippet": "dup"},
                                               {"title": "C", "url": "https://c.test/z", "snippet": "sc"}],
                "safety": [{"title": "D", "url": "", "snippet": "no link here"}]}
        return FakeTools(ask=ask, search=lambda q: srcs.get(q, []),
                         fetch=kw.get("fetch") or (lambda u: {"ok": True, "url": u, "title": "t", "text": "PAGE TEXT " + u, "error": ""}))

    def test_full_pipeline_cites_only_real_sources_and_saves_a_report(self):
        report = ("SUMMARY: Solid-state batteries swap the liquid for a solid [1]. They are safer [2].\n"
                  "## Short answer\nThey use a solid electrolyte [1][2].\n## Key points\n- Safer [3]\n- Invented claim [9]\n"
                  "## What is uncertain\nCost [4].")
        t = self._tools(report)
        progress = []
        r = self.a.run_agent("research", {"goal": "How do solid-state batteries work?"}, {"progress": progress.append}, t)
        self.assertTrue(r.ok)
        self.assertEqual(t.searched, ["solid state battery basics", "how solid electrolytes work", "safety"])   # cleaned and de-duplicated
        self.assertEqual(t.fetched, ["https://a.test/x", "https://b.test/y", "https://c.test/z"])           # the best pages were read
        report_prompt = t.asked[-1][0]
        self.assertIn("[1] A (https://a.test/x)\nPAGE TEXT https://a.test/x", report_prompt)
        self.assertEqual(report_prompt.count("https://b.test/y)"), 1)                                      # a duplicate source is listed once
        saved = pathlib.Path(r.files[0]).read_text(encoding="utf-8")
        self.assertNotIn("[9]", saved)                                                                     # an invented number is removed
        self.assertIn("[3]", saved)
        self.assertIn("## Sources", saved)
        self.assertIn("1. A - https://a.test/x", saved)
        self.assertIn("4. D", saved)
        self.assertIn("Solid-state batteries swap the liquid for a solid [1].", r.text)
        self.assertIn("saved", r.text)
        self.assertTrue(any("searching:" in m for m in progress))

    def test_unsourced_report_is_flagged_and_failures_are_honest(self):
        r = self.a.run_agent("research", {"goal": "x?"}, tools=self._tools("SUMMARY: It works.\n## Short answer\nIt just does."))
        self.assertIn("no source numbers", pathlib.Path(r.files[0]).read_text(encoding="utf-8"))
        self.assertFalse(self.a.run_agent("research", {"goal": "x?"}, tools=FakeTools(ask="q1\nq2", search=[])).ok)   # nothing found
        self.assertFalse(self.a.run_agent("research", {}, tools=FakeTools()).ok)                                      # no question
        t = FakeTools(ask=lambda p: "" if p.startswith("List") else "", search=[{"title": "T", "url": "u", "snippet": "s"}])
        self.assertEqual(self.a.run_agent("research", {"goal": "q"}, tools=t).text, "No AI answered while I was writing the report.")
        self.assertEqual(t.searched, ["q"])                                                                          # no plan -> the question itself

    def test_a_failed_page_fetch_falls_back_to_the_snippet(self):
        t = self._tools("SUMMARY: ok [1].\n## Short answer\nok [1]", fetch=lambda u: {"ok": False, "error": "HTTP 500"})
        self.assertTrue(self.a.run_agent("research", {"goal": "x"}, tools=t).ok)
        self.assertIn("[1] A (https://a.test/x)\nsa", t.asked[-1][0])


class Watch(Base):
    def test_page_first_run_no_change_then_change(self):
        pages = ["Price: 10\nStock: yes", "Price: 10\nStock: yes", "Price: 12\nStock: no"]
        t = FakeTools(ask="The price went up and it is out of stock.",
                      fetch=lambda u: {"ok": True, "url": u, "title": "Shop", "text": pages.pop(0), "error": ""})
        ctx = {"job_id": "j1"}
        r1 = self.a.run_agent("watch", {"target": "https://shop.test/item"}, ctx, t)
        self.assertTrue(r1.ok and not r1.notable and "Now watching" in r1.text)
        r2 = self.a.run_agent("watch", {"target": "https://shop.test/item"}, ctx, t)
        self.assertTrue(not r2.notable and r2.text == "No change.")
        r3 = self.a.run_agent("watch", {"target": "https://shop.test/item"}, ctx, t)
        self.assertTrue(r3.ok and r3.notable)
        self.assertIn("out of stock", r3.text)
        self.assertIn("+Price: 12", t.asked[-1][0])                       # the model sees the real diff
        self.assertIn("-Price: 10", t.asked[-1][0])
        bad = self.a.run_agent("watch", {"target": "https://down.test"}, {"job_id": "j2"}, FakeTools())
        self.assertFalse(bad.ok)

    def test_memory_is_per_job(self):
        t = FakeTools(fetch=lambda u: {"ok": True, "url": u, "title": "T", "text": "same", "error": ""})
        self.a.run_agent("watch", {"target": "https://x.test"}, {"job_id": "a"}, t)
        r = self.a.run_agent("watch", {"target": "https://x.test"}, {"job_id": "b"}, t)
        self.assertIn("Now watching", r.text)                             # job b has not seen it yet

    def test_folder_new_changed_removed_and_hidden_files_ignored(self):
        d = self.tmp / "Downloads"
        d.mkdir()
        (d / "a.txt").write_text("1")
        (d / ".hidden").write_text("x")
        ctx = {"job_id": "f1"}
        r = self.a.run_agent("watch", {"target": str(d)}, ctx, FakeTools())
        self.assertIn("(1 files)", r.text)
        self.assertEqual(self.a.run_agent("watch", {"target": str(d)}, ctx, FakeTools()).text, "No change.")
        (d / "b.pdf").write_text("pdf")
        (d / "a.txt").write_text("changed content")
        (d / ".other").write_text("ignored")
        (d / "x.crdownload").write_text("partial")
        r = self.a.run_agent("watch", {"target": str(d)}, ctx, FakeTools())
        self.assertTrue(r.notable)
        self.assertIn("1 new: b.pdf", r.text)
        self.assertIn("1 changed: a.txt", r.text)
        (d / "b.pdf").unlink()
        self.assertIn("1 removed: b.pdf", self.a.run_agent("watch", {"target": str(d)}, ctx, FakeTools()).text)

    def test_news_topic_only_reports_new_stories(self):
        batches = [[{"title": "Old A", "url": "u1"}], [{"title": "Old A", "url": "u1"}],
                   [{"title": "Old A", "url": "u1"}, {"title": "Fresh B", "url": "u2"}]]
        t = FakeTools(ask="", news=lambda q: batches.pop(0))
        ctx = {"job_id": "n1"}
        self.assertFalse(self.a.run_agent("watch", {"target": "chips"}, ctx, t).notable)
        self.assertEqual(self.a.run_agent("watch", {"target": "chips"}, ctx, t).text, "No new stories.")
        r = self.a.run_agent("watch", {"target": "chips"}, ctx, t)
        self.assertTrue(r.notable)
        self.assertIn("Fresh B", r.text)
        self.assertNotIn("Old A", r.text)


class TaskHelper(Base):
    def test_step_parsing_is_forgiving(self):
        ps = self.a.parse_step
        self.assertEqual(ps("Sure!\nACTION: search\nINPUT: karachi weather\nthanks"), ("action", "search", "karachi weather"))
        self.assertEqual(ps("action: News\ninput: chips"), ("action", "news", "chips"))
        self.assertEqual(ps("I think so.\nFINAL: Yes, they pass."), ("final", "Yes, they pass."))
        self.assertEqual(ps("just chatting"), (None,))
        self.assertEqual(ps("ACTION: tests\nINPUT:"), ("action", "tests", ""))

    def test_loop_uses_tools_then_answers_and_blocks_repeats(self):
        replies = iter(["ACTION: search\nINPUT: python 3.13 release", "ACTION: search\nINPUT: python 3.13 release",
                        "ACTION: weird\nINPUT: x", "FINAL: Python 3.13 came out in October 2024."])
        t = FakeTools(ask=lambda p: next(replies), search=[{"title": "Release", "url": "https://py.test", "snippet": "3.13 out Oct 2024"}])
        r = self.a.run_agent("task", {"goal": "when was python 3.13 released?"}, tools=t)
        self.assertTrue(r.ok)
        self.assertIn("October 2024", r.text)
        self.assertEqual(t.searched, ["python 3.13 release"])                      # the repeat was not run twice
        self.assertIn("already did exactly that", t.asked[2][0])
        self.assertIn("unknown tool", t.asked[3][0])
        self.assertIn("RESULT: - Release (https://py.test)", t.asked[1][0])        # the model sees what the tool returned

    def test_plain_first_answer_is_accepted_and_the_loop_is_bounded(self):
        self.assertEqual(self.a.run_agent("task", {"goal": "hi"}, tools=FakeTools(ask="Hello there")).text, "Hello there")
        n = {"i": 0}

        def endless(p):
            n["i"] += 1
            return f"ACTION: search\nINPUT: q{n['i']}"
        t = FakeTools(ask=endless, search=[])
        r = self.a.run_agent("task", {"goal": "x"}, tools=t)
        self.assertTrue(r.ok)
        self.assertLessEqual(len(t.searched), 6)                                   # never more than 6 steps

    def test_read_stays_inside_the_project_and_never_reads_secrets(self):
        proj = self.tmp / "p"
        proj.mkdir()
        (proj / "a.py").write_text("print('hi')\n")
        (proj / ".env").write_text("SECRET=1\n")
        p = {"project": str(proj)}
        self.assertIn("print('hi')", self.a._tool_read(p, "a.py"))
        self.assertIn("outside the project", self.a._tool_read(p, "../../etc/passwd"))
        self.assertIn("secrets", self.a._tool_read(p, ".env"))
        self.assertIn("no such file", self.a._tool_read(p, "nope.py"))

    def test_tests_tool_runs_the_projects_tests(self):
        proj = self.tmp / "q"
        proj.mkdir()
        (proj / "m.py").write_text("def f():\n    return 1\n")
        (proj / "test_m.py").write_text("import unittest\nfrom m import f\nclass T(unittest.TestCase):\n    def test(self):\n        self.assertEqual(f(), 1)\nif __name__ == '__main__':\n    unittest.main()\n")
        replies = iter(["ACTION: tests\nINPUT:", "FINAL: The tests pass."])
        t = FakeTools(ask=lambda p: next(replies))
        r = self.a.run_agent("task", {"goal": "do the tests pass?", "project": str(proj)}, tools=t)
        self.assertIn("tests pass", t.asked[1][0])
        self.assertTrue(r.ok)


class SafeTools(Base):
    def test_only_public_addresses_are_allowed(self):
        from core import agent_tools as at
        for url in ("http://127.0.0.1:8000/x", "http://localhost/", "http://169.254.169.254/latest/meta-data",
                    "http://10.0.0.5/admin", "http://192.168.1.1/", "http://[::1]/", "file:///etc/passwd",
                    "ftp://example.com/", "javascript:alert(1)", "not a url"):
            self.assertFalse(at.is_public_url(url)[0], url)
        self.assertTrue(at.is_public_url("http://93.184.216.34/")[0])
        self.assertEqual(at.fetch("http://127.0.0.1:9/")["ok"], False)

    def test_html_to_text_and_per_hop_redirect_check(self):
        from core import agent_tools as at
        title, text = at.html_to_text("<html><head><title>Hello</title><style>x{}</style></head><body>"
                                      "<script>var a=1;</script><h1>Head</h1><p>First para</p><p>Second</p></body></html>")
        self.assertEqual(title, "Hello")
        self.assertIn("First para", text)
        self.assertNotIn("var a", text)
        self.assertNotIn("x{}", text)

        class H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                if self.path == "/page":
                    body = b"<html><title>T</title><body><p>Real content</p></body></html>"
                    self.send_response(200)
                    self.send_header("content-type", "text/html")
                    self.end_headers()
                    self.wfile.write(body)
                else:
                    self.send_response(302)
                    self.send_header("location", "http://169.254.169.254/secret")
                    self.end_headers()
        srv = http.server.HTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        port = srv.server_port
        real = at.is_public_url
        at.is_public_url = lambda u: (True, "") if f":{port}/" in u else real(u)       # allow ONLY our own test server
        try:
            ok = at.fetch(f"http://127.0.0.1:{port}/page")
            self.assertTrue(ok["ok"])
            self.assertEqual((ok["title"], ok["text"]), ("T", "Real content"))
            bad = at.fetch(f"http://127.0.0.1:{port}/redirect")
            self.assertFalse(bad["ok"])
            self.assertIn("not a public internet address", bad["error"])                # the redirect target was re-checked
        finally:
            at.is_public_url = real
            srv.shutdown()
            srv.server_close()


class InTheScheduler(Base):
    def test_validation_and_limits(self):
        s = self.s
        now = datetime(2026, 10, 14, 21, 0)
        self.assertIn("Which agent", s.add_job("agent", "x", "every day at 8am", agent="nope", now=now)[1])
        self.assertIn("What should I research", s.add_job("agent", "", "every day at 8am", agent="research", now=now)[1])
        self.assertIn("What should I watch", s.add_job("agent", "", "every 30 minutes", agent="watch", now=now)[1])
        self.assertIn("at most every 10", s.add_job("agent", "https://x.test", "every 5 minutes", agent="watch", now=now)[1])
        self.assertIn("at most every 60", s.add_job("agent", "q", "every 30 minutes", agent="research", now=now)[1])
        job, err = s.add_job("agent", "", "every day at 8am", agent="digest", params={"city": "Karachi"}, now=now)
        self.assertEqual(err, "")
        self.assertEqual(job["speak"], "always")
        self.assertEqual(job["name"], "Daily digest")
        w, _ = s.add_job("agent", "https://x.test", "every 15 minutes", agent="watch", now=now)
        self.assertEqual(w["speak"], "changes")

    def test_a_watcher_runs_on_its_own_and_only_speaks_when_something_changed(self):
        s = self.s
        d = self.tmp / "Inbox"
        d.mkdir()
        (d / "one.txt").write_text("1")
        base = datetime.now() - timedelta(minutes=30)
        s.add_job("agent", str(d), "every 10 minutes", name="inbox", agent="watch", now=base)
        spoken, logged = [], []
        deliver = s.make_deliverer(logged.append, spoken.append, lambda: False, None)
        s.poll(deliver, base + timedelta(minutes=11))
        self.assertEqual(spoken, [])                                  # first look: just remembers, stays quiet
        self.assertIn("Now watching", logged[0])
        s.poll(deliver, base + timedelta(minutes=22))
        self.assertEqual(spoken, [])                                  # nothing changed: quiet
        (d / "two.txt").write_text("2")
        s.poll(deliver, base + timedelta(minutes=33))
        self.assertEqual(len(spoken), 1)                              # a new file: she speaks
        self.assertIn("two.txt", spoken[0])
        self.assertEqual(s.table()[0]["last_status"], "ok")


class VoiceTool(Base):
    def test_list_run_and_schedule(self):
        from plugins import agents as tool
        self.assertIn("digest", tool.run({"agent": "list"}))
        self.assertIn("I do not have an agent", tool.run({"agent": "magic"}))
        out = tool.run({"agent": "digest", "when": "every day at 8am", "city": "Karachi", "topics": "AI"})
        self.assertIn("scheduled 'Daily digest'", out)
        job = self.s.list_jobs()[0]
        self.assertEqual((job["kind"], job["agent"], job["params"]), ("agent", "digest", {"city": "Karachi", "topics": "AI"}))
        self.assertIn("What should I watch", tool.run({"agent": "watch", "when": "every 30 minutes"}))
        d = self.tmp / "W"
        d.mkdir()
        out = tool.run({"agent": "watch", "goal": str(d)})                        # run now, no AI or network needed
        self.assertIn("Now watching the folder W", out)

    def test_the_tool_is_valid_for_the_plugin_loader(self):
        from core.plugin_loader import discover_plugins
        reg = discover_plugins(REPO / "plugins", set(), logger=lambda m: None)
        self.assertIn("run_agent", reg._plugins)

    def test_a_broken_agent_returns_a_result_not_a_crash(self):
        spec = self.a.AGENTS["task"]
        real = spec["fn"]
        spec["fn"] = lambda p, c, t: 1 / 0
        try:
            r = self.a.run_agent("task", {"goal": "x"}, tools=FakeTools())
        finally:
            spec["fn"] = real
        self.assertFalse(r.ok)
        self.assertIn("hit a problem", r.text)


@unittest.skipUnless(__import__("importlib").util.find_spec("PyQt6"), "PyQt6 not installed")
class AgentsPage(Base):
    def test_run_schedule_and_forms(self):
        import os
        import time
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PyQt6.QtWidgets import QApplication, QLabel
        app = QApplication.instance() or QApplication(sys.argv)
        import ui
        face = next((str(q) for q in (REPO / "assets").rglob("*") if q.suffix.lower() in (".png", ".jpg")), "")
        win = ui.MainWindow(face)
        win.resize(1280, 800)
        win.show()
        win._toggle_drawer(True, page="agents")
        app.processEvents()
        texts = lambda: " | ".join(l.text() for l in win._settings_stack.currentWidget().findChildren(QLabel))
        self.assertEqual(len(win._ag_btns), 4)
        self.assertIn("A spoken briefing", texts())
        win._ag_set("research")
        self.assertIn("cited report", texts())
        win._ag_input.setText("")
        win._ag_run()                                              # a goal is required
        self.assertIn("Type what it should work on", win._ag_result.text())
        # a real run: the folder watcher needs neither AI nor network
        d = self.tmp / "Inbox"
        d.mkdir()
        (d / "a.txt").write_text("1")
        win._ag_set("watch")
        win._ag_input.setText(str(d))
        win._ag_run()
        t0 = time.time()
        while time.time() - t0 < 10 and not win._ag_run_btn.isEnabled():
            app.processEvents()
            time.sleep(0.05)
        app.processEvents()
        self.assertIn("Now watching the folder Inbox", win._ag_result.text())
        self.assertEqual(win._ag_run_btn.text(), "Run now")
        # hand over to the Schedule page, prefilled
        win._ag_input.setText("Karachi | AI, cricket")
        win._ag_set("digest")
        win._ag_schedule()
        app.processEvents()
        self.assertEqual(win._settings_stack.currentIndex(), win._settings_pages["schedule"][0])
        self.assertEqual(win._sched_kind, "agent")
        self.assertEqual(win._sched_agent.currentData(), "digest")
        self.assertEqual(win._sched_text.text(), "Karachi | AI, cricket")
        win._sched_when.setText("every day at 8am")
        win._sched_add()
        job = self.s.list_jobs()[0]
        self.assertEqual((job["kind"], job["agent"], job["params"]), ("agent", "digest", {"city": "Karachi", "topics": "AI, cricket"}))
        self.assertEqual(job["name"], "Daily digest")
        self.assertIn("Daily digest", " | ".join(l.text() for l in win._settings_stack.currentWidget().findChildren(QLabel)))
        # a watcher scheduled from the form speaks only on change
        win._sched_agent.setCurrentIndex(win._sched_agent.findData("watch"))
        win._sched_text.setText(str(d))
        win._sched_when.setText("every 15 minutes")
        win._sched_add()
        self.assertEqual({j["agent"]: j["speak"] for j in self.s.list_jobs()}["watch"], "changes")
        # the palette knows the agents
        titles = [a[0] for a in win._palette_actions()]
        self.assertIn("Agents: research something", titles)
        self.assertIn("Agents: watch something", titles)
        self.assertEqual(self.a.split_input("digest", "Karachi | AI, cricket"), ("", {"city": "Karachi", "topics": "AI, cricket"}))
        self.assertEqual(self.a.split_input("research", " why? "), ("why?", {}))


if __name__ == "__main__":
    unittest.main()
