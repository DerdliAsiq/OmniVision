"""Canli model degisimi yoneticisi: panelden secilen modeli ARKA PLANDA yukler (gerekirse indirir), eski model
calismaya devam eder, hazir olunca tek hamlede takas edilir. Secim `model_selection.json`'a yazilir ve bir
sonraki acilista kullanilir.

Guvenlik: yalniz models.CATALOG'daki kimlikler kabul edilir (panelden keyfi dosya yolu/URL yuklenemez);
YOLOE sinif metinleri models.sanitize_prompts ile temizlenir.
"""
import json
import logging
import threading
from pathlib import Path

from omnivision.core import models
from omnivision.config import SystemState
from omnivision.core.omni_backends import build_backend

logger = logging.getLogger("OmniVision")
SELECTION_FILE = Path(SystemState.BASE_DIR) / "model_selection.json"


class ModelBusy(Exception):
    pass


def load_selection(path=None):
    """Kaydedilmis secim -> (ModelInfo, prompts) ya da None (dosya yok/gecersiz)."""
    try:
        data = json.loads(Path(path or SELECTION_FILE).read_text(encoding="utf-8"))
        info = models.get(data.get("id"))
        if info is None:
            return None
        return info, models.sanitize_prompts(data.get("prompts"))
    except (OSError, ValueError, AttributeError):
        return None


def save_selection(info, prompts, path=None):
    try:
        Path(path or SELECTION_FILE).write_text(
            json.dumps({"id": info.id, "prompts": list(prompts or [])}, ensure_ascii=False, indent=2), encoding="utf-8")
    except OSError as e:
        logger.warning(f"[!] Model secimi kaydedilemedi: {e}")


class ModelManager:
    def __init__(self, detector, selection_path=None, backend_factory=build_backend):
        self.detector = detector
        self._path = selection_path
        self._factory = backend_factory
        self._lock = threading.Lock()
        self.loading_id = None
        self.error = ""
        self.note = ""          # orn. "Yeni modelde karsiligi olmayan hedefler: BOAT"
        self.prompts = list(getattr(getattr(detector, "backend", None), "prompts", []) or [])

    # --- durum (paneli besler)
    def state(self):
        cur = models.get(self.detector.model_id)
        return {"id": self.detector.model_id, "label": cur.label if cur else self.detector.model_id,
                "loading": self.loading_id, "error": self.error, "note": self.note, "prompts": list(self.prompts)}

    # --- istek
    def request(self, model_id, prompts=None):
        info = models.get(model_id)
        if info is None:
            raise ValueError(f"Bilinmeyen model: {model_id}")
        if info.backend == "rfdetr" and not models.rfdetr_available():
            raise ValueError("RF-DETR icin 'rfdetr' paketi kurulu degil (python start.py).")
        prompts = models.sanitize_prompts(prompts) if info.open_vocab else []
        with self._lock:
            if self.loading_id:
                raise ModelBusy(f"Baska bir model yukleniyor: {self.loading_id}")
            self.loading_id, self.error, self.note = info.id, "", ""
        threading.Thread(target=self._worker, args=(info, prompts), name="ModelLoader", daemon=True).start()
        return info

    def _worker(self, info, prompts):
        try:
            logger.info(f"[*] Model degisiyor: {info.label} (indirme/yukleme arka planda; eski model calismaya devam eder)")
            backend = self._factory(info, prompts)
            dropped = self.detector.swap_backend(backend, info.id)
            self.prompts = list(getattr(backend, "prompts", []) or [])
            if dropped:
                self.note = "Yeni modelde karsiligi olmayan hedefler cikarildi: " + ", ".join(dropped)
            save_selection(info, self.prompts, self._path)
            logger.info(f"[+] Model degisti: {info.label}")
        except Exception as e:  # yukleme hatasi: eski model aynen kalir
            self.error = str(e)[:300]
            logger.error(f"[X] Model yuklenemedi ({info.id}): {self.error}")
        finally:
            self.loading_id = None
