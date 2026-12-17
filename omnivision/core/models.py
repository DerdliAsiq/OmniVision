"""Secilebilir tespit modelleri katalogu (arayuzdeki 'Model' sekmesinin kaynagi).

Her kayit: kimlik, aile, arka uc, agirlik, Turkce aciklama, lisans, boyut, GORECELI hiz/dogruluk puani.
Puanlar (1-5) ayni katalog icinde karsilastirma icindir, olcum DEGILDIR: kendi videonda olc
(`python tools/compare_models.py video.mp4`). Boyutlar indirilen dosyalarin gercek boyutudur
(None: henuz olculmedi, ilk indirmede gorunur).
"""
import importlib.util
import os
from dataclasses import dataclass, asdict
from pathlib import Path

AGPL = "AGPL-3.0 (Ultralytics)"
APACHE = "Apache-2.0"


@dataclass(frozen=True)
class ModelInfo:
    id: str
    family: str          # yolo26 | rtdetr | rfdetr | yoloe
    backend: str         # ultralytics | rfdetr
    weights: str         # ultralytics: dosya adi; rfdetr: sinif adi
    label: str
    description: str
    license: str
    size_mb: int | None
    speed: int           # 1 yavas .. 5 cok hizli (goreceli)
    accuracy: int        # 1 dusuk .. 5 yuksek (goreceli, COCO benzeri genel nesneler)
    gpu: str             # cpu_ok | gpu_recommended | gpu_required
    open_vocab: bool = False   # sinif adlarini yaziyla verebilirsin (prompt)
    prompt_free: bool = False  # sinif vermeden kendi genis sozlugunu kullanir (YOLOE -pf)


FAMILIES = {
    "yolo26": ("YOLO26", "Ultralytics'in en yeni tek aşamalı dedektörü. Hız/doğruluk dengesi için 5 boy; kutu çizer, takip ve alarmla doğrudan çalışır."),
    "rtdetr": ("RT-DETR", "Transformer tabanlı gerçek zamanlı dedektör (NMS gerektirmez). Kalabalık ve üst üste binen nesnelerde YOLO'dan farklı davranabilir."),
    "rfdetr": ("RF-DETR", "Roboflow'un transformer dedektörü (Apache-2.0: lisans açısından rahat). İnce ayara çok uygun; ağırlıkları büyüktür ve ilk seçimde internetten iner."),
    "yoloe": ("YOLOE (açık sözlük)", "Sınıf adlarını yazıyla verirsin ('boat, ship, buoy'): eğitim gerekmez. Eğitilmiş modelden daha az kesindir; özel sınıf için hızlı çözüm. İlk kullanımda metin kodlayıcı ve ek paket internetten iner."),
}

_Y = dict(family="yolo26", backend="ultralytics", license=AGPL)
_R = dict(family="rtdetr", backend="ultralytics", license=AGPL)
_F = dict(family="rfdetr", backend="rfdetr", license=APACHE)
_E = dict(family="yoloe", backend="ultralytics", license=AGPL, open_vocab=True)

CATALOG = [
    ModelInfo(id="yolo26n", weights="yolo26n.pt", label="YOLO26 Nano", size_mb=5, speed=5, accuracy=2, gpu="cpu_ok",
              description="En küçük ve en hızlı boy. Raspberry Pi 5 / CPU için uygun; uzaktaki küçük nesnelerde en zayıf.", **_Y),
    ModelInfo(id="yolo26s", weights="yolo26s.pt", label="YOLO26 Small", size_mb=19, speed=4, accuracy=3, gpu="cpu_ok",
              description="Hafif ve dengeli. Orta sınıf GPU'da yüksek FPS, CPU'da kullanılabilir.", **_Y),
    ModelInfo(id="yolo26m", weights="yolo26m.pt", label="YOLO26 Medium", size_mb=42, speed=3, accuracy=4, gpu="gpu_recommended",
              description="Hız ve doğruluğun orta noktası; RTX 4060 gibi kartlarda dilimli (tiling) çıkarıma da yer bırakır.", **_Y),
    ModelInfo(id="yolo26l", weights="yolo26l.pt", label="YOLO26 Large", size_mb=50, speed=2, accuracy=4, gpu="gpu_recommended",
              description="Yüksek doğruluk, orta-yüksek maliyet. GPU önerilir.", **_Y),
    ModelInfo(id="yolo26x", weights="yolo26x.pt", label="YOLO26 XLarge (varsayılan)", size_mb=113, speed=1, accuracy=5, gpu="gpu_recommended",
              description="YOLO26 ailesinin en doğru boyu. CPU'da çıkarım saniyeler sürer; GPU ile gerçek zamanlı.", **_Y),
    ModelInfo(id="rtdetr-l", weights="rtdetr-l.pt", label="RT-DETR Large", size_mb=63, speed=2, accuracy=4, gpu="gpu_recommended",
              description="Transformer dedektör, NMS'siz. GPU'da gerçek zamanlı; CPU için ağır.", **_R),
    ModelInfo(id="rtdetr-x", weights="rtdetr-x.pt", label="RT-DETR XLarge", size_mb=129, speed=1, accuracy=5, gpu="gpu_required",
              description="RT-DETR'in en büyüğü. Yüksek doğruluk, yüksek GPU maliyeti.", **_R),
    ModelInfo(id="rfdetr-nano", weights="RFDETRNano", label="RF-DETR Nano", size_mb=349, speed=4, accuracy=3, gpu="gpu_recommended",
              description="RF-DETR ailesinin en hafifi (Apache-2.0). Ağırlığı yaklaşık 349 MB; ilk seçimde iner.", **_F),
    ModelInfo(id="rfdetr-small", weights="RFDETRSmall", label="RF-DETR Small", size_mb=None, speed=3, accuracy=4, gpu="gpu_recommended",
              description="Hız ve doğruluk dengesi. Boyut ilk indirmede görünür.", **_F),
    ModelInfo(id="rfdetr-medium", weights="RFDETRMedium", label="RF-DETR Medium", size_mb=None, speed=2, accuracy=4, gpu="gpu_recommended",
              description="Daha yüksek doğruluk, daha ağır. GPU önerilir.", **_F),
    ModelInfo(id="rfdetr-large", weights="RFDETRLarge", label="RF-DETR Large", size_mb=None, speed=1, accuracy=5, gpu="gpu_required",
              description="RF-DETR'in en doğru boyu. Güçlü GPU gerektirir.", **_F),
    ModelInfo(id="yoloe-26n", weights="yoloe-26n-seg.pt", label="YOLOE-26 Nano (yazılı sınıf)", size_mb=11, speed=5, accuracy=2, gpu="cpu_ok",
              description="Sınıf adlarını yazıyla ver. En hafif açık sözlük modeli.", **_E),
    ModelInfo(id="yoloe-26s", weights="yoloe-26s-seg.pt", label="YOLOE-26 Small (yazılı sınıf)", size_mb=29, speed=4, accuracy=3, gpu="cpu_ok",
              description="Hafif açık sözlük modeli; gemi/şamandıra gibi özel sınıflar için hızlı başlangıç.", **_E),
    ModelInfo(id="yoloe-26m", weights="yoloe-26m-seg.pt", label="YOLOE-26 Medium (yazılı sınıf)", size_mb=67, speed=3, accuracy=4, gpu="gpu_recommended",
              description="Açık sözlük, orta boy.", **_E),
    ModelInfo(id="yoloe-26l", weights="yoloe-26l-seg.pt", label="YOLOE-26 Large (yazılı sınıf)", size_mb=75, speed=2, accuracy=4, gpu="gpu_recommended",
              description="Açık sözlük, büyük boy.", **_E),
    ModelInfo(id="yoloe-26x", weights="yoloe-26x-seg.pt", label="YOLOE-26 XLarge (yazılı sınıf)", size_mb=163, speed=1, accuracy=5, gpu="gpu_required",
              description="Açık sözlük modelinin en büyüğü.", **_E),
    ModelInfo(id="yoloe-26l-pf", weights="yoloe-26l-seg-pf.pt", label="YOLOE-26 Large (komutsuz)", size_mb=90, speed=2, accuracy=4, gpu="gpu_recommended",
              description="Sınıf vermeden çalışır: kendi geniş sözlüğündeki (binlerce) nesneleri bulur. Çok sınıf geldiği için hedef seçimi uzun listeli olur.",
              family="yoloe", backend="ultralytics", license=AGPL, prompt_free=True),
]

_BY_ID = {m.id: m for m in CATALOG}
DEFAULT_ID = "yolo26x"
MAX_PROMPTS, MAX_PROMPT_LEN = 50, 40


def get(model_id):
    return _BY_ID.get(str(model_id))


def by_weights(name):
    """'yolo26x' / 'yolo26x.pt' -> kayit (yoksa None: kullanicinin ozel agirligi)."""
    stem = Path(str(name)).stem
    return _BY_ID.get(stem)


def rfdetr_available():
    return importlib.util.find_spec("rfdetr") is not None


def cache_paths(info):
    """Agirligin diskte olabilecegi yerler (indirilmis mi gostergesi icin)."""
    if info.backend == "rfdetr":
        short = info.id.split("-", 1)[1]  # nano/small/medium/large
        return [Path.home() / ".cache" / "roboflow" / "models" / f"rf-detr-{short}.pth"]
    from omnivision.config import SystemState
    base = Path(SystemState.BASE_DIR)
    return [base / info.weights, Path.cwd() / info.weights, base / (Path(info.weights).stem + ".engine")]


def status(info):
    """(kullanilabilir, indirilmis). rfdetr paketi yoksa kullanilabilir=False."""
    available = rfdetr_available() if info.backend == "rfdetr" else True
    downloaded = any(os.path.exists(p) for p in cache_paths(info))
    return available, downloaded


def public(info, current_id=None):
    d = asdict(info)
    d["family_label"] = FAMILIES[info.family][0]
    d["available"], d["downloaded"] = status(info)
    d["current"] = info.id == current_id
    return d


def sanitize_prompts(prompts):
    """YOLOE sinif metinleri: yalniz kisa, duz metin (kullanici girdisi!)."""
    out = []
    for p in prompts or []:
        p = " ".join(str(p).split())[:MAX_PROMPT_LEN]
        if p and p.lower() not in (x.lower() for x in out):
            out.append(p)
    return out[:MAX_PROMPTS]
