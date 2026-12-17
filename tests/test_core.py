"""OmniVision cekirdek testleri (stdlib unittest, ek bagimlilik yok).

Calistir:  python -m unittest discover -s tests -v

Agir bagimliliklar (cv2, fastapi/httpx, supervision) yoksa ilgili testler SKIP olur;
saf mantik testleri (kaynak dogrulama, DB) her ortamda calisir.
"""
import importlib.util
import os
from shutil import which as shutil_which
import sqlite3
import sys
import tempfile
import types
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

HAS_CV2 = importlib.util.find_spec("cv2") is not None   # stub eklenmeden ONCE olc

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
        from omnivision.core import omni_engine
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


class _TempCwd(unittest.TestCase):
    """OmniDatabase, CWD'deki eski 'tactical_vision_v2.db'yi yeni yola kopyalar (geriye uyumluluk):
    calisan bir uygulama repoda DB biraktiysa testi bozar. Testleri bos bir CWD'de calistir."""

    def setUp(self):
        self._old_cwd = os.getcwd()
        os.chdir(tempfile.mkdtemp())

    def tearDown(self):
        os.chdir(self._old_cwd)


class DatabaseTests(_TempCwd):
    def test_stop_drains_queue_and_stores_session(self):
        from omnivision.core import omni_database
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
        from omnivision.config import SystemState
        from omnivision.server import tactical_web_dashboard as dash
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

    def test_notify_state_never_exposes_token_and_test_endpoint_works(self):
        from omnivision.server import tactical_web_dashboard as dash
        import types as _t
        self.SS.TELEGRAM_BOT_TOKEN = "TOPSECRET"
        fake = _t.SimpleNamespace(configured=True, sent=3, test=lambda: (True, "ok"))
        dash.set_notifier(fake, _t.SimpleNamespace(enabled=True))
        try:
            r = self.client.get("/api/state", auth=self.auth)
            self.assertNotIn("TOPSECRET", r.text)
            j = r.json()
            self.assertTrue(j["notify"]["configured"])
            self.assertEqual(j["notify"]["sent"], 3)
            self.assertTrue(j["clip"]["enabled"])
            self.assertEqual(self.client.post("/api/notify/test", auth=self.auth).json(), {"ok": True, "detail": "ok"})
            self.assertEqual(self.client.post("/api/notify/test").status_code, 401)
            flip = self.client.post("/api/command", auth=self.auth, json={"action": "toggle_notify"})
            self.assertEqual(flip.status_code, 200)
            self.client.post("/api/command", auth=self.auth, json={"action": "toggle_notify"})
        finally:
            dash.set_notifier(None, None)
            self.SS.TELEGRAM_BOT_TOKEN = ""

    def test_clip_is_served_with_range_support(self):
        os.makedirs(self.SS.EVIDENCE_DIR, exist_ok=True)
        p = os.path.join(self.SS.EVIDENCE_DIR, "ALARM_unittest.mp4")
        with open(p, "wb") as fh:
            fh.write(b"0123456789" * 100)
        try:
            self.assertEqual(self.client.get("/evidence_captures/ALARM_unittest.mp4").status_code, 401)
            full = self.client.get("/evidence_captures/ALARM_unittest.mp4", auth=self.auth)
            self.assertEqual(full.status_code, 200)
            part = self.client.get("/evidence_captures/ALARM_unittest.mp4", auth=self.auth, headers={"Range": "bytes=0-9"})
            self.assertEqual(part.status_code, 206)             # tarayicida ileri/geri sarma icin sart
            self.assertEqual(part.content, b"0123456789")
        finally:
            os.remove(p)

    def test_models_endpoint_and_selection_validation(self):
        from omnivision.server import tactical_web_dashboard as dash
        import types as _t
        calls = []

        class FakeMgr:
            def state(self):
                return {"id": "yolo26x", "label": "YOLO26 XLarge", "loading": None, "error": "", "note": "", "prompts": []}

            def request(self, mid, prompts=None):
                from omnivision.core import models
                from omnivision.core.model_manager import ModelBusy
                if mid == "busy":
                    raise ModelBusy("yukleniyor")
                info = models.get(mid)
                if info is None:
                    raise ValueError("Bilinmeyen model")
                calls.append((mid, prompts))
                return info

        dash.set_model_manager(FakeMgr())
        try:
            self.assertEqual(self.client.get("/api/models").status_code, 401)
            j = self.client.get("/api/models", auth=self.auth).json()
            self.assertEqual(j["id"], "yolo26x")
            self.assertTrue(any(m["id"] == "rfdetr-nano" for m in j["models"]))
            cur = [m for m in j["models"] if m["current"]]
            self.assertEqual([m["id"] for m in cur], ["yolo26x"])
            self.assertEqual({f["id"] for f in j["families"]}, {"yolo26", "rtdetr", "rfdetr", "yoloe"})
            self.assertEqual(self.client.post("/api/model", json={"id": "yolo26n"}).status_code, 401)
            ok = self.client.post("/api/model", auth=self.auth, json={"id": "yoloe-26s", "prompts": ["boat"]})
            self.assertEqual(ok.status_code, 200)
            self.assertEqual(calls, [("yoloe-26s", ["boat"])])
            self.assertEqual(self.client.post("/api/model", auth=self.auth, json={"id": "../../x.pt"}).status_code, 400)
            self.assertEqual(self.client.post("/api/model", auth=self.auth, json={"id": "busy"}).status_code, 409)
            self.assertEqual(self.client.get("/api/state", auth=self.auth).json()["model"]["id"], "yolo26x")
        finally:
            dash.set_model_manager(None)

    def test_set_source_rejects_bad_source(self):
        from omnivision.server import tactical_web_dashboard as dash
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
        from omnivision.ui import target_menu
        from omnivision.ui import tk_policy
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


class ModelMenuTests(unittest.TestCase):
    """[M] model menusu: Tk'siz mantik + tus 'global' tuzagi + HUD bandi."""

    class FakeMgr:
        prompts = []
        def __init__(self): self.calls, self.exc = [], None
        def request(self, mid, prompts=None):
            if self.exc: raise self.exc
            self.calls.append((mid, prompts))
            from omnivision.core import models
            return models.get(mid)
        def state(self): return {"id": "yolo26x", "label": "YOLO26 XLarge", "loading": None, "error": "", "note": "", "prompts": []}

    def test_rows_mark_current_and_cover_catalog(self):
        from omnivision.ui import model_menu
        from omnivision.core import models
        rs = model_menu.rows("yolo26n")
        self.assertEqual([i for i, _ in rs], [m.id for m in models.CATALOG])
        self.assertTrue(dict(rs)["yolo26n"].startswith(" ●"))

    def test_describe_has_description_bars_and_yoloe_hint(self):
        from omnivision.ui import model_menu
        from omnivision.core import models
        t = model_menu.describe(models.get("yolo26n"))
        self.assertIn(models.get("yolo26n").description, t)
        self.assertIn("█████", t)  # hiz 5/5
        self.assertIn("virgülle", model_menu.describe(models.get("yoloe-26s")))
        self.assertNotIn("virgülle", t)

    def test_choose_passes_to_manager_and_reports_errors(self):
        from omnivision.ui import model_menu
        from omnivision.core.model_manager import ModelBusy
        m = self.FakeMgr()
        ok, _ = model_menu.choose(m, "yolo26n")
        self.assertTrue(ok); self.assertEqual(m.calls[0][0], "yolo26n")
        self.assertFalse(model_menu.choose(m, "yoloe-26s", " , ")[0])   # bos prompt reddedilir
        self.assertEqual(len(m.calls), 1)
        self.assertTrue(model_menu.choose(m, "yoloe-26s", "boat, ship")[0])
        self.assertEqual(m.calls[1][1], ["boat", " ship"])              # temizleme manager'da
        m.exc = ModelBusy("Baska bir model yukleniyor: x")
        self.assertFalse(model_menu.choose(m, "yolo26n")[0])
        m.exc = ValueError("Bilinmeyen model: z")
        self.assertEqual(model_menu.choose(m, "z"), (False, "Bilinmeyen model: z"))

    def test_banner_loading_then_success_then_expires(self):
        from omnivision.ui import model_menu
        b = model_menu.ModelBanner()
        idle = {"id": "yolo26x", "label": "YOLO26 XLarge", "loading": None, "error": ""}
        self.assertIsNone(b.update(idle, 0))
        txt, kind = b.update(dict(idle, loading="yolo26n"), 1)
        self.assertEqual(kind, "warning"); self.assertIn("YOLO26 Nano", txt)
        done = dict(idle, id="yolo26n", label="YOLO26 Nano")
        self.assertEqual(b.update(done, 2), ("Model: YOLO26 Nano ✓", "success"))
        self.assertIsNotNone(b.update(done, 5))
        self.assertIsNone(b.update(done, 2 + model_menu.BANNER_OK_SEC + 0.1))

    def test_banner_error(self):
        from omnivision.ui import model_menu
        b = model_menu.ModelBanner()
        b.update({"id": "a", "loading": "rfdetr-nano", "error": ""}, 0)
        txt, kind = b.update({"id": "a", "loading": None, "error": "indirilemedi"}, 1)
        self.assertEqual(kind, "danger"); self.assertIn("indirilemedi", txt)

    @unittest.skipUnless(importlib.util.find_spec("tkinter") is not None, "tkinter yok")
    def test_open_model_menu_does_not_crash_and_blocks_second_open(self):
        from omnivision.ui import model_menu
        from omnivision.ui import tk_policy
        orig = (tk_policy.tk_enabled, tk_policy.is_active, tk_policy.submit)
        tk_policy.tk_enabled = lambda: True
        tk_policy.is_active = lambda: False
        submitted = []
        tk_policy.submit = lambda fn: submitted.append(fn) or True
        try:
            model_menu._menu_open = False
            self.assertTrue(model_menu.open_model_menu(self.FakeMgr()))
            self.assertFalse(model_menu.open_model_menu(self.FakeMgr()))
            self.assertEqual(len(submitted), 1)
            self.assertFalse(model_menu.open_model_menu(None))
        finally:
            model_menu._menu_open = False
            tk_policy.tk_enabled, tk_policy.is_active, tk_policy.submit = orig

    @unittest.skipUnless(HAS_HUD, "Pillow yok")
    def test_hud_draws_model_banner_chip(self):
        import numpy as np
        from omnivision.ui.omni_ui import TacticalUI
        from omnivision.config import SystemState
        ui = TacticalUI()
        frame = np.zeros((720, 1280, 3), np.uint8)
        old = SystemState.MODEL_BANNER
        try:
            SystemState.MODEL_BANNER = None
            a = ui.draw_dashboard(frame, 30)
            SystemState.MODEL_BANNER = ("Model yükleniyor: YOLO26 Nano…", "warning")
            b = ui.draw_dashboard(frame, 30)
        finally:
            SystemState.MODEL_BANNER = old
        self.assertGreater(int(np.abs(a.astype(int) - b.astype(int)).sum()), 0)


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
        from omnivision.core.omni_pipeline import InferencePipeline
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
        from omnivision.core.omni_pipeline import InferencePipeline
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
        from omnivision.core.perf import StageProfiler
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
        from omnivision.core import omni_engine
        first = omni_engine.YT_DOWNLOAD_FORMAT.split("/")[0]
        self.assertIn("vcodec^=avc1", first)
        self.assertIn("height<=720", first)
        self.assertIn("fps<=30", first)
        self.assertNotIn("av01", omni_engine.YT_DOWNLOAD_FORMAT)
        with open(os.path.join(ROOT, "omnivision", "core", "omni_engine.py"), encoding="utf-8") as fh:
            self.assertIn('_h264.mp4', fh.read())   # eski AV1/4K onbellek dosyalari kullanilmasin


class FakeTelegram:
    """Yerel sahte Telegram API: istekleri kaydeder, siradaki yaniti doner."""

    def __init__(self, replies=None):
        import http.server
        import json
        import threading
        self.requests, self.replies = [], list(replies or [])
        outer = self

        class H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
                outer.requests.append((self.path, self.headers.get("Content-Type", ""), body))
                code, payload = outer.replies.pop(0) if outer.replies else (200, {"ok": True})
                data = json.dumps(payload).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()


class NotifierTests(unittest.TestCase):
    def _wait(self, cond, timeout=5.0):
        import time
        end = time.time() + timeout
        while time.time() < end and not cond():
            time.sleep(0.02)
        return cond()

    def test_photo_and_video_are_sent_as_multipart(self):
        from omnivision.core import omni_notify
        from omnivision.config import SystemState as SS
        fake = FakeTelegram()
        SS.NOTIFY_ENABLED = True
        n = omni_notify.TelegramNotifier("TOKEN123", "42", api_base=fake.url, min_gap=0)
        d = tempfile.mkdtemp()
        photo, video = os.path.join(d, "ALARM_obj1.jpg"), os.path.join(d, "ALARM_obj1.mp4")
        open(photo, "wb").write(b"\xff\xd8JPEG")
        open(video, "wb").write(b"MP4DATA")
        try:
            self.assertTrue(n.send_photo(photo, "ALARM PERSON"))
            self.assertTrue(n.send_video(video, "klip"))
            self.assertTrue(self._wait(lambda: len(fake.requests) == 2))
            (p1, c1, b1), (p2, c2, b2) = fake.requests
            self.assertEqual(p1, "/botTOKEN123/sendPhoto")
            self.assertEqual(p2, "/botTOKEN123/sendVideo")
            self.assertIn("multipart/form-data", c1)
            self.assertIn(b'name="chat_id"\r\n\r\n42', b1)
            self.assertIn(b'name="photo"; filename="ALARM_obj1.jpg"', b1)
            self.assertIn(b"JPEG", b1)
            self.assertIn(b'name="video"; filename="ALARM_obj1.mp4"', b2)
            self.assertIn(b"supports_streaming", b2)
            self.assertEqual(n.sent, 2)
        finally:
            n.stop()
            fake.close()

    def test_retries_on_429_then_succeeds_and_fatal_error_is_not_retried(self):
        from omnivision.core import omni_notify
        from omnivision.config import SystemState as SS
        SS.NOTIFY_ENABLED = True
        fake = FakeTelegram([(429, {"ok": False, "description": "Too Many Requests", "parameters": {"retry_after": 0}}),
                             (200, {"ok": True}),
                             (401, {"ok": False, "description": "Unauthorized"})])
        n = omni_notify.TelegramNotifier("TOK", "1", api_base=fake.url, min_gap=0, backoff=0.01)
        try:
            n.send_text("a")
            self.assertTrue(self._wait(lambda: n.sent == 1))
            self.assertEqual(len(fake.requests), 2)          # 429 -> yeniden denendi -> basarili
            n.send_text("b")
            self.assertTrue(self._wait(lambda: SS.NOTIFY_LAST_ERROR != ""))
            self.assertEqual(len(fake.requests), 3)          # 401: yeniden denenmez
            self.assertIn("Unauthorized", SS.NOTIFY_LAST_ERROR)
            self.assertNotIn("TOK", SS.NOTIFY_LAST_ERROR)
        finally:
            SS.NOTIFY_LAST_ERROR = ""
            n.stop()
            fake.close()

    def test_alarm_gate_limits_bursts(self):
        from omnivision.core.omni_notify import AlarmGate
        t = [100.0]
        g = AlarmGate(10, clock=lambda: t[0])
        self.assertTrue(g.allow())          # ilk alarm gider
        t[0] += 3
        self.assertFalse(g.allow())         # 3 sn sonra: ayni patlama, atla
        self.assertFalse(g.allow())
        t[0] += 8
        self.assertTrue(g.allow())          # 11 sn sonra yine gider

    def test_token_never_leaks_in_network_errors_and_inactive_does_not_send(self):
        from omnivision.core import omni_notify
        from omnivision.config import SystemState as SS
        SS.NOTIFY_ENABLED = True
        n = omni_notify.TelegramNotifier("SECRETTOKEN", "1", api_base="http://127.0.0.1:1", min_gap=0, retries=1)
        try:
            ok, detail = n.test()
            self.assertFalse(ok)
            self.assertNotIn("SECRETTOKEN", detail)
            SS.NOTIFY_ENABLED = False
            self.assertFalse(n.send_text("x"))               # panelden kapatilinca kuyruga girmez
        finally:
            SS.NOTIFY_ENABLED = True
            n.stop()
        unconfigured = omni_notify.TelegramNotifier("", "", min_gap=0)
        try:
            self.assertFalse(unconfigured.configured)
            self.assertFalse(unconfigured.send_text("x"))
            self.assertFalse(unconfigured.test()[0])
        finally:
            unconfigured.stop()


@unittest.skipUnless(shutil_which("ffmpeg") and HAS_CV2, "ffmpeg/cv2 yok")
class RecorderTests(unittest.TestCase):
    def test_clip_contains_frames_before_and_after_trigger(self):
        import time
        import numpy as np
        import cv2
        from omnivision.core.omni_recorder import ClipRecorder
        rec = ClipRecorder(pre_sec=1.0, post_sec=1.0, fps=10, width=320)
        out = os.path.join(tempfile.mkdtemp(), "ALARM_obj1.mp4")
        done = []
        try:
            def feed(seconds):
                end = time.time() + seconds
                while time.time() < end:
                    rec.push(np.full((180, 320, 3), int((time.time() * 50) % 255), np.uint8))
                    time.sleep(0.03)
            feed(1.2)                                         # onceki saniyeler tampona girer
            self.assertTrue(rec.trigger(out, on_done=done.append))
            feed(1.6)                                         # sonraki saniyeler
            end = time.time() + 15
            while not done and time.time() < end:
                time.sleep(0.1)
            self.assertEqual(done, [out])
            cap = cv2.VideoCapture(out)
            n = 0
            while cap.read()[0]:
                n += 1
            cap.release()
            self.assertGreaterEqual(n, 14)                    # ~1 sn once + 1 sn sonra @10 fps
        finally:
            rec.stop()

    def test_recorder_disabled_without_ffmpeg(self):
        from omnivision.core.omni_recorder import ClipRecorder
        rec = ClipRecorder(ffmpeg="")
        rec.ffmpeg, rec.enabled = None, False
        called = []
        self.assertFalse(rec.trigger("x.mp4", on_done=called.append))
        self.assertEqual(called, [None])                      # on_done(None): bildirim klipsiz de calisir


class ClipDatabaseTests(_TempCwd):
    def test_clip_path_roundtrip_and_purge_removes_files(self):
        from omnivision.core import omni_database
        d = tempfile.mkdtemp()
        img, clip = os.path.join(d, "a.jpg"), os.path.join(d, "a.mp4")
        for pth, data in ((img, b"x"), (clip, b"y")):
            with open(pth, "wb") as fh:
                fh.write(data)
        db = omni_database.OmniDatabase(os.path.join(d, "t.db"))
        db.log_threat(1, "PERSON", "ALARM", 1, 0.9, [0, 0, 1, 1], img, session=1, clip_path=clip)
        db.stop()
        conn = sqlite3.connect(os.path.join(d, "t.db"))
        self.assertEqual(conn.execute("SELECT clip_path FROM threat_logs").fetchone()[0], clip)
        conn.execute("UPDATE threat_logs SET timestamp='2000-01-01 00:00:00'")
        conn.commit()
        conn.close()
        db2 = omni_database.OmniDatabase(os.path.join(d, "t.db"))   # acilista eski kayitlari/dosyalari siler
        db2.stop()
        self.assertFalse(os.path.exists(img))
        self.assertFalse(os.path.exists(clip))


class ModelCatalogTests(unittest.TestCase):
    def test_catalog_is_consistent(self):
        from omnivision.core import models
        ids = [m.id for m in models.CATALOG]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertIn(models.DEFAULT_ID, ids)
        for m in models.CATALOG:
            self.assertTrue(m.description.strip(), m.id)
            self.assertIn(m.family, models.FAMILIES)
            self.assertTrue(1 <= m.speed <= 5 and 1 <= m.accuracy <= 5, m.id)
            self.assertIn(m.gpu, ("cpu_ok", "gpu_recommended", "gpu_required"))
            self.assertEqual(m.open_vocab, m.family == "yoloe" and not m.prompt_free, m.id)
            self.assertEqual(m.backend == "rfdetr", m.family == "rfdetr", m.id)
        # config'deki varsayilan model katalogda olmali (eski kodla uyum)
        from omnivision.config import SystemState
        self.assertIsNotNone(models.by_weights(SystemState.MODEL_NAME))

    def test_prompts_are_sanitized(self):
        from omnivision.core import models
        out = models.sanitize_prompts(["  person ", "PERSON", "boat\n\tship", "x" * 100, "", None] + [f"c{i}" for i in range(80)])
        self.assertEqual(out[0], "person")
        self.assertNotIn("PERSON", out)                    # buyuk/kucuk harf tekrari
        self.assertIn("boat ship", out)                    # bosluk/satir sonu temizlenir
        self.assertTrue(all(len(p) <= models.MAX_PROMPT_LEN for p in out))
        self.assertLessEqual(len(out), models.MAX_PROMPTS)


class FakeBackend:
    def __init__(self, names, prompts=None, device="cpu"):
        self.names, self.prompts, self.device, self.closed = names, prompts or [], device, False

    def predict(self, frame):
        raise AssertionError("kullanilmamali")

    def close(self):
        self.closed = True


def make_detector(names):
    """Gercek model yuklemeden OmniDetector (yalniz takas mantigini test etmek icin)."""
    import threading
    from omnivision.core.omni_detector import OmniDetector, new_tracker
    d = OmniDetector.__new__(OmniDetector)
    d._state_lock, d._infer_lock = threading.RLock(), threading.Lock()
    d.backend = d.model = FakeBackend(names)
    d.model_id, d.device = "yolo26x", "cpu"
    d.track_history, d.track_seen = {}, {}
    d.last_detections, d.last_labels, d.last_anomaly_boxes, d.last_anomaly_labels = None, [], [], []
    d.last_strobe_boxes, d.last_strobe_labels, d.last_threats = [], [], []
    d.tracker = new_tracker()
    return d


@unittest.skipUnless(HAS_SV, "supervision/trackers yok")
class ModelSwapTests(unittest.TestCase):
    def test_swap_remaps_targets_by_name_and_frees_old(self):
        from omnivision.config import SystemState as SS
        d = make_detector({0: "person", 2: "car", 8: "boat"})
        old = d.backend
        SS.ACTIVE_TARGET_NAMES, SS.ACTIVE_TARGET_IDS = ["PERSON", "BOAT"], [0, 8]
        new = FakeBackend({0: "car", 1: "person"})             # numaralar FARKLI, 'boat' yok
        dropped = d.swap_backend(new, "yolo26n")
        self.assertEqual(dropped, ["BOAT"])
        self.assertEqual(SS.ACTIVE_TARGET_NAMES, ["PERSON"])
        self.assertEqual(SS.ACTIVE_TARGET_IDS, [1])            # person artik 1 numarali
        self.assertEqual(SS.MODEL_CLASSES, {0: "car", 1: "person"})
        self.assertEqual(d.model_id, "yolo26n")
        self.assertTrue(old.closed)                            # eski model serbest birakildi
        SS.ACTIVE_TARGET_NAMES, SS.ACTIVE_TARGET_IDS = [], []


class ModelManagerTests(unittest.TestCase):
    def _mgr(self, factory=None, names=None):
        import tempfile
        from omnivision.core.model_manager import ModelManager
        det = make_detector(names or {0: "person"})
        path = os.path.join(tempfile.mkdtemp(), "sel.json")
        return ModelManager(det, selection_path=path, backend_factory=factory or (lambda info, prompts: FakeBackend({0: "person"}, prompts))), det, path

    def _wait(self, cond, timeout=5.0):
        import time
        end = time.time() + timeout
        while time.time() < end and not cond():
            time.sleep(0.02)
        return cond()

    def test_valid_request_swaps_and_persists(self):
        import json
        mgr, det, path = self._mgr()
        info = mgr.request("yoloe-26s", ["boat", "ship"])
        self.assertEqual(info.id, "yoloe-26s")
        self.assertTrue(self._wait(lambda: det.model_id == "yoloe-26s" and mgr.loading_id is None))
        self.assertEqual(json.load(open(path, encoding="utf-8"))["id"], "yoloe-26s")
        from omnivision.core.model_manager import load_selection
        sel = load_selection(path)
        self.assertEqual(sel[0].id, "yoloe-26s")

    def test_rejects_unknown_ids_and_paths(self):
        mgr, det, _ = self._mgr()
        for bad in ("", "../../etc/passwd", "yolo26x.pt", "http://evil/x.pt", "nope"):
            with self.assertRaises(ValueError, msg=bad):
                mgr.request(bad)

    def test_failed_load_keeps_old_model_and_reports_error(self):
        def boom(info, prompts):
            raise RuntimeError("indirme basarisiz")
        mgr, det, _ = self._mgr(boom)
        mgr.request("yolo26n")
        self.assertTrue(self._wait(lambda: mgr.loading_id is None and mgr.error))
        self.assertEqual(det.model_id, "yolo26x")              # eski model degismedi
        self.assertIn("indirme basarisiz", mgr.error)

    def test_busy_while_loading(self):
        import threading
        from omnivision.core.model_manager import ModelBusy
        gate = threading.Event()
        mgr, det, _ = self._mgr(lambda info, prompts: (gate.wait(5), FakeBackend({0: "person"}))[1])
        mgr.request("yolo26n")
        try:
            with self.assertRaises(ModelBusy):
                mgr.request("yolo26s")
        finally:
            gate.set()
            self._wait(lambda: mgr.loading_id is None)

    def test_rfdetr_needs_package(self):
        from omnivision.core import models
        mgr, det, _ = self._mgr()
        orig = models.rfdetr_available
        models.rfdetr_available = lambda: False
        try:
            with self.assertRaises(ValueError):
                mgr.request("rfdetr-nano")
        finally:
            models.rfdetr_available = orig

    def test_corrupt_selection_file_is_ignored(self):
        import tempfile
        from omnivision.core.model_manager import load_selection
        p = os.path.join(tempfile.mkdtemp(), "s.json")
        with open(p, "w", encoding="utf-8") as fh:
            fh.write("{bozuk json")
        self.assertIsNone(load_selection(p))
        self.assertIsNone(load_selection(os.path.join(os.path.dirname(p), "yok.json")))


def _bus_frame():
    import cv2
    import ultralytics
    img = cv2.imread(os.path.join(os.path.dirname(ultralytics.__file__), "assets", "bus.jpg"))
    return cv2.resize(img, (1280, 720))


@unittest.skipUnless(HAS_CV2 and os.path.exists(os.path.join(ROOT, "yolo26n.pt")), "yolo26n.pt diskte degil")
class RealUltralyticsBackendTests(unittest.TestCase):
    def test_yolo26n_detects_people_and_bus(self):
        from omnivision.core import models
        from omnivision.core.omni_backends import build_backend
        b = build_backend(models.get("yolo26n"))
        det = b.predict(_bus_frame())
        found = {b.names[int(c)] for c in det.class_id}
        self.assertIn("person", found)
        self.assertIn("bus", found)
        b.close()


@unittest.skipUnless(HAS_CV2 and os.path.exists(os.path.expanduser("~/.cache/roboflow/models/rf-detr-nano.pth")), "rf-detr-nano agirligi diskte degil")
class RealRFDETRBackendTests(unittest.TestCase):
    def test_rfdetr_nano_uses_coco_names_correctly(self):
        from omnivision.core import models
        from omnivision.core.omni_backends import build_backend
        b = build_backend(models.get("rfdetr-nano"))
        det = b.predict(_bus_frame())
        found = {b.names[int(c)] for c in det.class_id}
        self.assertIn("person", found)   # COCO-91 numaralari dogru adlara eslenmeli (eskiden 'bicycle' cikardi)
        self.assertIn("bus", found)
        b.close()


class ThemeSyncTests(unittest.TestCase):
    def test_css_matches_python_palette(self):
        import re
        from omnivision.ui.theme import PALETTE
        with open(os.path.join(ROOT, "web", "src", "theme.css"), encoding="utf-8") as fh:
            css = fh.read()
        found = dict(re.findall(r"--([a-z-]+):\s*(#[0-9a-fA-F]{6});", css))
        for name, value in PALETTE.items():
            self.assertEqual(found.get(name.replace("_", "-")), value, msg=name)


@unittest.skipUnless(HAS_HUD, "Pillow/numpy/psutil kurulu degil")
class HudTests(unittest.TestCase):
    def test_hud_fits_every_resolution(self):
        import numpy as np
        from omnivision.ui import omni_ui
        from omnivision.config import SystemState as SS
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
        from omnivision.ui import omni_ui
        from omnivision.config import SystemState as SS
        SS.SHOW_DASHBOARD = True
        frame = np.full((480, 854, 3), 77, np.uint8)
        before = frame.copy()
        omni_ui.TacticalUI().draw_dashboard(frame, 24.0, None, 30.0)
        self.assertTrue((frame == before).all())   # engine/dedektor ile paylasilan kare bozulmamali

    def test_text_helpers(self):
        from omnivision.ui.hud_text import get_font, wrap_text, fit_text, text_width
        f = get_font("sans", 15)
        lines = wrap_text("PERSON, BOAT, CAR, BICYCLE, MOTORCYCLE, TRUCK", f, 120, max_lines=2)
        self.assertLessEqual(len(lines), 2)
        self.assertTrue(all(text_width(x, f) <= 125 for x in lines))
        self.assertLessEqual(text_width(fit_text("ğüşiöçİ" * 20, f, 100), f), 100)


@unittest.skipUnless(HAS_SV, "supervision kurulu degil")
class ZoneScalingTests(unittest.TestCase):
    def test_zone_scales_with_frame_size(self):
        from omnivision.core.omni_detector import OmniDetector
        d = OmniDetector.__new__(OmniDetector)
        d._build_zones(640, 360)  # 1280x720'nin yarisi
        poly = d.zone_instances[0].polygon
        self.assertEqual(int(poly[:, 0].max()), 480)  # 960 * 0.5
        self.assertEqual(int(poly[:, 1].max()), 310)  # 620 * 0.5
        self.assertEqual(d.zone_dims, (640, 360))


if __name__ == "__main__":
    unittest.main()
