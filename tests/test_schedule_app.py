"""Offline tests for how the scheduler meets the app: the voice tool, delivery, the background
thread, the Doctor line, and (if PyQt6 is installed) the Schedule page.
    python -m unittest discover -s tests"""
import os
import pathlib
import sys
import tempfile
import threading
import time
import unittest
from datetime import datetime, timedelta

REPO = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))


class Base(unittest.TestCase):
    def setUp(self):
        from core import scheduler
        self.s = scheduler
        self.old = scheduler.STORE
        scheduler.STORE = pathlib.Path(tempfile.mkdtemp()) / "schedule.json"

    def tearDown(self):
        self.s.STORE = self.old


class VoiceTool(Base):
    def test_add_list_pause_resume_run_remove_by_voice(self):
        from plugins import schedule
        run = lambda **k: schedule.run(k)
        out = run(action="add", kind="remind", text="stretch", when="every day at 8am", name="stretch")
        self.assertIn("scheduled 'stretch'", out)
        self.assertIn("every day at 08:00", out)
        self.assertIn("1 scheduled task", run(action="list"))
        self.assertIn("paused 'stretch'", run(action="pause", name="stretch"))
        self.assertIn("resumed 'stretch'", run(action="resume", name="stretch"))
        self.assertIn("ran 'stretch'", run(action="run_now", name="stretch"))
        self.assertIn("removed 'stretch'", run(action="remove", name="stretch"))
        self.assertIn("no scheduled tasks", run(action="list"))

    def test_it_asks_back_instead_of_guessing(self):
        from plugins import schedule
        self.assertIn("did not understand", schedule.run({"action": "add", "text": "x", "when": "sometime"}))
        self.assertIn("What should I", schedule.run({"action": "add", "kind": "ask", "when": "every day at 8am"}))
        self.assertIn("could not find", schedule.run({"action": "remove", "name": "ghost"}))
        self.assertIn("which task", schedule.run({"action": "pause"}))

    def test_the_tool_is_valid_for_the_plugin_loader(self):
        from core.plugin_loader import discover_plugins
        reg = discover_plugins(REPO / "plugins", set(), logger=lambda m: None)
        self.assertIn("schedule_task", reg._plugins)


class Delivery(Base):
    def test_log_notification_and_voice_rules(self):
        log, spoken, notified = [], [], []
        speaking = {"v": False}
        deliver = self.s.make_deliverer(log.append, spoken.append, lambda: speaking["v"],
                                        lambda t, m: notified.append((t, m)))
        deliver({"name": "water", "speak": "always"}, "drink water", True)
        self.assertIn("water: drink water", log[0])
        self.assertEqual(len(spoken), 1)
        self.assertIn("drink water", spoken[0])
        self.assertEqual(notified[0][0], "Mira: water")
        deliver({"name": "tests", "speak": "problems"}, "the tests pass", True)     # good news stays quiet
        self.assertEqual(len(spoken), 1)
        self.assertEqual(len(log), 2)
        deliver({"name": "tests", "speak": "problems"}, "the tests FAIL", False)
        self.assertEqual(len(spoken), 2)
        speaking["v"] = True                                                        # she is already talking: do not interrupt
        deliver({"name": "water", "speak": "always"}, "again", True)
        self.assertEqual(len(spoken), 2)
        self.assertIn("again", log[-1])
        deliver({"name": "w", "speak": "never"}, "quiet", True)
        self.assertEqual(len(spoken), 2)

    def test_a_broken_speaker_or_notifier_does_not_break_delivery(self):
        def boom(*a):
            raise RuntimeError("no sound card")
        log = []
        deliver = self.s.make_deliverer(log.append, boom, lambda: False, boom)
        deliver({"name": "x", "speak": "always"}, "hello", True)
        self.assertEqual(len(log), 1)


class BackgroundThread(Base):
    def test_thread_runs_due_tasks_by_itself_and_stops(self):
        s = self.s
        s.add_job("remind", "ping", "every day at 9am", name="ping", now=datetime.now() - timedelta(days=1, minutes=5))
        # make it due right now
        jobs = s.list_jobs()
        jobs[0]["next_run"] = (datetime.now() - timedelta(minutes=1)).isoformat(timespec="seconds")
        s._save(jobs)
        got = []
        th, stop = s.start(lambda job, text, ok: got.append(text), interval=0.05, first_delay=0.05)
        t0 = time.time()
        while time.time() - t0 < 5 and not got:
            time.sleep(0.05)
        stop.set()
        th.join(2)
        self.assertEqual(got, ["ping"])
        self.assertFalse(th.is_alive())
        self.assertEqual(len(got), 1)                                              # not repeated on later ticks

    def test_the_loop_survives_an_error(self):
        calls = []
        real = self.s.poll
        n = {"i": 0}

        def flaky(deliver, now=None):
            n["i"] += 1
            calls.append(n["i"])
            if n["i"] == 1:
                raise RuntimeError("disk hiccup")
            return []
        self.s.poll = flaky
        try:
            th, stop = self.s.start(lambda *a: None, interval=0.05, first_delay=0.01)
            t0 = time.time()
            while time.time() - t0 < 5 and len(calls) < 3:
                time.sleep(0.05)
            stop.set()
            th.join(2)
        finally:
            self.s.poll = real
        self.assertGreaterEqual(len(calls), 3)


class DoctorLine(Base):
    def test_scheduler_check(self):
        from core import doctor
        self.assertEqual(doctor.check_scheduler()["status"], "ok")
        self.s.add_job("remind", "x", "every day at 8am", name="a")
        self.assertIn("1 active", doctor.check_scheduler()["message"])
        jobs = self.s.list_jobs()
        jobs[0]["last_status"], jobs[0]["last_result"] = "problem", "the tests FAIL"
        self.s._save(jobs)
        r = doctor.check_scheduler()
        self.assertEqual(r["status"], "warn")
        self.assertEqual(r["fix"]["page"], "schedule")


@unittest.skipUnless(__import__("importlib").util.find_spec("PyQt6"), "PyQt6 not installed")
class SchedulePage(Base):
    def test_page_adds_pauses_runs_and_deletes(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PyQt6.QtWidgets import QApplication, QLabel, QPushButton
        app = QApplication.instance() or QApplication(sys.argv)
        import ui
        face = next((str(q) for q in (REPO / "assets").rglob("*") if q.suffix.lower() in (".png", ".jpg")), "")
        win = ui.MainWindow(face)
        win.resize(1280, 800)
        win.show()
        win._toggle_drawer(True, page="schedule")
        app.processEvents()
        texts = lambda: " | ".join(l.text() for l in win._settings_stack.currentWidget().findChildren(QLabel))
        self.assertIn("No tasks yet", texts())
        # live preview of what was understood
        win._sched_when.setText("every monday at 9:30")
        self.assertIn("Understood: every Mon at 09:30", win._sched_preview.text())
        win._sched_when.setText("whenever")
        self.assertIn("do not understand", win._sched_preview.text())
        # validation message, then a real add
        win._sched_text.setText("")
        win._sched_add()
        self.assertIn("What should I say", win._sched_msg.text())
        win._sched_text.setText("stretch your back")
        win._sched_when.setText("every day at 8am")
        win._sched_name.setText("Stretch")
        win._sched_add()
        app.processEvents()
        self.assertIn("Added: Stretch", win._sched_msg.text())
        self.assertIn("every day at 08:00", texts())
        self.assertEqual(win._sched_when.text(), "")                               # the form is cleared
        # kinds switch the form
        win._sched_set_kind("tests")
        self.assertFalse(win._sched_text.isVisibleTo(win._settings_stack.currentWidget()))
        self.assertTrue(win._sched_project.isVisibleTo(win._settings_stack.currentWidget()))
        win._sched_set_kind("ask")
        self.assertTrue(win._sched_web.isVisibleTo(win._settings_stack.currentWidget()))
        # row buttons
        job = self.s.list_jobs()[0]
        win._sched_action(job["id"], "pause")
        self.assertFalse(self.s.list_jobs()[0]["enabled"])
        self.assertIn("paused", texts())
        win._sched_action(job["id"], "resume")
        self.assertTrue(self.s.list_jobs()[0]["enabled"])
        win._sched_action(job["id"], "run")
        t0 = time.time()
        while time.time() - t0 < 5 and not self.s.list_jobs()[0]["last_status"]:
            app.processEvents()
            time.sleep(0.05)
        self.assertEqual(self.s.list_jobs()[0]["last_status"], "ok")
        win._sched_action(job["id"], "delete")
        self.assertEqual(self.s.list_jobs(), [])
        win.grab()


if __name__ == "__main__":
    unittest.main()
