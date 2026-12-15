"""Offline tests for the AI health features: live probe (alive / limited / dead and why),
per-AI counters, rotate mode, the no-Gemini-key fix, and the status dialog.
    python -m unittest discover -s tests"""
import json
import os
import pathlib
import sys
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer

REPO = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))
MODE = {9851: "ok", 9852: "ok", 9853: "ok"}


class _H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        self.send_response(200)
        self.send_header("content-type", "application/json")
        self.end_headers()
        self.wfile.write(b'{"data":[{"id":"chat-8b"}]}')

    def do_POST(self):
        self.rfile.read(int(self.headers.get("content-length", 0)))
        m = MODE[self.server.server_port]
        if m == "401":
            self.send_response(401)
            self.end_headers()
            self.wfile.write(b"{}")
            return
        if m == "429":
            self.send_response(429)
            self.send_header("retry-after", "40")
            self.end_headers()
            self.wfile.write(b"{}")
            return
        self.send_response(200)
        self.send_header("content-type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps({"choices": [{"message": {"content": "OK"}}]}).encode())


class FakeModels:
    behaviour = "ok"

    def generate_content(self, **kw):
        if FakeModels.behaviour == "429":
            raise Exception("429 RESOURCE_EXHAUSTED quota")
        if FakeModels.behaviour == "404":
            raise Exception("404 NOT_FOUND model x")
        return type("R", (), {"text": "OK"})()


class FakeClient:
    models = FakeModels()


class Health(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.servers = []
        for port in MODE:
            s = HTTPServer(("127.0.0.1", port), _H)
            threading.Thread(target=s.serve_forever, daemon=True).start()
            cls.servers.append(s)

    @classmethod
    def tearDownClass(cls):
        for s in cls.servers:
            s.shutdown()
            s.server_close()

    def setUp(self):
        self.cfg_file = REPO / "config" / "api_keys.json"
        self.saved = self.cfg_file.read_bytes() if self.cfg_file.exists() else None
        self.cfg_file.parent.mkdir(exist_ok=True)
        from core import gemini
        self.g = gemini
        self.keep = (gemini.client, gemini._live_call, gemini.api_key, dict(gemini._LADDERS))
        gemini.client = lambda timeout_ms=0, key="": FakeClient()
        gemini._live_call = lambda *a, **k: type("R", (), {"text": "OK"})()
        FakeModels.behaviour = "ok"
        MODE.update({9851: "ok", 9852: "ok", 9853: "ok"})
        gemini._cooldown.clear()
        gemini._stats.clear()
        gemini._rr.clear()
        self.cfg()

    def tearDown(self):
        g = self.g
        g.client, g._live_call, g.api_key = self.keep[0], self.keep[1], self.keep[2]
        g._LADDERS.update(self.keep[3])
        if self.saved is None:
            self.cfg_file.unlink(missing_ok=True)
        else:
            self.cfg_file.write_bytes(self.saved)

    def cfg(self, extra=None, gem="x" * 30):
        ai = {"custom_name": "alpha", "custom_url": "http://127.0.0.1:9851/v1", "custom_key": "k", "custom_fast": "a-1",
              "custom2_name": "beta", "custom2_url": "http://127.0.0.1:9852/v1", "custom2_key": "k", "custom2_fast": "b-1",
              "custom3_name": "gamma", "custom3_url": "http://127.0.0.1:9853/v1", "custom3_key": "k", "custom3_fast": "g-1"}
        ai.update(extra or {})
        d = {"plugin_config": {"ai_providers": ai}}
        if gem:
            d["gemini_api_key"] = gem
        self.cfg_file.write_text(json.dumps(d))

    def test_probe_tells_alive_limited_dead_and_why(self):
        g = self.g
        self.assertEqual(g.probe("@alpha")["state"], "alive")
        MODE[9852] = "401"
        r = g.probe("@beta")
        self.assertEqual(r["state"], "dead")
        self.assertIn("rejected", r["detail"])
        MODE[9853] = "429"
        self.assertEqual(g.probe("@gamma")["state"], "limited")
        FakeModels.behaviour = "404"
        r = g.probe("gemini-2.5-flash")
        self.assertEqual(r["state"], "dead")
        self.assertIn("model id", r["detail"])
        FakeModels.behaviour = "429"
        self.assertEqual(g.probe("gemini-2.5-flash-lite")["state"], "limited")
        FakeModels.behaviour = "ok"
        self.assertEqual(g.probe("gemini-2.5-flash")["state"], "alive")
        self.assertNotIn("@alpha", g._cooldown)             # alive: not resting
        self.assertIn("@beta", g._cooldown)                 # dead: rested, so the ladder skips it

    def test_check_all_covers_every_ai_and_status_carries_it(self):
        res = self.g.check_all()
        labels = {x["label"] for x in res}
        self.assertTrue({"alpha", "beta", "gamma", "gemini-2.5-flash", "Gemini Live"} <= labels)
        rows = {x["label"]: x for x in self.g.status()["rows"]}
        self.assertEqual(rows["alpha"]["probe"]["state"], "alive")

    def test_counters_record_answers_speed_and_failure_reason(self):
        g = self.g
        g._LADDERS[g.FAST] = ()
        g.text("x", tier=g.FAST)
        g.text("x", tier=g.FAST)
        rows = {x["label"]: x for x in g.status()["rows"]}
        self.assertEqual(rows["alpha"]["ok"], 2)
        MODE[9851] = "401"
        g._cooldown.clear()
        g.text("x", tier=g.FAST)
        rows = {x["label"]: x for x in g.status()["rows"]}
        self.assertEqual(rows["alpha"]["fail"], 1)
        self.assertIn("rejected", rows["alpha"]["last_err"])

    def test_rotate_mode_spreads_work_over_every_ai(self):
        g = self.g
        g._LADDERS[g.FAST] = ()
        self.cfg({"order": "Rotate between all working AIs"})
        for _ in range(6):
            g.text("x", tier=g.FAST)
        rows = {x["label"]: x["ok"] for x in g.status()["rows"]}
        self.assertEqual((rows["alpha"], rows["beta"], rows["gamma"]), (2, 2, 2))
        self.cfg()
        g._stats.clear()
        for _ in range(4):
            g.text("x", tier=g.FAST)
        rows = {x["label"]: x["ok"] for x in g.status()["rows"]}
        self.assertEqual((rows["alpha"], rows["beta"]), (4, 0))      # default: first AI takes the work

    def test_backup_ai_works_even_with_no_gemini_key(self):
        g = self.g
        self.cfg(gem="")
        g.api_key = lambda: ""
        g._LADDERS[g.FAST] = ("gemini-2.5-flash",)
        self.assertEqual(g.text("x", tier=g.FAST), "OK")

    @unittest.skipUnless(__import__("importlib").util.find_spec("PyQt6"), "PyQt6 not installed")
    def test_status_dialog_shows_alive_limited_and_rejected(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PyQt6.QtWidgets import QApplication, QLabel
        app = QApplication.instance() or QApplication(sys.argv)
        import ui
        g = self.g
        MODE.update({9851: "ok", 9852: "401", 9853: "429"})
        g._LADDERS[g.FAST] = ("gemini-2.5-flash",)
        g._LADDERS[g.SMART] = g._LADDERS[g.CODE] = g._LADDERS[g.FAST]
        face = next((str(q) for q in (REPO / "assets").rglob("*") if q.suffix.lower() in (".png", ".jpg")), "")
        win = ui.MainWindow(face)
        win.resize(1280, 800)
        win.show()
        dlg = win._build_ai_status_dialog()
        dlg.show()
        dlg._check_btn.click()
        t0 = time.time()
        while time.time() - t0 < 20 and not dlg._check_btn.isEnabled():
            app.processEvents()
            time.sleep(0.05)
        app.processEvents()
        text = "\n".join(l.text() for l in dlg.findChildren(QLabel))
        for needle in ("Working: replied in", "Limit reached", "Rejected", "of "):
            self.assertIn(needle, text)
        self.assertTrue(dlg._check_btn.isEnabled())


if __name__ == "__main__":
    unittest.main()
