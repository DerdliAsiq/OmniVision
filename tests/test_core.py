"""OmniVision cekirdek testleri (stdlib unittest, ek bagimlilik yok).

Calistir:  python -m unittest discover -s tests -v

Agir bagimliliklar (cv2, fastapi/httpx, supervision) yoksa ilgili testler SKIP olur;
saf mantik testleri (kaynak dogrulama, DB) her ortamda calisir.
"""
import importlib.util
import os
import sqlite3
import sys
import tempfile
import types
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

# cv2 / dotenv kurulu degilse bos modullerle ice aktarimi mumkun kil (saf mantik testleri icin).
if importlib.util.find_spec("cv2") is None:
    sys.modules["cv2"] = types.ModuleType("cv2")
if importlib.util.find_spec("dotenv") is None:
    sys.modules["dotenv"] = types.SimpleNamespace(load_dotenv=lambda: None)

HAS_WEB = all(importlib.util.find_spec(m) for m in ("fastapi", "httpx"))
HAS_SV = importlib.util.find_spec("supervision") is not None


class ValidateSourceTests(unittest.TestCase):
    def setUp(self):
        import omni_engine
        self.v = omni_engine.validate_source

    def test_accepts_allowed(self):
        for s in (0, "1", "rtsp://10.0.0.5/stream", "http://cam.local:8080/video",
                  "https://www.youtube.com/watch?v=abc12345", "https://youtu.be/abc12345"):
            self.v(s)

    def test_rejects_dangerous(self):
        for s in ("", "-x", "--exec=foo youtube.com/", "file:///etc/passwd", "concat:a|b",
                  "/etc/passwd", "http://evil.example/?x=youtube.com/",
                  "https://notyoutube.com.evil.io/youtube.com/", "youtube.com/watch?v=1", "ftp://x/y"):
            with self.assertRaises(ValueError, msg=s):
                self.v(s)


class DatabaseTests(unittest.TestCase):
    def test_stop_drains_queue_and_stores_session(self):
        import omni_database
        path = os.path.join(tempfile.mkdtemp(), "t.db")
        db = omni_database.OmniDatabase(path)
        for _ in range(50):
            db.log_threat(1, "PERSON", "STANDARD", 1, 0.9, [0, 0, 10, 10], "", session=111)
        db.log_threat(1, "PERSON", "ALARM", 1, 0.9, [0, 0, 10, 10], "", session=222)
        db.stop()
        conn = sqlite3.connect(path)
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM threat_logs").fetchone()[0], 51)
        # Ayni object_id farkli oturumlarda iki ayri nesne sayilir.
        distinct = conn.execute(
            "SELECT COUNT(DISTINCT object_id || '-' || COALESCE(session, 0)) FROM threat_logs "
            "WHERE timestamp >= datetime('now', 'localtime', '-1 day')").fetchone()[0]
        self.assertEqual(distinct, 2)
        conn.close()


@unittest.skipUnless(HAS_WEB, "fastapi/httpx kurulu degil")
class DashboardTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from fastapi.testclient import TestClient
        from config import SystemState
        import tactical_web_dashboard as dash
        cls.SS = SystemState
        SystemState.C2_USERNAME, SystemState.C2_PASSWORD = "tester", "s3cret-pass"
        cls.client = TestClient(dash.app)
        cls.auth = ("tester", "s3cret-pass")

    def test_requires_auth(self):
        self.assertEqual(self.client.get("/api/classes").status_code, 401)

    def test_non_ascii_credentials_give_401_not_500(self):
        self.assertEqual(self.client.get("/api/classes", auth=("é", "ü")).status_code, 401)

    def test_evidence_needs_auth_and_blocks_traversal(self):
        os.makedirs(self.SS.EVIDENCE_DIR, exist_ok=True)
        p = os.path.join(self.SS.EVIDENCE_DIR, "ALARM_unittest.jpg")
        with open(p, "wb") as f:
            f.write(b"\xff\xd8\xff")
        try:
            self.assertEqual(self.client.get("/evidence_captures/ALARM_unittest.jpg").status_code, 401)
            self.assertEqual(self.client.get("/evidence_captures/ALARM_unittest.jpg", auth=self.auth).status_code, 200)
            self.assertEqual(self.client.get("/evidence_captures/..%2Fconfig.py", auth=self.auth).status_code, 404)
        finally:
            os.remove(p)

    def test_media_lists_videos(self):
        os.makedirs(self.SS.VIDEO_DIR, exist_ok=True)
        p = os.path.join(self.SS.VIDEO_DIR, "_unittest.mp4")
        open(p, "wb").close()
        try:
            r = self.client.get("/api/media", auth=self.auth)
            self.assertEqual(r.status_code, 200)
            self.assertIn("_unittest.mp4", r.json()["videos"])
        finally:
            os.remove(p)

    def test_set_source_rejects_bad_source(self):
        import tactical_web_dashboard as dash
        dash.set_engine_ref(types.SimpleNamespace(), None)
        try:
            r = self.client.post("/api/command", auth=self.auth, json={"action": "set_source", "source": "file:///etc/passwd"})
            self.assertEqual(r.status_code, 400)
        finally:
            dash.set_engine_ref(None, None)


@unittest.skipUnless(HAS_SV, "supervision kurulu degil")
class ZoneScalingTests(unittest.TestCase):
    def test_zone_scales_with_frame_size(self):
        from omni_detector import OmniDetector
        d = OmniDetector.__new__(OmniDetector)
        d._build_zones(640, 360)  # 1280x720'nin yarisi
        poly = d.zone_instances[0].polygon
        self.assertEqual(int(poly[:, 0].max()), 480)  # 960 * 0.5
        self.assertEqual(int(poly[:, 1].max()), 310)  # 620 * 0.5
        self.assertEqual(d.zone_dims, (640, 360))


if __name__ == "__main__":
    unittest.main()
