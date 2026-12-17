import threading
import tkinter as tk
from omnivision.config import SystemState
from omnivision.ui import tk_policy
from omnivision.ui import tk_theme

# Menü mainloop'u bloklayici oldugu icin ayri thread'de acilir (bkz. main.py).
# Ayni anda tek pencere acik olabilir (medya menusuyle ortak politika).
_menu_lock = threading.Lock()
_menu_open = False

def open_target_menu():
    """Taktiksel Hedef Seçim Paneli (Arama ve Demir Hafıza Entegreli)

    Non-blocking: istek Tk servis thread'ine kuyruklanir, video dongusu
    bloklanmaz. Tum Tk isi ayni thread'de olur (thread-affinity fix).
    """
    if not tk_policy.tk_enabled():
        print("[!] Tk kapali (OMNIVISION_TK=0). Web panelinden hedef secin.")
        return False
    with _menu_lock:
        if _menu_open:
            print("[!] Hedef menüsü zaten açık.")
            return False
        if tk_policy.is_active():
            print("[!] Baska bir menu acik, once onu kapatin.")
            return False
        # 'global' bildirimi olmadan atama _menu_open'i yerel yapar ve yukaridaki okuma
        # UnboundLocalError ile coker ([S] tusu hic calismaz). media_menu ile ayni kalip:
        globals()["_menu_open"] = True

    def _job():
        try:
            _open_target_menu_blocking()
        finally:
            with _menu_lock:
                globals()["_menu_open"] = False

    return tk_policy.submit(_job)


def _open_target_menu_blocking():
    """Taktiksel Hedef Seçim Paneli (Arama ve Demir Hafıza Entegreli)"""
    root = tk.Tk()
    root._after_ids = []
    tk_policy.register(root)
    root.title("OMNIVISION - HEDEF KONTROL PANELİ")
    root.geometry("450x600")
    root.attributes('-topmost', True) # Her zaman en üstte kal
    root.configure(bg=tk_theme.BG)

    # --- DEMİR HAFIZA (IRON-CLAD MEMORY) ---
    # Listeyi filtrelerken eski seçimlerin silinmemesi için hafıza kümesi
    selected_memory = set(SystemState.ACTIVE_TARGET_IDS)
    current_displayed_ids = []

    # Sınıfları ID'ye göre değil, A'dan Z'ye alfabetik olarak sırala
    class_map = SystemState.MODEL_CLASSES or {}
    if not class_map:
        import tkinter.messagebox as _mb
        try:
            _mb.showwarning("OmniVision", "Model siniflari henuz hazir degil (detector baslamadi).")
        except Exception:
            pass
        print("[!] MODEL_CLASSES bos, hedef menusu bos acilacak.")
    sorted_classes = sorted(class_map.items(), key=lambda x: x[1].lower())

    # --- ARAYÜZ BİLEŞENLERİ ---
    tk.Label(root, text="[ İZLENECEK HEDEFLERİ SEÇİN ]", font=(tk_theme.MONO, 14, "bold"), bg=tk_theme.BG, fg=tk_theme.ACCENT).pack(pady=10)

    # 1. Arama Çubuğu (Search Radar)
    search_frame = tk.Frame(root, bg=tk_theme.BG)
    search_frame.pack(fill=tk.X, padx=20, pady=5)
    
    tk.Label(search_frame, text="[ ARAMA ]:", font=(tk_theme.MONO, 12, "bold"), bg=tk_theme.BG, fg=tk_theme.ACCENT).pack(side=tk.LEFT)
    
    search_var = tk_policy.track_var(root, tk.StringVar(master=root))
    search_entry = tk.Entry(search_frame, textvariable=search_var, font=(tk_theme.MONO, 12, "bold"), 
                            bg=tk_theme.RAISED, fg=tk_theme.TEXT, insertbackground=tk_theme.TEXT, relief=tk.FLAT)
    search_entry.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(10, 0))
    search_entry.focus() # Menü açıldığında imleç direkt aramada başlar!

    # 2. Liste Çerçevesi
    frame = tk.Frame(root, bg=tk_theme.BG)
    frame.pack(fill=tk.BOTH, expand=True, padx=20, pady=5)

    scrollbar = tk.Scrollbar(frame)
    scrollbar.pack(side=tk.RIGHT, fill=tk.Y)

    listbox = tk.Listbox(frame, selectmode=tk.MULTIPLE, yscrollcommand=scrollbar.set, 
                         font=(tk_theme.MONO, 12), bg=tk_theme.RAISED, fg=tk_theme.TEXT, selectbackground=tk_theme.DANGER, highlightthickness=0)
    listbox.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
    scrollbar.config(command=listbox.yview)

    # --- DİNAMİK FİLTRELEME MOTORU ---
    def update_list(*args):
        search_term = search_var.get().lower()
        listbox.delete(0, tk.END)
        current_displayed_ids.clear()
        
        for cls_id, cls_name in sorted_classes:
            if search_term in cls_name.lower():
                listbox.insert(tk.END, f" ID: {cls_id:02d} | {cls_name.upper()}")
                current_displayed_ids.append(cls_id)
                
                # Eğer bu ID hafızadaysa, listeye eklendiğinde anında kırmızı (seçili) yap
                if cls_id in selected_memory:
                    listbox.select_set(listbox.size() - 1)

    # --- TIKLAMA VE HAFIZA SENKRONİZASYONU ---
    def on_select(event):
        selected_indices = listbox.curselection()
        # Ekranda görünenlerden hangileri seçiliyse hafızaya al, değilse hafızadan sil
        for i, cls_id in enumerate(current_displayed_ids):
            if i in selected_indices:
                selected_memory.add(cls_id)
            else:
                selected_memory.discard(cls_id)

    # Tetikleyicileri Bağla
    listbox.bind('<<ListboxSelect>>', on_select)
    root._trace_pairs = []
    try:
        _tid = search_var.trace_add("write", update_list) # Klavyeye her basıldığında listeyi güncelle
        root._trace_pairs.append((search_var, _tid))
    except Exception:
        pass

    # --- ONAY VE KİLİTLEME ---
    def apply_selection():
        SystemState.ACTIVE_TARGET_IDS = list(selected_memory)
        SystemState.ACTIVE_TARGET_NAMES = [class_map[cid].upper() for cid in SystemState.ACTIVE_TARGET_IDS]
        tk_policy.safe_close(root, getattr(root, "_after_ids", None), getattr(root, "_trace_pairs", None)) # Arayüzü kapat, karargaha dön

    btn = tk.Button(root, text=">>> HEDEFLERİ KİLİTLE <<<", command=apply_selection, 
                    bg=tk_theme.DANGER, fg=tk_theme.TEXT, font=(tk_theme.MONO, 14, "bold"), relief=tk.FLAT)
    btn.pack(pady=15, fill=tk.X, padx=20)

    # Başlangıçta listeyi tam doldur
    update_list()

    try:
        root.mainloop()
    finally:
        tk_policy.safe_close(root, getattr(root, "_after_ids", None), getattr(root, "_trace_pairs", None))