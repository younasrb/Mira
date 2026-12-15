"""Offline tests for presets: preview before apply, apply, replace on re-apply, revert.
    python -m unittest discover -s tests"""
import json
import pathlib
import sys
import tempfile
import unittest

REPO = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))


class Base(unittest.TestCase):
    def setUp(self):
        from core import presets, scheduler
        from memory import config_manager as cm
        self.p, self.s, self.cm = presets, scheduler, cm
        self.cfg_file = cm.CONFIG_FILE
        self.saved = self.cfg_file.read_bytes() if self.cfg_file.exists() else None
        self.keep = (presets.STATE, scheduler.STORE)
        tmp = pathlib.Path(tempfile.mkdtemp())
        presets.STATE, scheduler.STORE = tmp / "presets.json", tmp / "schedule.json"
        self.tmp = tmp
        self.cfg_file.parent.mkdir(exist_ok=True)
        self.cfg_file.write_text(json.dumps({"gemini_api_key": "x" * 30, "plugin_config": {
            "ai_providers": {"order": "Rotate between all working AIs", "hide_secrets": False}}}))

    def tearDown(self):
        self.p.STATE, self.s.STORE = self.keep
        if self.saved is None:
            self.cfg_file.unlink(missing_ok=True)
        else:
            self.cfg_file.write_bytes(self.saved)

    def conf(self, ns):
        return self.cm.get_plugin_config(ns)


class Presets(Base):
    def test_every_preset_has_a_plan_and_a_preview_that_does_not_change_anything(self):
        before = self.cfg_file.read_text()
        proj = self.tmp / "proj"
        proj.mkdir()
        inputs = {"daily_briefing": {"city": "Karachi"}, "research": {"topic": "chips"}, "code_assistant": {"project": str(proj)},
                  "private": {}, "free_fast": {}, "folder_watcher": {"folder": str(self.tmp)}}
        self.assertEqual({p["id"] for p in self.p.PRESETS}, set(inputs))
        for pid, inp in inputs.items():
            pv = self.p.preview(pid, inp)
            self.assertTrue(pv["ok"], (pid, pv))
            self.assertTrue(pv["lines"], pid)
        self.assertEqual(self.cfg_file.read_text(), before)                  # preview never writes
        self.assertEqual(self.s.list_jobs(), [])

    def test_validation_comes_back_as_plain_errors(self):
        pv = self.p.preview
        self.assertIn("at least a city", pv("daily_briefing", {})["error"])
        self.assertIn("required", pv("code_assistant", {})["error"])
        self.assertIn("does not exist", pv("code_assistant", {"project": "/no/such/folder"})["error"])
        self.assertIn("did not understand", pv("daily_briefing", {"city": "K", "time": "whenever"})["error"])
        self.assertIn("unknown preset", pv("nope", {})["error"])
        self.assertIn("does not exist", pv("folder_watcher", {"folder": "/no/such"})["error"])

    def test_apply_changes_settings_and_adds_tasks(self):
        proj = self.tmp / "shop"
        proj.mkdir()
        r = self.p.apply("code_assistant", {"project": str(proj), "coder_ai": "nvidia"})
        self.assertTrue(r["ok"], r)
        self.assertEqual(self.conf("coder")["project_folder"], str(proj))
        self.assertEqual(self.conf("coder")["coder_ai"], "nvidia")
        jobs = self.s.list_jobs()
        self.assertEqual([(j["kind"], j["name"], j["preset"]) for j in jobs], [("tests", "Tests: shop", "code_assistant")])
        self.assertEqual(jobs[0]["schedule"], {"type": "daily", "time": "18:00"})
        self.assertIn("code_assistant", self.p.applied())
        r = self.p.apply("daily_briefing", {"city": "Karachi", "topics": "AI, cricket", "time": "7:30am"})
        job = [j for j in self.s.list_jobs() if j["preset"] == "daily_briefing"][0]
        self.assertEqual((job["agent"], job["params"], job["schedule"]["time"]), ("digest", {"city": "Karachi", "topics": "AI, cricket"}, "07:30"))

    def test_applying_twice_replaces_instead_of_duplicating(self):
        self.p.apply("daily_briefing", {"city": "Karachi"})
        self.p.apply("daily_briefing", {"city": "Lahore", "time": "9am"})
        jobs = [j for j in self.s.list_jobs() if j["preset"] == "daily_briefing"]
        self.assertEqual(len(jobs), 1)
        self.assertEqual(jobs[0]["params"], {"city": "Lahore"})

    def test_revert_restores_old_settings_and_removes_what_it_added(self):
        self.p.apply("free_fast")
        ai = self.conf("ai_providers")
        self.assertEqual((ai["order"], ai["hide_secrets"]), ("Smart: the fastest and most reliable first", True))
        self.p.apply("research", {"topic": "batteries"})
        self.assertEqual(len(self.s.list_jobs()), 1)
        self.p.revert("research")
        self.assertEqual(self.s.list_jobs(), [])
        self.p.revert("free_fast")
        ai = self.conf("ai_providers")
        self.assertEqual(ai["order"], "Rotate between all working AIs")      # back to what it was
        self.assertEqual(ai["hide_secrets"], False)
        self.assertNotIn("private_mode", ai)                                  # a key it created is removed again
        self.assertEqual(self.p.applied(), {})
        self.assertFalse(self.p.revert("free_fast")["ok"])

    def test_private_mode_warns_when_no_local_ai_exists_and_sets_the_privacy_flags(self):
        pv = self.p.preview("private", {})
        self.assertTrue(any("No AI on this PC" in w for w in pv["warnings"]))
        self.assertFalse(any("No AI on this PC" in w for w in self.p.preview("private", {"ollama_model": "llama3"})["warnings"]))
        self.p.apply("private", {"ollama_model": "llama3"})
        ai = self.conf("ai_providers")
        self.assertEqual((ai["private_mode"], ai["hide_pii"], ai["ollama_fast"]), (True, True, "llama3"))
        from core import guard
        self.assertTrue(guard.settings()["private_mode"])                     # the app really reads it

    def test_a_failing_step_is_reported_not_hidden(self):
        r = self.p.apply("research", {"topic": "x"})                          # fine
        self.assertTrue(r["ok"])
        sched = self.s
        real = sched.add_job
        sched.add_job = lambda *a, **k: (None, "There are already 50 tasks.")
        try:
            r = self.p.apply("daily_briefing", {"city": "K"})
        finally:
            sched.add_job = real
        self.assertFalse(r["ok"])
        self.assertIn("already 50", r["errors"][0])


if __name__ == "__main__":
    unittest.main()
