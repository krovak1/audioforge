"""Ekvalizér, limiter a spektrum (numpy). Bez Qt."""
import numpy as np

BANDS = (60, 170, 310, 600, 1000, 3000, 6000, 12000, 14000, 16000)
PRESETS = {
    "Vypnuto": [0] * 10, "Rock": [5, 3.5, -2, -3, -1.5, 2, 4.5, 5.5, 5.5, 5.5], "Pop": [-1, 2.5, 4, 4.5, 3, -.5, -1.5, -1.5, -1, -1],
    "Dance": [6, 4.5, 1.5, 0, 0, -3, -4, -4, 0, 0], "Techno": [5, 3.5, 0, -3, -2.5, 0, 5, 6, 6, 5.5],
    "Klasika": [0, 0, 0, 0, 0, 0, -4, -4, -4, -5.5], "Jazz": [3, 2, 1, 1.5, -1, -1, 0, 1, 2, 3],
    "Více basů": [6.5, 6, 5.5, 3.5, 1, -2, -5, -6, -6.5, -6.5], "Více výšek": [-6, -6, -6, -2.5, 1.5, 6.5, 9, 9, 9, 9.5],
    "Hlas": [-3, -2, 0, 3, 4.5, 4.5, 3, 1, 0, -1.5], "Sluchátka": [3, 6.5, 3.5, -2, -1.5, 1, 3, 5.5, 7.5, 8.5],
    "Potichu (loudness)": [6, 4, 1, 0, -1, 0, 1.5, 4, 5, 5],
}
TAPS, NFFT = 2048, 8192


def _fir(db):
    """Minimálně fázový FIR filtr z křivky v dB (bez slyšitelného zpoždění)."""
    n = 8192
    c = np.fft.irfft(np.log(10 ** (db / 20)), n)
    w = np.zeros(n)
    w[0] = w[n // 2] = 1
    w[1:n // 2] = 2
    h = np.fft.irfft(np.exp(np.fft.rfft(c * w)), n)[:TAPS]
    h[-256:] *= np.linspace(1, 0, 256)
    return np.fft.rfft(h, NFFT)[:, None].astype(np.complex64)


def response(gains, preamp, rate):
    """Desetipásmový ekvalizér."""
    f = np.fft.rfftfreq(8192, 1 / rate)
    db = np.interp(np.log(np.maximum(f, 1)), np.log(BANDS), np.asarray(gains, float)) + preamp
    db[40:-40] = np.convolve(db, np.ones(9) / 9, "same")[40:-40]
    return _fir(db)


def channel(low, mid, high, sweep, rate):
    """Kanál mixpultu: tři pásma v dB a filtr (−1 = dolní propust zavřená, 0 = vypnuto, 1 = horní propust)."""
    f = np.maximum(np.fft.rfftfreq(8192, 1 / rate), 4)
    lo, hi = 1 / (1 + (f / 250) ** 4), 1 / (1 + (2500 / f) ** 4)
    db = low * lo + high * hi + mid * np.maximum(0, 1 - lo - hi)
    if sweep > .02:
        db -= 10 * np.log10(1 + (20 * 400 ** sweep / f) ** 8)
    elif sweep < -.02:
        db -= 10 * np.log10(1 + (f / (18000 * 120 ** sweep)) ** 8)
    return _fir(np.maximum(db, -70))


class Equalizer:
    def __init__(self, rate):
        self.rate, self.on = rate, False
        self.hist = np.zeros((TAPS, 2), np.float32)
        self.H = self.new = None
        self.was = False

    def set(self, on, preamp, gains):
        self.new = (bool(on), response(gains, preamp, self.rate) if on else None)

    def curve(self, H):
        """Přímo hotová křivka (kanál mixpultu); None = beze změny zvuku."""
        self.new = (H is not None, H)

    def _filt(self, x, H):
        if H is None:
            return x[TAPS:]
        return np.fft.irfft(np.fft.rfft(x, NFFT, axis=0) * H, NFFT, axis=0)[TAPS:len(x)].astype(np.float32)

    def process(self, x):
        """x: (n, 2), n ≤ NFFT − TAPS. Změna nastavení se prolne, aby nelupla."""
        b = np.concatenate((self.hist, x))
        self.hist = b[-TAPS:].copy()
        new, self.new = self.new, None
        if new is None:
            return self._filt(b, self.H)
        old, self.H = self.H, new[1]
        r = np.linspace(0, 1, len(x), dtype=np.float32)[:, None]
        return self._filt(b, old) * (1 - r) + self._filt(b, self.H) * r


class Limiter:
    """Zabrání praskání, když ekvalizér nebo ReplayGain zvuk přebudí."""
    def __init__(self):
        self.g = 1.0

    def process(self, x):
        peak = float(np.abs(x).max()) if len(x) else 0.0
        want = min(1.0, 0.985 / peak) if peak > 0 else 1.0
        new = want if want < self.g else min(want, self.g + 0.01)
        if new != 1.0 or self.g != 1.0:
            n = len(x)
            ramp = np.full((n, 1), new, np.float32)
            k = min(64, n)
            ramp[:k, 0] = np.linspace(self.g, new, k)
            x = np.clip(x * ramp, -1, 1)
        self.g = new
        return x


class Spectrum:
    def __init__(self, n=2048):
        self.n, self.win = n, np.hanning(n).astype(np.float32)
        self._edges = {}

    def bars(self, mono, rate, count):
        """count hodnot 0–1 v logaritmických pásmech 40 Hz – 16 kHz."""
        key = (count, rate)
        if key not in self._edges:
            f = np.geomspace(40, min(16000, rate / 2.1), count + 1) * self.n / rate
            lo = np.floor(f[:-1]).astype(int)
            self._edges = {key: (np.maximum(lo, 1), np.maximum(np.ceil(f[1:]).astype(int), lo + 1), f)}
        lo, hi, f = self._edges[key]
        m = np.abs(np.fft.rfft(mono[-self.n:] * self.win)) * (4 / self.n)
        v = np.array([m[a:b].max() for a, b in zip(lo, hi)])
        narrow = f[1:] - f[:-1] < 1
        if narrow.any():        # basy: mezi vzorky FFT se interpoluje, jinak by sousední sloupce byly stejné
            mid = (f[1:] + f[:-1]) / 2
            v[narrow] = np.interp(mid[narrow], np.arange(len(m)), m)
        db = 20 * np.log10(v + 1e-7) + np.linspace(0, 14, count)    # vyrovnání poklesu hudby k výškám
        return np.clip((db + 62) / 60, 0, 1)
