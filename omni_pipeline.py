"""Cikarimi goruntu dongusunden ayiran arka plan thread'i.

Neden: YOLO cikarimi (GPU'da onlarca ms, CPU'da saniye) ana dongude kosarsa goruntu, HUD ve klavye
cikarim bitene kadar bekler (takilma) ve gosterilen FPS kaynagin FPS'inden dusuk olur.
Burada ana dongu her yeni kareyi sadece `submit` eder ve son sonuclari cizer; cikarim kendi hizinda
(en yeni kareyi alip eskileri atarak) calisir. Model, imgsz ve conf degismez: dogruluk ayni kalir.
"""
import threading
import time


class InferencePipeline:
    def __init__(self, detector, name="InferenceWorker"):
        self.detector = detector
        self._cv = threading.Condition()
        self._frame = None
        self._fid = None
        self._pending = []        # henuz alinmamis tehditler (main.py pop_threats ile alir)
        self._running = True
        self._last_fid = None
        self.infer_ms = 0.0       # son cikarimlarin ustel ortalamasi
        self.infer_hz = 0.0       # saniyedeki tamamlanan cikarim
        self._last_done = None
        self.frames_skipped = 0   # cikarim yetismedigi icin atlanan kare sayisi
        self._thread = threading.Thread(target=self._loop, name=name, daemon=True)
        self._thread.start()

    # --- ana dongu API'si
    def submit(self, frame, fid):
        """En yeni kareyi birak (eskisi atilir). Bloklamaz."""
        with self._cv:
            if self._frame is not None:
                self.frames_skipped += 1
            self._frame, self._fid = frame, fid
            self._cv.notify()

    def pop_threats(self):
        with self._cv:
            out, self._pending = self._pending, []
        return out

    def stop(self):
        with self._cv:
            self._running = False
            self._cv.notify_all()
        self._thread.join(timeout=3)

    # --- worker
    def _min_gap(self):
        try:
            return max(1, int(getattr(self.detector, "process_interval", 1)))
        except Exception:
            return 1

    def _loop(self):
        while True:
            with self._cv:
                # PROCESS_INTERVAL: kaynak karelerinde en az bu kadar aralik (eski 'her N karede bir' davranisi).
                while self._running and (self._frame is None or (
                        self._last_fid is not None and self._fid - self._last_fid < self._min_gap())):
                    self._cv.wait(0.5)
                if not self._running:
                    return
                frame, fid = self._frame, self._fid
                self._frame = None
            t0 = time.perf_counter()
            try:
                threats = self.detector.infer(frame)
            except Exception:  # worker asla olmesin
                threats = []
            now = time.perf_counter()
            dt_ms = (now - t0) * 1000.0
            self.infer_ms = dt_ms if self.infer_ms == 0.0 else 0.8 * self.infer_ms + 0.2 * dt_ms
            if self._last_done is not None and now > self._last_done:
                inst = 1.0 / (now - self._last_done)
                self.infer_hz = inst if self.infer_hz == 0.0 else 0.8 * self.infer_hz + 0.2 * inst
            self._last_done = now
            self._last_fid = fid
            if threats:
                with self._cv:
                    self._pending.extend(threats)
