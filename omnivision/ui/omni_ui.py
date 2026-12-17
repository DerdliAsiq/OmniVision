"""OpenCV penceresi icin taktik HUD.

Tum cizim Pillow ile yapilir (Turkce karakterler icin). Yerlesim kare yuksekligine gore
olceklenir ve akar (sabit piksel koordinati yok): 480p'de de 1080p'de de tasmaz.
Palet theme.py'den gelir (web paneli ve Tk ile ayni).
"""
import logging
import math
import os
import threading
import time
from datetime import datetime

import numpy as np
import psutil
from PIL import Image, ImageDraw

# YENİ NESİL SES MOTORU (Windows Uyumlu)
os.environ['PYGAME_HIDE_SUPPORT_PROMPT'] = "hide"
try:
    import pygame
except ImportError:
    pygame = None

from omnivision.config import SystemState
from omnivision.ui.theme import PALETTE as P, BGR
from omnivision.ui.hud_text import get_font, text_width, wrap_text, fit_text

ALARM_HOLD_SEC = 1.5  # son tehditten sonra alarm bandi bu kadar ekranda kalir (titreme olmasin)

HOTKEYS = [("S", "Hedef"), ("C", "Kaynak"), ("Boşluk", "Duraklat"), (", .", "±5 sn"),
           ("A", "Alarm"), ("D", "HUD"), ("T", "Takip"), ("V", "Ses"),
           ("Z", "Çit"), ("L", "LiDAR"), ("H", "Hata ay."), ("P", "Tanı"), ("Q", "Çıkış")]


def _scale(h):
    """Yukseklige gore olcek: 720p = 1.0, alt/ust sinirli."""
    return max(0.75, min(1.6, h / 720.0))


def _rgba(hex_color, alpha):
    h = hex_color.lstrip("#")
    return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16), int(alpha))


def _mmss(sec):
    sec = max(0, int(sec))
    return f"{sec // 60:02d}:{sec % 60:02d}"


def _blit_region(frame, x0, y0, x1, y1, draw_fn):
    """frame[y0:y1, x0:x1] bolgesini PIL'e al, draw_fn(draw, w, h) ile ciz, BGR olarak geri yaz.
    Tum kareyi donusturmemek icin yalniz kucuk bolge islenir."""
    crop = frame[y0:y1, x0:x1]
    if crop.size == 0:
        return
    im = Image.fromarray(np.ascontiguousarray(crop[:, :, ::-1]))
    draw_fn(ImageDraw.Draw(im, "RGBA"), x1 - x0, y1 - y0)
    crop[:] = np.asarray(im)[:, :, ::-1]


class TacticalUI:
    def __init__(self):
        try:
            self.alarm_file = os.path.join(str(SystemState.BASE_DIR), "alarm.mp3")
        except Exception:
            self.alarm_file = "alarm.mp3"

        self.last_alarm_time = 0.0
        self.alarm_cooldown = 2.0
        self.alarm_until = 0.0
        self._panel_key = None   # sag panel yalniz gorunen bir sey degisince yeniden cizilir
        self._panel_img = None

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

    # ------------------------------------------------------------------ ana giris
    def draw_dashboard(self, frame, fps, engine=None, inference_ms=0):
        # Girdi kareyi DEGISTIRME (engine/dedektor ile paylasilir). Tek kopya: cikis tuvaline.
        h, w = frame.shape[:2]
        s = _scale(h)
        now = time.time()

        if SystemState.IS_THREAT_DETECTED:
            self.alarm_until = now + ALARM_HOLD_SEC
            if (now - self.last_alarm_time) >= self.alarm_cooldown:
                self.last_alarm_time = now
                threading.Thread(target=self._play_alarm_sound, daemon=True).start()
        alarm_active = now < self.alarm_until

        if not SystemState.SHOW_DASHBOARD:
            out = frame.copy()
            self._draw_video_overlays(out, w, h, s, fps, engine, alarm_active, now)
            return out
        # Kareyi dogrudan genis tuvale kopyala (eskiden: kopya + hstack = 2 buyuk kopya).
        pw = int(round(360 * s))
        canvas = np.empty((h, w + pw, 3), dtype=np.uint8)
        view = canvas[:, :w]
        view[:] = frame
        self._draw_video_overlays(view, w, h, s, fps, engine, alarm_active, now)
        canvas[:, w:] = self._panel(h, s, fps, engine, inference_ms)
        return canvas

    def _panel(self, h, s, fps, engine, inference_ms):
        """Sag panel: PIL ile cizmek ~10+ ms; icerik cogu karede ayni (saat/CPU saniyede bir degisir).
        Gorunen degerler (yuvarlanmis) degismedikce onceki goruntu yeniden kullanilir."""
        SS = SystemState
        key = (h, int(fps), int(inference_ms), int(getattr(SS, "INFER_HZ", 0.0) or 0), int(time.time()),
               bool(SS.ALARM_MODE), tuple(SS.ACTIVE_TARGET_NAMES), bool(SS.TRACKING_ACTIVE),
               bool(SS.VOICE_COMMANDS_ACTIVE), bool(SS.POLYGON_ZONES_ACTIVE), bool(SS.LIDAR_ACTIVE),
               SS.LIDAR_DISTANCE, bool(getattr(SS, "LIDAR_SIMULATED", False)), bool(SS.SHOW_PERFORMANCE),
               bool(SS.DEBUG_MODE), len(SS.ZONE_VIOLATIONS), int(getattr(engine, "frame_read_time", 0) or 0),
               int(getattr(engine, "drop_count", 0) or 0))
        if key != self._panel_key or self._panel_img is None:
            self._panel_img = self._render_panel(h, s, fps, engine, inference_ms)
            self._panel_key = key
        return self._panel_img

    # ------------------------------------------------------------ video ustu katman
    def _source_label(self, engine):
        try:
            if engine is not None and hasattr(engine, "get_source_label"):
                lbl = engine.get_source_label()
                if lbl:
                    return str(lbl)
        except Exception:
            pass
        return str(getattr(SystemState, "CURRENT_SOURCE_LABEL", "") or "")

    def _draw_video_overlays(self, frame, w, h, s, fps, engine, alarm_active, now):
        px = lambda v: int(round(v * s))

        if alarm_active:  # nabiz atan kirmizi cerceve
            a = 0.30 + 0.35 * (math.sin(now * 8.0) + 1.0) / 2.0
            red = np.array(BGR["danger"], dtype=np.float32)
            b = max(3, px(6))
            for strip in (frame[:b, :], frame[-b:, :], frame[:, :b], frame[:, -b:]):
                strip[:] = (strip * (1.0 - a) + red * a).astype(np.uint8)

        # --- chip satirlari (sol ust)
        lines = []
        label = self._source_label(engine)
        if label:
            lines.append((label, P["accent"]))
        connecting = bool(getattr(SystemState, "CONNECTING", False))
        pending = str(getattr(SystemState, "CONNECTING_LABEL", "") or "")
        paused = bool(getattr(SystemState, "PLAY_PAUSED", False))
        seekable = bool(getattr(SystemState, "SEEKABLE", False))
        if connecting:
            lines.append((f"Bağlanıyor: {pending}" if pending else "Bağlanıyor…", P["warning"]))
        elif paused:
            lines.append(("DURAKLATILDI  (Boşluk)", P["warning"]))
        elif seekable:
            dur = float(getattr(SystemState, "PLAY_DUR_SEC", 0.0) or 0.0)
            if dur > 0:
                lines.append((f"{_mmss(getattr(SystemState, 'PLAY_POS_SEC', 0.0))} / {_mmss(dur)}", P["muted"]))
        else:
            lines.append(("CANLI", P["success"]))
        if SystemState.DEBUG_MODE:
            lines.append(("HATA AYIKLAMA AÇIK", P["muted"]))
        mb = getattr(SystemState, "MODEL_BANNER", None)
        if mb:
            lines.append((mb[0], P.get(mb[1], P["muted"])))

        banners = []
        if alarm_active:
            banners.append(("ALARM  —  HEDEF TESPİT EDİLDİ", "#ffffff", _rgba(P["danger"], 225)))
        if connecting:
            banners.append((f"BAĞLANIYOR: {pending}" if pending else "BAĞLANIYOR…", P["bg_void"], _rgba(P["warning"], 235)))

        f_chip = get_font("sans", px(15))
        f_ban = get_font("sans_bold", px(19))
        f_fps = get_font("mono", px(14))
        pad, lh, gap = px(8), px(21), px(6)
        max_chip_w = int(w * 0.55)
        chip_w = 0
        if lines:
            lines = [(fit_text(t, f_chip, max_chip_w - 2 * pad), c) for t, c in lines]
            chip_w = max(text_width(t, f_chip) for t, _ in lines) + 2 * pad
        chip_h = len(lines) * lh + 2 * pad if lines else 0
        ban_h = px(36)
        fps_txt = f"{int(fps)} FPS"
        fps_col = P["success"] if fps >= 15 else P["warning"] if fps >= 8 else P["danger"]
        fps_w = text_width(fps_txt, f_fps) + 2 * pad
        ban_ws = [text_width(t, f_ban) + 2 * px(18) for t, _, _ in banners]
        widest = max(ban_ws, default=0)
        bx_widest = (w - widest) // 2
        # Banner chip veya FPS ile yatayda cakisirsa chip'in altina insin.
        overlap = bool(lines) and bool(banners) and (
            bx_widest < px(10) + chip_w + px(8) or bx_widest + widest > w - px(10) - fps_w - px(8))
        top = px(10)
        ban_y0 = top + chip_h + gap if overlap else top
        n = len(banners)
        band_h = min(h, max(top + max(chip_h, px(30)), ban_y0 + n * (ban_h + gap)) + px(8))

        def draw(d, bw, bh):
            if lines:
                d.rounded_rectangle((px(10), top, px(10) + chip_w, top + chip_h), radius=px(6),
                                    fill=_rgba(P["bg_void"], 190), outline=P["border"])
                for i, (t, c) in enumerate(lines):
                    d.text((px(10) + pad, top + pad + i * lh), t, font=f_chip, fill=c)
            d.rounded_rectangle((bw - px(10) - fps_w, top, bw - px(10), top + px(30)), radius=px(6),
                                fill=_rgba(P["bg_void"], 190), outline=P["border"])
            d.text((bw - px(10) - fps_w + pad, top + px(6)), fps_txt, font=f_fps, fill=fps_col)
            yy = ban_y0
            for (text, fg, bg), tw in zip(banners, ban_ws):
                bx = (bw - tw) // 2
                d.rounded_rectangle((bx, yy, bx + tw, yy + ban_h), radius=px(6), fill=bg)
                d.text((bx + px(18), yy + px(6)), text, font=f_ban, fill=fg)
                yy += ban_h + gap

        _blit_region(frame, 0, 0, w, band_h, draw)

    # ------------------------------------------------------------------ sag panel
    def _render_panel(self, h, s, fps, engine, inference_ms):
        px = lambda v: int(round(v * s))
        pw = px(360)
        im = Image.new("RGB", (pw, h), P["bg_void"])
        d = ImageDraw.Draw(im, "RGBA")
        m = px(14)
        iw = pw - 2 * m
        row_h = px(24)
        card_pad = px(10)
        head_h = px(26)

        f_title = get_font("sans_bold", px(24))
        f_h = get_font("mono", px(11))
        f_b = get_font("sans", px(15))
        f_bb = get_font("sans_bold", px(15))
        f_m = get_font("mono", px(13))

        state = {"y": m}

        def card(title, body_h):
            """Kart cercevesi ciz, govde baslangic y'sini don."""
            y0 = state["y"]
            d.rounded_rectangle((m, y0, pw - m, y0 + head_h + body_h + card_pad), radius=px(6),
                                fill=P["panel"], outline=P["border"])
            d.text((m + card_pad, y0 + px(7)), title, font=f_h, fill=P["muted"])
            state["y"] = y0 + head_h + body_h + card_pad + px(10)
            return y0 + head_h

        def led_row(y, label, value, on, value_color=None):
            cx, cy = m + card_pad + px(5), y + row_h // 2
            r = px(5)
            if on:
                d.ellipse((cx - r - 3, cy - r - 3, cx + r + 3, cy + r + 3), outline=_rgba(P["success"], 110))
                d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=P["success"])
            else:
                d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=P["off"])
            d.text((m + card_pad + px(18), y + px(2)), label, font=f_b, fill=P["text"] if on else P["muted"])
            vc = value_color or (P["accent"] if on else P["muted"])
            d.text((pw - m - card_pad - text_width(value, f_m), y + px(4)), value, font=f_m, fill=vc)

        def kv_row(y, label, value, value_color=None):
            d.text((m + card_pad, y + px(2)), label, font=f_b, fill=P["muted"])
            d.text((pw - m - card_pad - text_width(value, f_m), y + px(4)), value, font=f_m, fill=value_color or P["text"])

        def bar_row(y, label, pct):
            pct = max(0.0, min(100.0, float(pct)))
            color = P["danger"] if pct >= 85 else P["warning"] if pct >= 70 else P["accent"]
            d.text((m + card_pad, y), label, font=f_b, fill=P["muted"])
            val = f"{int(pct)}%"
            d.text((pw - m - card_pad - text_width(val, f_m), y + px(2)), val, font=f_m, fill=color)
            bx0, bx1, by = m + card_pad, pw - m - card_pad, y + px(22)
            d.rounded_rectangle((bx0, by, bx1, by + px(6)), radius=px(3), fill=P["off"])
            if pct > 0:
                d.rounded_rectangle((bx0, by, bx0 + int((bx1 - bx0) * pct / 100.0), by + px(6)), radius=px(3), fill=color)

        # --- baslik
        d.text((m, state["y"]), "OMNIVISION", font=f_title, fill=P["accent"])
        ver = f"v{getattr(SystemState, 'VERSION', '')}"
        d.text((pw - m - text_width(ver, f_m), state["y"] + px(10)), ver, font=f_m, fill=P["muted"])
        state["y"] += px(32)
        d.text((m, state["y"]), datetime.now().strftime("%d.%m.%Y  %H:%M:%S"), font=f_m, fill=P["muted"])
        state["y"] += px(26)

        # --- HEDEF
        names = list(SystemState.ACTIVE_TARGET_NAMES)
        alarm_on = bool(SystemState.ALARM_MODE)
        if names:
            tgt_lines, tgt_color = wrap_text(", ".join(names), f_bb, iw - 2 * card_pad, max_lines=2), P["danger"]
        elif alarm_on:
            tgt_lines, tgt_color = ["Hedef seçilmedi — [S] ile seçin"], P["warning"]
        else:
            tgt_lines, tgt_color = ["Yok"], P["muted"]
        line_h = px(20)
        body = px(18) + len(tgt_lines) * line_h + row_h
        y = card("HEDEF TARAMASI", body)
        d.text((m + card_pad, y), "Taranan", font=f_h, fill=P["muted"])
        yy = y + px(16)
        for ln in tgt_lines:
            d.text((m + card_pad, yy), ln, font=f_bb, fill=tgt_color)
            yy += line_h
        radar_txt = "ALARM AÇIK" if alarm_on else "BEKLEMEDE"
        radar_col = P["danger"] if alarm_on else P["muted"]
        d.text((m + card_pad, yy + px(2)), "Radar", font=f_b, fill=P["muted"])
        bw_ = text_width(radar_txt, f_m) + px(16)
        bx1 = pw - m - card_pad
        d.rounded_rectangle((bx1 - bw_, yy + px(1), bx1, yy + px(1) + px(22)), radius=px(4),
                            fill=_rgba(radar_col, 40 if alarm_on else 20), outline=radar_col)
        d.text((bx1 - bw_ + px(8), yy + px(4)), radar_txt, font=f_m, fill=radar_col)

        # --- MODULLER
        lidar_on = bool(SystemState.LIDAR_ACTIVE)
        dist = SystemState.LIDAR_DISTANCE
        if lidar_on:
            lidar_val = f"{dist} cm" if dist is not None else "Veri yok"
            if getattr(SystemState, "LIDAR_SIMULATED", False):
                lidar_val += " SİM"
        else:
            lidar_val = "KAPALI"
        y = card("MODÜLLER", 4 * row_h)
        led_row(y, "Takip  [T]", "AÇIK" if SystemState.TRACKING_ACTIVE else "KAPALI", SystemState.TRACKING_ACTIVE)
        led_row(y + row_h, "Sesli komut  [V]", "AÇIK" if SystemState.VOICE_COMMANDS_ACTIVE else "KAPALI", SystemState.VOICE_COMMANDS_ACTIVE)
        led_row(y + 2 * row_h, "Sanal çit  [Z]", "AÇIK" if SystemState.POLYGON_ZONES_ACTIVE else "KAPALI", SystemState.POLYGON_ZONES_ACTIVE)
        lc = None
        if lidar_on and dist is not None:
            lc = P["success"] if dist > 100 else P["warning"] if dist > 50 else P["danger"]
        led_row(y + 3 * row_h, "LiDAR  [L]", lidar_val, lidar_on, lc)

        # --- TANI
        if SystemState.SHOW_PERFORMANCE:
            try:
                cpu_v = psutil.cpu_percent(interval=None)
                mem_v = psutil.virtual_memory().percent
            except Exception:
                cpu_v = mem_v = 0.0
            extra = []
            if SystemState.DEBUG_MODE:
                extra = [("Okuma", f"{getattr(engine, 'frame_read_time', 0):.0f} ms"),
                         ("Kayıp kare", str(getattr(engine, 'drop_count', 0))),
                         ("Çit ihlali", str(len(SystemState.ZONE_VIOLATIONS)))]
            body = 2 * row_h + 2 * px(36) + len(extra) * row_h
            y = card("TANI", body)
            kv_row(y, "FPS", str(int(fps)))
            hz = float(getattr(SystemState, "INFER_HZ", 0.0) or 0.0)
            kv_row(y + row_h, "Çıkarım", f"{inference_ms:.0f} ms" + (f" · {hz:.0f}/sn" if hz > 0 else ""))
            yb = y + 2 * row_h + px(4)
            bar_row(yb, "CPU", cpu_v)
            bar_row(yb + px(36), "Bellek", mem_v)
            for i, (lbl, val) in enumerate(extra):
                kv_row(yb + 2 * px(36) + i * row_h - px(4), lbl, val)

        # --- KISAYOLLAR (yer varsa): 3 sutun, yer yoksa hic cizilmez
        cols = 3
        rows = (len(HOTKEYS) + cols - 1) // cols
        key_h = px(19)
        need = head_h + rows * key_h + card_pad
        if state["y"] + need <= h - m:
            y = card("KISAYOLLAR", rows * key_h)
            col_w = (iw - card_pad) // cols
            f_k = get_font("mono", px(12))
            f_l = get_font("sans", px(12))
            for i, (k, lbl) in enumerate(HOTKEYS):
                cx = m + card_pad + (i % cols) * col_w
                cy = y + (i // cols) * key_h
                kw = text_width(k, f_k) + px(5)
                d.text((cx, cy), k, font=f_k, fill=P["accent"])
                d.text((cx + kw, cy), fit_text(lbl, f_l, col_w - kw - px(4)), font=f_l, fill=P["muted"])

        # sag kenar ince cizgi (video ile ayrim)
        d.line((0, 0, 0, h), fill=P["border"], width=1)
        return np.ascontiguousarray(np.asarray(im)[:, :, ::-1])
