"""Offline tests for the scheduler core: reading plain words, next-run maths, limits, running due
tasks, catching up after Mira was closed, and the task kinds.   python -m unittest discover -s tests"""
import pathlib
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta

REPO = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))
NOW = datetime(2026, 10, 14, 21, 0, 0)            # a Wednesday evening


class Base(unittest.TestCase):
    def setUp(self):
        from core import scheduler
        self.s = scheduler
        self.old = scheduler.STORE
        scheduler.STORE = pathlib.Path(tempfile.mkdtemp()) / "schedule.json"

    def tearDown(self):
        self.s.STORE = self.old


class Parsing(Base):
    def test_plain_words(self):
        p = lambda t: self.s.parse_schedule(t, NOW)
        cases = {
            "every day at 8am": {"type": "daily", "time": "08:00"},
            "daily 20:30": {"type": "daily", "time": "20:30"},
            "Every day at 8:15 PM": {"type": "daily", "time": "20:15"},
            "every morning": {"type": "daily", "time": "08:00"},
            "every monday at 9:30": {"type": "weekly", "days": [0], "time": "09:30"},
            "every mon, wed at 6pm": {"type": "weekly", "days": [0, 2], "time": "18:00"},
            "weekdays at 7": {"type": "weekly", "days": [0, 1, 2, 3, 4], "time": "07:00"},
            "every weekend": {"type": "weekly", "days": [5, 6], "time": "09:00"},
            "every 30 minutes": {"type": "every", "minutes": 30},
            "every 2 hours": {"type": "every", "minutes": 120},
            "every hour": {"type": "every", "minutes": 60},
            "in 10 minutes": {"type": "once", "at": "2026-10-14T21:10:00"},
            "in 2 hours": {"type": "once", "at": "2026-10-14T23:00:00"},
            "tomorrow at 7:30am": {"type": "once", "at": "2026-10-15T07:30:00"},
            "at 8am": {"type": "once", "at": "2026-10-15T08:00:00"},          # 8 AM has passed tonight
            "at 11pm": {"type": "once", "at": "2026-10-14T23:00:00"},
            "2026-10-20 09:00": {"type": "once", "at": "2026-10-20T09:00:00"},
        }
        for text, want in cases.items():
            self.assertEqual(p(text), want, text)

    def test_roman_urdu(self):
        p = lambda t: self.s.parse_schedule(t, NOW)
        self.assertEqual(p("roz subah 8 baje"), {"type": "daily", "time": "08:00"})
        self.assertEqual(p("har roz shaam 6 baje"), {"type": "daily", "time": "18:00"})
        self.assertEqual(p("somwar ko subah 9 baje"), {"type": "weekly", "days": [0], "time": "09:00"})
        self.assertEqual(p("10 minute mein"), {"type": "once", "at": "2026-10-14T21:10:00"})

    def test_garbage_and_impossible_times_are_refused(self):
        for bad in ("", "blah blah", "every day at 25:00", "at 9:99", "sometime"):
            self.assertIsNone(self.s.parse_schedule(bad, NOW), bad)

    def test_describe(self):
        d = self.s.describe
        self.assertEqual(d({"type": "daily", "time": "08:00"}), "every day at 08:00")
        self.assertEqual(d({"type": "weekly", "days": [0, 2], "time": "18:30"}), "every Mon, Wed at 18:30")
        self.assertEqual(d({"type": "weekly", "days": [0, 1, 2, 3, 4], "time": "07:00"}), "every weekday at 07:00")
        self.assertEqual(d({"type": "every", "minutes": 120}), "every 2 hour(s)")


class NextRun(Base):
    def test_next_run_maths(self):
        n = self.s.next_run
        self.assertEqual(n({"type": "daily", "time": "08:00"}, NOW), datetime(2026, 10, 15, 8, 0))
        self.assertEqual(n({"type": "daily", "time": "22:00"}, NOW), datetime(2026, 10, 14, 22, 0))
        self.assertEqual(n({"type": "weekly", "days": [0], "time": "09:00"}, NOW), datetime(2026, 10, 19, 9, 0))
        self.assertEqual(n({"type": "weekly", "days": [2], "time": "09:00"}, NOW), datetime(2026, 10, 21, 9, 0))   # not today: 9 AM passed
        self.assertEqual(n({"type": "every", "minutes": 30}, NOW, NOW), NOW + timedelta(minutes=30))
        self.assertIsNone(n({"type": "once", "at": "2026-10-14T22:00:00"}, NOW, NOW))                              # already ran


class Storing(Base):
    def test_add_list_remove_pause_resume(self):
        s = self.s
        job, err = s.add_job("remind", "drink water", "every 2 hours", now=NOW)
        self.assertEqual(err, "")
        self.assertEqual(job["next_run"], "2026-10-14T23:00:00")
        j2, _ = s.add_job("remind", "stand up", "every day at 9am", name="Stretch", now=NOW)
        self.assertEqual([r["name"] for r in s.table(NOW)], ["drink water", "Stretch"])
        self.assertEqual(s.table(NOW)[1]["next_text"], "tomorrow 09:00")
        self.assertEqual(s.set_enabled("stretch", False), "Stretch")                 # by a piece of the name
        self.assertEqual(s.table(NOW)[1]["next_text"], "paused")
        s.set_enabled(j2["id"], True, NOW)
        self.assertEqual(s.table(NOW)[1]["next_text"], "tomorrow 09:00")
        self.assertEqual(s.remove_job(job["id"]), "drink water")
        self.assertEqual(s.remove_job("nope"), "")
        self.assertEqual(len(s.list_jobs()), 1)
        self.assertFalse(list(s.STORE.parent.glob("*.tmp")))                          # atomic write left nothing behind

    def test_limits_and_questions_it_asks_back(self):
        s = self.s
        self.assertIn("did not understand", s.add_job("remind", "x", "sometime", now=NOW)[1])
        self.assertIn("What should I say", s.add_job("remind", "", "every day at 8", now=NOW)[1])
        self.assertIn("shortest repeat", s.add_job("remind", "x", "every 2 minutes", now=NOW)[1])
        self.assertIn("at most every 15", s.add_job("ask", "news", "every 10 minutes", now=NOW)[1])
        self.assertIn("already passed", s.add_job("remind", "x", "2026-10-01 09:00", now=NOW)[1])
        self.assertIn("I can schedule", s.add_job("format", "x", "every day at 8", now=NOW)[1])
        for i in range(s.MAX_JOBS):
            self.assertEqual(s.add_job("remind", f"t{i}", "every day at 8", now=NOW)[1], "")
        self.assertIn("already 50", s.add_job("remind", "one more", "every day at 8", now=NOW)[1])


class Running(Base):
    def collect(self):
        got = []
        return got, (lambda job, text, ok: got.append((job["name"], text, ok)))

    def test_due_tasks_run_once_and_move_on(self):
        s = self.s
        s.add_job("remind", "drink water", "every day at 9pm", name="water", now=NOW - timedelta(days=1))
        s.add_job("remind", "call mom", "in 10 minutes", name="mom", now=NOW)
        got, deliver = self.collect()
        self.assertEqual(s.poll(deliver, NOW - timedelta(minutes=5)), [])                  # nothing due yet
        later = NOW + timedelta(minutes=11)                                                # 21:11: "mom" is due, water was due at 21:00
        res = s.poll(deliver, later)
        self.assertEqual({r[0] for r in res}, {"water", "mom"})
        self.assertIn(("mom", "call mom", True), got)
        rows = {r["name"]: r for r in s.table(later)}
        self.assertEqual(rows["mom"]["next_text"], "done")                                 # a once-task finishes
        self.assertFalse(rows["mom"]["enabled"])
        self.assertEqual(rows["water"]["next_text"], "tomorrow 21:00")
        self.assertEqual(rows["water"]["last_status"], "ok")
        self.assertEqual(s.poll(deliver, later + timedelta(seconds=30)), [])               # not run twice

    def test_catching_up_after_mira_was_closed(self):
        s = self.s
        s.add_job("remind", "morning", "every day at 8am", name="daily8", now=NOW)
        got, deliver = self.collect()
        # Mira starts at 11:00 the next day: due at 8:00 = 3 hours late -> runs
        self.assertEqual(len(s.poll(deliver, datetime(2026, 10, 15, 11, 0))), 1)
        # closed for days: a stale 8 AM task must not run at 9 PM, it just waits for tomorrow
        s2 = self.s
        s2.STORE = pathlib.Path(tempfile.mkdtemp()) / "x.json"
        s2.add_job("remind", "morning", "every day at 8am", name="stale", now=NOW - timedelta(days=3))
        res = s2.poll(deliver, NOW)
        self.assertEqual(res, [])
        row = s2.table(NOW)[0]
        self.assertEqual(row["last_status"], "missed")
        self.assertEqual(row["next_text"], "tomorrow 08:00")

    def test_ask_uses_the_ai_and_reports_when_none_answers(self):
        s = self.s
        from core import gemini
        real = gemini.text
        try:
            gemini.text = lambda *a, **k: "Sunny and 30 degrees."
            s.add_job("ask", "weather in Karachi?", "every day at 9am", name="wx", now=NOW - timedelta(days=1))
            got, deliver = self.collect()
            s.poll(deliver, NOW)
            self.assertEqual(got[0][1:], ("Sunny and 30 degrees.", True))
            gemini.text = lambda *a, **k: ""
            got.clear()
            s.run_now("wx", deliver)
            self.assertFalse(got[0][2])
            self.assertIn("no AI answered", got[0][1])
        finally:
            gemini.text = real

    def test_tests_task_reports_pass_and_fail(self):
        s = self.s
        proj = pathlib.Path(tempfile.mkdtemp()) / "shop"
        proj.mkdir()
        (proj / "calc.py").write_text("def add(a, b):\n    return a + b\n")
        (proj / "test_calc.py").write_text("import unittest\nfrom calc import add\nclass T(unittest.TestCase):\n    def test(self):\n        self.assertEqual(add(2, 3), 5)\nif __name__ == '__main__':\n    unittest.main()\n")
        s.add_job("tests", "", "every day at 9am", name="t", project=str(proj), now=NOW - timedelta(days=1))
        got, deliver = self.collect()
        s.run_now("t", deliver)
        self.assertEqual(got[0][2], True)
        self.assertIn("tests pass", got[0][1])
        (proj / "calc.py").write_text("def add(a, b):\n    return a - b\n")
        got.clear()
        s.run_now("t", deliver)
        self.assertFalse(got[0][2])
        self.assertIn("FAIL", got[0][1])
        self.assertTrue(s.should_speak({"speak": "problems"}, False))
        self.assertFalse(s.should_speak({"speak": "problems"}, True))               # a passing run stays quiet
        (proj / "test_calc.py").unlink()
        got.clear()
        s.run_now("t", deliver)
        self.assertIn("no tests found", got[0][1])

    def test_run_now_does_not_touch_the_schedule_and_delivery_errors_do_not_break_polling(self):
        s = self.s
        job, _ = s.add_job("remind", "hi", "every day at 9am", name="hi", now=NOW - timedelta(days=1))
        before = s.table(NOW)[0]["next_run"]
        s.run_now("hi", None, NOW)
        self.assertEqual(s.table(NOW)[0]["next_run"], before)
        self.assertEqual(s.table(NOW)[0]["last_status"], "ok")

        def boom(*a):
            raise RuntimeError("speaker is broken")
        self.assertEqual(len(s.poll(boom, NOW)), 1)                                   # still recorded as run


if __name__ == "__main__":
    unittest.main()
