"""Tespit modeli arka uclari: hepsi ayni arayuzu verir -> takip/alarm/HUD kodu model degisiminden etkilenmez.

    backend.predict(bgr_frame) -> sv.Detections   (guven >= CONF, class_id = backend.names anahtari)
    backend.names              -> {class_id: ad}
    backend.device, backend.label
    backend.close()

UltralyticsBackend: YOLO26 / RT-DETR / YOLOE.   RFDETRBackend: RF-DETR (ayri paket).
"""
import logging
import os

import numpy as np
import supervision as sv

from omnivision.core import models
from omnivision.config import SystemState

try:
    from ultralytics import YOLO, RTDETR, YOLOE
    import torch
except ImportError:  # ultralytics yok: build_backend anlasilir hata verir
    YOLO = RTDETR = YOLOE = None
    torch = None

logger = logging.getLogger("OmniVision")
CONF = 0.45
DEFAULT_YOLOE_PROMPTS = ["person", "boat", "ship", "buoy"]  # metin kodlayici Ingilizce'de en iyi calisir


class UltralyticsBackend:
    def __init__(self, spec, prompts=None):
        """spec: models.ModelInfo ya da ozel agirlik yolu/adi (str)."""
        if YOLO is None:
            raise RuntimeError("[X] ultralytics paketi bulunamadi.")
        info = spec if isinstance(spec, models.ModelInfo) else None
        weights = info.weights if info else str(spec)
        stem = os.path.splitext(weights)[0]
        if os.path.exists(f"{stem}.engine"):   # TensorRT dosyasi varsa onu tercih et
            weights = f"{stem}.engine"
        family = info.family if info else "yolo26"
        cls = {"rtdetr": RTDETR, "yoloe": YOLOE}.get(family, YOLO)
        self.label = info.label if info else str(spec)
        self.model = cls(weights)

        self.prompts = []
        if info and info.open_vocab:
            self.prompts = models.sanitize_prompts(prompts) or list(DEFAULT_YOLOE_PROMPTS)
            self.model.set_classes(self.prompts, self.model.get_text_pe(self.prompts))
            self.names = {i: p for i, p in enumerate(self.prompts)}
        else:
            self.names = {int(k): str(v) for k, v in dict(self.model.names).items()}

        # [VRAM] FP16: ultralytics>=8.4 'quantize=16'; kabul etmezse 'half=True'.
        if torch and torch.cuda.is_available():
            self.device = 0
            torch.backends.cudnn.benchmark = True  # sabit giris: en hizli cekirdekleri sec
            self.infer_kw = {"quantize": 16}
        else:
            self.device = "cpu"
            self.infer_kw = {}
        self._warmup_with_fallbacks()

    def _warmup(self, size):
        dummy = np.zeros((size, size, 3), dtype=np.uint8)
        self.model(dummy, imgsz=size, device=self.device, verbose=False, **self.infer_kw)

    def _warmup_with_fallbacks(self):
        try:
            try:
                self._warmup(SystemState.AI_RESOLUTION)
            except Exception as e:
                # 'quantize' bu ultralytics surumunde gecerli arguman degilse 'half=True'ya don.
                if self.infer_kw.get("quantize") and "valid YOLO argument" in str(e):
                    logger.warning("[!] 'quantize' bu ultralytics surumunde yok, half=True kullaniliyor.")
                    self.infer_kw = {"half": True}
                    self._warmup(SystemState.AI_RESOLUTION)
                else:
                    raise
        except Exception as e:
            # Az VRAM + buyuk model OOM olabilir: cozunurlugu dusurup CPU'ya dus.
            logger.warning(f"Warmup basarisiz ({e}), 480p/CPU fallback deneniyor...")
            try:
                SystemState.AI_RESOLUTION = 480
                self.device = "cpu"
                self.infer_kw = {}
                self._warmup(480)
            except Exception as e2:
                raise RuntimeError(f"Model warmup basarisiz: {e2}") from e2

    def predict(self, frame):
        results = self.model(frame, imgsz=SystemState.AI_RESOLUTION, device=self.device, conf=CONF,
                             verbose=False, **self.infer_kw)[0]
        det = sv.Detections.from_ultralytics(results)
        det.mask = None  # seg agirlikli modellerde (YOLOE) maske kullanilmiyor: bellek/is tasarrufu
        return det

    def close(self):
        self.model = None


class RFDETRBackend:
    def __init__(self, info, prompts=None):
        if not models.rfdetr_available():
            raise RuntimeError("[X] rfdetr paketi kurulu degil (pip install rfdetr veya python start.py).")
        import rfdetr
        from rfdetr.assets.coco_classes import COCO_CLASSES  # {coco_id: ad}; RF-DETR COCO-91 numaralari doner
        self.label = info.label
        self.model = getattr(rfdetr, info.weights)()   # agirlik ilk seferde internetten iner
        self.names = {int(k): str(v) for k, v in COCO_CLASSES.items()}
        self.prompts = []
        self.device = "cuda" if (torch and torch.cuda.is_available()) else "cpu"
        self.predict(np.zeros((640, 640, 3), dtype=np.uint8))  # isinma

    def predict(self, frame):
        rgb = np.ascontiguousarray(frame[:, :, ::-1])  # RF-DETR RGB bekler
        det = self.model.predict(rgb, threshold=CONF)
        if isinstance(det, list):
            det = det[0]
        det.mask = None
        return det

    def close(self):
        self.model = None


def build_backend(spec, prompts=None):
    """spec: models.ModelInfo | agirlik adi (str). Yuklenir + isitilir; hata firlatirsa cagiran eski modeli korur."""
    info = spec if isinstance(spec, models.ModelInfo) else models.by_weights(spec)
    if info is not None and info.backend == "rfdetr":
        return RFDETRBackend(info, prompts)
    return UltralyticsBackend(info if info is not None else spec, prompts)
