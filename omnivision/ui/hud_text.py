"""HUD yazi tipleri (Pillow). cv2.putText Turkce karakterleri (ğ ş İ ö ü ç) ciziemez.

Sistem TTF'lerini sirayla dener; hicbiri yoksa Pillow'un dahili fontuna duser.
Projeye ozel font koymak icin TTF'i `fonts/` klasorune at (adlar: sans.ttf, sans_bold.ttf, mono.ttf).
"""
import os
from functools import lru_cache

from PIL import ImageFont

_HERE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # proje koku: fonts/ burada

_CANDIDATES = {
    "sans": [
        os.path.join(_HERE, "fonts", "sans.ttf"),
        "/usr/share/fonts/TTF/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/noto/NotoSans-Regular.ttf",
        "/usr/share/fonts/liberation/LiberationSans-Regular.ttf",
        "C:/Windows/Fonts/segoeui.ttf",
        "C:/Windows/Fonts/arial.ttf",
        "/System/Library/Fonts/Supplemental/Arial.ttf",
    ],
    "sans_bold": [
        os.path.join(_HERE, "fonts", "sans_bold.ttf"),
        "/usr/share/fonts/TTF/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/noto/NotoSans-Bold.ttf",
        "/usr/share/fonts/liberation/LiberationSans-Bold.ttf",
        "C:/Windows/Fonts/segoeuib.ttf",
        "C:/Windows/Fonts/arialbd.ttf",
        "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
    ],
    "mono": [
        os.path.join(_HERE, "fonts", "mono.ttf"),
        "/usr/share/fonts/TTF/DejaVuSansMono.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
        "/usr/share/fonts/liberation/LiberationMono-Regular.ttf",
        "C:/Windows/Fonts/consola.ttf",
        "/System/Library/Fonts/Menlo.ttc",
    ],
}


@lru_cache(maxsize=64)
def get_font(kind, size):
    """kind: 'sans' | 'sans_bold' | 'mono'. size piksel."""
    size = max(6, int(size))
    for path in _CANDIDATES.get(kind, _CANDIDATES["sans"]):
        if os.path.isfile(path):
            try:
                return ImageFont.truetype(path, size)
            except OSError:
                continue
    try:
        return ImageFont.load_default(size)
    except TypeError:  # Pillow < 10.1: boyutsuz dahili font
        return ImageFont.load_default()


def text_width(text, font):
    return int(font.getlength(text))


def wrap_text(text, font, max_width, max_lines=None):
    """Kelime bazli satir kirma; max_lines asilirsa son satir '...' ile biter."""
    words = str(text).split()
    lines, cur = [], ""
    for w in words:
        trial = f"{cur} {w}".strip()
        if text_width(trial, font) <= max_width or not cur:
            cur = trial
        else:
            lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    if max_lines and len(lines) > max_lines:
        lines = lines[:max_lines]
        last = lines[-1]
        while last and text_width(last + "…", font) > max_width:
            last = last[:-1]
        lines[-1] = last + "…"
    return lines or [""]


def fit_text(text, font, max_width):
    """Tek satira sigdir: sigmazsa sonunu '…' ile kes."""
    text = str(text)
    if text_width(text, font) <= max_width:
        return text
    while text and text_width(text + "…", font) > max_width:
        text = text[:-1]
    return text + "…"
