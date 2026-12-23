"""DJ pult: dva virtuální gramofony a mixpult. Bez Qt; render() volá zvukové vlákno.

Skladba je celá v paměti, takže jde scratchovat, skákat na cue body a dělat smyčky bez čekání.
Okno jen nastavuje hodnoty, zvukové vlákno si je bere na začátku každého bloku.
"""
import os
import queue
import subprocess
import threading

import numpy as np

from . import autodj, store
from .dsp import Equalizer, channel
from .streams import NOWIN, ffmpeg

WAVE_FPS = 150
MAX_MIN = 20
FX = ("echo", "flanger", "gate")


def load_pcm(src, rate):
    p = subprocess.run([ffmpeg(), "-nostdin", "-v", "error", "-i", src, "-map", "0:a:0", "-ac", "2", "-ar", str(rate),
                        "-t", str(MAX_MIN * 60), "-f", "s16le", "pipe:1"], capture_output=True, timeout=400, **NOWIN)
    a = np.frombuffer(p.stdout[:len(p.stdout) // 4 * 4], np.int16).reshape(-1, 2)
    if not len(a):
        raise ValueError(p.stderr.decode("utf-8", "replace").strip()[-160:] or "Prázdný soubor")
    return a


def waveform(pcm, rate):
    """(N, 3) hlasitost basů, středů a výšek po 1/150 s v rozsahu 0–1."""
    hop, win = rate // WAVE_FPS, 1024
    m = pcm.astype(np.float32).mean(1) / 32768
    m = np.concatenate((np.zeros(win // 2, np.float32), m, np.zeros(win, np.float32)))
    fr = np.lib.stride_tricks.sliding_window_view(m, win)[::hop]
    w = np.hanning(win).astype(np.float32)
    f = np.fft.rfftfreq(win, 1 / rate)
    cut = [f < 200, (f >= 200) & (f < 2500), f >= 2500]
    out = []
    for i in range(0, len(fr), 4096):
        e = np.abs(np.fft.rfft(fr[i:i + 4096] * w, axis=1)) ** 2
        out.append(np.stack([np.sqrt(e[:, c].sum(1)) for c in cut], 1))
    v = np.concatenate(out)
    top = np.percentile(v.sum(1), 99.5) + 1e-9
    return np.clip(v / top * np.array([1.0, 1.15, 1.7]), 0, 1).astype(np.float32)


def _cues_file(path):
    import hashlib
    return os.path.join(store.data_dir("cues"), hashlib.sha1(path.encode()).hexdigest() + ".json")


class Loaded:
    """Výsledek načtení skladby (připraví pracovní vlákno)."""
    def __init__(self, track, src, rate):
        self.track, self.pcm = track, load_pcm(src, rate)
        try:
            self.ana = autodj.analyze(track, src)
        except Exception:  # noqa: BLE001 – bez rozboru se dá hrát, jen nejde sync
            self.ana = {}
        self.wave = waveform(self.pcm, rate)
        n = len(self.pcm) // 4096 * 4096
        r = np.sqrt((self.pcm[:n:4].astype(np.float32).mean(1).reshape(-1, 1024) ** 2).mean(1)) / 32768 if n else np.ones(1)
        self.gain = float(np.clip(.16 / (np.percentile(r, 85) + 1e-6), .4, 2.5))
        d = store.read_json(_cues_file(track.path), {}) or {}
        c = d.get("hot") if isinstance(d.get("hot"), list) else []
        self.hot = [x if isinstance(x, (int, float)) else None for x in (c + [None] * 8)[:8]]


class Stretch:
    """Zámek tóniny (WSOLA): mění tempo beze změny výšky."""
    W, S = 2048, 400

    def __init__(self, pos):
        self.H = self.W // 2
        self.win = np.hanning(self.W + 1)[:-1].astype(np.float32)[:, None]
        self.fifo, self.nom, self.last = np.zeros((0, 2), np.float32), float(pos), None
        self.ola = np.zeros((self.W, 2), np.float32)
        self.first = True

    def read(self, deck, n, vel):
        while len(self.fifo) < n:
            if self.first:          # první půlokno navazuje na předchozí zvuk
                self.first = False
                a = int(self.nom) - self.H
                self.ola = deck.raw(a, self.W) * self.win
                self.last = a
                self.fifo = np.zeros((0, 2), np.float32)
                self._shift()
                continue
            base = int(self.nom)
            want = deck.raw(self.last + self.H, self.H)[::4].sum(1)
            area = deck.raw(base - self.S, self.H + 2 * self.S)[::4].sum(1)
            d = (int(np.correlate(area, want, "valid").argmax()) * 4 - self.S) if want.any() else 0
            self.last = base + d
            self.ola += deck.raw(self.last, self.W) * self.win
            self.nom = deck.wrap(self.nom + self.H * vel)
            self._emit()
        y, self.fifo = self.fifo[:n], self.fifo[n:]
        return y, self.nom - len(self.fifo) * vel

    def _shift(self):
        self.ola = np.concatenate((self.ola[self.H:], np.zeros((self.H, 2), np.float32)))

    def _emit(self):
        self.fifo = np.concatenate((self.fifo, self.ola[:self.H]))
        self._shift()


class Echo:
    def __init__(self, rate):
        self.buf, self.w, self.send = np.zeros((rate * 4, 2), np.float32), 0, 0.0

    def run(self, x, delay, on, amount):
        n, L = len(x), len(self.buf)
        d = int(np.clip(delay, n, L - n))
        i = (self.w + np.arange(n)) % L
        wet = self.buf[(i - d) % L]
        s = 1.0 if on else 0.0
        self.buf[i] = x * np.linspace(self.send, s, n, dtype=np.float32)[:, None] + wet * (.35 + .4 * amount)
        self.send, self.w = s, (self.w + n) % L
        return x + wet * (.3 + .6 * amount)


class Flanger:
    def __init__(self, rate):
        self.rate, self.hist, self.ph = rate, np.zeros((1024, 2), np.float32), 0.0

    def run(self, x, amount):
        n = len(x)
        b = np.concatenate((self.hist, x))
        self.hist = b[-1024:].copy()
        t = self.ph + np.arange(n) / self.rate * .25
        self.ph = (self.ph + n / self.rate * .25) % 1
        p = 1024 + np.arange(n) - (.0006 + .0035 * (1 + np.sin(2 * np.pi * t))) * self.rate
        i = p.astype(int)
        f = (p - i).astype(np.float32)[:, None]
        return x * (1 - .25 * amount) + (b[i] * (1 - f) + b[i + 1] * f) * .8 * amount


class DjDeck:
    def __init__(self, rate):
        self.rate = rate
        self.eq = Equalizer(rate)
        self.fader, self.low, self.mid, self.high, self.sweep, self.trim = 1.0, 0.0, 0.0, 0.0, 0.0, 0.0
        self.key, self.pfl = True, False
        self.fx, self.fx_on, self.fx_amt = "echo", False, .5
        self.synced, self.pitch, self.quant = False, 1.0, True
        self.echo, self.flg = Echo(rate), Flanger(rate)
        self.peak, self._ch, self._g = 0.0, None, 1.0
        self.eject()

    def eject(self):
        self.pcm = None
        self.track, self.ana, self.wave, self.hot, self.auto = None, {}, None, [None] * 8, 1.0
        self.pos = self.vel = 0.0
        self.playing, self.bend, self.scratch, self.jump = False, 0.0, None, None
        self.loop, self.loop_on, self.cue = None, False, 0.0
        self.st, self.offset, self.gate_g = None, 0.0, 1.0

    def load(self, ld):
        self.eject()
        self.track, self.ana, self.wave, self.hot, self.auto = ld.track, ld.ana, ld.wave, ld.hot, ld.gain
        self.cue = self.pos = float((ld.ana.get("grid_in") or ld.ana.get("in") or 0) * self.rate)
        self.pcm = ld.pcm           # až nakonec: tím se deck pro zvukové vlákno zapne

    # --- údaje ---
    @property
    def bpm(self):
        return self.ana.get("bpm") or 0.0

    def bpm_now(self):
        return self.bpm * self.pitch

    def secs(self):
        return self.pos / self.rate

    def length(self):
        return len(self.pcm) / self.rate if self.pcm is not None else 0.0

    def grid(self):
        """Kotva mřížky: u konce skladby ta naměřená na konci."""
        g = self.ana.get("grid_in")
        if g is None:
            return None
        o = self.ana.get("grid_out", g)
        return o if abs(self.secs() - o) < abs(self.secs() - g) else g

    def beat(self, pos=None):
        """Pozice v dobách (celé číslo = na dobu)."""
        g = self.grid()
        if g is None or not self.bpm:
            return None
        return ((self.pos if pos is None else pos) / self.rate - g) * self.bpm / 60

    def snap(self, pos):
        b = self.beat(pos)
        if not self.quant or b is None:
            return pos
        return max(0.0, pos + (round(b) - b) * 60 / self.bpm * self.rate)

    def beat_len(self):
        return 60 / self.bpm * self.rate if self.bpm else .5 * self.rate

    # --- ovládání (volá okno) ---
    def toggle(self):
        if self.pcm is not None:
            self.playing = not self.playing

    def seek(self, pos):
        if self.pcm is not None:
            self.jump = float(np.clip(pos, 0, len(self.pcm) - 1))

    def cue_press(self):
        """Jako na CD přehrávači: za hraní skočí zpět na cue a zastaví, v klidu cue nastaví."""
        if self.pcm is None:
            return
        if self.playing:
            self.playing = False
            self.vel = 0.0
            self.seek(self.cue)
        elif abs(self.pos - self.cue) < self.rate * .02:
            self.playing = True             # držené tlačítko = poslech od cue
            self.hold = True
        else:
            self.cue = self.snap(self.pos)
            self.seek(self.cue)

    def cue_release(self):
        if getattr(self, "hold", False):
            self.hold = False
            self.playing, self.vel = False, 0.0
            self.seek(self.cue)

    def hot_cue(self, i, clear=False):
        if self.pcm is None:
            return
        if clear:
            self.hot[i] = None
        elif self.hot[i] is None:
            self.hot[i] = round(self.snap(self.pos) / self.rate, 4)
        else:
            t = self.hot[i] * self.rate
            b = self.beat()
            if self.playing and self.quant and b is not None:       # skok drží rytmus
                f = (b - np.floor(b)) * self.beat_len()
                t += f if f < self.beat_len() * .5 else f - self.beat_len()
            self.seek(t)
            return
        store.write_json(_cues_file(self.track.path), {"path": self.track.path, "hot": self.hot})

    def set_loop(self, beats):
        if self.pcm is None:
            return
        a = self.snap(self.pos)
        if a > self.pos + 64:
            a -= self.beat_len() if self.quant and self.bpm else 0
        a = max(0.0, a)
        self.loop, self.loop_on = (a, min(a + beats * self.beat_len(), len(self.pcm) - 1)), True

    def resize_loop(self, k):
        if self.loop:
            a, b = self.loop
            n = np.clip((b - a) * k, self.beat_len() / 16, self.beat_len() * 64)
            self.loop = (a, min(a + n, len(self.pcm) - 1))
            if self.loop_on and a + n <= self.pos < b:      # zkrácená smyčka: skočit dovnitř ve stejném rytmu
                self.seek(a + (self.pos - a) % n)

    def wrap(self, p):
        lp = self.loop
        if self.loop_on and lp and p >= lp[1] and self.pos < lp[1] + 4096:
            return lp[0] + (p - lp[0]) % (lp[1] - lp[0])
        return p

    # --- zvuk ---
    def raw(self, a, n):
        out = np.zeros((n, 2), np.float32)
        i, j = max(0, a), min(len(self.pcm), a + n)
        if j > i:
            out[i - a:j - a] = self.pcm[i:j] * np.float32(1 / 32768)
        return out

    def _at(self, p):
        """Vzorky na zlomkových pozicích (kubicky)."""
        i = np.floor(p).astype(np.int64)
        f = (p - i).astype(np.float32)[:, None]
        ok = ((i >= 1) & (i < len(self.pcm) - 3))[:, None]
        i = np.clip(i, 1, len(self.pcm) - 3)
        a, b, c, d = (self.pcm[i + k].astype(np.float32) for k in (-1, 0, 1, 2))
        y = b + .5 * f * (c - a + f * (2 * a - 5 * b + 4 * c - d + f * (3 * (b - c) + d - a)))
        return y * ok * np.float32(1 / 32768)

    def _source(self, n, lock):
        if self.jump is not None:
            self.pos, self.jump, self.st = self.jump, None, None
        old = self.vel
        if self.scratch is not None:
            goal = float(np.clip((self.scratch - self.pos) / (n * 2.2), -12, 12))
            step = 99.0
        else:
            goal = self.pitch * (1 + self.bend + lock) if self.playing else 0.0
            step = n / self.rate / (.09 if self.playing else .28)       # rozjezd a dobrzdění talíře
        self.vel = goal if abs(goal - old) <= step else old + np.sign(goal - old) * step
        if self.vel == 0 and old == 0:
            self.st = None
            return np.zeros((n, 2), np.float32)
        steady = self.scratch is None and self.playing and abs(self.vel - old) < .02
        if self.key and steady and abs(self.vel - 1) > .0005 and .4 < self.vel < 2:
            if self.st is None:
                self.st = Stretch(self.pos)
            y, self.pos = self.st.read(self, n, self.vel)
        else:
            self.st = None
            v = np.linspace(old, self.vel, n + 1)[1:]
            p = self.pos + np.concatenate(([0.0], np.cumsum(v)))
            if self.loop_on and self.loop and self.pos < self.loop[1] and self.vel > 0:
                a, b = self.loop
                p = np.where(p >= b, a + (p - b) % (b - a), p)
            y = self._at(p[:-1])
            self.pos = float(p[-1])
        if self.pos >= len(self.pcm) - 4:
            self.playing, self.vel, self.pos = False, 0.0, float(len(self.pcm) - 4)
        elif self.pos < 0:
            self.pos = 0.0
        return y

    def render(self, n, lock=0.0):
        """(zvuk před faderem) – po ekvalizéru, filtru a efektech."""
        if self.pcm is None:
            self.peak = 0.0
            return np.zeros((n, 2), np.float32)
        y = self._source(n, lock)
        ch = (round(self.low, 1), round(self.mid, 1), round(self.high, 1), round(self.sweep, 2))
        if ch != self._ch:
            self._ch = ch
            self.eq.curve(None if not any(ch) else channel(*ch, self.rate))
        g = self.auto * 10 ** (self.trim / 20)
        y = self.eq.process(y) * np.linspace(self._g, g, n, dtype=np.float32)[:, None]
        self._g = g
        sp = max(.25, abs(self.vel)) if self.vel else 1.0
        y = self.echo.run(y, self.beat_len() * .5 / sp, self.fx_on and self.fx == "echo", self.fx_amt)
        if self.fx_on and self.fx == "flanger":
            y = self.flg.run(y, self.fx_amt)
        elif self.fx_on and self.fx == "gate" and self.vel:
            b = (self.pos - self.vel * np.arange(n, 0, -1)) / self.beat_len() * 4
            g0 = self.ana.get("grid_in") or 0
            m = np.where((b - g0 * self.rate / self.beat_len() * 4) % 1 < .5, 1.0, 1 - self.fx_amt)
            m = np.convolve(np.concatenate((np.full(63, self.gate_g), m)), np.ones(64) / 64, "valid")
            self.gate_g = float(m[-1])
            y = y * m.astype(np.float32)[:, None]
        self.peak = max(float(np.abs(y).max()), self.peak * .86)
        return y


class Mixer:
    def __init__(self, rate):
        self.rate = rate
        self.a, self.b = DjDeck(rate), DjDeck(rate)
        self.decks = (self.a, self.b)
        self.cross, self.sharp = .5, True
        self.master, self.phones_mix, self.phones_vol = 1.0, 0.0, .8
        self.g = [0.0, 0.0]
        self.peak = 0.0
        self.rec = None

    def busy(self):
        return any(d.playing or d.vel or d.scratch is not None for d in self.decks)

    def other(self, d):
        return self.b if d is self.a else self.a

    def gains(self):
        x = self.cross
        if self.sharp:
            return min(1.0, 2 * (1 - x)), min(1.0, 2 * x)
        return float(np.cos(x * np.pi / 2)), float(np.sin(x * np.pi / 2))

    # --- sync ---
    def can_sync(self, d):
        o = self.other(d)
        return bool(d.bpm and o.bpm and d.grid() is not None and o.grid() is not None)

    def sync(self, d, on=True):
        if on and not self.can_sync(d):
            return False
        d.synced = on
        if on:
            self.other(d).synced = False        # jeden vede, druhý se přizpůsobuje
            self.follow(d)
            self.align(d)
        return True

    def follow(self, d):
        o = self.other(d)
        d.pitch = autodj.ratio(o.bpm_now(), d.bpm)

    def error(self, d):
        """O kolik dob je deck vedle druhého (−0,5 až 0,5)."""
        x, y = d.beat(), self.other(d).beat()
        if x is None or y is None:
            return 0.0
        k = d.bpm_now() / self.other(d).bpm_now()
        if k > 1.5:             # poloviční a dvojnásobné tempo: porovnává se po společných dobách
            x = x / 2
        elif k < .67:
            y = y / 2
        e = (y - x) % 1
        e = e - 1 if e > .5 else e
        return e * (2 if k > 1.5 else 1)

    def align(self, d):
        d.offset = 0.0
        d.seek(d.pos + self.error(d) * d.beat_len())

    def _lock(self, d):
        """Jemné dorovnávání, aby se rytmy nerozjely kvůli nepřesně změřenému tempu."""
        o = self.other(d)
        if not (d.synced and d.playing and o.playing and self.can_sync(d)) or d.scratch is not None or o.scratch is not None:
            return 0.0
        self.follow(d)
        if d.jump is not None or o.jump is not None or abs(d.vel - d.pitch) > .05:
            return 0.0
        e = self.error(d)
        if d.bend or o.bend:
            d.offset = e            # DJ si posunul fázi schválně, drží se nová
            return 0.0
        return float(np.clip((e - d.offset) * .35, -.02, .02))

    def render(self, n):
        """(hlavní výstup, sluchátka)"""
        lock = [self._lock(d) for d in self.decks]      # obě chyby dřív, než se některý deck pohne
        ys = [d.render(n, k) for d, k in zip(self.decks, lock)]
        cue = sum((y for y, d in zip(ys, self.decks) if d.pfl), np.zeros((n, 2), np.float32))
        out = np.zeros((n, 2), np.float32)
        for i, (y, d, c) in enumerate(zip(ys, self.decks, self.gains())):
            g = c * d.fader ** 1.5 * self.master
            out += y * np.linspace(self.g[i], g, n, dtype=np.float32)[:, None]
            self.g[i] = g
        self.peak = max(float(np.abs(out).max()), self.peak * .86)
        return out, (cue * (1 - self.phones_mix) + out * self.phones_mix) * self.phones_vol

    # --- záznam setu ---
    def record(self, path):
        self.rec = MixRecorder(path, self.rate)

    def stop_record(self):
        r, self.rec = self.rec, None
        return r.close() if r else None


class MixRecorder:
    def __init__(self, path, rate):
        self.path, self.q, self.frames, self.rate = path, queue.Queue(), 0, rate
        self.p = subprocess.Popen([ffmpeg(), "-nostdin", "-v", "error", "-y", "-f", "s16le", "-ar", str(rate), "-ac", "2",
                                   "-i", "pipe:0", "-c:a", "libmp3lame", "-b:a", "320k", path],
                                  stdin=subprocess.PIPE, stderr=subprocess.DEVNULL, **NOWIN)
        self.th = threading.Thread(target=self._run, daemon=True)
        self.th.start()

    def feed(self, y):
        self.frames += len(y)
        self.q.put((np.clip(y, -1, 1) * 32767).astype("<i2").tobytes())

    def _run(self):
        while (b := self.q.get()) is not None:
            try:
                self.p.stdin.write(b)
            except OSError:
                return

    def close(self):
        self.q.put(None)
        self.th.join(10)
        try:
            self.p.stdin.close()
        except OSError:
            pass
        self.p.wait(30)
        return self.path if self.p.returncode == 0 else None
