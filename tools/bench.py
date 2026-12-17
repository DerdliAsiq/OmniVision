#!/usr/bin/env python3
"""OmniVision hat benchmark'i: pencere acmadan bir videoyu gercek hatta (okuma -> cikarim -> cizim -> HUD -> web)
isler ve asama basina ms + ekranda gorulecek kare hizini yazar. Optimizasyon oncesi/sonrasi kiyas icin.

    python tools/bench.py Video_Analiz/ornek.mp4 --seconds 20
    python tools/bench.py Video_Analiz/ornek.mp4 --sync          # eski senkron cikarim (kiyas)
    python tools/bench.py Video_Analiz/ornek.mp4 --max-width 0   # genislik sinirini kapat (kiyas)
    python tools/bench.py Video_Analiz/ornek.mp4 --model yolo26n # daha kucuk model (hizli deneme)
"""
import argparse
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.chdir(ROOT)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("video")
    ap.add_argument("--seconds", type=float, default=20.0)
    ap.add_argument("--sync", action="store_true", help="cikarimi ana dongude calistir (eski davranis)")
    ap.add_argument("--max-width", type=int, default=None, help="girdi genislik siniri (0=kapali)")
    ap.add_argument("--model", default=None, help="model adi (varsayilan: config MODEL_NAME)")
    a = ap.parse_args()

    from omnivision.config import SystemState
    if a.max_width is not None:
        SystemState.MAX_FRAME_WIDTH = a.max_width
    SystemState.SHOW_DASHBOARD = True

    from omnivision.server import tactical_web_dashboard as web
    from omnivision.core.omni_detector import OmniDetector
    from omnivision.core.omni_engine import OmniEngine
    from omnivision.core.omni_pipeline import InferencePipeline
    from omnivision.ui.omni_ui import TacticalUI
    from omnivision.core.perf import StageProfiler

    engine = OmniEngine(source=os.path.abspath(a.video))
    detector = OmniDetector(a.model)
    ui = TacticalUI()
    pipeline = None if a.sync else InferencePipeline(detector)
    web._active_streams = 1  # web kucultme maliyetini de olc
    prof = StageProfiler(True, interval=1e9)
    engine.start()
    while engine.get_frame() is None:
        time.sleep(0.01)

    print(f"video={a.video} mod={'SENKRON' if a.sync else 'ASENKRON'} max_width={SystemState.MAX_FRAME_WIDTH} "
          f"cihaz={detector.device} model={a.model or SystemState.MODEL_NAME}")
    last_fid, fps_ema, last_new = None, 0.0, None
    shown = 0
    t_start = time.time()
    infer_calls_sync = 0
    frame = engine.get_frame()
    while time.time() - t_start < a.seconds:
        prof.begin()
        frame = engine.get_frame()
        fid = engine.frame_id
        now = time.time()
        if fid != last_fid:
            if pipeline is not None:
                pipeline.submit(frame, fid)
                processed = detector.draw(frame)
            else:
                processed, _ = detector.process(frame)
                infer_calls_sync += 1
            last_fid = fid
            if last_new is not None and now > last_new:
                inst = 1.0 / (now - last_new)
                fps_ema = inst if fps_ema == 0.0 else 0.85 * fps_ema + 0.15 * inst
            last_new = now
            prof.lap("cizim")
            final = ui.draw_dashboard(processed, fps_ema, engine, pipeline.infer_ms if pipeline else 0.0)
            prof.lap("hud")
            web.update_video_frame(final)
            prof.lap("web")
            shown += 1
            prof.frame(1)
        engine.wait_for_frame(last_fid, 0.02)

    dur = time.time() - t_start
    frame_ms = {k: v / max(shown, 1) for k, v in prof._sum.items()}
    src_h, src_w = frame.shape[:2]
    print(f"islenen kare boyutu : {src_w}x{src_h}")
    print(f"EKRANDA GORULEN FPS : {shown / dur:.1f}  (kaynak {engine.video_fps:.0f} fps)")
    if pipeline is not None:
        print(f"cikarim             : {pipeline.infer_ms:.0f} ms/cagri, {pipeline.infer_hz:.1f} cagri/sn, atlanan kare {pipeline.frames_skipped}")
    else:
        print(f"cikarim             : ana donguda, {infer_calls_sync} cagri / {dur:.0f} sn")
    print("kare basina ms      : " + "  ".join(f"{k}={v:.1f}" for k, v in frame_ms.items()))
    if pipeline is not None:
        pipeline.stop()
    engine.stop()


if __name__ == "__main__":
    main()
