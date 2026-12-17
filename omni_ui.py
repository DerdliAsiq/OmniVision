import cv2
import psutil
import numpy as np
import time
import threading
import os
import logging
from datetime import datetime

# YENİ NESİL SES MOTORU (Windows Uyumlu)
os.environ['PYGAME_HIDE_SUPPORT_PROMPT'] = "hide"
try:
    import pygame
except ImportError:
    pygame = None

try:
    from config import SystemState
except ImportError:
    pass

class TacticalUI:
    def __init__(self):
        self.font = cv2.FONT_HERSHEY_SIMPLEX
        self.alert_font = cv2.FONT_HERSHEY_DUPLEX
        self.panel_width = 380
        try:
            from config import SystemState as _SS
            self.alarm_file = os.path.join(str(_SS.BASE_DIR), "alarm.mp3")
        except Exception:
            self.alarm_file = "alarm.mp3"
        
        self.CLR_BG = (18, 18, 18)
        self.CLR_ACCENT = (255, 191, 0)
        self.CLR_NEON_G = (120, 255, 0)
        self.CLR_NEON_R = (60, 60, 255)
        self.CLR_TEXT = (230, 230, 230)
        self.CLR_SUBTEXT = (150, 150, 150)
        self.CLR_BORDER = (50, 50, 50)
        
        self.start_time = time.time()
        self.pulse_val = 0
        self.scan_line_y = 0
        self.static_canvas = None
        self.last_dim = None
        self.last_alarm_time = 0.0
        self.alarm_cooldown = 2.0
        
        # --- PYGAME SES BAŞLATMA ---
        try:
            pygame.mixer.init()
            if os.path.exists(self.alarm_file):
                self.alarm_sound = pygame.mixer.Sound(self.alarm_file)
                self.alarm_sound.set_volume(0.8)
            else:
                self.alarm_sound = None
                logging.warning(f"[{self.alarm_file}] bulunamadı!")
        except Exception as e:
            logging.error(f"Ses motoru başlatılamadı: {e}")
            self.alarm_sound = None

    def _play_alarm_sound(self):        
        if self.alarm_sound:
            self.alarm_sound.play()
        else:
            print("\a", end="", flush=True)

    def _build_static_canvas(self, h, w):
        canvas = np.zeros((h, w + self.panel_width, 3), dtype=np.uint8)
        panel_x = w
        cv2.rectangle(canvas, (panel_x, 0), (panel_x + self.panel_width, h), (12, 12, 12), -1)
        cv2.line(canvas, (panel_x, 0), (panel_x, h), (40, 40, 40), 1)

        def draw_glass(y, height, title):
            x = panel_x + 15
            cv2.rectangle(canvas, (x, y), (x + self.panel_width - 30, y + height), self.CLR_BG, -1)
            cv2.rectangle(canvas, (x, y), (x + self.panel_width - 30, y + height), self.CLR_BORDER, 1)
            l = 15
            cv2.line(canvas, (x, y), (x + l, y), self.CLR_ACCENT, 2)
            cv2.line(canvas, (x, y), (x, y + l), self.CLR_ACCENT, 2)
            cv2.line(canvas, (x + self.panel_width - 30, y + height), (x + self.panel_width - 30 - l, y + height), self.CLR_ACCENT, 2)
            cv2.line(canvas, (x + self.panel_width - 30, y + height), (x + self.panel_width - 30, y + height - l), self.CLR_ACCENT, 2)
            cv2.putText(canvas, title, (x + 10, y - 8), self.font, 0.45, self.CLR_ACCENT, 1, cv2.LINE_AA)

        draw_glass(115, 110, "TARGET ACQUISITION")
        draw_glass(265, 140, "SYSTEM MODULES")
        if SystemState.SHOW_PERFORMANCE:
            draw_glass(405, 150, "DIAGNOSTICS")

        footer_h = 45
        cv2.rectangle(canvas, (0, h - footer_h), (w + self.panel_width, h), (10, 10, 10), -1)
        cv2.line(canvas, (0, h - footer_h), (w + self.panel_width, h - footer_h), (40, 40, 40), 1)
        controls = "[Q] ABORT | [S] TARGETS | [C] MEDIA | [Space] PAUSE | [,/.] SEEK | [A] ALARM | [D] HUD | [T] TRACK | [V] VOICE | [Z] ZONE | [L] LiDAR | [H] DEBUG"
        ts = cv2.getTextSize(controls, self.font, 0.4, 1)[0]
        cv2.putText(canvas, controls, ((w + self.panel_width - ts[0]) // 2, h - 18), self.font, 0.4, self.CLR_SUBTEXT, 1, cv2.LINE_AA)

        return canvas

    def draw_dashboard(self, frame, fps, engine=None, inference_ms=0):
        # Engine'in paylasilan frame'ini mutate etme: kopya uzerinde calis.
        try:
            frame = frame.copy()
        except Exception:
            pass
        h, w = frame.shape[:2]
        elapsed = time.time() - self.start_time
        self.pulse_val = (np.sin(elapsed * 5) + 1) / 2 

        now = time.time()
        if SystemState.IS_THREAT_DETECTED and (now - self.last_alarm_time) >= self.alarm_cooldown:
            self.last_alarm_time = now
            threading.Thread(target=self._play_alarm_sound, daemon=True).start()
            alpha = self.pulse_val * 0.4
            overlay = frame.copy()
            cv2.rectangle(overlay, (0, 0), (w, h), self.CLR_NEON_R, 15)
            cv2.addWeighted(overlay, alpha, frame, 1 - alpha, 0, frame)
            
            warn_msg = "!! CRITICAL THREAT DETECTED !!"
            ts = cv2.getTextSize(warn_msg, self.alert_font, 1.0, 2)[0]
            tx, ty = (w - ts[0]) // 2, 80
            cv2.rectangle(frame, (tx-20, ty-45), (tx+ts[0]+20, ty+20), (0,0,180), -1)
            cv2.putText(frame, warn_msg, (tx, ty), self.alert_font, 1.0, (255,255,255), 2, cv2.LINE_AA)

        cv2.putText(frame, f"{int(fps)} FPS", (w - 95, 25), self.font, 0.5, (0, 255, 0), 1, cv2.LINE_AA)
        try:
            src_label = engine.get_source_label() if engine is not None and hasattr(engine, "get_source_label") else ""
        except Exception:
            src_label = ""
        if not src_label:
            try:
                src_label = str(SystemState.CURRENT_SOURCE_LABEL)
            except Exception:
                src_label = ""
        if src_label:
            if len(src_label) > 42:
                src_label = src_label[:39] + "..."
            cv2.putText(frame, f"SRC: {src_label}", (10, 45), self.font, 0.5, (0, 255, 255), 1, cv2.LINE_AA)
        # Baglanti durumu: async geciste son iyi frame + banner (donma yerine bilgi).
        try:
            connecting = bool(getattr(SystemState, "CONNECTING", False))
            connecting_label = str(getattr(SystemState, "CONNECTING_LABEL", "") or "")[:40]
        except Exception:
            connecting = False
            connecting_label = ""
        if connecting:
            msg = f"BAGLANIYOR: {connecting_label}" if connecting_label else "BAGLANIYOR..."
            ts = cv2.getTextSize(msg, self.font, 0.7, 2)[0]
            tx, ty = (w - ts[0]) // 2, 110
            cv2.rectangle(frame, (tx - 15, ty - 32), (tx + ts[0] + 15, ty + 12), (0, 0, 0), -1)
            cv2.putText(frame, msg, (tx, ty), self.font, 0.7, (0, 255, 255), 2, cv2.LINE_AA)
        # Playback durumu: pause rozeti + seekable pozisyon.
        try:
            paused = bool(SystemState.PLAY_PAUSED)
            seekable = bool(getattr(SystemState, "SEEKABLE", False))
        except Exception:
            paused = False
            seekable = False
        if paused:
            cv2.putText(frame, "|| PAUSED (Space)", (10, 68), self.font, 0.55, (0, 255, 255), 2, cv2.LINE_AA)
        elif seekable:
            try:
                pos = float(getattr(SystemState, "PLAY_POS_SEC", 0.0))
                dur = float(getattr(SystemState, "PLAY_DUR_SEC", 0.0))
                if dur > 0:
                    cv2.putText(frame, f"{pos:.0f}/{dur:.0f}s [,/.]", (10, 68), self.font, 0.5, (180, 180, 180), 1, cv2.LINE_AA)
            except Exception:
                pass
        if SystemState.DEBUG_MODE:
            cv2.putText(frame, "DEBUG", (10, 25), self.font, 0.5, (0, 255, 255), 1, cv2.LINE_AA)

        if not SystemState.SHOW_DASHBOARD:
            return frame

        cache_key = (h, w, bool(SystemState.SHOW_PERFORMANCE))
        if self.static_canvas is None or self.last_dim != cache_key:
            self.static_canvas = self._build_static_canvas(h, w)
            self.last_dim = cache_key

        canvas = self.static_canvas.copy()
        canvas[0:h, 0:w] = frame
        
        panel_x = w
        x_off = panel_x + 25
        
        cv2.putText(canvas, "OMNIVISION", (x_off, 35), self.font, 0.75, self.CLR_ACCENT, 2, cv2.LINE_AA)
        try:
            _ver = str(SystemState.VERSION)
        except Exception:
            _ver = "2.0"
        cv2.putText(canvas, f"TACTICAL OS v{_ver}", (x_off + 155, 35), self.font, 0.4, self.CLR_SUBTEXT, 1, cv2.LINE_AA)
        cv2.putText(canvas, datetime.now().strftime("%Y-%m-%d  %H:%M:%S"), (x_off, 65), self.font, 0.4, self.CLR_SUBTEXT, 1, cv2.LINE_AA)
        
        targets = ", ".join(SystemState.ACTIVE_TARGET_NAMES) if SystemState.ACTIVE_TARGET_NAMES else "CLEAR"
        if len(targets) > 28: targets = targets[:25] + "..."
        t_color = self.CLR_NEON_R if SystemState.ACTIVE_TARGET_NAMES else self.CLR_NEON_G
        cv2.putText(canvas, "ACTIVE SCAN:", (x_off, 150), self.font, 0.45, self.CLR_SUBTEXT, 1, cv2.LINE_AA)
        cv2.putText(canvas, targets, (x_off + 110, 150), self.font, 0.45, t_color, 1, cv2.LINE_AA)
        
        radar_st = "ENGAGED" if SystemState.ALARM_MODE else "STANDBY"
        radar_clr = self.CLR_ACCENT if SystemState.ALARM_MODE else self.CLR_SUBTEXT
        cv2.putText(canvas, "RADAR MODE:", (x_off, 185), self.font, 0.45, self.CLR_SUBTEXT, 1, cv2.LINE_AA)
        cv2.putText(canvas, f"[{radar_st}]", (x_off + 110, 185), self.font, 0.45, radar_clr, 2, cv2.LINE_AA)

        def draw_led(x, y, label, active):
            color = self.CLR_NEON_G if active else (80, 80, 80)
            if active:
                cv2.circle(canvas, (x, y), 6, color, -1, cv2.LINE_AA)
                cv2.circle(canvas, (x, y), 9, color, 1, cv2.LINE_AA)
            else:
                cv2.circle(canvas, (x, y), 5, color, -1, cv2.LINE_AA)
            cv2.putText(canvas, label, (x + 20, y + 5), self.font, 0.45, self.CLR_TEXT, 1, cv2.LINE_AA)
            cv2.putText(canvas, "ONLINE" if active else "OFFLINE", (x + 180, y + 5), self.font, 0.4, color, 1, cv2.LINE_AA)

        draw_led(x_off + 5, 300, "Tracking (T)", SystemState.TRACKING_ACTIVE)
        draw_led(x_off + 5, 335, "Voice C2 (V)", SystemState.VOICE_COMMANDS_ACTIVE)
        draw_led(x_off + 5, 370, "PolyZone (Z)", SystemState.POLYGON_ZONES_ACTIVE)

        if SystemState.LIDAR_ACTIVE:
            dist = SystemState.LIDAR_DISTANCE
            if dist is not None:
                dist_color = self.CLR_NEON_G if dist > 100 else (0, 255, 255) if dist > 50 else self.CLR_NEON_R
                cv2.putText(canvas, f"LiDAR: {dist}cm" + (" [SIM]" if getattr(SystemState, "LIDAR_SIMULATED", False) else ""), (x_off + 5, 400), self.font, 0.5, dist_color, 1, cv2.LINE_AA)
                bar_len = min(int(dist / 200 * 240), 240)
                cv2.rectangle(canvas, (x_off + 5, 407), (x_off + 5 + 240, 415), (40, 40, 40), -1)
                cv2.rectangle(canvas, (x_off + 5, 407), (x_off + 5 + bar_len, 415), dist_color, -1)

        if SystemState.SHOW_PERFORMANCE:
            cv2.putText(canvas, f"ENGINE FPS: {int(fps)}", (x_off, 440), self.font, 0.45, self.CLR_NEON_G, 1, cv2.LINE_AA)
            def draw_bar(y_pos, label, val, clr):
                try:
                    v = max(0.0, min(100.0, float(val)))
                except Exception:
                    v = 0.0
                cv2.putText(canvas, label, (x_off, y_pos - 10), self.font, 0.4, self.CLR_SUBTEXT, 1, cv2.LINE_AA)
                cv2.rectangle(canvas, (x_off, y_pos), (x_off + 240, y_pos + 8), (40, 40, 40), -1)
                cv2.rectangle(canvas, (x_off, y_pos), (x_off + int((v/100)*240), y_pos + 8), clr, -1)
                cv2.putText(canvas, f"{int(v)}%", (x_off + 250, y_pos + 8), self.font, 0.4, clr, 1, cv2.LINE_AA)
            
            try:
                cpu_v = psutil.cpu_percent(interval=None)
            except Exception:
                cpu_v = 0.0
            try:
                mem_v = psutil.virtual_memory().percent
            except Exception:
                mem_v = 0.0
            draw_bar(485, "CPU LOAD", cpu_v, self.CLR_ACCENT)
            draw_bar(530, "MEMORY", mem_v, self.CLR_NEON_G)

        if SystemState.DEBUG_MODE:
            read_ms = engine.frame_read_time if engine else 0
            drop_cnt = engine.drop_count if engine else 0
            lines = [
                f"FPS: {int(fps)}",
                f"INF: {inference_ms:.0f}ms",
                f"READ: {read_ms:.0f}ms",
                f"THR: {len(SystemState.ACTIVE_TARGET_IDS)}",
                f"ZONE: {len(SystemState.ZONE_VIOLATIONS)}",
                f"LIDAR: {SystemState.LIDAR_DISTANCE or '-'}cm" + (" [SIM]" if getattr(SystemState, "LIDAR_SIMULATED", False) else ""),
                f"DROP: {drop_cnt}",
                f"VRAM: N/A",
            ]
            dx, dy = x_off + 5, 445
            for li, line in enumerate(lines):
                cv2.putText(canvas, line, (dx, dy + li * 18), self.font, 0.4, (0, 255, 255), 1, cv2.LINE_AA)

        self.scan_line_y = (self.scan_line_y + 4) % h
        overlay = canvas.copy()
        cv2.line(overlay, (0, self.scan_line_y), (w, self.scan_line_y), self.CLR_ACCENT, 1)
        cv2.addWeighted(overlay, 0.1, canvas, 0.9, 0, canvas)

        return canvas