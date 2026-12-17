# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

OmniVision: a single-process Python surveillance/C2 app. YOLO detection + ByteTrack tracking on a video source, an OpenCV HUD window, an async SQLite evidence log, and a FastAPI web terminal, all running inside one process. It has two hardware targets: an HQ machine with a CUDA GPU (`requirements.txt`, torch cu124) and a Raspberry Pi 5 that runs on CPU only (`requirements-pi.txt`). Code comments, log strings and `proje.md` are in Turkish; the README is in English.

## Commands

```bash
python start.py                        # one-shot setup + launch (venv, GPU-matched torch, model, .env, checks); --check / --dry-run to preview
pip install -r requirements.txt        # manual: install CUDA torch first (see header of requirements.txt); Pi: requirements-pi.txt
python download_model.py [model_name]  # pre-fetch <MODEL_NAME>.pt into CWD
python main.py                         # OpenCV window + web server on 127.0.0.1:8000
HEADLESS=1 python main.py              # web only, no window, no keyboard hotkeys
python test_project.py                 # validation suite (9 checks, mostly source-text asserts), exit code 0/1
python -m unittest discover -s tests -v  # behaviour tests; web/zone tests skip if fastapi+httpx / supervision missing
python test_mic.py                     # microphone check for Voice C2
python tools/compare_models.py Video_Analiz/x.mp4 --models yolo26n,yolo26x,rfdetr-nano   # per-model ms/frame, detections, agreement with the first model, sample frames in compare_out/
python tools/bench.py Video_Analiz/x.mp4 --seconds 20   # headless pipeline benchmark: per-stage ms + on-screen FPS (--sync / --max-width 0 / --model for comparisons)
```

There is no linter or build step. `test_project.py` is a hand-rolled `ValidationSuite` (each `test_N` is a property returning a callable); `tests/test_core.py` holds the stdlib `unittest` behaviour tests. Run one `ValidationSuite` check like this:

```bash
python -c "from test_project import ValidationSuite as V; s=V(); s.test_3(); print(s.passed, s.failed)"
```

Web UI (Preact + Vite): sources in `web/`, the built output is committed in `static/` and served by FastAPI, so running the app needs no Node. After editing `web/src`: `cd web && npm install && npm run build` (dev server with API proxy: `npm run dev`).

OS deps: `tk` (Tk menus), `ffmpeg` (alarm clips; `start.py` installs it) and `mpg123`. YouTube sources need `yt-dlp` and Node.js.

## Architecture

**Shared global state is `config.SystemState`**: a class with mutable class attributes, never instantiated. Hotkeys, the web `/api/command`, voice commands and the Tk menus all toggle flags on it (`ALARM_MODE`, `TRACKING_ACTIVE`, `ACTIVE_TARGET_IDS`, `POLYGON_ZONES_ACTIVE`, …). The detector, UI and engine read those flags every frame. `config.py` calls `load_dotenv()`, so it reads `.env` at import time. It is the single source for `VERSION`, `MODEL_NAME`, `DB_PATH`, `EVIDENCE_DIR`, `VIDEO_DIR`; `__init__.py`, the detector and the tests read from it. Do not hardcode these values elsewhere.

**Thread layout** (all daemon threads, orchestrated by `main.py`):
- Main thread: the frame loop. It only *draws*: for each NEW frame (`engine.frame_id` changed) it `pipeline.submit()`s the frame, draws the latest detections with `detector.draw()`, then `ui.draw_dashboard()` → `update_video_frame()` → `cv2.imshow` and hotkeys; between frames it sleeps in `engine.wait_for_frame()`. The HUD/web/imshow refresh only on new frames (or every 100 ms). The per-object log cooldown (`LOG_COOLDOWN`) and ALARM evidence snapshots are handled here.
- `InferencePipeline` (`omni_pipeline.py`): worker thread that runs `detector.infer()` on the newest submitted frame (older ones are dropped, `PROCESS_INTERVAL` spacing kept) and hands threats back via `pop_threats()`. This keeps display FPS at source FPS regardless of inference time; model/imgsz/conf are unchanged. `OMNIVISION_SYNC=1` restores the old in-loop `detector.process()`; `OMNIVISION_PROFILE=1` logs per-stage ms every 5 s (`perf.py`).
- `OmniEngine` (`omni_engine.py`): the capture thread. It classifies sources as camera / video / rtsp / stream / youtube-vod / youtube-live. Every source goes through `validate_source()` (allowed: camera index, `Video_Analiz` files, rtsp/rtmp/http(s), host-checked YouTube); unknown strings used to reach `cv2.VideoCapture`/yt-dlp. A dropped camera is reconnected with backoff (max 20 tries). `engine.frame_id` + `wait_for_frame()` let `main.py` skip unchanged frames without busy-waiting; `get_frame()` returns the shared array (no copy), so never mutate it in place (`detector.draw` copies). Frames wider than `MAX_FRAME_WIDTH` (default 1280) are downscaled once on read. YouTube VODs are downloaded as H.264 ≤720p ≤30 fps video-only (`YT_DOWNLOAD_FORMAT`); the old `mp4/...` selector picked 4K/60fps AV1, which was the 'slow only on YouTube' cause. `request_switch()` opens the new source in a worker thread while the old frame stays on screen (`is_connecting()`), then swaps under `self.lock`. YouTube VODs are downloaded to `Video_Analiz/_yt_<id>.mp4` and then played as a looping, seekable local file; live sources are not seekable. The engine publishes playback state back into `SystemState` (`PLAY_*`, `SEEKABLE`, `CURRENT_SOURCE_LABEL`).
- `OmniDatabase`: a bounded `queue.Queue(1000)` and one writer thread, SQLite in WAL mode, hourly purge (`LOG_RETENTION_DAYS`). `log_threat()` returns whether the queue accepted the row. `main.py` writes the ALARM JPG **only if accepted**, so that no orphan evidence files are left behind; keep that ordering. Rows carry `session` (`SystemState.TRACK_SESSION`, renewed by `detector.reset_history()`) because ByteTrack IDs restart at 1; count objects by `(object_id, session)`. `main.py` logs STANDARD events once per object and snapshots ALARM JPGs at most every `ALARM_SNAPSHOT_INTERVAL` seconds per object. `stop()` drains the queue before clearing `is_running`.
- Web: uvicorn runs `tactical_web_dashboard.app` in its own thread. `main.py` injects the engine and detector via `set_engine_ref()` so the web terminal can switch sources. `GET /api/state` is the UI's single read point (all toggle/indicator state, polled each second). The UI (`static/`, `/assets/*`) is served by authenticated routes too. Every endpoint uses HTTP Basic Auth (`verify_credentials`), including `/evidence_captures/{name}`, which is an authenticated route, not a `StaticFiles` mount (mounts bypass `Depends`). DB endpoints are plain `def` (threadpool). MJPEG frames are downscaled to 480p and encoded once per frame (`latest_seq`) for all clients.
- HUD (`omni_ui.py` + `hud_text.py`): all drawing is Pillow (Turkish glyphs), layout scales with frame height and flows (no fixed pixel coordinates); fonts come from system TTFs or an optional `fonts/` folder. Palette lives in `theme.py` and is shared with the web CSS (`web/src/theme.css`, checked by a test) and Tk (`tk_theme.py`).
- Alarm evidence (`omni_recorder.py`, `omni_notify.py`): `ClipRecorder` keeps a JPEG ring buffer of the last seconds of drawn frames (fed by `recorder.push()` in the main loop) and, on an ALARM snapshot, writes `ALARM_obj<ID>_<ts>.mp4` (H.264 via ffmpeg, `CLIP_PRE_SEC` before + `CLIP_POST_SEC` after) on its own threads. `TelegramNotifier` (stdlib urllib, queue + retries) sends the photo, then the clip when ready; `AlarmGate` spaces Telegram alarm notifications by `NOTIFY_MIN_GAP_SEC` (recording/archiving is still per alarm). The bot token/chat id live only in `.env` and are never returned by any API or logged (errors are redacted); `/api/state` exposes only `notify.configured/enabled/sent/last_error`. `threat_logs.clip_path` links the clip; purge/wipe delete clips too. `TELEGRAM_API_BASE` overrides the API URL (tests).
- Models (`models.py`, `omni_backends.py`, `model_manager.py`): `models.CATALOG` is the single list of selectable detectors (YOLO26 n/s/m/l/x, RT-DETR l/x, RF-DETR nano..large, YOLOE-26 text-prompt + one prompt-free) with Turkish descriptions, licence, sizes and *relative* speed/accuracy scores. `build_backend()` returns a backend with `predict(frame) -> sv.Detections` and `names {id: name}`; `UltralyticsBackend` owns device/FP16/warm-up, `RFDETRBackend` feeds RGB and maps RF-DETR's COCO-91 ids via `rfdetr.assets.coco_classes`. `ModelManager.request(id, prompts)` loads in a worker thread (old model keeps running), then `detector.swap_backend()` swaps under the inference lock, remaps the selected targets BY NAME (class ids differ per model), resets tracking and frees the old model; the choice is saved to `model_selection.json` and reloaded at start. Only catalogue ids are accepted (`POST /api/model`), YOLOE prompts are sanitised. YOLOE text prompts need internet + git on first use (Ultralytics auto-installs `clip`). `tools/compare_models.py` measures models on your own video. The OpenCV window's [M] key opens `model_menu.py` (Tk list + description + speed/accuracy bars, YOLOE prompt box) which calls the same `ModelManager.request()`; `ModelBanner` turns `ModelManager.state()` into `SystemState.MODEL_BANNER`, drawn as a HUD chip (loading / done / error).
- `OmniVoice` (faster-whisper, `alfa` wake word) and `OmniLidar` (serial, with a simulation fallback) each run their own listener thread.
- Tk menus (`target_menu.py` [S], `media_menu.py` [C], `model_menu.py` [M]): every Tk call must go through `tk_policy.submit()`, which runs it on one dedicated Tk service thread. Never call `tk.Tk()` from another thread, because that causes Tcl cross-thread delete errors (see the `tk_policy.py` docstring). `OMNIVISION_TK=0` disables Tk entirely, and `tk_policy.shutdown()` must run before process exit.

**Detector** (`omni_detector.py`): runs inference every `PROCESS_INTERVAL` frames and redraws cached detections on the frames in between. It loads `<MODEL_NAME>.engine` if that file exists, otherwise `<MODEL_NAME>.pt`. On CUDA it uses FP16 via `quantize=16` (the ultralytics ≥8.4 API, not `half=True`). If warmup runs out of memory, it falls back to 480p on CPU. Each threat has an `event_type` of `STANDARD`, `ALARM` (inside a polygon zone, or alarm mode with a selected target class) or `ANOMALY` (loitering past `LOITER_THRESHOLD`). Zones are drawn by `_draw_zone` (not `sv.PolygonZoneAnnotator`, which crashes on numpy>=2.5); ByteTrack comes from the `trackers` package (`new_tracker()` in `omni_detector.py`; `sv.ByteTrack` was removed in supervision 0.27) and needs `supervision>=0.31`; it assigns an id only from a track's second inference, so unconfirmed (-1) detections are dropped. Polygon zone coordinates are given in a 1280x720 reference frame; `_build_zones()` rescales them to the actual frame size and rebuilds when it changes. FP16 args live in `self.infer_kw` (`quantize=16`, falling back to `half=True` if the installed ultralytics rejects `quantize`). A tracked object keeps its loiter timer through up to 5 s of missed detections.

## Security constraints already in place

- `main.py:run_web_server` binds to `0.0.0.0` only when `C2_ALLOW_LAN=1` **and** `SystemState.C2_USES_DEFAULT_CREDS` is false (default `admin/1234` or the `.env.example` placeholder password counts as default). Otherwise it stays on `127.0.0.1`. Keep that guard.
- `DELETE /api/wipe` deletes only the log rows and `ALARM_*` images.

## Not in the repo

Model weights (`*.pt`, `*.engine`), `whisper_model_local/`, `*.db`, media files in `Video_Analiz/`, evidence images and `.env` are all gitignored. Note that `*.jpg` and `*.png` are gitignored repo-wide. `horizon_engine.py` appears in `proje.md`, but it is roadmap only and does not exist.
