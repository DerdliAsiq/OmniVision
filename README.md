# OmniVision: Tactical C2 Surveillance Platform

## Website

https://omnivision-q8xdmnay.manus.space/

## Overview

OmniVision is an open-source, edge-oriented surveillance and command-and-control (C2) platform for fixed facilities and field operations. It combines real-time object detection and tracking (YOLO + ByteTrack), a tactical HUD, an async SQLite evidence pipeline, and a FastAPI web terminal for remote monitoring and control.

Maintainer: DerdliAsiq. License: MIT (see `LICENSE`).

Current version: `2.0` (single source: `config.py: SystemState.VERSION`). Canonical model: `yolo26x` (single source: `config.py: SystemState.MODEL_NAME`).

## Features

- **Detection and tracking:** YOLO inference with configurable stride (`PROCESS_INTERVAL`), ByteTrack IDs, trace history, per-class target filtering with persistent selection ("iron memory").
- **C2 web terminal:** FastAPI + MJPEG (`/video_feed`), log search (`/api/logs` with `q/limit/offset`), summary, CSV export, media/source control, target selection, playback and volume commands. HTTP Basic Auth on all endpoints.
- **Evidence pipeline:** Async SQLite (`tactical_vision_v2.db` at `config.SystemState.DB_PATH`) in WAL mode, bounded queue, ALARM snapshots under `evidence_captures/`, 1-day retention with hourly purge.
- **HUD and telemetry:** OpenCV overlay with FPS, source label, playback state, CPU/RAM diagnostics, LiDAR readout, polygon zones, strobe highlight for locked targets.
- **Voice C2 (optional):** Offline faster-whisper (`whisper_model_local/`) with `alfa` wake word. Disabled by default; toggle at runtime.
- **LiDAR/sonar input:** Serial readout with simulation fallback when no port is present. Displayed only when enabled.
- **Source manager:** Camera, local video loop (`Video_Analiz/`), RTSP, generic HTTP streams, YouTube VOD (download + loop + seek) and YouTube LIVE (direct, no seek).

Horizon/skyline ROI for USV pitch/roll compensation is on the roadmap and not implemented.

## Hardware matrix

| Component | Field (Raspberry Pi 5) | HQ (reference) |
| :-------- | :--------------------- | :------------- |
| CPU | Cortex-A76 | AMD Ryzen 5 7535HS (3.3–4.4 GHz) |
| GPU | XNNPACK / Arm NEON (CPU) | NVIDIA RTX 2050 4 GB (CUDA, FP16) |
| RAM / Disk | 8 GB LPDDR4X | 16 GB DDR5 / 512 GB NVMe |
| YOLO model | `yolo26n` Nano / INT8 (planned) | `yolo26x` (canonical) |
| Expected | ~15–25 FPS | Depends on GPU, resolution, and stride |

## Quickstart

One command (creates the venv, installs the right torch for your GPU, downloads the model, creates `.env` with a random password, runs checks, starts the app):

```shell
python start.py        # Windows: py start.py
```

Useful flags: `--check` (inspect only), `--dry-run` (print what it would run), `--headless`, `--no-run`, `--cpu`, `--cuda cu126|cu128`, `--skip-tests`, `--reinstall`. Details go to `start.log`. Manual steps below.

```shell
# OS deps (Arch/Garuda example)
sudo pacman -S tk mpg123

git clone https://github.com/DerdliAsiq/OmniVision.git
cd OmniVision

python3 -m venv venv
source venv/bin/activate  # Windows: venv\Scripts\activate

# HQ / CUDA
pip install -r requirements.txt

# Field / Pi 5 / CPU-only (instead of the above)
# pip install -r requirements-pi.txt

# Pre-fetch model weights (also auto-fetched on first detector init)
python download_model.py

# Run (starts OpenCV loop + web server)
python main.py
```

Headless (no OpenCV window, web only):

```shell
HEADLESS=1 python main.py
```

Diagnostics:

```shell
python tests/test_project.py
python -m unittest discover -s tests -v   # behaviour tests (web/zone tests need fastapi+httpx / supervision)
python tools/test_mic.py   # microphone check for Voice C2
```

## Web terminal

Default: `http://127.0.0.1:8000`. LAN bind requires explicit opt-in (see Configuration).

- `GET /` — dashboard (Operations + Intelligence Archive; Preact UI, prebuilt in `static/`)
- `GET /api/state` — live state of every toggle/indicator (used by the UI)
- `GET /video_feed` — MJPEG stream
- `GET /api/logs?q=&limit=100&offset=0` — threat logs (dict rows, paginated)
- `GET /api/summary` — 24h distinct-object counts
- `GET /api/export_csv` — CSV report
- `GET /api/media` — local videos + playback state
- `GET /api/classes` — model class map
- `POST /api/command` — `toggle_alarm`, `toggle_hud`, `toggle_track`, `set_targets`, `set_source`, `play_pause`, `seek_fwd/back`, `vol_up/down/mute/max`
- `DELETE /api/wipe` — clears logs (VACUUM) and `ALARM_*` evidence images only

## Keyboard shortcuts

| Key | Action |
| :-- | :----- |
| `S` | Target selection menu |
| `C` | Source menu (camera / Video_Analiz / RTSP / YouTube) |
| `Space` | Pause / resume |
| `,` / `.` | −5s / +5s (seekable sources only) |
| `A` | Alarm mode on/off |
| `D` | HUD show/hide |
| `T` | Tracking overlay on/off |
| `V` | Voice C2 on/off |
| `H` | Debug overlay on/off |
| `Z` | Polygon zone on/off |
| `L` | LiDAR display on/off |
| `P` | Performance panel on/off |
| `Q` | Clean shutdown |

Source behavior:

- `Video_Analiz/*.mp4|avi|mov|mkv` — infinite loop with PTS pacing.
- RTSP (`rtsp://...`) — low-latency TCP, no seek.
- YouTube VOD — downloaded to `Video_Analiz/_yt_<id>.mp4`, then loop + seek. Requires `yt-dlp` + Node.js LTS (`winget install OpenJS.NodeJS.LTS` on Windows).
- YouTube LIVE — direct stream, no seek, 30 fps cap.
- ALARM snapshots go to `evidence_captures/` and are served at `/evidence_captures/<file>`.

Tk menus run on a single dedicated service thread and are non-blocking. To disable Tk entirely and use web only: `OMNIVISION_TK=0`.

## Voice commands

Enable with `[V]`, then prefix every command with the `alfa` wake word (example: `alfa alarm aktif`). Without the prefix the utterance is ignored.

| Utterance | Effect |
| :-------- | :----- |
| `alfa alarm aktif` | Alarm on |
| `alfa alarm kapat` | Alarm off |
| `alfa panel aç` | Show HUD |
| `alfa panel gizle` / `alfa panel kapat` | Hide HUD |

Requires `PyAudio`. If the engine reports not ready, check `pip install PyAudio` and `python tools/test_mic.py`. Model files live in `whisper_model_local/` (not committed; fetched on first run).

## Configuration

Copy `.env.example` to `.env`:

| Variable | Default | Notes |
| :------- | :------ | :---- |
| `C2_USERNAME` / `C2_PASSWORD` | `admin` / `1234` | Change in production. With defaults the server binds `127.0.0.1` only. |
| `C2_ALLOW_LAN` | `0` | Set `1` to bind `0.0.0.0` (trusted LAN/VPN only, no HTTPS). |
| `C2_PORT` | `8000` | Web port. |
| `LIDAR_PORT` / `LIDAR_BAUD` | `auto` / `115200` | Force e.g. `COM4` or `/dev/ttyUSB0`. |
| `PROCESS_INTERVAL` | `3` | Inference spacing in source frames (1 = every frame). Inference runs in its own thread, so display FPS no longer depends on it. |
| `MAX_FRAME_WIDTH` | `1280` | Wider frames (1080p/4K) are downscaled once on read; the model resizes to 640 anyway. `0` disables. |
| `TELEGRAM_BOT_TOKEN` / `TELEGRAM_CHAT_ID` | empty | Telegram alarm notifications (photo, then a clip). Create a bot with @BotFather; leave empty to disable. Secret: never commit `.env`. |
| `CLIP_PRE_SEC` / `CLIP_POST_SEC` | `5` / `5` | Seconds of video kept before/after an alarm (needs `ffmpeg`). |
| `NOTIFY_MIN_GAP_SEC` | `10` | Minimum gap between Telegram alarm notifications (all alarms are still recorded). |
| `OMNIVISION_PROFILE` | `0` | `1` logs per-stage timings (draw/HUD/web/imshow) and inference rate every 5 s. |
| `OMNIVISION_SYNC` | `0` | `1` runs inference inside the display loop (old behaviour, for comparison). |
| `OMNIVISION_TK` | `1` | `0` disables Tk menus. |
| `HEADLESS` | `0` | `1` disables the OpenCV window. |

Security notes: Basic Auth without TLS, no rate limiting — do not expose to the internet. Use LAN/VPN. `DELETE /api/wipe` is destructive (confirmation in UI + auth required).

## Models

The web panel's **Model** tab lists YOLO26 (n/s/m/l/x), RT-DETR, RF-DETR and YOLOE (open-vocabulary: type the classes, e.g. `boat, ship, buoy`) with descriptions, licence, size and relative speed/accuracy. Selecting one loads it in the background (the current model keeps running) and your selected targets are carried over by name; the choice is remembered in `model_selection.json`. Weights download on first use (RF-DETR Nano is ~349 MB; YOLOE needs internet + `git` the first time). The speed/accuracy bars are relative estimates: measure on your own footage with `python tools/compare_models.py video.mp4`. Licences differ: YOLO26/RT-DETR/YOLOE are AGPL-3.0 (Ultralytics), RF-DETR is Apache-2.0.

## Web UI development

The UI source is in `web/` (Preact + Vite). The built files in `static/` are committed, so running OmniVision needs no Node. To change the UI:

```shell
cd web && npm install
npm run dev     # dev server, proxies /api and /video_feed to 127.0.0.1:8000
npm run build   # writes ../static
```

## Dependencies

- `ultralytics` — YOLO core (`config.py: SystemState.MODEL_NAME`)
- `supervision` — annotators + ByteTrack
- `fastapi` + `uvicorn` — C2 server
- `opencv-python` — capture, MJPEG encoding
- `Pillow` — HUD drawing (Turkish glyphs, responsive layout)
- `torch` — CUDA (`requirements.txt`) or CPU (`requirements-pi.txt`)
- `faster-whisper`, `SpeechRecognition`, `PyAudio` — Voice C2
- `pyserial`, `psutil`, `pygame`, `python-dotenv`, `yt-dlp`

## Repository hygiene

Not committed (see `.gitignore`): `*.pt`, `*.db*`, `whisper_model_local/`, `Video_Analiz` media, `evidence_captures` images, `venv/`. Tracked placeholders: `Video_Analiz/README.txt`, `evidence_captures/.gitkeep`.

## License

MIT. See `LICENSE`.
