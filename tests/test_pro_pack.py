"""Offline tests for: usage telemetry, the privacy guard and private mode, Smart order, the
Doctor, the "AIs used" line, and (if PyQt6 is installed) the Health page and command palette.
    python -m unittest discover -s tests"""
import json
import os
import pathlib
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer

REPO = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))
SEEN = []
DELAY = {}


class _H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_POST(self):
        b = json.loads(self.rfile.read(int(self.headers.get("content-length", 0))))
        port = self.server.server_port
        SEEN.append((port, b["messages"][-1]["content"]))
        time.sleep(DELAY.get(port, 0))
        self.send_response(200)
        self.send_header("content-type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps({"choices": [{"message": {"content": "OK " + str(port)}}]}).encode())


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.servers = []
        for port in (9871, 9872, 9873):
            s = HTTPServer(("127.0.0.1", port), _H)
            threading.Thread(target=s.serve_forever, daemon=True).start()
            cls.servers.append(s)

    @classmethod
    def tearDownClass(cls):
        for s in cls.servers:
            s.shutdown()
            s.server_close()

    def setUp(self):
        from core import gemini, providers, telemetry
        self.g, self.providers, self.tm = gemini, providers, telemetry
        self.cfg_file = REPO / "config" / "api_keys.json"
        self.saved = self.cfg_file.read_bytes() if self.cfg_file.exists() else None
        self.cfg_file.parent.mkdir(exist_ok=True)
        self.old_db, self.old_local = telemetry.DB_PATH, dict(providers.LOCAL)
        self.old_ladders = dict(gemini._LADDERS)
        telemetry.DB_PATH = pathlib.Path(tempfile.mkdtemp()) / "t.db"
        providers.LOCAL["ollama"] = "http://127.0.0.1:9872/v1"
        gemini._cooldown.clear()
        gemini._stats.clear()
        gemini._rr.clear()
        SEEN.clear()
        DELAY.clear()

    def tearDown(self):
        self.tm.DB_PATH = self.old_db
        self.providers.LOCAL.clear()
        self.providers.LOCAL.update(self.old_local)
        self.g._LADDERS.update(self.old_ladders)
        if self.saved is None:
            self.cfg_file.unlink(missing_ok=True)
        else:
            self.cfg_file.write_bytes(self.saved)

    def cfg(self, **ui):
        base = {"custom_name": "cloud", "custom_url": "http://127.0.0.1:9871/v1", "custom_key": "k", "custom_fast": "c-1"}
        base.update(ui)
        self.cfg_file.write_text(json.dumps({"gemini_api_key": "x" * 30, "plugin_config": {"ai_providers": base}}))


class Telemetry(Base):
    def test_summary_score_and_privacy_of_the_log(self):
        tm = self.tm
        tm.record("@a", "a", "cloud", "fast", "fast", True, 400, 100, 50)
        tm.record("@a", "a", "cloud", "fast", "fast", True, 600, 100, 50)
        tm.record("@a", "a", "cloud", "fast", "fast", False, 100, 100, 0, "401 rejected")
        tm.record("@a", "a", "cloud", "fast", "probe", True, 10)             # a health probe is not work
        r = {x["rung"]: x for x in tm.summary()}["@a"]
        self.assertEqual((r["calls"], r["ok"], r["avg_ms"]), (3, 2, 500))
        self.assertIn("401", r["last_err"])
        self.assertEqual(tm.daily()[0]["calls"], 3)
        for _ in range(10):
            tm.record("@fast", "f", "cloud", "fast", "fast", True, 200)
            tm.record("@slow", "s", "cloud", "fast", "fast", True, 5000)
            tm.record("@flaky", "x", "cloud", "fast", "fast", False, 100)
        sc = {k: tm.score(k)[1] for k in ("@fast", "@slow", "@flaky", "@never")}
        self.assertTrue(sc["@fast"] > sc["@slow"] > sc["@flaky"])
        self.assertEqual(sc["@never"], 0.5)                                    # unknown = neutral, so it gets tried

    def test_real_calls_are_recorded_and_the_text_is_not(self):
        g = self.g
        g._LADDERS[g.FAST] = ()
        self.cfg()
        g.text("my private sentence about nothing", tier=g.FAST)
        self.assertEqual({x["rung"]: x["calls"] for x in self.tm.summary()}["@cloud"], 1)
        import sqlite3
        con = sqlite3.connect(str(self.tm.DB_PATH))
        dump = " ".join(str(c) for row in con.execute("SELECT * FROM calls") for c in row)
        con.close()
        self.assertNotIn("private sentence", dump)


class Guard(Base):
    TXT = ("key sk-abcdefghijklmnopqrstuvwxyz123456 and AIzaSyA1234567890abcdefghijklmnopqrstuv token "
           "ghp_abcdefghijklmnopqrstuvwxyz0123456789 password = 'hunter22secret' db "
           "postgres://admin:pw123@db.example.com:5432/x mail ali@example.com phone 0300-1234567 "
           "card 4111 1111 1111 1111 cnic 42101-1234567-1 notacard 1234 5678 9012 3456")

    def test_strict_and_pii_levels(self):
        from core import guard
        red, c = guard.redact(self.TXT, "strict", pii=False)
        self.assertTrue({"api-key", "google-key", "github-token", "password", "database-url"} <= set(c))
        self.assertIn("ali@example.com", red)                                  # PII is opt-in
        for secret in ("sk-abcdef", "hunter22secret", "pw123"):
            self.assertNotIn(secret, red)
        red2, c2 = guard.redact(self.TXT, "strict", pii=True)
        self.assertTrue({"email", "phone", "card", "cnic"} <= set(c2))
        self.assertIn("1234 5678 9012 3456", red2)                             # fails Luhn: not a card

    def test_code_level_keeps_edit_context_but_hides_real_tokens(self):
        from core import guard
        r, c = guard.redact("password = 'letmein123'\nk = 'sk-abcdefghijklmnopqrstuvwxyz123456'", "code")
        self.assertIn("password = 'letmein123'", r)
        self.assertIn("[HIDDEN:api-key]", r)

    def test_cloud_gets_hidden_text_local_and_off_get_the_original(self):
        g = self.g
        g._LADDERS[g.FAST] = ()
        secret = "use sk-abcdefghijklmnopqrstuvwxyz123456 please"
        self.cfg()
        g.text(secret, tier=g.FAST)
        self.assertIn("[HIDDEN:api-key]", SEEN[0][1])
        self.assertEqual(self.tm.redaction_summary().get("api-key"), 1)
        SEEN.clear()
        self.cfg(hide_secrets=False)
        g.text(secret, tier=g.FAST)
        self.assertIn("sk-abcdefghijklmnopqrstuvwxyz123456", SEEN[0][1])
        SEEN.clear()
        self.cfg(ollama_fast="local-1", custom_name="", custom_url="", custom_key="")      # only the local AI
        g._cooldown.clear()
        g.text(secret, tier=g.FAST)
        self.assertEqual(SEEN[0][0], 9872)
        self.assertIn("sk-abcdefghijklmnopqrstuvwxyz123456", SEEN[0][1])

    def test_private_mode_uses_only_this_pc(self):
        g = self.g
        g._LADDERS[g.FAST] = ()
        self.cfg(private_mode=True, ollama_fast="local-1")
        out = g.text("secret plan", tier=g.FAST)
        self.assertTrue(out.startswith("OK 9872"))
        self.assertTrue(all(p == 9872 for p, _ in SEEN))
        SEEN.clear()
        self.cfg(private_mode=True)                                                        # no local AI set up
        g._cooldown.clear()
        self.assertEqual(g.text("x", tier=g.FAST), "")
        self.assertEqual(SEEN, [])                                                         # nothing left the PC


class SmartOrder(Base):
    def test_fast_reliable_ai_ends_up_taking_most_calls(self):
        g = self.g
        g._LADDERS[g.FAST] = ()
        self.cfg(custom2_name="slowone", custom2_url="http://127.0.0.1:9873/v1", custom2_key="k", custom2_fast="s-1",
                 order="Smart: the fastest and most reliable first")
        DELAY[9873] = 0.4
        for _ in range(14):
            g.text("hi", tier=g.FAST)
        n = {p: sum(1 for q, _ in SEEN if q == p) for p in (9871, 9873)}
        self.assertGreater(n[9871], n[9873] * 2)


class UsedSince(Base):
    def test_which_ais_answered_a_task(self):
        g = self.g
        g._LADDERS[g.FAST] = ()
        self.cfg()
        snap = g.snapshot()
        g.text("a", tier=g.FAST)
        g.text("b", tier=g.FAST)
        self.assertEqual(g.used_since(snap), "cloud x2")
        self.assertEqual(g.used_since(g.snapshot()), "none")


class Doctor(Base):
    def test_checks_report_problems_with_a_fix_and_never_hide_each_other(self):
        from core import doctor
        home = pathlib.Path(tempfile.mkdtemp())
        old = (doctor.KEY_FILE, doctor.MIRA_HOME)
        doctor.KEY_FILE, doctor.MIRA_HOME = home / "api_keys.json", home / ".mira"
        try:
            res = {r["id"]: r for r in doctor.run_checks()}
            self.assertEqual(res["gemini_key"]["status"], "fail")
            self.assertEqual(res["gemini_key"]["fix"]["action"], "setup")
            self.assertEqual(res["python"]["status"], "ok")
            self.assertTrue(all(r["status"] in ("ok", "warn", "fail") for r in res.values()))
            self.assertTrue(all(("fix" in r) for r in res.values()))
            doctor.KEY_FILE.write_text(json.dumps({"gemini_api_key": "x" * 30}))
            self.assertEqual({r["id"]: r for r in doctor.run_checks()}["gemini_key"]["status"], "ok")
            ok, warn, fail = doctor.summary(doctor.run_checks())
            self.assertGreaterEqual(ok, 3)
        finally:
            doctor.KEY_FILE, doctor.MIRA_HOME = old

    def test_a_crashing_check_does_not_stop_the_rest(self):
        from core import doctor
        orig = doctor.check_disk

        def check_disk():
            raise ZeroDivisionError("boom")
        i = doctor._QUICK.index(orig)
        doctor._QUICK[i] = check_disk
        try:
            res = doctor.run_checks()
            self.assertTrue(any(r["id"] == "disk" and "failed" in r["message"] for r in res))
            self.assertTrue(any(r["id"] == "python" for r in res))           # the others still ran
        finally:
            doctor._QUICK[i] = orig

    def test_failing_ai_shows_up_as_a_warning(self):
        from core import doctor
        for _ in range(5):
            self.tm.record("@flaky", "flaky", "cloud", "fast", "fast", False, 100, 0, 0, "401 rejected")
        r = doctor.check_ai_failures()
        self.assertEqual(r["status"], "warn")
        self.assertIn("flaky", r["message"])
        self.assertEqual(r["fix"]["action"], "check_ais")


@unittest.skipUnless(__import__("importlib").util.find_spec("PyQt6"), "PyQt6 not installed")
class Ui(Base):
    def test_health_page_palette_and_shortcut(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PyQt6.QtGui import QShortcut
        from PyQt6.QtWidgets import QApplication, QLabel, QPushButton
        from PyQt6.QtCore import Qt
        app = QApplication.instance() or QApplication(sys.argv)
        import ui
        for _ in range(14):
            self.tm.record("@groq", "groq", "cloud", "fast", "fast", True, 420)
        self.tm.record_redactions({"api-key": 2})
        self.cfg_file.write_text(json.dumps({"gemini_api_key": "x" * 30}))
        face = next((str(q) for q in (REPO / "assets").rglob("*") if q.suffix.lower() in (".png", ".jpg")), "")
        win = ui.MainWindow(face)
        win.resize(1280, 800)
        win.show()
        win._toggle_drawer(True, page="health")
        t0 = time.time()
        while time.time() - t0 < 10 and win._health_rows.count() == 0:
            app.processEvents()
            time.sleep(0.05)
        for _ in range(10):
            app.processEvents()
        page = win._settings_stack.currentWidget()
        text = " | ".join(l.text() for l in page.findChildren(QLabel))
        self.assertIn("groq", text)
        self.assertIn("14 calls", text)
        self.assertIn("2 api-key", text)
        fixes = [b for b in page.findChildren(QPushButton) if b.text() in ("Add one", "Set a folder", "Open voice settings")]
        self.assertTrue(fixes)
        next(b for b in fixes if b.text() == "Open voice settings").click()
        self.assertEqual(win._settings_stack.currentIndex(), win._settings_pages["voice"][0])
        # command palette
        self.assertIsNotNone(ui._fuzzy("aipro", "AI providers: add or edit"))
        self.assertIsNone(ui._fuzzy("zzz", "AI providers"))
        pal = ui.CommandPalette(win, win._palette_actions())
        pal.show()
        self.assertGreater(pal._list.count(), 5)
        pal._edit.setText("coder")
        self.assertIn("Coder", pal._list.item(0).data(Qt.ItemDataRole.UserRole + 1))
        pal._edit.setText("qqqqq")
        self.assertEqual(pal._list.count(), 0)
        called = []
        p2 = ui.CommandPalette(win, [("Test action", "hint", lambda: called.append(1))])
        p2.show()
        p2._edit.setText("tes")
        p2._run()
        p2.chosen()
        self.assertEqual(called, [1])
        self.assertTrue(any(s.key().toString() == "Ctrl+K" for s in win.findChildren(QShortcut)))


if __name__ == "__main__":
    unittest.main()
