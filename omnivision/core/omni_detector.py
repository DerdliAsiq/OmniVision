import logging
import threading
import cv2
import time
import warnings
import numpy as np
from omnivision.config import SystemState
import gc
import supervision as sv
from trackers import ByteTrackTracker
from omnivision.core import models
from omnivision.core.omni_backends import build_backend

# ultralytics>=8.4 'half' parametresini kaldirdi ('quantize' kullaniliyor).
# Asagidaki cagrilar yeni API ile yapilir; bu filtre sadece ucuncu parti
# ic yollardan gelebilecek kalinti uyarilari susturmak icin emniyet supabidir.
warnings.filterwarnings("ignore", message=".*'half' is deprecated.*")

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("OmniVision")

def new_tracker():
    """ByteTrack (Roboflow 'trackers' paketi: supervision>=0.27 sv.ByteTrack'i kaldirdi).
    Parametreler eski sv.ByteTrack davranisini korur: cikarim zaten conf>=0.45 oldugundan tum kutular iz
    baslatabilir (aktivasyon/yuksek-guven esigi 0.45) ve iz ilk gorulmede onaylanir (stride-3 ile 2 kare
    onay iz acilisini ~6 kare geciktirirdi); eslesme icin en az IoU 0.2 (eski 'matching threshold 0.8')."""
    return ByteTrackTracker(lost_track_buffer=30, frame_rate=30.0, track_activation_threshold=0.45,
                            minimum_consecutive_frames=1, minimum_iou_threshold=0.2, high_conf_det_threshold=0.45)


class OmniDetector:
    def __init__(self, base_model_name=None, prompts=None):
        # Kanonik model adi: config.SystemState.MODEL_NAME (tek kaynak)
        if base_model_name is None:
            base_model_name = SystemState.MODEL_NAME
        self.model = None
        self.track_history = {} 
        self.frame_count = 0
        try:
            self.process_interval = max(1, int(getattr(SystemState, "PROCESS_INTERVAL", 3) or 3))
        except Exception:
            self.process_interval = 3
        
        self.last_detections = None
        self.last_labels = []
        self.last_anomaly_boxes = []
        self.last_anomaly_labels = []
        self.last_strobe_boxes = []
        self.last_strobe_labels = []
        self.last_threats = []
        # Cikarim ayri thread'de kosabilir: sonuc anlik goruntusu _state_lock altinda degisir,
        # cikarim/reset _infer_lock ile birbirini bekler (kilit sirasi: _infer_lock -> _state_lock).
        self._state_lock = threading.RLock()
        self._infer_lock = threading.Lock()

        # Model: katalogdaki kimlik/agirlik adi ya da ozel agirlik yolu. Arka uc (Ultralytics/RF-DETR) cihazi,
        # FP16'yi ve isinmayi kendi halleder; takip/alarm kodu yalniz backend.predict()'i bilir.
        info = models.by_weights(base_model_name)
        self.model_id = info.id if info else str(base_model_name)
        logger.info(f"[*] Model yukleniyor: {info.label if info else base_model_name} ...")
        self.backend = build_backend(info or base_model_name, prompts)
        self.model = self.backend  # eski kodla uyum (None kontrolleri)
        self.device = self.backend.device
        SystemState.MODEL_CLASSES = self.backend.names
        if self.device == "cpu":
            logger.warning("[!] CUDA GPU bulunamadı. Sistem CPU modunda.")
        else:
            logger.info("[*] GPU Aktif. VRAM tüketimi FP16 (yarı hassasiyet) ile optimize edildi.")

        self.tracker = new_tracker()
        self.box_annotator = sv.BoxAnnotator(thickness=2)
        self.label_annotator = sv.LabelAnnotator(text_thickness=2, text_scale=0.5)
        self.trace_annotator = sv.TraceAnnotator(thickness=2, trace_length=30, position=sv.Position.BOTTOM_CENTER)

        self.track_seen = {}
        self._build_zones(1280, 720)

    def _build_zones(self, w, h):
        """Poligonlar 1280x720 referans cerceveye gore tanimli; gercek kare boyutuna olceklenir."""
        scale = np.array([w / 1280.0, h / 720.0], dtype=np.float32)
        instances, polys, colors, masks = [], [], [], []
        for z in SystemState.POLYGON_ZONES:
            polygon = (np.array(z["polygon"], dtype=np.float32) * scale).astype(np.int32)
            instances.append(sv.PolygonZone(polygon=polygon))
            polys.append(polygon)
            colors.append(tuple(int(c) for c in z["color"]))  # BGR
            masks.append(None)
        self.zone_instances, self.zone_polys, self.zone_colors, self.zone_masks = instances, polys, colors, masks
        self.zone_dims = (w, h)

    @staticmethod
    def _draw_zone(frame, polygon, color):
        # sv.PolygonZoneAnnotator yerine kendi cizimimiz: supervision'in get_polygon_center'i
        # numpy>=2.5'te 2B np.cross yuzunden coker. Yalniz yarim saydam dolgu + kontur.
        x, y, bw, bh = cv2.boundingRect(polygon)
        x0, y0 = max(x, 0), max(y, 0)
        x1, y1 = min(x + bw, frame.shape[1]), min(y + bh, frame.shape[0])
        if x1 <= x0 or y1 <= y0:
            return
        roi = frame[y0:y1, x0:x1]
        overlay = roi.copy()
        cv2.fillPoly(overlay, [polygon - np.array([x0, y0], dtype=np.int32)], color)
        cv2.addWeighted(overlay, 0.15, roi, 0.85, 0, roi)
        cv2.polylines(frame, [polygon], True, color, 2)

    def _draw_cached(self, frame):
        """Son cikarim sonuclarini verilen karenin KOPYASINA cizer (frame'e dokunmaz)."""
        with self._state_lock:  # tutarli goruntu: ayni cikarimin tum listeleri
            dets, labels = self.last_detections, self.last_labels
            anom_boxes, anom_labels = self.last_anomaly_boxes, self.last_anomaly_labels
            strobe_boxes, strobe_labels = self.last_strobe_boxes, self.last_strobe_labels

        if dets is None or len(labels) != len(dets):
            return frame.copy()

        processed_frame = frame.copy()

        processed_frame = self.box_annotator.annotate(scene=processed_frame, detections=dets)
        processed_frame = self.label_annotator.annotate(scene=processed_frame, detections=dets, labels=labels)
        processed_frame = self.trace_annotator.annotate(scene=processed_frame, detections=dets)

        for i, box in enumerate(anom_boxes):
            x1, y1, x2, y2 = map(int, box)
            is_orange = int(time.time() * 4) % 2 == 0
            box_color = (0, 165, 255) if is_orange else (15, 15, 15)
            cv2.rectangle(processed_frame, (x1, y1), (x2, y2), box_color, 3)
            cv2.putText(processed_frame, anom_labels[i], (x1 + 5, y1 - 5), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 165, 255), 2)

        if SystemState.POLYGON_ZONES_ACTIVE:
            for polygon, color in zip(self.zone_polys, self.zone_colors):
                try:
                    self._draw_zone(processed_frame, polygon, color)
                except Exception:
                    pass

        if SystemState.ALARM_MODE and len(strobe_boxes) > 0:
            SystemState.IS_THREAT_DETECTED = True
            is_red = int(time.time() * 6) % 2 == 0
            strobe_color = (0, 0, 255) if is_red else (10, 10, 10)
            for i, box in enumerate(strobe_boxes):
                x1, y1, x2, y2 = map(int, box)
                cv2.rectangle(processed_frame, (x1, y1), (x2, y2), strobe_color, 4)
                cv2.putText(processed_frame, strobe_labels[i], (x1 + 5, y1 - 5), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 255), 2)

        return processed_frame

    def _reset_locked(self):
        """Takip gecmisini sifirla. Cagiran _infer_lock + _state_lock'u tutuyor olmali."""
        self.track_history = {}
        self.track_seen = {}
        # Takip ID'leri bastan baslar: DB'de farkli oturumlar karismasin diye oturum no yenile.
        SystemState.TRACK_SESSION = int(time.time() * 1000)
        self.last_detections = None
        self.last_labels = []
        self.last_anomaly_boxes = []
        self.last_anomaly_labels = []
        self.last_strobe_boxes = []
        self.last_strobe_labels = []
        self.last_threats = []
        try:
            self.tracker = new_tracker()
        except Exception:
            pass

    def reset_history(self):
        """Kaynak degisiminde eski takip ID'lerini tasiyma."""
        with self._infer_lock:  # suren bir cikarim bitsin, eski tracker'a yazmasin
            with self._state_lock:
                self._reset_locked()

    def swap_backend(self, backend, model_id):
        """Yeni (yuklenmis+isinmis) arka ucu tek hamlede devreye al, eskisini bellekten at.
        Sinif numaralari modeller arasinda farkli: secili hedefler ISIMLE yeni modele tasinir.
        Donus: yeni modelde karsiligi olmayan hedef adlari."""
        with self._infer_lock:          # suren cikarim bitsin
            with self._state_lock:
                old = self.backend
                self.backend, self.model, self.model_id, self.device = backend, backend, model_id, backend.device
                SystemState.MODEL_CLASSES = backend.names
                by_name = {n.upper(): i for i, n in backend.names.items()}
                kept_names = [n for n in SystemState.ACTIVE_TARGET_NAMES if n.upper() in by_name]
                dropped = [n for n in SystemState.ACTIVE_TARGET_NAMES if n.upper() not in by_name]
                SystemState.ACTIVE_TARGET_NAMES = kept_names
                SystemState.ACTIVE_TARGET_IDS = [by_name[n.upper()] for n in kept_names]
                self._reset_locked()    # eski sinif numaralariyla uretilmis izler gecersiz
        try:
            old.close()
        except Exception:
            pass
        del old
        gc.collect()
        try:
            import torch
            if torch.cuda.is_available():
                torch.cuda.empty_cache()  # model degisiminde bir kez (periyodik degil)
        except Exception:
            pass
        return dropped

    # ------------------------------------------------------------------ cikarim (ayri thread'den cagrilabilir)
    def infer(self, frame):
        """Yalniz cikarim + takip + tehdit hesabi (cizim yok). Donus: tehdit listesi.
        InferencePipeline'in thread'i cagirir; sonuclari son-goruntu olarak yayinlar."""
        with self._infer_lock:
            if not SystemState.TRACKING_ACTIVE or self.model is None:
                return []
            return self._infer(frame)

    def draw(self, frame):
        """Son sonuclari kareye cizip kopya dondurur (cikarim beklemez)."""
        SystemState.IS_THREAT_DETECTED = False
        if not SystemState.TRACKING_ACTIVE or self.model is None:
            return frame.copy()
        return self._draw_cached(frame)

    def _infer(self, frame):
        threats = []
        try:
            fh, fw = frame.shape[:2]
            if (fw, fh) != self.zone_dims:
                self._build_zones(fw, fh)
            backend = self.backend  # swap sirasinda tek cikarim tutarli bir modelle bitsin
            detections = backend.predict(frame)
            detections = self.tracker.update(detections)
            if detections.tracker_id is not None:
                # 'trackers' paketi bir nesneyi ilk gordugunde kimlik vermez (-1), ikinci cikarimda onaylar.
                # Onaysizlar goruntulenmez/loglanmaz (aksi halde hepsi ortak '#-1' olurdu).
                detections = detections[detections.tracker_id >= 0]

            if SystemState.POLYGON_ZONES_ACTIVE:
                SystemState.ZONE_VIOLATIONS.clear()
                for zi, zone in enumerate(self.zone_instances):
                    try:
                        self.zone_masks[zi] = zone.trigger(detections=detections)
                    except Exception:
                        self.zone_masks[zi] = None

            current_ids = []
            labels, anom_boxes, anom_labels = [], [], []
            strobe_boxes, strobe_labels = [], []

            if detections.tracker_id is not None:
                # ALARM acik ama hedef secilmemisse kullaniciyi bir kez uyar.
                if SystemState.ALARM_MODE and not SystemState.ACTIVE_TARGET_IDS and not getattr(self, "_empty_target_warned", False):
                    logger.warning("[!] ALARM acik ama hedef listesi bos ([S] ile secin).")
                    self._empty_target_warned = True
                for i in range(len(detections)):
                    tracker_id = int(detections.tracker_id[i])
                    current_ids.append(tracker_id)

                    now_m = time.monotonic()
                    self.track_seen[tracker_id] = now_m
                    if tracker_id not in self.track_history:
                        self.track_history[tracker_id] = now_m

                    elapsed_time = now_m - self.track_history[tracker_id]
                    class_name = backend.names.get(int(detections.class_id[i]), str(int(detections.class_id[i]))).upper()
                    confidence = float(detections.confidence[i])
                    box = detections.xyxy[i]

                    in_zone = False
                    if SystemState.POLYGON_ZONES_ACTIVE:
                        for mask in self.zone_masks:
                            try:
                                if mask is not None and i < len(mask) and mask[i]:
                                    in_zone = True
                                    break
                            except Exception:
                                pass

                    event_type = "STANDARD"
                    if in_zone or (SystemState.ALARM_MODE and detections.class_id[i] in SystemState.ACTIVE_TARGET_IDS):
                        event_type = "ALARM"
                        if in_zone:
                            SystemState.ZONE_VIOLATIONS.append(tracker_id)
                    elif elapsed_time >= SystemState.LOITER_THRESHOLD:
                        event_type = "ANOMALY"

                    if event_type == "ANOMALY":
                        labels.append("")
                        anom_boxes.append(box)
                        anom_labels.append(f"[ANOMALY: {int(elapsed_time)}s] {class_name}")
                    else:
                        labels.append(f"#{tracker_id} {class_name} %{int(confidence*100)}")

                    if event_type == "ALARM":
                        strobe_boxes.append(box)
                        strobe_labels.append(f"#{tracker_id} {class_name} [LOCKED]")

                    threats.append({
                        'id': tracker_id,
                        'label': class_name,
                        'event_type': event_type,
                        'duration_sec': int(elapsed_time),
                        'confidence': confidence,
                        'bbox': box.tolist()
                    })

            # Kisa kayiplarda (oklüzyon, atlanan kare) gezinme sayaci sifirlanmasin: 5 sn tolerans.
            now_m = time.monotonic()
            ids_to_remove = [t_id for t_id in self.track_history
                             if t_id not in current_ids and now_m - self.track_seen.get(t_id, 0.0) > 5.0]
            for t_id in ids_to_remove:
                del self.track_history[t_id]
                self.track_seen.pop(t_id, None)

            # Sonuclari tek hamlede yayinla: cizim thread'i yarim liste gormesin.
            with self._state_lock:
                self.last_labels, self.last_anomaly_boxes, self.last_anomaly_labels = labels, anom_boxes, anom_labels
                self.last_strobe_boxes, self.last_strobe_labels = strobe_boxes, strobe_labels
                self.last_threats = threats
                self.last_detections = detections

        except Exception as e:
            logger.error(f"Detection failed: {e}")
            return []

        return threats

    # ------------------------------------------------------------------ eski senkron yol (OMNIVISION_SYNC=1, testler)
    def process(self, frame):
        self.frame_count += 1
        SystemState.IS_THREAT_DETECTED = False

        if not SystemState.TRACKING_ACTIVE or self.model is None:
            return frame.copy(), []

        # Her karede cikarim yapma; onbellektekini ciz. Cached karelerde eski tehditler tekrar loglanmasin.
        if self.frame_count % self.process_interval != 0 and self.last_detections is not None:
            return self._draw_cached(frame), []

        threats = self.infer(frame)
        return self._draw_cached(frame), threats
