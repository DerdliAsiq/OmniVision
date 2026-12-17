import os
import sys
import time
from pathlib import Path
from dotenv import load_dotenv

# Windows konsolu (cp1254) emoji/Turkce karakterlerde patlar; tum uygulamayi UTF-8'e zorla.
if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    except Exception:
        pass

load_dotenv()

class SystemState:
    # Proje versiyonu ve kanonik YOLO modeli (tek kaynak - bkz. __init__.py, omni_detector.py, test_project.py)
    VERSION = "2.0"
    MODEL_NAME = "yolo26x"

    # [SIFIR HATA] Çapraz platform uyumlu mutlak dizin yönetimi
    BASE_DIR = Path(__file__).resolve().parent.parent  # proje koku (omnivision/ paketinin ustu)
    # Kanit fotograflari: repo'daki evidence_captures/ klasoru ile ayni (tek kaynak).
    EVIDENCE_DIR = str(BASE_DIR / "evidence_captures")
    # Video analiz klasoru: kullanicinin attigi videolar buradan okunur (tek kaynak).
    VIDEO_DIR = str(BASE_DIR / "Video_Analiz")
    SUPPORTED_VIDEO_EXTS = (".mp4", ".avi", ".mov", ".mkv")
    # Veritabani dosyasi: CWD'ye bagli goreceli yol degil, BASE_DIR'e sabitli mutlak yol.
    # Gecmis surumdeki CWD-relative "tactical_vision_v2.db" ile uyumluluk icin
    # OmniDatabase acilista eski CWD kopyasini tasiyabilir (bkz. omni_database.py).
    DB_NAME = "tactical_vision_v2.db"
    DB_PATH = str(BASE_DIR / DB_NAME)

    # Aktif goruntu kaynagi: "camera" | "video" | "youtube-vod" | "youtube-live" | "rtsp" | "stream"
    # Not: eski "youtube"/"stream" degerleri geriye donuk kabul edilir.
    SOURCE_TYPE = "camera"
    CURRENT_SOURCE = "0"
    CURRENT_SOURCE_LABEL = "CAM 0"

    # Playback / transport durumu (OmniEngine tarafindan guncellenir)
    PLAY_PAUSED = False
    PLAY_POS_SEC = 0.0
    PLAY_DUR_SEC = 0.0
    SEEKABLE = False

    # Asenkron gecis durumu: eski frame ekranda kalir, isci thread acar.
    CONNECTING = False
    CONNECTING_LABEL = ""
    CONNECT_ERROR = ""
    
    LOG_RETENTION_DAYS = 1
    LOG_COOLDOWN = 3.0  # [YAMA] Veritabanı darboğazını ve çökmeyi engelleyen bekleme süresi
    # Ayni nesne icin ALARM kanit JPG'si en sik bu aralikta (sn) kaydedilir (disk sismesini onler).
    ALARM_SNAPSHOT_INTERVAL = 30.0
    # Arayuz durumu (main.py gunceller, /api/state okur).
    CURRENT_FPS = 0.0
    INFER_HZ = 0.0   # saniyedeki tamamlanan cikarim (InferencePipeline)
    ALARM_EVENT_COUNT = 0
    LAST_ALARM = {"ts": 0.0, "label": "", "image": "", "id": None}
    # Takip oturumu: ByteTrack ID'leri kaynak degisince/yeniden baslayinca 1'den baslar.
    # DB'de (object_id, session) cifti nesneyi tekillestirir (detector.reset_history yeniler).
    TRACK_SESSION = int(time.time() * 1000)
    
    MODEL_CLASSES = {}
    MODEL_BANNER = None   # HUD: (metin, renk_anahtari) ya da None; main.py model_menu.ModelBanner ile yazar
    ALARM_MODE = False
    TRACKING_ACTIVE = True
    SHOW_DASHBOARD = True
    VOICE_COMMANDS_ACTIVE = False
    IS_THREAT_DETECTED = False
    IS_AUDIO_PLAYING = False
    ACTIVE_TARGET_IDS = []
    ACTIVE_TARGET_NAMES = []
    SHOW_PERFORMANCE = True
    AI_RESOLUTION = 640
    LOITER_THRESHOLD = 300

    C2_USERNAME = os.getenv("C2_USERNAME", "admin")
    C2_PASSWORD = os.getenv("C2_PASSWORD", "1234")
    # Varsayilan/yer tutucu sifre (.env.example'dan oldugu gibi kopyalanan dahil): LAN'a acilmaz.
    C2_USES_DEFAULT_CREDS = (C2_USERNAME == "admin" and C2_PASSWORD in ("1234", "buraya-guclu-bir-sifre-yazin"))
    # C2'yi LAN'a acmak icin acik onay gerekir: C2_ALLOW_LAN=1.
    # Varsayilan admin/1234 ile LAN'a acilma main.py'de engellenir.
    C2_ALLOW_LAN = os.getenv("C2_ALLOW_LAN", "0") == "1"
    C2_HOST_FALLBACK = "127.0.0.1"
    C2_PORT = int(os.getenv("C2_PORT", "8000") or 8000)

    # LiDAR/Sonar Mesafe Sensörü
    LIDAR_ACTIVE = False
    LIDAR_DISTANCE = None
    # True: seri port yok, mesafe SIMULASYON (HUD'da SIM etiketi gosterilir).
    LIDAR_SIMULATED = False
    LIDAR_PORT = os.getenv("LIDAR_PORT", "auto")
    LIDAR_BAUD = int(os.getenv("LIDAR_BAUD", "115200") or 115200)

    # Detector / tracker ayarlari (tek kaynak)
    PROCESS_INTERVAL = int(os.getenv("PROCESS_INTERVAL", "3") or 3)
    # Kaynak kareleri bu genisligi asarsa girisde kucultulur (0 = kapali). Model 640'a olcekler, dogruluk ayni.
    MAX_FRAME_WIDTH = int(os.getenv("MAX_FRAME_WIDTH", "1280") or 0)

    # Telegram bildirimi + olay klibi. TOKEN gizlidir: log'a, API'ye, panele ASLA yazilmaz.
    TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", "").strip()
    TELEGRAM_API_BASE = os.getenv("TELEGRAM_API_BASE", "https://api.telegram.org").strip()  # testlerde yerel sahte sunucu
    NOTIFY_MIN_GAP_SEC = float(os.getenv("NOTIFY_MIN_GAP_SEC", "10") or 10)  # alarm bildirimleri arasi en az sure
    NOTIFY_ENABLED = True          # panelden acilip kapatilir (token yoksa etkisiz)
    CLIP_PRE_SEC = float(os.getenv("CLIP_PRE_SEC", "5") or 5)    # alarmdan ONCE kaydedilen sure
    CLIP_POST_SEC = float(os.getenv("CLIP_POST_SEC", "5") or 5)  # alarmdan SONRA kaydedilen sure
    CLIP_FPS = float(os.getenv("CLIP_FPS", "15") or 15)
    CLIP_WIDTH = int(os.getenv("CLIP_WIDTH", "960") or 960)
    NOTIFY_LAST_ERROR = ""         # son gonderim hatasi (token icermez)

    # Polygon Zone (Sanal Çit) Yapılandırması
    # Not: koordinatlar 1280x720 referans cerceveye gore olceklenir
    # (detector giris cozunurlugu degisse bile oran korunur).
    POLYGON_ZONES_ACTIVE = False
    POLYGON_ZONES = [
        {
            "name": "GÜVENLİ_BÖLGE",
            "polygon": [(320, 180), (960, 180), (960, 620), (320, 620)],
            "color": (0, 255, 255)
        }
    ]
    ZONE_VIOLATIONS = []

    DEBUG_MODE = False