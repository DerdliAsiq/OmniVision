"""Ortak tasarim paleti.

Web paneli (web/src/theme.css), OpenCV HUD (omni_ui.py) ve Tk menuleri (tk_theme.py)
ayni degerleri kullanir. Degeri burada degistirirsen web/src/theme.css'i de guncelle
(tests/test_core.py ikisinin eslestigini dogrular).
"""

PALETTE = {
    "bg_void": "#050608",
    "panel": "#0a0e17",
    "panel_raised": "#111827",
    "border": "#083945",
    "text": "#e2e8f0",
    "muted": "#64748b",
    "off": "#334155",
    "accent": "#00e5ff",
    "danger": "#ff2a2a",
    "warning": "#ffb700",
    "success": "#00ff66",
}


def hex_to_bgr(h):
    """'#rrggbb' -> (b, g, r): OpenCV renk sirasi."""
    h = h.lstrip("#")
    return (int(h[4:6], 16), int(h[2:4], 16), int(h[0:2], 16))


BGR = {name: hex_to_bgr(value) for name, value in PALETTE.items()}
