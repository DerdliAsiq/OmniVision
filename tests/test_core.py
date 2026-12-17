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
HAS_HUD = all(importlib.util.find_spec(m) for m in ("PIL", "numpy", "psutil"))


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

    def test_state_endpoint_shape(self):
        r = self.client.get("/api/state", auth=self.auth)
        self.assertEqual(r.status_code, 200)
        j = r.json()
        for key in ("alarm_mode", "hud", "tracking", "zones", "threat", "fps", "targets", "lidar", "source", "playback", "alarm"):
            self.assertIn(key, j)
        self.assertEqual(self.client.get("/api/state").status_code, 401)

    def test_new_toggles_flip_state(self):
        before = self.client.get("/api/state", auth=self.auth).json()["zones"]
        self.assertEqual(self.client.post("/api/command", auth=self.auth, json={"action": "toggle_zones"}).status_code, 200)
        after = self.client.get("/api/state", auth=self.auth).json()["zones"]
        self.assertNotEqual(before, after)
        self.client.post("/api/command", auth=self.auth, json={"action": "toggle_zones"})

    def test_index_served_with_auth_only(self):
        self.assertEqual(self.client.get("/").status_code, 401)
        r = self.client.get("/", auth=self.auth)
        self.assertEqual(r.status_code, 200)
        self.assertIn("text/html", r.headers["content-type"])

    def test_set_source_rejects_bad_source(self):
        import tactical_web_dashboard as dash
        dash.set_engine_ref(types.SimpleNamespace(), None)
        try:
            r = self.client.post("/api/command", auth=self.auth, json={"action": "set_source", "source": "file:///etc/passwd"})
            self.assertEqual(r.status_code, 400)
        finally:
            dash.set_engine_ref(None, None)


class StartScriptTests(unittest.TestCase):
    """start.py'nin saf mantigi (kurulum yapmadan)."""

    def setUp(self):
        import start
        self.s = start

    def test_torch_index_by_driver(self):
        gpu = lambda d: {"name": "RTX 4060", "driver": d}
        pick = self.s.pick_torch_index
        self.assertEqual(pick("Windows", "AMD64", gpu("572.16"))[0], "cu128")
        self.assertEqual(pick("Linux", "x86_64", gpu("570.1"))[0], "cu128")
        self.assertEqual(pick("Linux", "x86_64", gpu("565.77"))[0], "cu126")
        self.assertEqual(pick("Windows", "AMD64", gpu("535.0"))[0], "cpu")   # eski surucu
        self.assertEqual(pick("Windows", "AMD64", None)[0], "cpu")           # NVIDIA yok
        self.assertIsNone(pick("Linux", "aarch64", None)[0])                 # Pi: PyPI varsayilani
        self.assertIsNone(pick("Darwin", "arm64", None)[0])
        self.assertEqual(pick("Windows", "AMD64", gpu("572"), force="cu126")[0], "cu126")

    def test_requirements_parsing_skips_torch_and_pyaudio(self):
        text = "# yorum\n--extra-index-url http://x\ntorch\ntorchvision\nPyAudio\nopencv-python\n" \
               "supervision<0.27  # aciklama\n\nPillow\n"
        self.assertEqual(self.s.parse_requirements(text), ["opencv-python", "supervision<0.27", "Pillow"])

    def test_real_requirements_file_parses(self):
        with open(os.path.join(ROOT, "requirements.txt"), encoding="utf-8") as fh:
            reqs = self.s.parse_requirements(fh.read())
        names = {self.s.req_name(r) for r in reqs}
        self.assertTrue({"ultralytics", "supervision", "pillow", "yt-dlp"} <= names)
        self.assertNotIn("torch", names)
        self.assertTrue(all("pillow" not in n or n == "pillow" for n in names))  # 'yt-dlpPillow' gibi birlesik satir yok

    def test_env_text_gets_strong_password(self):
        with open(os.path.join(ROOT, ".env.example"), encoding="utf-8") as fh:
            example = fh.read()
        out = self.s.build_env_text(example, "S3cretPass_xyz")
        self.assertEqual(self.s.env_value(out, "C2_PASSWORD"), "S3cretPass_xyz")
        self.assertEqual(self.s.env_value(out, "C2_ALLOW_LAN"), "0")   # LAN kapali kalir
        self.assertNotIn("buraya-guclu", out)

    def test_python_range(self):
        self.assertTrue(self.s.py_in_range((3, 12)))
        self.assertTrue(self.s.py_in_range((3, 14)))
        self.assertFalse(self.s.py_in_range((3, 15)))   # torch'un 3.15 paketi yok
        self.assertFalse(self.s.py_in_range((3, 9)))

    def test_venv_version_and_resolution(self):
        import pathlib
        tmp = pathlib.Path(tempfile.mkdtemp())
        bad = tmp / "venv"
        bad.mkdir()
        (bad / "pyvenv.cfg").write_text("home = x\nversion = 3.15.2\n", encoding="utf-8")
        self.assertEqual(self.s.venv_version(bad), (3, 15))
        old = (self.s.ROOT, self.s.VENV, self.s.ARGS, self.s.find_compatible_python)
        try:
            self.s.ROOT, self.s.VENV = tmp, tmp / "venv"
            self.s.ARGS = self.s.parse_args([])
            self.s.find_compatible_python = lambda: sys.executable
            interp = self.s.resolve_venv()
            # Uyumsuz 3.15 venv silinmez; yaninda uyumlu surumle yeni dizin secilir.
            self.assertEqual(interp, sys.executable)
            self.assertNotEqual(self.s.VENV, tmp / "venv")
            self.assertTrue(self.s.VENV.name.startswith("venv3"))
            self.assertTrue(bad.exists())
            # Uyumlu bir venv varsa o kullanilir, yeni yorumlayici aranmaz.
            good = tmp / "venv312"
            good.mkdir()
            (good / "pyvenv.cfg").write_text("version = 3.12.4\n", encoding="utf-8")
            self.s.find_compatible_python = lambda: self.fail("aranmamali")
            self.assertIsNone(self.s.resolve_venv())
            self.assertEqual(self.s.VENV, good)
        finally:
            self.s.ROOT, self.s.VENV, self.s.ARGS, self.s.find_compatible_python = old

    def test_driver_major(self):
        self.assertEqual(self.s.driver_major("572.16"), 572)
        self.assertEqual(self.s.driver_major(""), 0)


@unittest.skipUnless(importlib.util.find_spec("tkinter") is not None and HAS_HUD, "tkinter/Pillow yok")
class TargetMenuKeyTests(unittest.TestCase):
    """[S] tusu: open_target_menu 'global' eksikligi yuzunden UnboundLocalError ile cokuyordu."""

    def test_open_target_menu_does_not_crash_and_blocks_second_open(self):
        import target_menu
        import tk_policy
        orig = (tk_policy.tk_enabled, tk_policy.is_active, tk_policy.submit)
        tk_policy.tk_enabled = lambda: True
        tk_policy.is_active = lambda: False
        submitted = []
        tk_policy.submit = lambda fn: submitted.append(fn) or True   # Tk acmadan yalniz kuyruga al
        try:
            target_menu._menu_open = False
            self.assertTrue(target_menu.open_target_menu())           # eskiden UnboundLocalError
            self.assertFalse(target_menu.open_target_menu())          # zaten acik
            self.assertEqual(len(submitted), 1)
        finally:
            target_menu._menu_open = False
            tk_policy.tk_enabled, tk_policy.is_active, tk_policy.submit = orig


class PipelineTests(unittest.TestCase):
    """Cikarim thread'i: ana dongu beklemez, en yeni kare alinir, PROCESS_INTERVAL korunur."""

    class FakeDetector:
        def __init__(self, interval=1, delay=0.0):
            self.process_interval, self.delay, self.seen = interval, delay, []

        def infer(self, frame):
            import time
            time.sleep(self.delay)
            self.seen.append(frame)
            return [{"id": frame}]

    def _wait(self, cond, timeout=3.0):
        import time
        end = time.time() + timeout
        while time.time() < end and not cond():
            time.sleep(0.01)
        return cond()

    def test_latest_frame_wins_and_submit_does_not_block(self):
        import time
        from omni_pipeline import InferencePipeline
        det = self.FakeDetector(delay=0.15)
        pl = InferencePipeline(det)
        try:
            t = time.time()
            for fid in range(1, 8):          # cikarimdan cok hizli gonder
                pl.submit(fid, fid)
            self.assertLess(time.time() - t, 0.1)             # submit bloklamaz
            self.assertTrue(self._wait(lambda: 7 in det.seen))  # en yeni kare mutlaka islenir
            self.assertLess(len(det.seen), 7)                 # aradakilerin cogu atildi
            self.assertGreater(pl.frames_skipped, 0)
            threats = pl.pop_threats()
            self.assertTrue(any(x["id"] == 7 for x in threats))
            self.assertEqual(pl.pop_threats(), [])            # ikinci alis bos
        finally:
            pl.stop()

    def test_process_interval_is_respected(self):
        from omni_pipeline import InferencePipeline
        det = self.FakeDetector(interval=3)
        pl = InferencePipeline(det)
        try:
            pl.submit(1, 1)
            self.assertTrue(self._wait(lambda: det.seen == [1]))
            pl.submit(2, 2)          # 2-1 < 3: islenmemeli
            pl.submit(3, 3)          # 3-1 < 3: islenmemeli
            import time
            time.sleep(0.3)
            self.assertEqual(det.seen, [1])
            pl.submit(4, 4)          # 4-1 >= 3: islenir
            self.assertTrue(self._wait(lambda: det.seen == [1, 4]))
        finally:
            pl.stop()


class ProfilerAndFormatTests(unittest.TestCase):
    def test_stage_profiler_summary(self):
        from perf import StageProfiler
        t = [0.0]
        p = StageProfiler(True, interval=0.25, clock=lambda: t[0])
        p.begin()
        line = None
        for _ in range(10):
            t[0] += 0.010; p.lap("cizim")
            t[0] += 0.020; p.lap("hud")
            line = line or p.frame(1)        # ilk ozet (pencere 0.25 sn dolunca)
        self.assertIsNotNone(line)
        self.assertIn("cizim=10.0ms", line)
        self.assertIn("hud=20.0ms", line)
        self.assertIn("33.3 kare/sn", line)  # 30 ms/kare
        self.assertIsNone(StageProfiler(False).frame(1))   # kapaliyken sessiz

    def test_youtube_format_prefers_h264_720p(self):
        import omni_engine
        first = omni_engine.YT_DOWNLOAD_FORMAT.split("/")[0]
        self.assertIn("vcodec^=avc1", first)
        self.assertIn("height<=720", first)
        self.assertIn("fps<=30", first)
        self.assertNotIn("av01", omni_engine.YT_DOWNLOAD_FORMAT)
        with open(os.path.join(ROOT, "omni_engine.py"), encoding="utf-8") as fh:
            self.assertIn('_h264.mp4', fh.read())   # eski AV1/4K onbellek dosyalari kullanilmasin


class ThemeSyncTests(unittest.TestCase):
    def test_css_matches_python_palette(self):
        import re
        from theme import PALETTE
        with open(os.path.join(ROOT, "web", "src", "theme.css"), encoding="utf-8") as fh:
            css = fh.read()
        found = dict(re.findall(r"--([a-z-]+):\s*(#[0-9a-fA-F]{6});", css))
        for name, value in PALETTE.items():
            self.assertEqual(found.get(name.replace("_", "-")), value, msg=name)


@unittest.skipUnless(HAS_HUD, "Pillow/numpy/psutil kurulu degil")
class HudTests(unittest.TestCase):
    def test_hud_fits_every_resolution(self):
        import numpy as np
        import omni_ui
        from config import SystemState as SS
        SS.SHOW_DASHBOARD = True
        SS.ACTIVE_TARGET_NAMES = ["PERSON", "BOAT", "CAR", "BICYCLE", "MOTORCYCLE", "TRUCK", "BUS", "TRAIN"]
        SS.CURRENT_SOURCE_LABEL = "YT-VOD: https://www.youtube.com/watch?v=" + "x" * 80
        SS.IS_THREAT_DETECTED = True
        ui = omni_ui.TacticalUI()
        for w, h in ((854, 480), (1280, 720), (1920, 1080), (320, 240)):
            frame = np.zeros((h, w, 3), np.uint8)
            out = ui.draw_dashboard(frame, 24.0, None, 30.0)
            self.assertEqual(out.shape[0], h)
            self.assertGreater(out.shape[1], w)          # sag panel eklendi
            self.assertTrue(out[:, w:].any())             # panel bos degil
        SS.SHOW_DASHBOARD = False
        self.assertEqual(ui.draw_dashboard(np.zeros((480, 854, 3), np.uint8), 20.0).shape, (480, 854, 3))
        SS.SHOW_DASHBOARD = True
        SS.IS_THREAT_DETECTED = False
        SS.ACTIVE_TARGET_NAMES = []

    def test_hud_does_not_mutate_input_frame(self):
        import numpy as np
        import omni_ui
        from config import SystemState as SS
        SS.SHOW_DASHBOARD = True
        frame = np.full((480, 854, 3), 77, np.uint8)
        before = frame.copy()
        omni_ui.TacticalUI().draw_dashboard(frame, 24.0, None, 30.0)
        self.assertTrue((frame == before).all())   # engine/dedektor ile paylasilan kare bozulmamali

    def test_text_helpers(self):
        from hud_text import get_font, wrap_text, fit_text, text_width
        f = get_font("sans", 15)
        lines = wrap_text("PERSON, BOAT, CAR, BICYCLE, MOTORCYCLE, TRUCK", f, 120, max_lines=2)
        self.assertLessEqual(len(lines), 2)
        self.assertTrue(all(text_width(x, f) <= 125 for x in lines))
        self.assertLessEqual(text_width(fit_text("ğüşiöçİ" * 20, f, 100), f), 100)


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
