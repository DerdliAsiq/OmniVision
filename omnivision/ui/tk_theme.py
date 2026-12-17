"""Tk menuleri icin ortak tema (theme.py paletinden). Davranis degil, yalniz gorunum."""
from omnivision.ui.theme import PALETTE as P

BG = P["bg_void"]
PANEL = P["panel"]
RAISED = P["panel_raised"]
BORDER = P["border"]
TEXT = P["text"]
MUTED = P["muted"]
ACCENT = P["accent"]
DANGER = P["danger"]
WARN = P["warning"]
OK = P["success"]

# Tk, kurulu olmayan ailede varsayilan fonta duser (hata vermez).
FONT = "DejaVu Sans"
MONO = "DejaVu Sans Mono"
