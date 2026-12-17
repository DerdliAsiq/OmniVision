import csv
import sqlite3
import cv2
import threading
import os
from pathlib import Path
import asyncio
import subprocess
import io
import platform
import ctypes
import secrets
import logging
import time
from fastapi import FastAPI, Depends, HTTPException, status, Query
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from fastapi.responses import HTMLResponse, StreamingResponse, Response, FileResponse
from pydantic import BaseModel
from omnivision.config import SystemState
from omnivision.core import models as model_catalog
from omnivision.core.model_manager import ModelBusy

try:
    from omnivision.core.omni_engine import list_local_videos as _list_local_videos, is_youtube_url as _is_youtube_url, validate_source as _validate_source
except Exception:
    _list_local_videos = None
    _is_youtube_url = None
    _validate_source = None

app = FastAPI(title="OmniVision C2 Merkezi")
security = HTTPBasic()
logger = logging.getLogger("OmniVision")
try:
    DB_NAME = str(SystemState.DB_PATH)
except Exception:
    DB_NAME = str(Path(__file__).resolve().parents[2] / "tactical_vision_v2.db")

# [OFANSİF ZİHNİYET] - C2 Paneli ve API'ler için Kimlik Doğrulama Kalkanı
# NOT: Basic Auth + paylasilan oturum nedeniyle tarayici CSRF riski vardir.
# C2 panelini internete ACMAYIN; yalnizca guvenilir LAN/VPN icinde kullanin.
# DELETE /api/wipe gibi yikici islemler icin tarayici onayi (confirm) + auth gerekir.
if SystemState.C2_USES_DEFAULT_CREDS:
    logger.warning("[!] C2 varsayilan/yer tutucu kimlik bilgileri kullaniliyor! .env ile guclu sifre belirleyin.")
def verify_credentials(credentials: HTTPBasicCredentials = Depends(security)):
    # compare_digest str'de ASCII disi karakterde TypeError atar (500): bytes ile karsilastir.
    is_user_ok = secrets.compare_digest(credentials.username.encode("utf-8"), str(SystemState.C2_USERNAME).encode("utf-8"))
    is_pass_ok = secrets.compare_digest(credentials.password.encode("utf-8"), str(SystemState.C2_PASSWORD).encode("utf-8"))
    if not (is_user_ok and is_pass_ok):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Yetkisiz Erişim - İntruder Tespit Edildi",
            headers={"WWW-Authenticate": "Basic"},
        )
    return credentials

# Kanıt klasörünü oluştur. StaticFiles mount'u Depends uygulamaz (kimliksiz erisim),
# bu yuzden kanitlar auth'lu rota ile servis edilir.
if not os.path.exists(SystemState.EVIDENCE_DIR):
    os.makedirs(SystemState.EVIDENCE_DIR)

STATIC_DIR = Path(__file__).resolve().parents[2] / "static"

@app.get("/assets/{name:path}")
async def web_asset(name: str, credentials: HTTPBasicCredentials = Depends(verify_credentials)):
    base = (STATIC_DIR / "assets").resolve()
    p = (base / name).resolve()
    if base not in p.parents or not p.is_file():
        raise HTTPException(status_code=404, detail="Bulunamadi")
    return FileResponse(p)

@app.get("/evidence_captures/{name}")
async def evidence_file(name: str, credentials: HTTPBasicCredentials = Depends(verify_credentials)):
    base = Path(SystemState.EVIDENCE_DIR).resolve()
    p = (base / name).resolve()
    # Yol gecisini engelle: dosya dogrudan kanit klasorunde olmali.
    if p.parent != base or not p.is_file() or p.suffix.lower() not in (".jpg", ".jpeg", ".png", ".mp4"):
        raise HTTPException(status_code=404, detail="Kanit bulunamadi")
    return FileResponse(p)

latest_frame = None
latest_seq = 0          # her yeni kareyle artar: MJPEG yalniz yeni karede encode eder
_active_streams = 0     # acik /video_feed baglantisi: 0 ise kare kucultme/encode hic yapilmaz
_last_web_update = 0.0
WEB_MAX_FPS = 20.0      # web yayini ust siniri (ana dongu daha hizli olsa da)
frame_lock = threading.Lock()
_enc_cache = {"seq": -1, "bytes": None}   # tum istemciler ayni JPEG'i paylasir
_enc_lock = threading.Lock()

# C2 uzerinden kaynak degisimi icin engine/detector referansi (main.py set eder).
_engine_ref = None
_detector_ref = None

_notifier = None
_recorder = None
_model_manager = None


def set_model_manager(manager=None):
    """main.py: panelden canli model degisimi icin."""
    global _model_manager
    _model_manager = manager


def set_notifier(notifier=None, recorder=None):
    """main.py: bildirim ve klip kaydedicisini panele bagla (durum + test dugmesi icin)."""
    global _notifier, _recorder
    _notifier, _recorder = notifier, recorder


def set_engine_ref(engine=None, detector=None):
    global _engine_ref, _detector_ref
    _engine_ref = engine
    _detector_ref = detector

def update_video_frame(frame):
    global latest_frame, latest_seq, _last_web_update
    # Kimse izlemiyorsa veya cok sik cagriliyorsa yeniden boyutlandirma maliyetini oduyoruz.
    if _active_streams <= 0:
        return
    now = time.monotonic()
    if now - _last_web_update < 1.0 / WEB_MAX_FPS:
        return
    _last_web_update = now
    try:
        # Web yayını 480p Downscale (Ağ bant genişliği optimizasyonu)
        h, w = frame.shape[:2]
        scale = 480 / h
        new_w = int(w * scale)
        small_frame = cv2.resize(frame, (new_w, 480))
        with frame_lock:
            latest_frame = small_frame
            latest_seq += 1
    except Exception as e:
        logger.warning(f"Video frame güncelleme hatası: {e}")

def _encoded_latest():
    """Son kareyi (seq basina bir kez) JPEG'e cevir; istemciler ayni sonucu paylasir."""
    with frame_lock:
        seq, frame = latest_seq, latest_frame
    if frame is None:
        return None, seq
    with _enc_lock:
        if _enc_cache["seq"] != seq:
            ok, buf = cv2.imencode('.jpg', frame, [cv2.IMWRITE_JPEG_QUALITY, 65])
            if not ok:
                return None, seq
            _enc_cache["seq"] = seq
            _enc_cache["bytes"] = buf.tobytes()
        return _enc_cache["bytes"], seq

async def video_generator():
    global _active_streams
    last_seq = -1
    _active_streams += 1   # update_video_frame yalniz izleyen varsa kareyi hazirlar
    try:
        while True:
            if latest_frame is None or latest_seq == last_seq:
                await asyncio.sleep(0.03)
                continue
            # Encode olay dongusunu bloklamasin: thread'de.
            data, seq = await asyncio.to_thread(_encoded_latest)
            if data is None:
                await asyncio.sleep(0.03)
                continue
            last_seq = seq
            yield (b'--frame\r\n' b'Content-Type: image/jpeg\r\n\r\n' + data + b'\r\n')
            await asyncio.sleep(0.03)
    finally:
        _active_streams = max(0, _active_streams - 1)

@app.get("/video_feed")
async def video_feed(credentials: HTTPBasicCredentials = Depends(verify_credentials)):
    return StreamingResponse(video_generator(), media_type="multipart/x-mixed-replace; boundary=frame")

class ModelData(BaseModel):
    id: str
    prompts: list[str] | None = None


class CommandData(BaseModel):
    action: str
    payload: list = None
    source: str = None
    amount: float = 10.0

# [SIFIR HATA] Çapraz Platform Ses Motoru Kontrolü
def system_volume_control(action_type):
    os_name = platform.system()
    if os_name == "Windows":
        VK_VOLUME_MUTE = 0xAD
        VK_VOLUME_DOWN = 0xAE
        VK_VOLUME_UP = 0xAF
        try:
            user32 = ctypes.windll.user32
            def _tap(vk):
                # Bas + birak (KEYEVENTF_KEYUP) cifti gonder, tusa basili kalmasin.
                user32.keybd_event(vk, 0, 0, 0)
                user32.keybd_event(vk, 0, 2, 0)
            if action_type == "up":
                _tap(VK_VOLUME_UP)
            elif action_type == "down":
                _tap(VK_VOLUME_DOWN)
            elif action_type == "mute":
                _tap(VK_VOLUME_MUTE)
            elif action_type == "max":
                _tap(VK_VOLUME_MUTE)  # Olasi mute durumunu kaldir
                for _ in range(20):  # %100'e yaklastir (50x flood yerine sinirli)
                    _tap(VK_VOLUME_UP)
        except Exception as e:
            logger.warning(f"Windows ses kontrol hatasi: {e}")
    else:
        # Linux (Arch/Garuda) Fallback - kabuk kullanmadan, liste arguman.
        def _run(*args):
            try:
                subprocess.Popen(list(args), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            except Exception as e:
                logger.warning(f"pactl hatasi: {e}")
        if action_type == "up":
            _run("pactl", "set-sink-volume", "@DEFAULT_SINK@", "+10%")
        elif action_type == "down":
            _run("pactl", "set-sink-volume", "@DEFAULT_SINK@", "-10%")
        elif action_type == "mute":
            _run("pactl", "set-sink-mute", "@DEFAULT_SINK@", "toggle")
        elif action_type == "max":
            _run("pactl", "set-sink-mute", "@DEFAULT_SINK@", "0")
            _run("pactl", "set-sink-volume", "@DEFAULT_SINK@", "100%")

@app.post("/api/command")
async def execute_command(cmd: CommandData, credentials: HTTPBasicCredentials = Depends(verify_credentials)):
    action = cmd.action
    allowed = {"toggle_alarm", "toggle_hud", "toggle_track", "toggle_zones", "toggle_lidar", "toggle_notify", "set_targets", "set_source",
               "play_pause", "toggle_pause", "seek_fwd", "seek_back", "seek",
               "vol_up", "vol_down", "vol_mute", "vol_max"}
    if action not in allowed:
        raise HTTPException(status_code=400, detail=f"Bilinmeyen komut: {action}")
    if action == "toggle_alarm": SystemState.ALARM_MODE = not SystemState.ALARM_MODE
    elif action == "toggle_hud": SystemState.SHOW_DASHBOARD = not SystemState.SHOW_DASHBOARD
    elif action == "toggle_track": SystemState.TRACKING_ACTIVE = not SystemState.TRACKING_ACTIVE
    elif action == "toggle_zones": SystemState.POLYGON_ZONES_ACTIVE = not SystemState.POLYGON_ZONES_ACTIVE
    elif action == "toggle_lidar": SystemState.LIDAR_ACTIVE = not SystemState.LIDAR_ACTIVE
    elif action == "toggle_notify": SystemState.NOTIFY_ENABLED = not SystemState.NOTIFY_ENABLED
    elif action == "set_targets" and cmd.payload is not None:
        try:
            ids = [int(i) for i in cmd.payload]
        except Exception:
            raise HTTPException(status_code=400, detail="payload int liste olmali")
        if not SystemState.MODEL_CLASSES:
            raise HTTPException(status_code=409, detail="Model siniflari henuz hazir degil")
        unknown = [i for i in ids if i not in SystemState.MODEL_CLASSES]
        if unknown:
            raise HTTPException(status_code=400, detail=f"Bilinmeyen sinif ID: {unknown[:10]}")
        SystemState.ACTIVE_TARGET_IDS = ids
        SystemState.ACTIVE_TARGET_NAMES = [SystemState.MODEL_CLASSES[i].upper() for i in ids]
    elif action == "set_source" and cmd.source:
        if _engine_ref is None:
            raise HTTPException(status_code=409, detail="Goruntu motoru henuz bagli degil")
        src = cmd.source.strip()
        # Web panel sadece dosya adi gonderirse Video_Analiz icinde coz.
        try:
            _is_yt = bool(_is_youtube_url(src)) if _is_youtube_url else ("youtube.com/" in src or "youtu.be/" in src)
        except Exception:
            _is_yt = False
        if src and "/" not in src and "\\" not in src and not src.isdigit() \
           and "://" not in src and not _is_yt:
            cand = os.path.join(SystemState.VIDEO_DIR, src)
            if os.path.isfile(cand):
                src = cand
        # Izinli kaynak degilse (SSRF/arguman enjeksiyonu/dosya sizmasi) acmadan reddet.
        if _validate_source is not None:
            try:
                _validate_source(src)
            except ValueError as e:
                raise HTTPException(status_code=400, detail=str(e))
        if hasattr(_engine_ref, "request_switch"):
            # Async: event-loop bloklanmaz, eski yayin akmaya devam eder.
            def _done(ok, payload):
                if ok and _detector_ref is not None and hasattr(_detector_ref, "reset_history"):
                    try:
                        _detector_ref.reset_history()
                    except Exception:
                        pass
            try:
                _engine_ref.request_switch(src, on_done=_done)
            except Exception as e:
                raise HTTPException(status_code=400, detail=str(e))
            return {"status": "connecting", "action": action, "source": src,
                    "label": _engine_ref.get_source_label()}
        try:
            stype = _engine_ref.switch_source(src)
            if _detector_ref is not None and hasattr(_detector_ref, "reset_history"):
                try:
                    _detector_ref.reset_history()
                except Exception:
                    pass
            return {"status": "success", "action": action, "source_type": stype,
                    "label": _engine_ref.get_source_label()}
        except Exception as e:
            raise HTTPException(status_code=400, detail=str(e))
    elif action in ["play_pause", "toggle_pause"]:
        if _engine_ref is None:
            raise HTTPException(status_code=409, detail="Goruntu motoru henuz bagli degil")
        paused = _engine_ref.toggle_pause()
        return {"status": "success", "action": action, "paused": bool(_engine_ref.is_paused())}
    elif action in ["seek_fwd", "seek_back", "seek"]:
        if _engine_ref is None:
            raise HTTPException(status_code=409, detail="Goruntu motoru henuz bagli degil")
        try:
            amt = float(cmd.amount if cmd.amount else 10.0)
        except Exception:
            amt = 10.0
        if action == "seek_back":
            amt = -abs(amt)
        elif action == "seek_fwd":
            amt = abs(amt)
        ok = _engine_ref.seek(amt)
        if not ok:
            raise HTTPException(status_code=400, detail="Bu kaynakta seek yok (canli yayin).")
        return {"status": "success", "action": action, "amount": amt}
    elif action in ["vol_up", "vol_down", "vol_mute", "vol_max"]:
        system_volume_control(action.replace("vol_", ""))
    return {"status": "success", "action": action}

@app.get("/api/media")
async def list_media(credentials: HTTPBasicCredentials = Depends(verify_credentials)):
    vdir = SystemState.VIDEO_DIR
    try:
        os.makedirs(vdir, exist_ok=True)
        if _list_local_videos is not None:
            files = [os.path.basename(p) for p in _list_local_videos()]
        else:
            files = []
    except Exception as e:
        logger.warning(f"Medya listeleme hatasi: {e}")
        files = []
    info = {}
    try:
        if _engine_ref is not None and hasattr(_engine_ref, "get_playback_info"):
            info = _engine_ref.get_playback_info()
    except Exception:
        info = {}
    return {"video_dir": vdir,
            "videos": files,
            "current_source": getattr(SystemState, "CURRENT_SOURCE", "0"),
            "current_label": getattr(SystemState, "CURRENT_SOURCE_LABEL", ""),
            "source_type": getattr(SystemState, "SOURCE_TYPE", "camera"),
            "paused": info.get("paused", bool(getattr(SystemState, "PLAY_PAUSED", False))),
            "seekable": info.get("seekable", bool(getattr(SystemState, "SEEKABLE", False))),
            "pos": info.get("pos", float(getattr(SystemState, "PLAY_POS_SEC", 0.0))),
            "dur": info.get("dur", float(getattr(SystemState, "PLAY_DUR_SEC", 0.0))),
            "connecting": info.get("connecting", bool(getattr(SystemState, "CONNECTING", False))),
            "pending": info.get("pending", str(getattr(SystemState, "CONNECTING_LABEL", ""))),
            "connect_error": info.get("connect_error", str(getattr(SystemState, "CONNECT_ERROR", "")))}

def _state_payload():
    """Arayuzun tek okuma noktasi: tum dugme/gosterge durumlari."""
    SS = SystemState
    info = {}
    try:
        if _engine_ref is not None and hasattr(_engine_ref, "get_playback_info"):
            info = _engine_ref.get_playback_info()
    except Exception:
        info = {}
    last = dict(getattr(SS, "LAST_ALARM", {}) or {})
    return {
        "version": str(SS.VERSION),
        "fps": round(float(getattr(SS, "CURRENT_FPS", 0.0) or 0.0), 1),
        "engine_ready": _engine_ref is not None,
        "alarm_mode": bool(SS.ALARM_MODE),
        "hud": bool(SS.SHOW_DASHBOARD),
        "tracking": bool(SS.TRACKING_ACTIVE),
        "voice": bool(SS.VOICE_COMMANDS_ACTIVE),
        "zones": bool(SS.POLYGON_ZONES_ACTIVE),
        "threat": bool(SS.IS_THREAT_DETECTED),
        "targets": {"ids": list(SS.ACTIVE_TARGET_IDS), "names": list(SS.ACTIVE_TARGET_NAMES)},
        "lidar": {"active": bool(SS.LIDAR_ACTIVE), "distance": SS.LIDAR_DISTANCE,
                  "simulated": bool(getattr(SS, "LIDAR_SIMULATED", False))},
        "source": {
            "label": info.get("label") or str(getattr(SS, "CURRENT_SOURCE_LABEL", "")),
            "type": info.get("source_type") or str(getattr(SS, "SOURCE_TYPE", "camera")),
            "connecting": bool(info.get("connecting", getattr(SS, "CONNECTING", False))),
            "pending": str(info.get("pending", getattr(SS, "CONNECTING_LABEL", ""))),
            "error": str(info.get("connect_error", getattr(SS, "CONNECT_ERROR", ""))),
        },
        "playback": {
            "paused": bool(info.get("paused", getattr(SS, "PLAY_PAUSED", False))),
            "seekable": bool(info.get("seekable", getattr(SS, "SEEKABLE", False))),
            "pos": float(info.get("pos", getattr(SS, "PLAY_POS_SEC", 0.0))),
            "dur": float(info.get("dur", getattr(SS, "PLAY_DUR_SEC", 0.0))),
        },
        # TOKEN/chat id ASLA donmez: yalniz "ayarli mi" bilgisi.
        "notify": {"configured": bool(_notifier and _notifier.configured), "enabled": bool(SS.NOTIFY_ENABLED),
                   "sent": int(getattr(_notifier, "sent", 0) or 0), "last_error": str(getattr(SS, "NOTIFY_LAST_ERROR", "") or "")},
        "clip": {"enabled": bool(_recorder and _recorder.enabled), "pre": SS.CLIP_PRE_SEC, "post": SS.CLIP_POST_SEC},
        "model": _model_manager.state() if _model_manager else None,
        "alarm": {"count": int(getattr(SS, "ALARM_EVENT_COUNT", 0)),
                  "last_ts": float(last.get("ts", 0.0)), "last_label": str(last.get("label", "")),
                  "last_image": str(last.get("image", "")), "last_id": last.get("id")},
    }

@app.get("/api/state")
def get_state(credentials: HTTPBasicCredentials = Depends(verify_credentials)):
    return _state_payload()

@app.get("/api/models")
def list_models(credentials: HTTPBasicCredentials = Depends(verify_credentials)):
    st = _model_manager.state() if _model_manager else {"id": None, "loading": None, "error": "", "note": "", "prompts": []}
    return {**st,
            "families": [{"id": k, "label": v[0], "description": v[1]} for k, v in model_catalog.FAMILIES.items()],
            "models": [model_catalog.public(m, st["id"]) for m in model_catalog.CATALOG]}


@app.post("/api/model")
def select_model(body: ModelData, credentials: HTTPBasicCredentials = Depends(verify_credentials)):
    """Modeli canli degistir (arka planda yuklenir). Yalniz katalogdaki kimlikler kabul edilir."""
    if _model_manager is None:
        raise HTTPException(status_code=409, detail="Model yoneticisi henuz hazir degil")
    try:
        info = _model_manager.request(body.id, body.prompts)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except ModelBusy as e:
        raise HTTPException(status_code=409, detail=str(e))
    return {"status": "loading", "id": info.id, "label": info.label}


@app.post("/api/notify/test")
def notify_test(credentials: HTTPBasicCredentials = Depends(verify_credentials)):
    if _notifier is None:
        raise HTTPException(status_code=409, detail="Bildirim servisi henuz hazir degil")
    ok, detail = _notifier.test()
    return {"ok": bool(ok), "detail": str(detail)}

@app.get("/api/classes")
async def get_model_classes(credentials: HTTPBasicCredentials = Depends(verify_credentials)):
    return SystemState.MODEL_CLASSES

@app.get("/api/logs")
def get_logs(q: str = "", limit: int = 100, offset: int = 0,
                   credentials: HTTPBasicCredentials = Depends(verify_credentials)):
    if not os.path.exists(DB_NAME): return []
    limit = max(1, min(int(limit or 100), 500))
    offset = max(0, int(offset or 0))
    try:
        conn = sqlite3.connect(DB_NAME, timeout=10)
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()
        if q:
            query = f"%{q}%"
            cursor.execute("SELECT * FROM threat_logs WHERE label LIKE ? OR event_type LIKE ? ORDER BY id DESC LIMIT ? OFFSET ?", (query, query, limit, offset))
        else:
            cursor.execute("SELECT * FROM threat_logs ORDER BY id DESC LIMIT ? OFFSET ?", (limit, offset))
        rows = [dict(r) for r in cursor.fetchall()]
        conn.close()
        for r in rows:  # klip, alarmdan ~post sn sonra yazilir: dosya hazir mi?
            cp = r.get("clip_path")
            r["clip_ready"] = bool(cp and os.path.isfile(cp))
        return rows
    except Exception as e:
        logger.warning(f"Log sorgulama hatası: {e}")
        return []

@app.get("/api/summary")
def get_summary(credentials: HTTPBasicCredentials = Depends(verify_credentials)):
    if not os.path.exists(DB_NAME): return {"total": 0, "anomalies": 0, "alarms": 0}
    try:
        conn = sqlite3.connect(DB_NAME, timeout=10)
        cursor = conn.cursor()
        cursor.execute("SELECT COUNT(DISTINCT object_id || '-' || COALESCE(session, 0)) FROM threat_logs WHERE timestamp >= datetime('now', 'localtime', '-1 day')")
        total = cursor.fetchone()[0] or 0
        cursor.execute("SELECT COUNT(DISTINCT object_id || '-' || COALESCE(session, 0)) FROM threat_logs WHERE event_type='ANOMALY' AND timestamp >= datetime('now', 'localtime', '-1 day')")
        anomalies = cursor.fetchone()[0] or 0
        cursor.execute("SELECT COUNT(DISTINCT object_id || '-' || COALESCE(session, 0)) FROM threat_logs WHERE event_type='ALARM' AND timestamp >= datetime('now', 'localtime', '-1 day')")
        alarms = cursor.fetchone()[0] or 0
        conn.close()
        return {"total": total, "anomalies": anomalies, "alarms": alarms}
    except Exception as e:
        logger.warning(f"Özet sorgulama hatası: {e}")
        return {"total": 0, "anomalies": 0, "alarms": 0}

@app.get("/api/export_csv")
def export_csv(credentials: HTTPBasicCredentials = Depends(verify_credentials)):
    if not os.path.exists(DB_NAME): return Response(content="No data", media_type="text/plain")

    def _rows():
        # Tum tabloyu bellege almadan satir satir akit; csv modulu tirnaklamayi yapar.
        conn = sqlite3.connect(DB_NAME, timeout=10)
        try:
            buf = io.StringIO()
            w = csv.writer(buf)
            w.writerow(["ID", "TARIH", "NESNE_ID", "SINIF", "OLAY_TURU", "SURE_SN", "GUVEN_ORANI", "X", "Y"])
            yield buf.getvalue()
            cur = conn.execute("SELECT id, timestamp, object_id, label, event_type, duration_sec, confidence, x_center, y_center FROM threat_logs ORDER BY id DESC")
            for r in cur:
                buf.seek(0); buf.truncate(0)
                w.writerow([r[0], r[1], r[2], r[3], r[4], r[5], f"{(r[6] or 0):.2f}", r[7], r[8]])
                yield buf.getvalue()
        except Exception as e:
            logger.warning(f"CSV export hatası: {e}")
        finally:
            conn.close()

    return StreamingResponse(_rows(), media_type="text/csv",
                             headers={"Content-Disposition": "attachment; filename=omnivision_istihbarat_raporu.csv"})

@app.delete("/api/wipe")
def wipe_database(credentials: HTTPBasicCredentials = Depends(verify_credentials)):
    if os.path.exists(DB_NAME):
        conn = sqlite3.connect(DB_NAME)
        cursor = conn.cursor()
        cursor.execute("DELETE FROM threat_logs")
        conn.commit()
        try:
            cursor.execute("VACUUM")
        except Exception:
            pass
        conn.close()
        if os.path.exists(SystemState.EVIDENCE_DIR):
            for f in os.listdir(SystemState.EVIDENCE_DIR):
                # Sadece kanit JPG'leri sil, .gitkeep/README gibi dosyalara dokunma.
                if not f.startswith("ALARM_") or not f.lower().endswith((".jpg", ".jpeg", ".png", ".mp4")):
                    continue
                try:
                    os.remove(os.path.join(SystemState.EVIDENCE_DIR, f))
                except Exception as e:
                    logger.warning(f"Kanıt dosyası silme hatası: {e}")
    return {"status": "cleared"}

@app.get("/", response_class=HTMLResponse)
async def serve_dashboard(credentials: HTTPBasicCredentials = Depends(verify_credentials)):
    # Derlenmis Preact arayuzu (web/ -> static/). Repoda hazir gelir; kaynak degisirse: cd web && npm run build
    html_path = STATIC_DIR / "index.html"
    if not html_path.is_file():
        raise HTTPException(status_code=503, detail="Web arayuzu derlenmemis: cd web && npm install && npm run build")
    return html_path.read_text(encoding="utf-8")
