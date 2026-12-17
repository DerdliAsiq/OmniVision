"""[M] tusu: model secim menusu (Tk) + HUD durum bandi.

Menu, web panelindeki 'Model' sekmesiyle ayni yolu kullanir: ModelManager.request().
Tum Tk isi tk_policy.submit() ile tek Tk servis thread'inde olur (bkz. tk_policy.py).
Veri/mantik kisimlari (rows/describe/choose/ModelBanner) Tk'siz test edilebilir.
"""
import threading
import time

from omnivision.core import models
from omnivision.ui import tk_policy
from omnivision.ui import tk_theme
from omnivision.core.model_manager import ModelBusy

_menu_lock = threading.Lock()
_menu_open = False

BANNER_OK_SEC = 4.0
BANNER_ERR_SEC = 8.0


# --------------------------------------------------------------- Tk'siz mantik
def bar(score, total=5):
    score = max(0, min(total, int(score)))
    return "█" * score + "░" * (total - score)


def rows(current_id):
    """Katalog satirlari: (id, liste metni). Aktif model '●', henuz inmemis '↓' isaretli."""
    out = []
    for info in models.CATALOG:
        _, downloaded = models.status(info)
        mark = "●" if info.id == current_id else ("↓" if not downloaded else " ")
        out.append((info.id, f" {mark} {info.label}"))
    return out


def describe(info):
    """Sag panel metni: aile + model aciklamasi, lisans, boyut, hiz/dogruluk, uyarilar."""
    fam_label, fam_desc = models.FAMILIES[info.family]
    available, downloaded = models.status(info)
    size = f"{info.size_mb} MB" if info.size_mb else "ilk indirmede görünür"
    lines = [info.label, "", info.description, "", f"[{fam_label}] {fam_desc}", "",
             f"Lisans   : {info.license}", f"Boyut    : {size}",
             f"Hız      : {bar(info.speed)}  (göreceli)", f"Doğruluk : {bar(info.accuracy)}  (göreceli)"]
    gpu = {"cpu_ok": "CPU'da da çalışır", "gpu_recommended": "GPU önerilir",
           "gpu_required": "GPU gerekir"}.get(info.gpu, "")
    if gpu:
        lines.append(f"Donanım  : {gpu}")
    if not available:
        lines += ["", "! 'rfdetr' paketi kurulu değil (python start.py)."]
    elif not downloaded:
        lines += ["", "↓ İlk seçimde internetten iner; bu sırada eski model çalışmaya devam eder."]
    if info.open_vocab:
        lines += ["", "Aşağıya aranacak sınıfları virgülle yaz (ör: boat, ship, buoy)."]
    return "\n".join(lines)


def choose(manager, model_id, prompt_text=""):
    """Menuden secim -> (basarili, mesaj). Web paneliyle ayni dogrulama ve kilit."""
    info = models.get(model_id)
    prompts = str(prompt_text or "").split(",")
    if info is not None and info.open_vocab and not models.sanitize_prompts(prompts):
        return False, "YOLOE için en az bir sınıf yaz (ör: boat, ship)."
    try:
        info = manager.request(model_id, prompts)
    except (ModelBusy, ValueError) as e:
        return False, str(e)
    return True, f"Yükleniyor: {info.label}"


class ModelBanner:
    """ModelManager.state() -> HUD'da gosterilecek (metin, renk_anahtari) ya da None.

    Ana dongu her turda update() cagirir; sonuc SystemState.MODEL_BANNER'a yazilir.
    """

    def __init__(self):
        self._loading = None
        self._until = 0.0
        self._msg = None

    def update(self, state, now=None):
        now = time.time() if now is None else now
        loading, err = state.get("loading"), state.get("error")
        if loading:
            self._loading = loading
            info = models.get(loading)
            return (f"Model yükleniyor: {info.label if info else loading}…", "warning")
        if self._loading:  # yukleme az once bitti
            self._loading = None
            if err:
                self._msg, self._until = (f"Model yüklenemedi: {err[:80]}", "danger"), now + BANNER_ERR_SEC
            else:
                self._msg, self._until = (f"Model: {state.get('label') or state.get('id')} ✓", "success"), now + BANNER_OK_SEC
        if self._msg and now < self._until:
            return self._msg
        self._msg = None
        return None


# ----------------------------------------------------------------------- Tk
def open_model_menu(manager):
    """Non-blocking: istek Tk servis thread'ine kuyruklanir (target_menu ile ayni kalip)."""
    if not tk_policy.tk_enabled():
        print("[!] Tk kapali (OMNIVISION_TK=0). Web panelinden model secin.")
        return False
    if manager is None:
        print("[!] Model yoneticisi hazir degil.")
        return False
    with _menu_lock:
        if _menu_open:
            print("[!] Model menüsü zaten açık.")
            return False
        if tk_policy.is_active():
            print("[!] Baska bir menu acik, once onu kapatin.")
            return False
        # 'global' bildirimi olmadan atama yerel degisken yapar ([S] tusundaki hata); globals() ile yaz.
        globals()["_menu_open"] = True

    def _job():
        try:
            _open_model_menu_blocking(manager)
        finally:
            with _menu_lock:
                globals()["_menu_open"] = False

    return tk_policy.submit(_job)


def _open_model_menu_blocking(manager):
    import tkinter as tk

    root = tk.Tk()
    root._after_ids = []
    tk_policy.register(root)
    root.title("OMNIVISION - MODEL SEÇİMİ")
    root.geometry("820x560")
    root.attributes("-topmost", True)
    root.configure(bg=tk_theme.BG)

    tk.Label(root, text="[ TESPİT MODELİNİ SEÇİN ]", font=(tk_theme.MONO, 14, "bold"),
             bg=tk_theme.BG, fg=tk_theme.ACCENT).pack(pady=(10, 4))
    body = tk.Frame(root, bg=tk_theme.BG)
    body.pack(fill=tk.BOTH, expand=True, padx=16, pady=4)

    left = tk.Frame(body, bg=tk_theme.BG)
    left.pack(side=tk.LEFT, fill=tk.Y)
    listbox = tk.Listbox(left, width=34, exportselection=False, font=(tk_theme.MONO, 11), bg=tk_theme.RAISED,
                         fg=tk_theme.TEXT, selectbackground=tk_theme.ACCENT, highlightthickness=0)
    sb = tk.Scrollbar(left, command=listbox.yview)
    sb.pack(side=tk.RIGHT, fill=tk.Y)
    listbox.config(yscrollcommand=sb.set)
    listbox.pack(side=tk.LEFT, fill=tk.Y, expand=True)

    right = tk.Frame(body, bg=tk_theme.BG)
    right.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(12, 0))
    detail = tk.Label(right, justify=tk.LEFT, anchor="nw", wraplength=440, font=(tk_theme.FONT, 10),
                      bg=tk_theme.BG, fg=tk_theme.TEXT)
    detail.pack(fill=tk.BOTH, expand=True)

    prompt_var = tk_policy.track_var(root, tk.StringVar(master=root))
    prompt_var.set(", ".join(getattr(manager, "prompts", []) or []))
    prompt_entry = tk.Entry(right, textvariable=prompt_var, font=(tk_theme.MONO, 11), bg=tk_theme.RAISED,
                            fg=tk_theme.TEXT, insertbackground=tk_theme.TEXT, relief=tk.FLAT)
    msg = tk.Label(root, text="", font=(tk_theme.FONT, 10, "bold"), bg=tk_theme.BG, fg=tk_theme.WARN)
    msg.pack(fill=tk.X, padx=16)

    state = manager.state()
    order = rows(state.get("id"))
    ids = [i for i, _ in order]
    for _, text in order:
        listbox.insert(tk.END, text)
    if state.get("id") in ids:
        listbox.selection_set(ids.index(state["id"]))
        listbox.see(ids.index(state["id"]))

    def selected():
        sel = listbox.curselection()
        return models.get(ids[sel[0]]) if sel else None

    def on_select(_e=None):
        info = selected()
        if info is None:
            return
        detail.config(text=describe(info))
        if info.open_vocab:
            prompt_entry.pack(fill=tk.X, pady=(6, 0))
        else:
            prompt_entry.pack_forget()

    def close():
        tk_policy.safe_close(root, getattr(root, "_after_ids", None), getattr(root, "_trace_pairs", None))

    def apply(_e=None):
        info = selected()
        if info is None:
            return
        ok, text = choose(manager, info.id, prompt_var.get())
        msg.config(text=text, fg=tk_theme.OK if ok else tk_theme.DANGER)
        if ok:  # yukleme arka planda surer, ilerleme HUD'da gorunur
            tk_policy.schedule(root, 600, close, root._after_ids)

    listbox.bind("<<ListboxSelect>>", on_select)
    listbox.bind("<Double-Button-1>", apply)
    root.bind("<Return>", apply)
    root.bind("<Escape>", lambda _e: close())
    tk.Button(root, text=">>> MODELİ YÜKLE <<<", command=apply, bg=tk_theme.ACCENT, fg=tk_theme.BG,
              font=(tk_theme.MONO, 13, "bold"), relief=tk.FLAT).pack(pady=10, fill=tk.X, padx=16)
    on_select()
    try:
        root.mainloop()
    finally:
        close()
