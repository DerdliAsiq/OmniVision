#!/usr/bin/env python3
"""Modelleri KENDI videonda yan yana olcer (tahmin degil, olcum).

    python tools/compare_models.py Video_Analiz/ornek.mp4
    python tools/compare_models.py Video_Analiz/ornek.mp4 --models yolo26n,yolo26m,rfdetr-nano --frames 40
    python tools/compare_models.py Video_Analiz/ornek.mp4 --models yoloe-26s --prompts "boat, ship, buoy"

Videodan esit aralikli kareler secilir; her model ayni karelerde calisir. Tablo:
  ms/kare (medyan)  : cikarim suresi (ilk isinma karesi haric)
  tespit/kare       : ortalama nesne sayisi          guven: ortalama guven
  uyum %            : REFERANS modelle (listedeki ilk) ayni sinifta ve IoU>=0.5 ortusen kutu orani (F1).
                      Referans gercek degildir: yuksek uyum "ayni seyi goruyor" demektir, "dogru" demek degil.
Her model icin ilk karenin kutulu ornegi compare_out/<model>.jpg olarak kaydedilir.
"""
import argparse
import os
import statistics
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.chdir(ROOT)


def iou(a, b):
    ix1, iy1, ix2, iy2 = max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3])
    inter = max(0.0, ix2 - ix1) * max(0.0, iy2 - iy1)
    union = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / union if union > 0 else 0.0


def f1_against(ref, other):
    """ref/other: [(ad, [x1,y1,x2,y2]), ...]. Ayni ad + IoU>=0.5 acgozlu eslesme -> F1."""
    used, tp = set(), 0
    for name, box in other:
        best, best_i = 0.0, None
        for i, (rn, rb) in enumerate(ref):
            if i in used or rn != name:
                continue
            v = iou(box, rb)
            if v > best:
                best, best_i = v, i
        if best >= 0.5:
            used.add(best_i)
            tp += 1
    if not ref and not other:
        return 1.0
    prec = tp / len(other) if other else 0.0
    rec = tp / len(ref) if ref else 0.0
    return 2 * prec * rec / (prec + rec) if (prec + rec) else 0.0


def sample_frames(video, n):
    import cv2
    cap = cv2.VideoCapture(video)
    total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    idx = [int(i * max(total - 1, 1) / max(n - 1, 1)) for i in range(n)] if total > 0 else list(range(n))
    frames = []
    for i in idx:
        cap.set(cv2.CAP_PROP_POS_FRAMES, i)
        ok, f = cap.read()
        if ok:
            h, w = f.shape[:2]
            if w > 1280:
                f = cv2.resize(f, (1280, int(h * 1280 / w)), interpolation=cv2.INTER_AREA)
            frames.append(f)
    cap.release()
    return frames


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("video")
    ap.add_argument("--models", default="yolo26n,yolo26s,yolo26x", help="virgullu model kimlikleri (models.py); ilki referans")
    ap.add_argument("--frames", type=int, default=20)
    ap.add_argument("--prompts", default="", help="YOLOE modelleri icin sinif metinleri (virgullu)")
    a = ap.parse_args()

    import cv2
    import supervision as sv
    from omnivision.core import models
    from omnivision.core.omni_backends import build_backend

    frames = sample_frames(a.video, a.frames)
    if len(frames) < 2:
        raise SystemExit("[X] Videodan kare okunamadi.")
    prompts = [p.strip() for p in a.prompts.split(",") if p.strip()]
    os.makedirs("compare_out", exist_ok=True)
    ref_dets = None
    rows = []
    for mid in [m.strip() for m in a.models.split(",") if m.strip()]:
        info = models.get(mid)
        if info is None:
            print(f"[!] Bilinmeyen model atlandi: {mid}")
            continue
        print(f"... {info.label} yukleniyor", flush=True)
        try:
            b = build_backend(info, prompts)
        except Exception as e:
            print(f"[X] {mid} yuklenemedi: {e}")
            continue
        b.predict(frames[0])  # isinma
        ms, per_frame, confs = [], [], []
        for f in frames:
            t = time.perf_counter()
            det = b.predict(f)
            ms.append((time.perf_counter() - t) * 1000)
            per_frame.append([(b.names.get(int(c), str(int(c))), xy.tolist()) for c, xy in zip(det.class_id, det.xyxy)])
            confs += [float(x) for x in det.confidence]
        if ref_dets is None:
            ref_dets = per_frame
        agree = statistics.mean(f1_against(r, o) for r, o in zip(ref_dets, per_frame)) * 100
        det0 = b.predict(frames[0])
        labels = [f"{b.names.get(int(c), c)} {x:.2f}" for c, x in zip(det0.class_id, det0.confidence)]
        img = sv.LabelAnnotator().annotate(sv.BoxAnnotator().annotate(frames[0].copy(), det0), det0, labels)
        cv2.imwrite(os.path.join("compare_out", f"{mid}.jpg"), img)
        rows.append((mid, statistics.median(ms), statistics.mean(len(p) for p in per_frame),
                     statistics.mean(confs) if confs else 0.0, agree, b.device))
        b.close()

    print(f"\nvideo={a.video}  kare={len(frames)}  referans={rows[0][0] if rows else '-'}")
    print(f"{'model':<14}{'ms/kare':>10}{'tespit/kare':>13}{'guven':>8}{'uyum %':>9}  cihaz")
    for mid, med, cnt, conf, agree, dev in rows:
        print(f"{mid:<14}{med:>10.0f}{cnt:>13.1f}{conf:>8.2f}{agree:>9.0f}  {dev}")
    print("\nOrnek kareler: compare_out/<model>.jpg  (uyum referansa gore; 'dogruluk' degil, ayni seyi gormedir)")


if __name__ == "__main__":
    main()
