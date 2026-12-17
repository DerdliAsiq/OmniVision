"""Telegram bildirimi (yalniz standart kutuphane: urllib).

Alarmda once fotograf, klip hazir olunca video gonderir. Ana donguyu bloklamamak icin istekler arka plan
kuyrugundadir; hiz siniri + yeniden deneme vardir. TOKEN hicbir yere yazilmaz: hata mesajlarindan da
temizlenir (URL'de gectigi icin istisna metninde bulunabilir).
"""
import json
import logging
import mimetypes
import os
import queue
import threading
import time
import urllib.error
import urllib.request
import uuid

from omnivision.config import SystemState

logger = logging.getLogger("OmniVision")
MAX_UPLOAD_BYTES = 49 * 1024 * 1024  # Telegram bot sinir: 50 MB


class AlarmGate:
    """Telegram'a giden ALARM bildirimleri arasinda genel bekleme: ayni anda 6 nesne alarm verse bile
    sohbet dolmaz (Telegram ~20 mesaj/dk sinirina de takilmaz). Kayit/klip/arsiv yine HER alarm icin tutulur."""

    def __init__(self, min_gap=10.0, clock=time.monotonic):
        self.min_gap, self._clock, self._last = float(min_gap), clock, None

    def allow(self):
        now = self._clock()
        if self._last is not None and now - self._last < self.min_gap:
            return False
        self._last = now
        return True


class TelegramNotifier:
    def __init__(self, token=None, chat_id=None, api_base=None, min_gap=1.5, retries=3, backoff=2.0):
        self.token = (token if token is not None else SystemState.TELEGRAM_BOT_TOKEN) or ""
        self.chat_id = str(chat_id if chat_id is not None else SystemState.TELEGRAM_CHAT_ID) or ""
        self.api_base = (api_base or SystemState.TELEGRAM_API_BASE).rstrip("/")
        self.min_gap, self.retries, self.backoff = float(min_gap), int(retries), float(backoff)
        self._q = queue.Queue(maxsize=50)
        self._last_send = 0.0
        self.sent = 0
        self._running = True
        self._thread = threading.Thread(target=self._loop, name="TelegramNotifier", daemon=True)
        self._thread.start()

    # --- durum
    @property
    def configured(self):
        return bool(self.token and self.chat_id)

    @property
    def active(self):
        return self.configured and bool(SystemState.NOTIFY_ENABLED)

    def stop(self):
        self._running = False

    # --- kuyruga ekleme (bloklamaz)
    def send_text(self, text):
        return self._enqueue(("sendMessage", {"text": text}, None))

    def send_photo(self, path, caption=""):
        return self._enqueue(("sendPhoto", {"caption": caption}, ("photo", str(path))))

    def send_video(self, path, caption=""):
        return self._enqueue(("sendVideo", {"caption": caption, "supports_streaming": "true"}, ("video", str(path))))

    def _enqueue(self, job):
        if not self.active:
            return False
        try:
            self._q.put_nowait(job)
            return True
        except queue.Full:
            logger.warning("[!] Telegram kuyrugu dolu, bildirim atlandi.")
            return False

    def test(self):
        """Panelden 'test mesaji': kuyruga girmeden, aninda sonucu dondurur -> (ok, aciklama)."""
        if not self.configured:
            return False, "TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID .env'de ayarli degil"
        return self._call("sendMessage", {"text": "OmniVision test mesaji: bildirimler calisiyor."}, None)

    # --- worker
    def _loop(self):
        while self._running:
            try:
                method, fields, file = self._q.get(timeout=0.5)
            except queue.Empty:
                continue
            wait = self.min_gap - (time.monotonic() - self._last_send)
            if wait > 0:
                time.sleep(wait)
            ok, desc = False, ""
            for attempt in range(self.retries):
                ok, desc = self._call(method, fields, file)
                if ok or "retry" not in desc and "ag hatasi" not in desc:
                    break
                time.sleep(min(2 ** attempt * self.backoff, 15))
            self._last_send = time.monotonic()
            if ok:
                self.sent += 1
                SystemState.NOTIFY_LAST_ERROR = ""
            else:
                SystemState.NOTIFY_LAST_ERROR = desc[:200]
                logger.warning(f"[!] Telegram gonderilemedi ({method}): {desc[:200]}")

    # --- HTTP
    def _redact(self, text):
        return str(text).replace(self.token, "***") if self.token else str(text)

    def _call(self, method, fields, file):
        """Tek istek. (ok, aciklama). 'retry' / 'ag hatasi' gecici hata isaretidir."""
        body_fields = {"chat_id": self.chat_id, **fields}
        files = []
        if file:
            kind, path = file
            try:
                size = os.path.getsize(path)
                if size > MAX_UPLOAD_BYTES:
                    return False, f"dosya cok buyuk ({size // (1024 * 1024)} MB)"
                with open(path, "rb") as fh:
                    files.append((kind, os.path.basename(path), fh.read()))
            except OSError as e:
                return False, f"dosya okunamadi: {e}"
        data, ctype = self._multipart(body_fields, files)
        url = f"{self.api_base}/bot{self.token}/{method}"
        req = urllib.request.Request(url, data=data, headers={"Content-Type": ctype}, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                payload = json.loads(r.read().decode("utf-8", "replace") or "{}")
            return (True, "ok") if payload.get("ok") else (False, str(payload.get("description", "bilinmeyen hata")))
        except urllib.error.HTTPError as e:
            try:
                info = json.loads(e.read().decode("utf-8", "replace"))
            except Exception:
                info = {}
            desc = str(info.get("description", f"HTTP {e.code}"))
            if e.code == 429 or e.code >= 500:
                retry_after = (info.get("parameters") or {}).get("retry_after", 2)
                time.sleep(min(float(retry_after), 15))
                return False, f"retry: {desc}"
            return False, desc  # 400/401/403: yeniden denemek anlamsiz (yanlis token/chat)
        except Exception as e:  # ag kesintisi, zaman asimi
            return False, f"ag hatasi: {self._redact(type(e).__name__ + ': ' + str(e))}"

    @staticmethod
    def _multipart(fields, files):
        boundary = uuid.uuid4().hex
        out = []
        for name, value in fields.items():
            out.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode("utf-8"))
        for name, filename, content in files:
            ctype = mimetypes.guess_type(filename)[0] or "application/octet-stream"
            out.append((f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"; filename="{filename}"\r\n'
                        f'Content-Type: {ctype}\r\n\r\n').encode("utf-8") + content + b"\r\n")
        out.append(f"--{boundary}--\r\n".encode())
        return b"".join(out), f"multipart/form-data; boundary={boundary}"
