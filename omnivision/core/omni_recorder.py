"""Alarm olay klibi: alarmdan ONCE ve SONRA birkac saniyeyi H.264 .mp4 olarak kaydeder.

Tasarim (ana donguyu yavaslatmamak icin):
  * push(frame): ana donguden cagrilir, bloklamaz; kareleri ayri thread JPEG'e cevirip halka tampona koyar
    (CLIP_FPS'e indirilmis, CLIP_WIDTH'e kucultulmus: ~5 MB / 10 sn).
  * trigger(path): tampondaki onceki saniyeler + sonraki saniyeler toplanir, ffmpeg ile yazilir.
ffmpeg yoksa kaydedici kapali kalir (alarm fotografi ve bildirim yine calisir).
"""
import collections
import logging
import queue
import shutil
import subprocess
import threading
import time

import cv2

logger = logging.getLogger("OmniVision")


class _Job:
    def __init__(self, path, frames, end_at, on_done):
        self.path, self.frames, self.end_at, self.on_done = path, frames, end_at, on_done


class ClipRecorder:
    def __init__(self, pre_sec=5.0, post_sec=5.0, fps=15.0, width=960, quality=75, ffmpeg=None):
        self.pre, self.post, self.fps, self.width, self.quality = float(pre_sec), float(post_sec), float(fps), int(width), int(quality)
        self.ffmpeg = ffmpeg or shutil.which("ffmpeg")
        self.enabled = bool(self.ffmpeg)
        self._q = queue.Queue(maxsize=8)
        self._ring = collections.deque()   # (zaman, jpeg_bytes)
        self._lock = threading.Lock()
        self._jobs = []
        self._last_push = 0.0
        self._running = True
        if not self.enabled:
            logger.warning("[!] ffmpeg bulunamadi: olay klibi kaydedilmeyecek (python start.py kurar).")
            return
        self._thread = threading.Thread(target=self._loop, name="ClipRecorder", daemon=True)
        self._thread.start()

    # --- ana dongu API'si
    def push(self, frame):
        """Bloklamaz. CLIP_FPS'ten sik gelen kareler atilir, kuyruk doluysa kare dusurulur."""
        if not self.enabled:
            return
        now = time.monotonic()
        if now - self._last_push < 1.0 / self.fps:
            return
        self._last_push = now
        try:
            self._q.put_nowait((now, frame))
        except queue.Full:
            pass

    def trigger(self, path, on_done=None):
        """Klip kaydini baslat. Dosya `post` saniye sonra yazilir; on_done(path|None) arka plan thread'inden cagrilir."""
        if not self.enabled:
            if on_done:
                on_done(None)
            return False
        now = time.monotonic()
        with self._lock:
            pre_frames = [j for t, j in self._ring if now - t <= self.pre]
            self._jobs.append(_Job(str(path), pre_frames, now + self.post, on_done))
        return True

    def stop(self):
        self._running = False

    # --- worker
    def _loop(self):
        while self._running:
            try:
                t, frame = self._q.get(timeout=0.5)
            except queue.Empty:
                t, frame = time.monotonic(), None
            if frame is not None:
                jpg = self._encode(frame)
                if jpg is not None:
                    with self._lock:
                        self._ring.append((t, jpg))
                        while self._ring and t - self._ring[0][0] > self.pre + 1.0:
                            self._ring.popleft()
                        for job in self._jobs:
                            if t <= job.end_at:
                                job.frames.append(jpg)
            # suresi dolan isleri ayri thread'de yaz (ffmpeg bekleme yapar)
            with self._lock:
                due = [j for j in self._jobs if t >= j.end_at]
                self._jobs = [j for j in self._jobs if t < j.end_at]
            for job in due:
                threading.Thread(target=self._write_clip, args=(job,), daemon=True).start()

    def _encode(self, frame):
        try:
            h, w = frame.shape[:2]
            if self.width and w > self.width:
                frame = cv2.resize(frame, (self.width, max(1, int(h * self.width / w))), interpolation=cv2.INTER_AREA)
            ok, buf = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, self.quality])
            return buf.tobytes() if ok else None
        except Exception:
            return None

    def _write_clip(self, job):
        path = None
        try:
            if len(job.frames) >= 2:
                cmd = [self.ffmpeg, "-y", "-loglevel", "error", "-f", "image2pipe", "-framerate", f"{self.fps:g}",
                       "-vcodec", "mjpeg", "-i", "-", "-c:v", "libx264", "-preset", "veryfast", "-crf", "27",
                       "-pix_fmt", "yuv420p", "-vf", "pad=ceil(iw/2)*2:ceil(ih/2)*2", "-movflags", "+faststart", job.path]
                p = subprocess.run(cmd, input=b"".join(job.frames), capture_output=True, timeout=120)
                if p.returncode == 0:
                    path = job.path
                else:
                    logger.warning(f"[!] Klip yazilamadi (ffmpeg {p.returncode}): {p.stderr.decode(errors='replace')[-200:]}")
            else:
                logger.warning("[!] Klip icin yeterli kare yok (kaynak duragan olabilir).")
        except Exception as e:
            logger.warning(f"[!] Klip hatasi: {e}")
        if job.on_done:
            try:
                job.on_done(path)
            except Exception:
                pass
