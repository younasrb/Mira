"""Offline tests for the in-app Dashboard, Get started and Logs pages, and the data behind them
(core/overview.py). Nothing here opens a browser or a web server.   python -m unittest discover -s tests"""
import json
import os
import pathlib
import sys
import tempfile
import time
import unittest

REPO = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))


class Base(unittest.TestCase):
    def setUp(self):
        from core import activity, overview, presets, scheduler, telemetry
        from memory import config_manager as cm
        self.o, self.act, self.p, self.s, self.tm, self.cm = overview, activity, presets, scheduler, telemetry, cm
        self.cfg_file = cm.CONFIG_FILE
        self.saved = self.cfg_file.read_bytes() if self.cfg_file.exists() else None
        self.keep = (presets.STATE, scheduler.STORE, telemetry.DB_PATH, overview.LOG_DIR)
        tmp = pathlib.Path(tempfile.mkdtemp())
        presets.STATE, scheduler.STORE = tmp / "presets.json", tmp / "schedule.json"
        telemetry.DB_PATH, overview.LOG_DIR = tmp / "t.db", tmp / "logs"
        self.tmp = tmp
        self.cfg_file.parent.mkdir(exist_ok=True)
        self.cfg_file.write_text(json.dumps({"gemini_api_key": "x" * 30}))
        activity._buf.clear()

    def tearDown(self):
        self.p.STATE, self.s.STORE, self.tm.DB_PATH, self.o.LOG_DIR = self.keep
        if self.saved is None:
            self.cfg_file.unlink(missing_ok=True)
        else:
            self.cfg_file.write_bytes(self.saved)


class Overview(Base):
    def test_row_view_words_for_every_state(self):
        rv = self.o.row_view
        base = {"state": "ready", "wait": 0, "reason": "", "ok": 0, "fail": 0, "ms": 0, "last_err": "", "probe": None}
        self.assertEqual(rv(base)[0], "unknown")
        self.assertEqual(rv(dict(base, ok=3, ms=420))[:2], ("alive", "Working"))
        self.assertEqual(rv(dict(base, state="cooling", wait=40, reason="limit reached"))[:2], ("limited", "Limit reached"))
        d = rv(dict(base, state="cooling", wait=600, reason="rejected: key or model id problem", last_err="404 NOT_FOUND"))
        self.assertEqual(d[:2], ("dead", "Rejected"))
        self.assertIn("model id not found", d[2])
        d = rv(dict(base, state="cooling", wait=600, reason="rejected: key or model id problem", last_err="401"))
        self.assertIn("key was rejected", d[2])
        self.assertEqual(rv(dict(base, state="cooling", wait=50, reason="unavailable (timeout)"))[:2], ("dead", "Not answering"))
        fresh = {"state": "alive", "detail": "OK", "ms": 120, "ts": time.time()}
        self.assertEqual(rv(dict(base, probe=fresh))[:2], ("alive", "Working"))
        stale = dict(fresh, ts=time.time() - 3600)
        self.assertEqual(rv(dict(base, probe=stale))[0], "unknown")                  # an old test result is not trusted
        now = time.time()                                                            # yesterday's usage still counts
        self.assertEqual(rv(dict(base, hist={"ok": True, "ts": now - 600, "ms": 300, "err": ""}))[:2], ("alive", "Working"))
        self.assertEqual(rv(dict(base, hist={"ok": True, "ts": now - 3 * 86400, "ms": 300, "err": ""}))[0], "unknown")
        failed = rv(dict(base, hist={"ok": False, "ts": now - 300, "ms": 0, "err": "401 rejected"}))
        self.assertEqual(failed[:2], ("dead", "Failed lately"))
        self.assertIn("401", failed[2])
        self.assertEqual(rv(dict(base, hist={"ok": False, "ts": now - 7200, "ms": 0, "err": "x"}))[0], "unknown")   # old failure: forgiven

    def test_dashboard_numbers_come_from_the_history_after_a_restart(self):
        from core import gemini
        gemini._stats.clear()
        gemini._cooldown.clear()
        for rung in gemini.status()["rows"][:2]:
            self.tm.record(rung["rung"], rung["label"], rung["kind"], "fast", "fast", True, 400)
        s = self.o.ai_summary()
        self.assertGreaterEqual(s["working"], 2)
        self.assertEqual(s["calls_today"], 2)
        self.assertEqual(s["rows"][-1]["state"], "alive")                           # working ones sort last, problems first

    def test_attention_is_worst_first_and_limited(self):
        res = [{"id": str(i), "status": s, "title": s, "message": "", "fix": None}
               for i, s in enumerate(["ok", "warn", "fail", "warn", "warn", "warn", "ok"])]
        att = self.o.attention(res, limit=3)
        self.assertEqual([r["status"] for r in att], ["fail", "warn", "warn"])

    def test_coming_up_skips_paused_and_finished(self):
        from datetime import datetime
        now = datetime.now()
        self.s.add_job("remind", "a", "every day at 8am", name="A", now=now)
        self.s.add_job("remind", "b", "every day at 9am", name="B", now=now)
        self.s.add_job("remind", "c", "in 3 hours", name="C", now=now)
        self.s.set_enabled("B", False)
        names = [r["name"] for r in self.o.coming_up(5)]
        self.assertEqual(sorted(names), ["A", "C"])

    def test_log_kinds_filter_and_privacy_of_coder_traces(self):
        self.act.record("SYS: scheduled task water ok")
        self.act.record("MIRA: edited calc.py")
        self.assertEqual(len(self.o.log_lines("activity")), 2)
        self.assertEqual(len(self.o.log_lines("activity", filt="CALC")), 1)               # case-insensitive
        self.tm.record("@groq", "groq", "cloud", "fast", "fast", False, 100, 0, 0, "401 rejected")
        self.tm.record("@groq", "groq", "cloud", "fast", "probe", False, 100, 0, 0, "429 limit")
        errs = self.o.log_lines("errors")
        self.assertTrue(any("groq (fast): 401 rejected" in l for l in errs))
        self.assertTrue(any("(health check)" in l for l in errs))
        self.assertEqual(self.o.log_lines("errors", filt="nomatch"), [])
        self.assertEqual(self.o.log_lines("coder"), ["The coder has not run yet."])
        self.o.LOG_DIR.mkdir(parents=True)
        (self.o.LOG_DIR / "coder_20261010.jsonl").write_text(json.dumps(
            {"t": "2026-10-10T09:00:01", "kind": "guided_prompt", "round": 1, "chars": 900,
             "prompt": "MY SECRET SOURCE CODE password='x'"}) + "\n" + json.dumps(
            {"t": "2026-10-10T09:00:05", "kind": "task_end", "ais_used": "groq x2", "calls": 2, "changed": "calc.py (+1 -1)"}) + "\n")
        text = "\n".join(self.o.log_lines("coder"))
        self.assertIn("ais_used=groq x2", text)
        self.assertNotIn("SECRET SOURCE", text)                                          # prompts are never shown
        self.assertEqual(self.o.log_lines("schedule"), ["No scheduled tasks."])

    def test_the_browser_console_is_gone(self):
        self.assertFalse((REPO / "core" / "webui.py").exists())
        self.assertFalse((REPO / "core" / "webui_static").exists())


@unittest.skipUnless(__import__("importlib").util.find_spec("PyQt6"), "PyQt6 not installed")
class Pages(Base):
    def make_window(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PyQt6.QtWidgets import QApplication
        self.app = QApplication.instance() or QApplication(sys.argv)
        import ui
        self.ui = ui
        face = next((str(q) for q in (REPO / "assets").rglob("*") if q.suffix.lower() in (".png", ".jpg")), "")
        win = ui.MainWindow(face)
        win.resize(1280, 820)
        win.show()
        self.app.processEvents()
        return win

    def wait(self, cond, seconds=8):
        t0 = time.time()
        while time.time() - t0 < seconds and not cond():
            self.app.processEvents()
            time.sleep(0.05)
        self.app.processEvents()

    def test_sidebar_order_and_everything_fits(self):
        win = self.make_window()
        self.assertEqual(list(win._settings_pages), ["dashboard", "getstarted", "general", "schedule", "agents",
                                                     "voice", "look", "ai", "health", "logs", "more"])
        win._toggle_drawer(True)
        self.app.processEvents()
        side_h = win._settings_pages["more"][1].parentWidget().height()
        last = win._settings_pages["more"][1]
        self.assertLessEqual(last.geometry().bottom(), side_h)                          # the last entry is not cut off
        self.assertTrue(win._settings_pages["dashboard"][1].isChecked())                # opens on the Dashboard

    def test_dashboard_shows_ais_attention_schedule_and_asks(self):
        from PyQt6.QtWidgets import QLabel
        from core import gemini
        win = self.make_window()
        gemini._stats.clear()
        gemini._cooldown.clear()
        self.s.add_job("remind", "stretch", "every day at 8am", name="Stretch")
        win._toggle_drawer(True, page="dashboard")
        win._dash_refresh(True)
        self.wait(lambda: win._dash_attn_rows.count() > 0 or win._dash_attn_line.text() == "Everything looks fine.")
        page = win._settings_stack.currentWidget()
        text = " | ".join(l.text() for l in page.findChildren(QLabel))
        self.assertIn("of", text)
        self.assertIn("working", text)
        self.assertIn("Stretch", text)                                                  # coming up
        self.assertTrue(win._dash_attn_rows.count() > 0)                                # backup AIs missing etc.
        self.assertFalse(win._dash_banner.isHidden())                                   # no preset yet: the banner shows
        # ask: the answer and WHICH AI gave it
        real = gemini.text
        try:
            def fake(prompt, **kw):
                gemini._note_ok("@groq", 900)
                return "Paris."
            gemini.text = fake
            win._dash_ask.setText("capital of France?")
            win._dash_ask_run()
            self.wait(lambda: win._dash_ask_btn.isEnabled())
            self.assertEqual(win._dash_answer.text(), "Paris.")
            self.assertIn("answered by groq", win._dash_xray.text())
            gemini.text = lambda *a, **k: ""
            win._dash_ask_run()
            self.wait(lambda: win._dash_ask_btn.isEnabled())
            self.assertIn("No AI answered", win._dash_answer.text())
            self.assertEqual(win._dash_xray.text(), "")
        finally:
            gemini.text = real

    def test_get_started_preset_dialog_apply_and_revert(self):
        from PyQt6.QtWidgets import QLabel
        win = self.make_window()
        win._toggle_drawer(True, page="getstarted")
        win._gs_refresh()
        self.app.processEvents()
        self.assertEqual(win._gs_cards.count(), 6)
        # the dialog: Apply stays off until the answers make sense, and it shows the plan first
        dlg = self.ui._PresetDialog(win, self.p.get("daily_briefing"))
        self.assertFalse(dlg._apply.isEnabled())
        self.assertIn("at least a city", dlg._plan.text())
        dlg._edits["city"].setText("Karachi")
        dlg._edits["topics"].setText("AI, cricket")
        self.assertTrue(dlg._apply.isEnabled())
        self.assertIn("every day at 8am", dlg._plan.text())
        self.assertIn("Karachi", dlg._plan.text())
        dlg._do_apply()
        self.assertTrue(dlg.result_info["ok"])
        win._gs_finished(dlg.result_info)
        self.assertEqual([j["name"] for j in self.s.list_jobs()], ["Morning briefing"])
        page = win._settings_stack.currentWidget()
        self.assertIn("applied", " | ".join(l.text() for l in page.findChildren(QLabel)))
        self.assertIn("Done:", win._gs_msg.text())
        self.assertTrue(win._dash_banner.isHidden())                                    # the 'new here' banner goes away
        # a bad folder is explained, not applied
        bad = self.ui._PresetDialog(win, self.p.get("code_assistant"))
        bad._edits["project"].setText("/no/such/folder")
        self.assertFalse(bad._apply.isEnabled())
        self.assertIn("does not exist", bad._plan.text())
        win._gs_revert("daily_briefing")
        self.assertEqual(self.s.list_jobs(), [])
        self.assertIn("Reverted", win._gs_msg.text())
        self.assertFalse(win._dash_banner.isHidden())
        # the checklist fills in from the Doctor
        self.wait(lambda: win._gs_check.count() > 0)
        self.assertGreater(win._gs_check.count(), 2)

    def test_logs_page_kinds_filter_follow_and_copy(self):
        win = self.make_window()
        self.act.record("SYS: task water ok")
        self.act.record("MIRA: edited calc.py")
        win._toggle_drawer(True, page="logs")
        win._logs_refresh()
        view = win._logs_view
        self.assertIn("edited calc.py", view.toPlainText())
        win._logs_filter.setText("water")
        self.assertIn("water", view.toPlainText())
        self.assertNotIn("calc.py", view.toPlainText())
        win._logs_filter.setText("zzz")
        self.assertEqual(view.toPlainText(), "(nothing matches)")
        win._logs_filter.setText("")
        win._logs_set("errors")
        self.assertIn("No AI has failed lately", view.toPlainText())
        self.assertTrue(win._logs_btns["errors"].isChecked() and not win._logs_btns["activity"].isChecked())
        win._logs_set("schedule")
        self.assertIn("No scheduled tasks", view.toPlainText())
        win._logs_copy()
        self.assertIn("No scheduled tasks", self.app.clipboard().text())
        # new lines appear by themselves while the page is open
        win._logs_set("activity")
        self.act.record("MIRA: a brand new line")
        win._logs_tick()
        self.assertIn("a brand new line", view.toPlainText())

    def test_palette_knows_the_new_pages(self):
        win = self.make_window()
        titles = [a[0] for a in win._palette_actions()]
        for want in ("Dashboard", "Get started: presets", "Ask the AI a question", "Logs: activity and errors"):
            self.assertIn(want, titles)


if __name__ == "__main__":
    unittest.main()
