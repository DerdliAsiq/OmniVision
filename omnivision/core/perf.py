"""Hafif asama zamanlayicisi. OMNIVISION_PROFILE=1 iken main.py her 5 sn'de bir ozet loglar:
hangi asama (cizim, HUD, web, imshow, tus bekleme) ne kadar ms aliyor, kac kare/sn isleniyor."""
import time


class StageProfiler:
    def __init__(self, enabled=False, interval=5.0, clock=time.perf_counter):
        self.enabled = bool(enabled)
        self.interval = interval
        self._clock = clock
        self._sum = {}
        self._frames = 0
        self._t = clock()
        self._window_start = self._t

    def lap(self, name):
        """Bir onceki lap/begin'den bu yana gecen ms'yi 'name' asamasina yaz."""
        if not self.enabled:
            return
        now = self._clock()
        self._sum[name] = self._sum.get(name, 0.0) + (now - self._t) * 1000.0
        self._t = now

    def begin(self):
        if self.enabled:
            self._t = self._clock()

    def frame(self, new_frames=1):
        """Dongu sonu: yeni islenen kare sayisini ekle. Pencere dolduysa (summary_str, ) dondur, yoksa None."""
        if not self.enabled:
            return None
        self._frames += new_frames
        now = self._clock()
        span = now - self._window_start
        if span < self.interval:
            return None
        parts = " ".join(f"{k}={v / max(self._frames, 1):.1f}ms" for k, v in self._sum.items())
        text = f"[PROFIL] {self._frames / span:.1f} kare/sn | kare basina: {parts}"
        self._sum, self._frames, self._window_start = {}, 0, now
        return text
