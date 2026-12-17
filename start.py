#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""OmniVision tek komutla kurulum + baslatma.

    python start.py            (Windows: py start.py)

Yaptiklari (hepsi tekrar calistirilabilir; hazir olani atlar):
  1. Ortami tani (OS, Python, NVIDIA GPU/surucu)
  2. Eksik sistem paketlerini kur (winget / pacman / apt / dnf / brew)
  3. venv olustur ve kendini venv icinde yeniden baslat
  4. GPU'ya uygun torch + requirements.txt'teki eksik paketler
  5. Model agirligi, .env (guclu rastgele sifre), klasorler
  6. Gerekirse web arayuzunu derle (static/ yoksa)
  7. Saglik kontrolu + birim testleri
  8. main.py'yi baslat

Yalniz standart kutuphane kullanir (venv'den once de calisabilsin diye).
Ayrinti `start.log` dosyasina yazilir.
"""
import argparse
import hashlib
import json
import os
import platform
import re
import secrets
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
VENV = ROOT / "venv"
LOG = ROOT / "start.log"
STATE = ROOT / ".start_state.json"
IS_WIN = os.name == "nt"
MIN_PY = (3, 10)
MAX_PY = (3, 14)  # PyTorch'un Windows/Linux CUDA tekerlekleri 3.14'e kadar var (3.15'te 'from versions: none'). Torch destegi gelince yukselt.
PY_PREFERENCE = ("3.12", "3.13", "3.11", "3.14", "3.10")  # en cok test edilenden baslayarak
TORCH_INDEX_URL = "https://download.pytorch.org/whl/{}"
# Saglik kontrolunde import edilecek moduller (requirements.txt ile eslesir).
CORE_MODULES = ["cv2", "ultralytics", "supervision", "torch", "fastapi", "uvicorn", "PIL", "psutil",
                "numpy", "pygame", "dotenv", "serial", "speech_recognition", "faster_whisper", "yt_dlp", "trackers"]
# Torch'u start.py ayri kurar; PyAudio derleme gerektirebildigi icin en iyi cabayla kurulur.
SKIP_IN_REQ = {"torch", "torchvision", "pyaudio"}

# Mantiksal paket adi -> paket yoneticisine gore gercek adlar.
PKG = {
    "pacman": {"tk": ["tk"], "node": ["nodejs", "npm"], "portaudio": ["portaudio"], "venv": [], "ffmpeg": ["ffmpeg"]},
    "apt-get": {"tk": ["python3-tk"], "node": ["nodejs", "npm"], "portaudio": ["portaudio19-dev"], "venv": ["python3-venv"], "ffmpeg": ["ffmpeg"]},
    "dnf": {"tk": ["python3-tkinter"], "node": ["nodejs", "npm"], "portaudio": ["portaudio-devel"], "venv": [], "ffmpeg": ["ffmpeg-free"]},
    "brew": {"tk": ["python-tk"], "node": ["node"], "portaudio": ["portaudio"], "venv": [], "ffmpeg": ["ffmpeg"]},
    "winget": {"node": ["OpenJS.NodeJS.LTS"], "python": ["Python.Python.3.12"], "ffmpeg": ["Gyan.FFmpeg"]},
}

ARGS = None  # main() doldurur


# ----------------------------------------------------------------------------- yardimcilar
def _log(text):
    try:
        with open(LOG, "a", encoding="utf-8") as fh:
            fh.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {text}\n")
    except OSError:
        pass


def say(kind, msg):
    tag = {"ok": "[OK] ", "warn": "[!]  ", "err": "[X]  ", "step": "==> ", "info": "     "}[kind]
    print(f"{tag}{msg}", flush=True)
    _log(f"{kind}: {msg}")


def run(cmd, capture=False, check=False, timeout=None, cwd=None, env=None):
    """Komutu calistir. capture=False iken cikti dogrudan ekrana akar (pip ilerlemesi gorunsun).
    --dry-run'da yalniz capture=False (degistirici) komutlar calistirilmaz, yazilir."""
    cmd = [str(c) for c in cmd]
    _log("$ " + " ".join(cmd))
    if ARGS is not None and ARGS.dry_run and not capture:
        print("     [dry-run] " + " ".join(cmd), flush=True)
        return subprocess.CompletedProcess(cmd, 0, "", "")
    try:
        p = subprocess.run(cmd, cwd=str(cwd or ROOT), capture_output=capture, text=capture,
                           errors="replace" if capture else None, timeout=timeout, env=env)
    except FileNotFoundError:
        p = subprocess.CompletedProcess(cmd, 127, "", "komut bulunamadi")
    except subprocess.TimeoutExpired:
        p = subprocess.CompletedProcess(cmd, 124, "", "zaman asimi")
    if check and p.returncode != 0:
        raise SystemExit(f"[X]  Komut basarisiz ({p.returncode}): {' '.join(cmd)}")
    return p


def can_change():
    return not (ARGS.check or ARGS.dry_run)


def venv_python():
    return VENV / ("Scripts/python.exe" if IS_WIN else "bin/python")


def in_venv():
    try:
        return Path(sys.prefix).resolve() == VENV.resolve()
    except OSError:
        return False


def load_state():
    try:
        return json.loads(STATE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save_state(state):
    if not can_change():
        return
    try:
        STATE.write_text(json.dumps(state, indent=2), encoding="utf-8")
    except OSError:
        pass


# ----------------------------------------------------------------------------- saf mantik (testli)
def driver_major(version):
    m = re.match(r"\s*(\d+)", version or "")
    return int(m.group(1)) if m else 0


def pick_torch_index(system, machine, gpu, force=None):
    """(index_adi, aciklama). index_adi None ise PyPI varsayilani kullanilir.
    gpu: {'name':..., 'driver':...} veya None."""
    if force:
        return force, "elle secildi"
    if system == "Darwin":
        return None, "macOS: varsayilan torch"
    if machine.lower() in ("aarch64", "arm64"):
        return None, "ARM: PyPI torch (CPU)"
    if gpu:
        major = driver_major(gpu.get("driver"))
        if major >= 570:
            return "cu128", f"{gpu['name']} (surucu {gpu['driver']})"
        if major >= 560:
            return "cu126", f"{gpu['name']} (surucu {gpu['driver']})"
        return "cpu", f"surucu {gpu['driver']} eski (<560): CPU torch. Surucuyu guncelleyip start.py'yi tekrar calistir."
    return "cpu", "NVIDIA GPU yok"


def req_name(line):
    return re.split(r"[<>=!~;\[ ]", line.strip(), maxsplit=1)[0].lower()


def parse_requirements(text):
    """requirements.txt -> torch/PyAudio haric, yorum ve secenek satirsiz gereksinim listesi."""
    out = []
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line or line.startswith("-"):
            continue
        if req_name(line) in SKIP_IN_REQ:
            continue
        out.append(line)
    return out


def build_env_text(example_text, password):
    """.env.example metninde C2_PASSWORD satirini verilen sifreyle degistir."""
    lines, done = [], False
    for line in example_text.splitlines():
        if line.startswith("C2_PASSWORD="):
            lines.append(f"C2_PASSWORD={password}")
            done = True
        else:
            lines.append(line)
    if not done:
        lines.append(f"C2_PASSWORD={password}")
    return "\n".join(lines) + "\n"


def env_value(text, key, default=None):
    for line in text.splitlines():
        if line.startswith(key + "="):
            return line.split("=", 1)[1].strip()
    return default


def py_in_range(ver):
    return MIN_PY <= tuple(ver[:2]) <= MAX_PY


def venv_version(venv_dir):
    """venv/pyvenv.cfg'den (major, minor) oku."""
    try:
        text = (Path(venv_dir) / "pyvenv.cfg").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    m = re.search(r"^version(?:_info)?\s*=\s*(\d+)\.(\d+)", text, re.M)
    return (int(m.group(1)), int(m.group(2))) if m else None


def venv_dir_names():
    return ["venv"] + ["venv" + v.replace(".", "") for v in PY_PREFERENCE]


# ----------------------------------------------------------------------------- 1) ortam
def pkg_manager():
    for name in ("winget", "pacman", "apt-get", "dnf", "brew"):
        if shutil.which(name):
            return name
    return None


def detect_gpu():
    exe = shutil.which("nvidia-smi")
    if not exe:
        return None
    p = run([exe, "--query-gpu=name,driver_version", "--format=csv,noheader"], capture=True, timeout=20)
    if p.returncode != 0 or not (p.stdout or "").strip():
        return None
    parts = [x.strip() for x in p.stdout.strip().splitlines()[0].split(",", 1)]
    return {"name": parts[0], "driver": parts[1] if len(parts) > 1 else ""}


def find_compatible_python():
    """torch'un destekledigi bir Python yorumlayicisi (yol) ya da None."""
    cur = sys.version_info[:2]
    if py_in_range(cur) and sys.prefix == sys.base_prefix:  # baska bir venv'in icinde degiliz
        return sys.executable
    for v in PY_PREFERENCE:
        if IS_WIN:
            p = run(["py", f"-{v}", "-c", "import sys;print(sys.executable)"], capture=True, timeout=20)
            out = (p.stdout or "").strip().splitlines()
            if p.returncode == 0 and out:
                return out[-1].strip()
        else:
            exe = shutil.which(f"python{v}")
            if exe:
                return exe
    return sys.executable if py_in_range(cur) else None


def resolve_venv():
    """Kullanilacak VENV'i belirle. Uyumsuz Python'la (orn. 3.15) acilmis venv'i silmeden
    yanina yenisini acar (venv312 gibi). Donus: venv olusturmak icin yorumlayici ya da None
    (uyumlu venv zaten var)."""
    global VENV
    for n in venv_dir_names():
        d = ROOT / n
        ver = venv_version(d) if (d / "pyvenv.cfg").exists() else None
        if ver and py_in_range(ver):
            VENV = d
            return None
    interp = find_compatible_python()
    if not interp:
        cur = platform.python_version()
        say("warn", f"Python {cur} torch icin uygun degil (desteklenen: {MIN_PY[0]}.{MIN_PY[1]}-{MAX_PY[0]}.{MAX_PY[1]}).")
        if IS_WIN and pkg_manager() == "winget":
            say("info", "Python 3.12 winget ile kuruluyor...")
            run(["winget", "install", "-e", "--id", PKG["winget"]["python"][0],
                 "--accept-package-agreements", "--accept-source-agreements"])
            if not can_change():
                say("info", "Kuru calisma/denetim: Python kurulduktan sonra devam edilir.")
                raise SystemExit(0)
            interp = find_compatible_python()
        if not interp:
            say("err", "Uyumlu Python bulunamadi. Python 3.12 veya 3.13 kur (https://www.python.org/downloads/) ve tekrar calistir.")
            if IS_WIN:
                say("info", "Kurduysan yeni bir terminal ac; 'py -3.12 start.py' ile calistir.")
            raise SystemExit(1)
    p = run([interp, "-c", "import sys;print('%d.%d' % sys.version_info[:2])"], capture=True, timeout=20)
    ver = (p.stdout or "").strip().replace(".", "") or "312"
    VENV = ROOT / "venv" if not (ROOT / "venv").exists() else ROOT / f"venv{ver}"
    return interp


def step_preflight():
    quiet = bool(os.environ.get("OMNIVISION_BOOTSTRAPPED"))  # venv'de yeniden baslayinca ayni ozeti tekrarlama
    if not quiet:
        say("step", f"[1/8] Ortam: {platform.system()} {platform.machine()}, Python {platform.python_version()}")
    if not quiet and not py_in_range(sys.version_info[:2]):
        say("warn", f"Python {platform.python_version()} torch icin uygun degil (desteklenen {MIN_PY[0]}.{MIN_PY[1]}-{MAX_PY[0]}.{MAX_PY[1]}): uyumlu surum aranacak/kurulacak.")
    gpu = detect_gpu()
    idx, why = pick_torch_index(platform.system(), platform.machine(), gpu, ARGS.torch_index)
    if not quiet:
        say("ok" if gpu else "info", "GPU: " + (f"{gpu['name']} / surucu {gpu['driver']}" if gpu else "NVIDIA bulunamadi"))
        say("info", f"torch hedefi: {idx or 'varsayilan (PyPI)'} - {why}")
        if idx == "cpu" and gpu:
            say("warn", why)
    return gpu, idx


# ----------------------------------------------------------------------------- 2) sistem paketleri
def sudo_prefix():
    if IS_WIN or (hasattr(os, "geteuid") and os.geteuid() == 0) or not shutil.which("sudo"):
        return []
    return ["sudo"]


def sys_install(names):
    pm = pkg_manager()
    if not pm:
        say("warn", f"Paket yoneticisi bulunamadi; elle kur: {', '.join(names)}")
        return False
    if not can_change() and not ARGS.dry_run:
        return False
    if pm == "winget":
        ok = True
        for n in names:
            for pkg in PKG["winget"].get(n, []):
                p = run(["winget", "install", "-e", "--id", pkg,
                         "--accept-package-agreements", "--accept-source-agreements"])
                ok = ok and p.returncode in (0, 1)  # 1: zaten kurulu olabilir
        # winget kurulumlari PATH'i bu surecte guncellemez: bilinen dizinleri ekle.
        for d in (Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "nodejs",
                  Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft" / "WinGet" / "Links"):
            if d.exists():
                os.environ["PATH"] = str(d) + os.pathsep + os.environ.get("PATH", "")
        return ok
    pkgs = []
    for n in names:
        pkgs += PKG[pm].get(n, [])
    if not pkgs:
        return True
    if pm == "brew":
        return run(["brew", "install"] + pkgs).returncode == 0
    base = {"pacman": ["pacman", "-S", "--needed", "--noconfirm"],
            "apt-get": ["apt-get", "install", "-y"], "dnf": ["dnf", "install", "-y"]}[pm]
    pre = sudo_prefix()
    if pm == "apt-get":
        run(pre + ["apt-get", "update"])
    return run(pre + base + pkgs).returncode == 0


def step_system_packages():
    say("step", "[2/8] Sistem paketleri")
    missing = []
    try:
        import tkinter  # noqa: F401
    except ImportError:
        if not IS_WIN:
            missing.append("tk")
        else:
            say("warn", "tkinter yok: Python'u python.org'dan 'tcl/tk' secenegiyle kur (menuler icin).")
    if not shutil.which("node"):
        missing.append("node")  # YouTube kaynagi (yt-dlp) ve web derlemesi icin
    if not shutil.which("ffmpeg"):
        missing.append("ffmpeg")  # olay klibi (H.264) icin
    if not missing:
        say("ok", "Eksik sistem paketi yok")
        return
    say("info", "Eksik: " + ", ".join(missing))
    if not can_change() and not ARGS.dry_run:
        say("warn", "--check: kurulmadi")
        return
    if not sys_install(missing):
        say("warn", "Bazi sistem paketleri kurulamadi; devam ediliyor (YouTube/menuler etkilenebilir).")
    else:
        say("ok", "Sistem paketleri tamam")


# ----------------------------------------------------------------------------- 3) venv
def step_venv(interp=None):
    """True: venv icinde devam edilebilir (normalde yeniden baslatir, donmez)."""
    say("step", f"[3/8] venv ({VENV.name})")
    if not venv_python().exists():
        say("info", f"olusturuluyor: {VENV}")
        if can_change() or ARGS.dry_run:
            py = interp or sys.executable
            p = run([py, "-m", "venv", VENV])
            if p.returncode != 0 and not IS_WIN:
                say("warn", "venv modulu eksik olabilir, kuruluyor...")
                sys_install(["venv"])
                p = run([py, "-m", "venv", VENV])
            if p.returncode != 0:
                raise SystemExit("[X]  venv olusturulamadi (ayrinti: start.log)")
    else:
        say("ok", "venv hazir")
    if not venv_python().exists():
        say("info", "venv henuz yok: sonraki adimlar venv olusunca yapilir: torch, paketler, model, .env, web, saglik kontrolu, baslatma.")
        return False
    args = [str(venv_python()), str(Path(__file__).resolve())] + sys.argv[1:]
    env = dict(os.environ, OMNIVISION_BOOTSTRAPPED="1")
    say("info", "venv ile yeniden baslatiliyor...")
    if IS_WIN:
        raise SystemExit(subprocess.call(args, env=env))
    os.execve(args[0], args, env)


# ----------------------------------------------------------------------------- 4) paketler
def torch_info():
    p = run([venv_python(), "-c", "import torch;print(torch.__version__);print(torch.cuda.is_available())"],
            capture=True, timeout=180)
    if p.returncode != 0:
        return None
    parts = (p.stdout or "").split()
    if len(parts) < 2:
        return None
    return parts[0], parts[1] == "True"


def step_torch(idx, gpu):
    say("step", "[4/8] torch")
    info = torch_info() if venv_python().exists() else None
    want_cuda = bool(idx and idx.startswith("cu"))
    if info and not ARGS.reinstall:
        ver, cuda = info
        if not want_cuda or "+cu" in ver:
            say("ok", f"torch {ver}, CUDA kullanilabilir: {cuda}")
            if want_cuda and not cuda:
                say("warn", "CUDA build kurulu ama GPU gorunmuyor: NVIDIA surucusunu/yeniden baslatmayi kontrol et.")
            return
        say("warn", f"torch {ver} CPU surumu ama GPU var: CUDA surumune gecilecek")
    if not can_change() and not ARGS.dry_run:
        say("warn", "--check: torch kurulmadi")
        return
    cmd = [venv_python(), "-m", "pip", "install", "torch", "torchvision"]
    if info or ARGS.reinstall:
        cmd.insert(4, "--force-reinstall")
    if idx:
        cmd += ["--index-url", TORCH_INDEX_URL.format(idx)]
    say("info", "torch indiriliyor (CUDA surumu ~2.5 GB olabilir)...")
    if run(cmd).returncode != 0:
        raise SystemExit("[X]  torch kurulamadi (ayrinti yukarida / start.log). --cuda cu126 veya --cpu dene.")
    info = torch_info()
    if info:
        say("ok" if (info[1] or not want_cuda) else "warn", f"torch {info[0]}, CUDA kullanilabilir: {info[1]}")


def imports_ok():
    code = "import importlib\n" + "\n".join(f"importlib.import_module('{m}')" for m in CORE_MODULES)
    return run([venv_python(), "-c", code], capture=True, timeout=240).returncode == 0


def step_packages():
    say("step", "[5/8] Python paketleri")
    text = (ROOT / "requirements.txt").read_text(encoding="utf-8")
    reqs = parse_requirements(text)
    key = hashlib.sha256((text + platform.python_version()).encode()).hexdigest()
    state = load_state()
    if state.get("req_key") == key and not ARGS.reinstall and imports_ok():
        say("ok", f"{len(reqs)} paket hazir (onceki kurulum gecerli)")
    else:
        if not can_change() and not ARGS.dry_run:
            if imports_ok():
                say("ok", "Moduller yuklenebiliyor (surum damgasi yok; ilk 'python start.py' calistirmasinda dogrulanir)")
            else:
                say("warn", "--check: paketler eksik, kurulmadi")
            return
        req_file = VENV / "req_filtered.txt"
        if can_change():
            req_file.write_text("\n".join(reqs) + "\n", encoding="utf-8")
        run([venv_python(), "-m", "pip", "install", "--upgrade", "pip"])
        if run([venv_python(), "-m", "pip", "install", "-r", req_file]).returncode != 0:
            raise SystemExit("[X]  Paket kurulumu basarisiz (ayrinti yukarida / start.log).")
        say("ok" if can_change() else "info", "Paketler kuruldu" if can_change() else "(dry-run) paketler kurulacak")
        if can_change():
            state["req_key"] = key
            save_state(state)
    ensure_pyaudio()


def ensure_pyaudio():
    if run([venv_python(), "-c", "import pyaudio"], capture=True).returncode == 0:
        say("ok", "PyAudio hazir (sesli komut kullanilabilir)")
        return
    if not can_change() and not ARGS.dry_run:
        say("warn", "PyAudio yok (sesli komut calismaz)")
        return
    pip = [venv_python(), "-m", "pip", "install", "PyAudio"]
    if ARGS.dry_run:
        run(pip)
        say("info", "(dry-run) PyAudio kurulmayi denenecek")
        return
    if run(pip).returncode != 0 and not IS_WIN:
        say("info", "PortAudio kuruluyor, PyAudio tekrar denenecek...")
        if sys_install(["portaudio"]):
            run(pip)
    if run([venv_python(), "-c", "import pyaudio"], capture=True).returncode == 0:
        say("ok", "PyAudio kuruldu")
    else:
        say("warn", "PyAudio kurulamadi: sesli komut (V) devre disi kalir, diger her sey calisir.")


# ----------------------------------------------------------------------------- 5) dosyalar
def model_name():
    p = run([venv_python(), "-c", "from omnivision.config import SystemState as S; print(S.MODEL_NAME)"], capture=True, timeout=60)
    lines = (p.stdout or "").strip().splitlines() if p.returncode == 0 else []
    return lines[-1] if lines else "yolo26x"


def step_assets():
    say("step", "[6/8] Model, .env, klasorler")
    for d in ("Video_Analiz", "evidence_captures"):
        if can_change():
            (ROOT / d).mkdir(exist_ok=True)
    name = model_name()
    if (ROOT / f"{name}.pt").exists() or (ROOT / f"{name}.engine").exists():
        say("ok", f"model hazir: {name}")
    elif can_change() or ARGS.dry_run:
        say("info", f"{name}.pt indiriliyor (~120 MB)...")
        if run([venv_python(), "download_model.py"]).returncode != 0:
            say("warn", "Model indirilemedi; uygulama ilk acilista tekrar deneyecek (internet gerekir).")
    else:
        say("warn", f"--check: {name}.pt yok")
    env_path = ROOT / ".env"
    if env_path.exists():
        pw = env_value(env_path.read_text(encoding="utf-8"), "C2_PASSWORD", "")
        if pw in ("", "1234", "buraya-guclu-bir-sifre-yazin"):
            say("warn", ".env'deki sifre varsayilan/yer tutucu: sunucu yalniz 127.0.0.1'de dinler. Guclu sifre yaz.")
        else:
            say("ok", ".env hazir")
    elif can_change():
        password = secrets.token_urlsafe(12)
        example = (ROOT / ".env.example").read_text(encoding="utf-8")
        env_path.write_text(build_env_text(example, password), encoding="utf-8")
        say("ok", ".env olusturuldu")
        say("info", f"Panel girisi -> kullanici: admin   sifre: {password}   (.env icinde saklandi)")
    else:
        say("warn", ".env yok (--check/--dry-run: olusturulmadi)")


def step_web():
    say("step", "[7/8] Web arayuzu")
    if (ROOT / "static" / "index.html").exists():
        say("ok", "static/ hazir")
        return
    npm = shutil.which("npm")
    if not npm:
        say("warn", "static/ yok ve npm bulunamadi: web paneli acilmaz. Node.js kurup tekrar calistir.")
        return
    if not can_change() and not ARGS.dry_run:
        say("warn", "--check: web derlenmedi")
        return
    web = ROOT / "web"
    run([npm, "install"], cwd=web)
    if run([npm, "run", "build"], cwd=web).returncode != 0:
        say("warn", "Web derlemesi basarisiz (ayrinti yukarida).")
    else:
        say("ok", "Web arayuzu derlendi")


# ----------------------------------------------------------------------------- 6) saglik
def port_in_use(port):
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=1):
            return True
    except OSError:
        return False


def step_health():
    say("step", "[8/8] Saglik kontrolu")
    problems = []
    if not venv_python().exists():
        say("info", "venv yok: kontrol atlandi")
        return problems
    if imports_ok():
        say("ok", "Tum moduller yuklenebiliyor")
    elif not can_change():
        say("warn", "Bazi moduller henuz yok (kuru calisma/denetim: kurulumdan sonra tamamlanir)")
    else:
        say("err", "Bazi moduller yuklenemiyor (python start.py --reinstall dene)")
        problems.append("import")
    env_text = (ROOT / ".env").read_text(encoding="utf-8") if (ROOT / ".env").exists() else ""
    try:
        port = int(env_value(env_text, "C2_PORT", os.environ.get("C2_PORT", "8000")) or 8000)
    except ValueError:
        port = 8000
    if port_in_use(port):
        say("warn", f"Port {port} dolu: baska bir OmniVision acik olabilir. Kapat veya .env'de C2_PORT degistir.")
    else:
        say("ok", f"Port {port} bos")
    vdir = ROOT / "Video_Analiz"
    vids = [f for f in vdir.glob("*") if f.suffix.lower() in (".mp4", ".avi", ".mov", ".mkv")] if vdir.exists() else []
    cam = run([venv_python(), "-c", "import cv2;c=cv2.VideoCapture(0);print(c.isOpened());c.release()"],
              capture=True, timeout=30)
    cam_ok = cam.returncode == 0 and "True" in (cam.stdout or "")
    say("ok" if cam_ok else "info", "Kamera 0: " + ("var" if cam_ok else "yok"))
    say("ok" if vids else "info", f"Video_Analiz: {len(vids)} video")
    say("ok" if shutil.which("ffmpeg") else "warn", "ffmpeg: " + ("var (olay klibi acik)" if shutil.which("ffmpeg") else "yok: olay klibi kaydedilmez (fotograf yine gider)"))
    env_t = (ROOT / ".env").read_text(encoding="utf-8") if (ROOT / ".env").exists() else ""
    tg = bool(env_value(env_t, "TELEGRAM_BOT_TOKEN", "")) and bool(env_value(env_t, "TELEGRAM_CHAT_ID", ""))
    say("ok" if tg else "info", "Telegram: " + ("ayarli" if tg else ".env'de TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID bos: bildirim kapali"))
    if not cam_ok and not vids:
        say("err", "Ne kamera ne video var: Video_Analiz/ klasorune bir .mp4 koy ve tekrar calistir.")
        problems.append("source")
    if not ARGS.skip_tests:
        t = run([venv_python(), "-m", "unittest", "discover", "-s", "tests"], capture=True, timeout=300)
        # unittest ozeti stderr'de; stdout'a alarm zili (\a) karisabilir, bos satirlari ele.
        lines = [l for l in (t.stderr or "").splitlines() if l.strip()] or [l for l in (t.stdout or "").splitlines() if l.strip()]
        say("ok" if t.returncode == 0 else "warn", "Birim testleri: " + (lines[-1].strip() if lines else f"cikis kodu {t.returncode}"))
    return problems


# ----------------------------------------------------------------------------- ana akis
def parse_args(argv=None):
    ap = argparse.ArgumentParser(description="OmniVision kur + baslat")
    ap.add_argument("--check", action="store_true", help="yalniz denetle: hicbir sey kurma/baslatma")
    ap.add_argument("--dry-run", action="store_true", help="neyi calistiracagini yaz, calistirma")
    ap.add_argument("--no-run", action="store_true", help="kur ama main.py'yi baslatma")
    ap.add_argument("--headless", action="store_true", help="OpenCV penceresi olmadan, yalniz web")
    ap.add_argument("--cpu", action="store_const", const="cpu", dest="torch_index", help="CPU torch'u zorla")
    ap.add_argument("--cuda", choices=["cu126", "cu128"], dest="torch_index", help="CUDA torch indeksini elle sec")
    ap.add_argument("--skip-tests", action="store_true")
    ap.add_argument("--reinstall", action="store_true", help="torch ve paketleri yeniden kur")
    return ap.parse_args(argv)


def main():
    global ARGS
    ARGS = parse_args()
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    os.chdir(ROOT)
    _log("---- start.py " + " ".join(sys.argv[1:]))
    mode = " (--check)" if ARGS.check else " (--dry-run)" if ARGS.dry_run else ""
    if not os.environ.get("OMNIVISION_BOOTSTRAPPED"):
        say("step", f"OmniVision baslatici{mode}")

    gpu, idx = step_preflight()
    interp = resolve_venv()
    if not in_venv():
        if not os.environ.get("OMNIVISION_BOOTSTRAPPED"):
            step_system_packages()
        if not step_venv(interp):
            say("info", "Bitti (kuru calisma/denetim kipi).")
            return 0
    step_torch(idx, gpu)
    step_packages()
    step_assets()
    step_web()
    problems = step_health()
    if problems:
        say("err", "Kritik sorun var, baslatilmadi: " + ", ".join(problems))
        return 1
    if ARGS.no_run or ARGS.check or ARGS.dry_run:
        say("ok", "Hazir. Baslatmak icin: python start.py")
        return 0
    say("step", "main.py baslatiliyor... (durdurmak: Q veya Ctrl+C)")
    env = dict(os.environ)
    if ARGS.headless:
        env["HEADLESS"] = "1"
    cmd = [str(venv_python()), str(ROOT / "main.py")]
    if IS_WIN:
        return subprocess.call(cmd, env=env, cwd=str(ROOT))
    os.execve(cmd[0], cmd, env)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("\n[!]  Iptal edildi.")
        sys.exit(130)
