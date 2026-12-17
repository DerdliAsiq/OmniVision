import cv2
import time
import logging
import threading
import uvicorn
import os
from omnivision.core.omni_engine import OmniEngine
from omnivision.core.omni_detector import OmniDetector
from omnivision.core.omni_pipeline import InferencePipeline
from omnivision.core.omni_recorder import ClipRecorder
from omnivision.core.omni_notify import TelegramNotifier, AlarmGate
from omnivision.core.model_manager import ModelManager, load_selection
from omnivision.core.perf import StageProfiler
from omnivision.ui.omni_ui import TacticalUI
from omnivision.core.omni_database import OmniDatabase
from omnivision.hardware.omni_voice import OmniVoice 
from omnivision.hardware.omni_lidar import OmniLidar
from omnivision.config import SystemState
from omnivision.ui.target_menu import open_target_menu
from omnivision.ui.media_menu import open_media_menu
from omnivision.ui.model_menu import open_model_menu, ModelBanner
from omnivision.server import tactical_web_dashboard
from omnivision.ui import tk_policy

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("OmniVision")

DEBUG_FONT = None

def run_web_server():
    # Varsayilan kimlik bilgileriyle LAN'a acilma: acik onay (C2_ALLOW_LAN=1) sart.
    # LAN yalniz C2_ALLOW_LAN=1 ile VE varsayilan/yer tutucu sifre degilse acilir.
    use_default_creds = bool(getattr(SystemState, "C2_USES_DEFAULT_CREDS", True))
    allow_lan = bool(getattr(SystemState, "C2_ALLOW_LAN", False))
    host = getattr(SystemState, "C2_HOST_FALLBACK", "127.0.0.1")
    if allow_lan and not use_default_creds:
        host = "0.0.0.0"
    elif allow_lan and use_default_creds:
        logger.error("[X] C2_ALLOW_LAN=1 ama varsayilan/yer tutucu sifre var: yalniz 127.0.0.1'de dinlenecek. .env ile guclu sifre belirleyin.")
    try:
        port = int(getattr(SystemState, "C2_PORT", 8000) or 8000)
    except Exception:
        port = 8000
    logger.info(f"[+] C2 Web Sunucusu Başlatılıyor: http://{host}:{port}")
    uvicorn.run(tactical_web_dashboard.app, host=host, port=port, log_level="warning")

# OPTİMİZASYON: Görüntü Kaydetme İşlemini Ana Döngüden Koparan Gölge Fonksiyon
def save_evidence_async(img_path, frame_copy, on_saved=None):
    try:
        d = os.path.dirname(img_path)
        if d and not os.path.exists(d):
            os.makedirs(d, exist_ok=True)
        cv2.imwrite(img_path, frame_copy)
    except Exception as e:
        logger.warning(f"Kanit yazilamadi ({img_path}): {e}")
        return
    if on_saved:  # foto diske yazildiktan sonra (Telegram'a gonderim)
        try:
            on_saved()
        except Exception:
            pass

def main():
    print(f"[+] OmniVision V{SystemState.VERSION} Başlatılıyor (Voice C2 Devrede)...")
    
    if not os.path.exists(SystemState.EVIDENCE_DIR):
        os.makedirs(SystemState.EVIDENCE_DIR)
    if not os.path.exists(SystemState.VIDEO_DIR):
        os.makedirs(SystemState.VIDEO_DIR)
        
    web_thread = threading.Thread(target=run_web_server, daemon=True)
    web_thread.start()
    
    try:
        try:
            engine = OmniEngine(source=0)
        except Exception as cam_err:
            # Kamera yoksa Video_Analiz'deki ilk videoya dus (saha/offline modu).
            logger.warning(f"Kamera acilamadi ({cam_err}). Video_Analiz taraniyor...")
            try:
                from omnivision.core.omni_engine import list_local_videos
                vids = list_local_videos()
            except Exception:
                vids = []
            if not vids:
                raise cam_err
            engine = OmniEngine(source=vids[0])
        # Panelden secilen son model (varsa) ile baslat; yuklenemezse varsayilana don.
        sel = load_selection()
        try:
            detector = OmniDetector(sel[0].id, sel[1]) if sel else OmniDetector()
        except Exception as model_err:
            logger.warning(f"Kayitli model yuklenemedi ({model_err}); varsayilan modele donuluyor.")
            detector = OmniDetector()
        model_manager = ModelManager(detector)
        ui = TacticalUI()
        db = OmniDatabase() 
        voice = OmniVoice() 
        lidar = OmniLidar()
        try:
            tactical_web_dashboard.set_engine_ref(engine, detector)
            tactical_web_dashboard.set_model_manager(model_manager)
        except Exception:
            pass
    except Exception as e:
        logger.error(f"Failed to initialize system components: {e}")
        return
    
    engine.start()
    voice.start()
    lidar.start()
    
    max_wait = 5  
    start_time = time.time()
    while engine.get_frame() is None and (time.time() - start_time) < max_wait:
        time.sleep(0.1)
    
    if engine.get_frame() is None:
        logger.error("Camera failed to provide frames after initialization")
        engine.stop()
        if 'db' in locals(): db.stop()
        if 'voice' in locals(): voice.stop()
        return

    window_name = "OmniVision: Tactical Intelligence"
    headless = os.getenv("HEADLESS", "0") == "1" or os.getenv("OMNIVISION_HEADLESS", "0") == "1"
    if not headless:
        try:
            cv2.namedWindow(window_name, cv2.WINDOW_NORMAL | cv2.WINDOW_FREERATIO)
            cv2.setWindowProperty(window_name, cv2.WND_PROP_FULLSCREEN, cv2.WINDOW_FULLSCREEN)
        except Exception as e:
            logger.warning(f"Fullscreen acilamadi, headless moda geciliyor: {e}")
            headless = True

    prev_time = time.time()
    last_log_state = {}
    LOG_STATE_TTL = 600.0
    LOG_STATE_MAX = 500
    last_final = None
    # Ayni kareyi iki kez isleme (duraklatma / kameradan hizli dongu): son sonucu yeniden kullan.
    last_fid = None
    last_processed = None
    last_inference_ms = 0.0
    last_new_time = None   # son YENI karenin zamani: gosterilen FPS = gercek kare hizi
    fps_ema = 0.0
    last_ui_time = 0.0
    # Cikarim ayri thread'de: goruntu/HUD cikarimi beklemez. OMNIVISION_SYNC=1 eski senkron davranisi geri getirir.
    pipeline = None if os.getenv("OMNIVISION_SYNC", "0") == "1" else InferencePipeline(detector)
    model_banner = ModelBanner()
    prof = StageProfiler(os.getenv("OMNIVISION_PROFILE", "0") == "1")
    # Alarm olay klibi (ffmpeg) + Telegram bildirimi. Ikisi de yoksa/ayarsizsa sessizce devre disi kalir.
    recorder = ClipRecorder(SystemState.CLIP_PRE_SEC, SystemState.CLIP_POST_SEC, SystemState.CLIP_FPS, SystemState.CLIP_WIDTH)
    notifier = TelegramNotifier()
    alarm_gate = AlarmGate(SystemState.NOTIFY_MIN_GAP_SEC)
    tactical_web_dashboard.set_notifier(notifier, recorder)
    logger.info("[*] Telegram bildirimi: " + ("hazir" if notifier.configured else "ayarsiz (.env: TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID)")
                + " | olay klibi: " + ("acik" if recorder.enabled else "kapali (ffmpeg yok)"))
    
    try:
        while True:
            loop_start = time.perf_counter()

            # Motor reconnect limitini asip durduysa hayalet kareyle donme, cik.
            try:
                engine_alive = bool(getattr(engine, "is_running", True))
            except Exception:
                engine_alive = True
            if not engine_alive and engine.get_frame() is None:
                logger.error("[X] Goruntu motoru durdu (reconnect limiti). Cikis yapiliyor.")
                break
            
            frame = engine.get_frame()
            # Motor durdu + frame yoksa ayni sekilde cik (sonsuz dongu olmasin).
            if frame is None and not engine_alive:
                logger.error("[X] Goruntu motoru durdu, gosterilecek kare yok.")
                break
            if frame is None:
                # Gecis/buffer aninda CPU'yu yakma; son iyi kareyi baglaniyor
                # overlay'iyle goster, hic kare yoksa kisa bekle.
                connecting = False
                try:
                    connecting = bool(engine.is_connecting())
                except Exception:
                    pass
                if last_final is not None and connecting:
                    try:
                        show = last_final.copy()
                        msg = "BAGLANIYOR..."
                        try:
                            pend = str(getattr(engine, "_pending_label", "") or "")[:40]
                            if pend:
                                msg = f"BAGLANIYOR: {pend}"
                        except Exception:
                            pass
                        cv2.putText(show, msg, (20, 40), cv2.FONT_HERSHEY_SIMPLEX, 0.9, (0, 255, 255), 2, cv2.LINE_AA)
                        tactical_web_dashboard.update_video_frame(show)
                        if not headless:
                            cv2.imshow(window_name, show)
                    except Exception:
                        pass
                    if not headless:
                        cv2.waitKey(30)
                    else:
                        time.sleep(0.03)
                else:
                    time.sleep(0.03)
                    if not headless:
                        cv2.waitKey(1)
                continue
                
            prof.begin()
            fid = getattr(engine, "frame_id", None)
            if fid is None:  # eski motor: kendi sayacimiz
                fid = (last_fid or 0) + 1
            new_frame = fid != last_fid
            threats = []
            now = time.time()
            if new_frame:
                if pipeline is not None:
                    pipeline.submit(frame, fid)
                    processed_frame = detector.draw(frame)
                    inference_ms = pipeline.infer_ms
                else:  # OMNIVISION_SYNC=1
                    t0 = time.perf_counter()
                    processed_frame, threats = detector.process(frame)
                    inference_ms = (time.perf_counter() - t0) * 1000
                last_fid, last_processed, last_inference_ms = fid, processed_frame, inference_ms
                recorder.push(processed_frame)  # klip halka tamponu (kutulu kare, HUD paneli yok)
                if last_new_time is not None and now > last_new_time:
                    inst = 1.0 / (now - last_new_time)
                    fps_ema = inst if fps_ema == 0.0 else 0.85 * fps_ema + 0.15 * inst
                last_new_time = now
            else:
                processed_frame, inference_ms = last_processed, last_inference_ms
            if pipeline is not None:
                threats = pipeline.pop_threats()
                inference_ms = pipeline.infer_ms
                SystemState.INFER_HZ = pipeline.infer_hz
            fps = fps_ema
            SystemState.CURRENT_FPS = fps
            prof.lap("cizim")

            # HUD/web/imshow yalniz yeni karede (ya da en az 100 ms'de bir): tekrar karede bos is yok.
            redraw = new_frame or last_final is None or (now - last_ui_time) >= 0.1
            if redraw:
                final_frame = ui.draw_dashboard(processed_frame, fps, engine, inference_ms)
                last_ui_time = now
            else:
                final_frame = last_final
            prof.lap("hud")

            curr_time = time.time()
            # TTL evict: uzun calismada last_log_state sissin diye periyodik temizle.
            if len(last_log_state) > LOG_STATE_MAX:
                try:
                    stale = [k for k, v in last_log_state.items() if (curr_time - v.get("time", 0)) > LOG_STATE_TTL]
                    for k in stale:
                        last_log_state.pop(k, None)
                    # Hala buyukse en eskileri at.
                    while len(last_log_state) > LOG_STATE_MAX:
                        oldest = min(last_log_state, key=lambda k: last_log_state[k].get("time", 0))
                        last_log_state.pop(oldest, None)
                except Exception:
                    pass
            for t in threats:
                obj_id = t['id']
                e_type = t['event_type']
                should_log = False
                prev = last_log_state.get(obj_id)
                
                if prev is None:
                    should_log = True
                else:
                    time_passed = curr_time - prev['time']
                    type_changed = e_type != prev['type']
                    
                    # STANDARD tekrar tekrar yazilmaz (log sismesi): yalniz ilk gorulme ve tur degisimi.
                    if type_changed or (time_passed >= SystemState.LOG_COOLDOWN and e_type != "STANDARD"):
                        should_log = True
                prev_snap = prev.get("snap") if prev else None
                snap_due = prev_snap is None or (curr_time - prev_snap) >= SystemState.ALARM_SNAPSHOT_INTERVAL
                        
                if should_log:
                    img_path = ""
                    if e_type == "ALARM" and snap_due:
                        timestamp_str = time.strftime("%Y%m%d_%H%M%S")
                        img_filename = f"ALARM_obj{obj_id}_{timestamp_str}.jpg"
                        img_path = os.path.join(SystemState.EVIDENCE_DIR, img_filename)
                        # Queue doluysa orphan JPG birakma: once DB'ye sor, kabul edilirse yaz.
                        clip_path = img_path[:-4] + ".mp4" if recorder.enabled else ""
                        accepted = db.log_threat(
                            object_id=obj_id, label=t['label'], event_type=e_type,
                            duration_sec=t['duration_sec'], confidence=t['confidence'],
                            bbox=t['bbox'], image_path=img_path, session=SystemState.TRACK_SESSION,
                            clip_path=clip_path
                        )
                        if accepted:
                            prev_snap = curr_time
                            SystemState.ALARM_EVENT_COUNT += 1
                            SystemState.LAST_ALARM = {"ts": curr_time, "label": t['label'],
                                                      "image": img_filename, "id": obj_id}
                            caption = (f"🚨 ALARM — {t['label']} #{obj_id}\n{time.strftime('%d.%m.%Y %H:%M:%S')}\n"
                                       f"Kaynak: {engine.get_source_label()}")
                            # Telegram: genel bekleme (spam onleme). Kayit ve klip yine HER alarm icin tutulur.
                            notify_now = notifier.active and alarm_gate.allow()
                            try:
                                threading.Thread(
                                    target=save_evidence_async,
                                    args=(img_path, final_frame.copy(),
                                          (lambda p=img_path, c=caption: notifier.send_photo(p, c)) if notify_now else None),
                                    daemon=True).start()
                            except Exception:
                                pass
                            if clip_path:  # alarmdan once/sonra birkac sn; hazir olunca (bildirim aciksa) Telegram'a video
                                recorder.trigger(clip_path, on_done=(lambda p, c=caption: notifier.send_video(p, c + "\n(klip)") if p else None) if notify_now else None)
                        else:
                            img_path = ""
                        last_log_state[obj_id] = {"time": curr_time, "type": e_type, "snap": prev_snap}
                    else:
                        db.log_threat(
                            object_id=obj_id, label=t['label'], event_type=e_type,
                            duration_sec=t['duration_sec'], confidence=t['confidence'],
                            bbox=t['bbox'], image_path=img_path, session=SystemState.TRACK_SESSION
                        )
                        last_log_state[obj_id] = {"time": curr_time, "type": e_type, "snap": prev_snap}

            prof.lap("log")
            if redraw:
                tactical_web_dashboard.update_video_frame(final_frame)
                prof.lap("web")
                if not headless:
                    cv2.imshow(window_name, final_frame)
                last_final = final_frame
                prof.lap("imshow")
            if headless:
                key = 255  # headless'ta klavye yok
            else:
                key = cv2.waitKey(1) & 0xFF
            prof.lap("tus")
            if key == ord('q'): break
            elif key == ord('d'): SystemState.SHOW_DASHBOARD = not SystemState.SHOW_DASHBOARD
            elif key == ord('t'): SystemState.TRACKING_ACTIVE = not SystemState.TRACKING_ACTIVE
            elif key == ord('v'): 
                SystemState.VOICE_COMMANDS_ACTIVE = not SystemState.VOICE_COMMANDS_ACTIVE
                if SystemState.VOICE_COMMANDS_ACTIVE:
                    if 'voice' in locals() and voice.is_ready():
                        voice.play_feedback("listening.mp3")
                    else:
                        print("[X] Sesli komut motoru hazır değil (PyAudio/Whisper modelini kontrol edin).")
                        if 'voice' in locals(): voice.play_feedback("error.mp3")
            elif key == ord('p'): SystemState.SHOW_PERFORMANCE = not SystemState.SHOW_PERFORMANCE
            elif key == ord('a'): 
                SystemState.ALARM_MODE = not SystemState.ALARM_MODE
                print(f"[*] RADAR DURUMU: {'AKTİF' if SystemState.ALARM_MODE else 'PASİF'}")
            elif key == ord('s'):
                # Tk servis thread'ine kuyruklanir, video dongusu bloklanmaz.
                try:
                    open_target_menu()
                except Exception as e:
                    print(f"[X] Hedef menus acilamadi: {e}")
            elif key == ord('m') or key == ord('M'):
                # [M] Model menusu (Tk servis thread'ine kuyruklanir; yukleme arka planda).
                try:
                    open_model_menu(model_manager)
                except Exception as e:
                    print(f"[X] Model menusu acilamadi: {e}")
            elif key == ord('c') or key == ord('C'):
                # [C] Goruntu kaynagi menusu: kamera / Video_Analiz / RTSP / YouTube.
                try:
                    open_media_menu(engine, detector)
                except Exception as e:
                    print(f"[X] Medya menus acilamadi: {e}")
            elif key == ord(' '):
                # Space: duraklat/devam (video + canli).
                try:
                    paused = engine.toggle_pause()
                    print(f"[*] OYNATMA: {'DURAKLATILDI' if engine.is_paused() else 'DEVAM'}")
                except Exception as e:
                    print(f"[X] Pause hatasi: {e}")
            elif key == ord(','):
                # , : -5 sn (sadece seekable: video / indirilmis YT-VOD).
                if not engine.seek(-5):
                    print("[!] Geri sarma bu kaynakta yok (canli).")
            elif key == ord('.'):
                # . : +5 sn (sadece seekable).
                if not engine.seek(5):
                    print("[!] Ileri sarma bu kaynakta yok (canli).")
            elif key == ord('z'):
                SystemState.POLYGON_ZONES_ACTIVE = not SystemState.POLYGON_ZONES_ACTIVE
                print(f"[*] SANAL ÇİT: {'AKTİF' if SystemState.POLYGON_ZONES_ACTIVE else 'PASİF'}")
            elif key == ord('l'):
                SystemState.LIDAR_ACTIVE = not SystemState.LIDAR_ACTIVE
                print(f"[*] LiDAR/SONAR: {'AKTİF' if SystemState.LIDAR_ACTIVE else 'PASİF'}")
            elif key == ord('h') or key == ord('H'):
                SystemState.DEBUG_MODE = not SystemState.DEBUG_MODE
                print(f"[*] DEBUG MOD: {'AKTİF' if SystemState.DEBUG_MODE else 'PASİF'}")

            # Yeni kare gelene kadar uyu (en fazla 20 ms): bos donmez, yeni kare gecikmeden alinir.
            if hasattr(engine, "wait_for_frame"):
                engine.wait_for_frame(last_fid, 0.02)
            else:
                time.sleep(0.005)
            if model_manager is not None:
                SystemState.MODEL_BANNER = model_banner.update(model_manager.state())
            prof.lap("bekle")
            line = prof.frame(1 if new_frame else 0)
            if line:
                if pipeline is not None:
                    line += f" | cikarim={pipeline.infer_ms:.0f}ms {pipeline.infer_hz:.1f}/sn atlanan={pipeline.frames_skipped}"
                logger.info(line)

    except KeyboardInterrupt:
        print("[!] Kullanıcı tarafından durduruldu.")
    except Exception as e:
        logger.error(f"Unexpected error in main loop: {e}")
    finally:
        if pipeline is not None:
            pipeline.stop()
        recorder.stop()
        notifier.stop()
        # Tk servis thread'ini once graceful kapat (daemon abort -> Tcl_AsyncDelete olmasin).
        try:
            tk_policy.shutdown(timeout=3.0)
        except Exception:
            pass
        if 'engine' in locals(): engine.stop()
        if 'db' in locals(): db.stop()
        if 'voice' in locals(): voice.stop()
        if 'lidar' in locals(): lidar.stop()
        try:
            cv2.destroyAllWindows()
        except Exception:
            pass

if __name__ == "__main__":
    main()