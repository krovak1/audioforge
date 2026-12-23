"""Zvukový engine: dva decky, plynulé přechody, mix Auto DJ, ekvalizér, spektrum.

Běží ve vlastním vlákně. Metody play/pause/seek… jen zařadí příkaz, takže nikdy neblokují okno.
"""
import collections
import math
import queue
import threading
import time

import numpy as np
from PyQt6.QtCore import QObject, QThread, QTimer, pyqtSignal
from PyQt6.QtMultimedia import QAudio, QAudioDevice, QAudioFormat, QAudioSink, QMediaDevices

from .dsp import Equalizer, Limiter, channel
from .streams import IcyStream, decode_args, popen

BLOCK = 1024
BASS_CUT = [-30, -26, -9, 0, 0, 0, 0, 0, 0, 0]


class Source:
    """Popis toho, co se má přehrát (už s konečnou adresou)."""
    def __init__(self, track, url, headers=None, start=0.0, gain_db=0.0, precise=False):
        self.track, self.url, self.headers = track, url, headers
        self.start, self.gain, self.precise = start, 10 ** (gain_db / 20), precise


class Decoder:
    """ffmpeg v procesu na pozadí; drží nejvýš ~10 s dopředu."""
    def __init__(self, src, rate, on_title=None, on_info=None):
        self.rate, self.src = rate, src
        self.q, self.off = collections.deque(), 0
        self.frames = 0             # připraveno ve frontě
        self.eof, self.error, self.closed = False, "", False
        self.cv = threading.Condition()
        self.icy = self.p = None
        self.on_title = on_title or (lambda t: None)
        self.max = rate * 10
        if src.track.live:
            self._spawn("pipe:0", start=0)
            self.icy = IcyStream(src.url, self._feed, self.on_title, on_info, self._icy_end, self._hls)
        else:
            self._spawn(src.url, src.start)

    def _spawn(self, what, start):
        import subprocess
        pipe = what == "pipe:0"
        try:
            self.p = popen(decode_args(what, self.rate, start, self.src.headers, self.src.precise),
                           stdin=subprocess.PIPE if pipe else subprocess.DEVNULL, stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE, bufsize=0)
        except OSError as e:
            self.error, self.eof = str(e), True
            return
        threading.Thread(target=self._read, args=(self.p,), daemon=True).start()
        threading.Thread(target=self._err, args=(self.p,), daemon=True).start()

    def _feed(self, b):
        try:
            self.p.stdin.write(b)
        except (OSError, ValueError, AttributeError):
            if self.icy:
                self.icy.stop()

    def _hls(self, url):
        old, self.p = self.p, None
        old.kill()
        if not self.closed:
            self._spawn(url, 0)

    def _icy_end(self, err):
        if err is not None:
            self.error = str(err)
        try:
            self.p.stdin.close()
        except (OSError, AttributeError):
            pass

    def _err(self, p):
        tail = collections.deque(maxlen=4)
        for ln in p.stderr:
            tail.append(ln.decode("utf-8", "replace").strip())
        if p is self.p and tail and not self.error:
            self.error = tail[-1]

    def _read(self, p):
        rest = b""
        while True:
            b = p.stdout.read(32768)
            if not b:
                break
            b = rest + b
            k = len(b) // 8 * 8
            rest = b[k:]
            a = np.frombuffer(b[:k], np.float32).reshape(-1, 2)
            with self.cv:
                while self.frames > self.max and not self.closed:
                    self.cv.wait(0.5)
                if self.closed:
                    break
                self.q.append(a)
                self.frames += len(a)
        p.wait()
        if p is self.p:
            self.eof = True

    def read(self, n):
        out, got = [], 0
        with self.cv:
            while got < n and self.q:
                a = self.q[0]
                part = a[self.off:self.off + n - got]
                out.append(part)
                got += len(part)
                self.off += len(part)
                if self.off >= len(a):
                    self.q.popleft()
                    self.off = 0
            self.frames -= got
            self.cv.notify_all()
        if not out:
            return np.zeros((0, 2), np.float32)
        return out[0] if len(out) == 1 else np.concatenate(out)

    def close(self):
        self.closed = True
        if self.icy:
            self.icy.stop()
        with self.cv:
            self.q.clear()
            self.cv.notify_all()
        p = self.p
        if p:
            try:
                p.kill()
            except OSError:
                pass
            for s in (p.stdin,):
                try:
                    if s:
                        s.close()
                except OSError:
                    pass


class Deck:
    """Dekodér + plynulá změna rychlosti jako u gramofonu + vlastní ekvalizér pro mix."""
    def __init__(self, src, rate, **kw):
        self.src, self.rate, self.track = src, rate, src.track
        self.dec = Decoder(src, rate, **kw)
        self.speed, self.frac = 1.0, 0.0
        self.buf = np.zeros((0, 2), np.float32)
        self.pos = src.start * rate         # pozice ve skladbě (vzorky zdroje)
        self.eq = Equalizer(rate)
        self.started = False

    def available(self):
        return int((self.dec.frames + len(self.buf)) / self.speed)

    @property
    def finished(self):
        return self.dec.eof and self.dec.frames == 0 and len(self.buf) < 4

    def read(self, n):
        if self.speed == 1.0 and not len(self.buf):
            x = self.dec.read(n)
            self.pos += len(x)
            return x * self.src.gain
        need = int(math.ceil(self.frac + n * self.speed)) + 4
        if len(self.buf) < need:
            self.buf = np.concatenate((self.buf, self.dec.read(need - len(self.buf))))
        t = self.frac + np.arange(n) * self.speed
        i = t.astype(np.int64)
        ok = i + 3 < len(self.buf)
        if not ok.all():
            t, i = t[ok], i[ok]
        m = len(t)
        if m == 0:
            return np.zeros((0, 2), np.float32)
        f = (t - i).astype(np.float32)[:, None]
        b = self.buf
        p0, p1, p2, p3 = b[i], b[i + 1], b[i + 2], b[i + 3]
        y = p1 + 0.5 * f * (p2 - p0 + f * (2 * p0 - 5 * p1 + 4 * p2 - p3 + f * (3 * (p1 - p2) + p3 - p0)))
        end = self.frac + m * self.speed
        k = int(end)
        self.frac = end - k
        self.pos += k
        self.buf = self.buf[k:]
        if self.speed == 1.0 and self.frac < 1e-6:
            pass
        return y.astype(np.float32) * self.src.gain

    def settle(self):
        """Po návratu na původní rychlost dočte zásobník a vrátí se k přímému čtení."""
        if self.speed == 1.0 and len(self.buf):
            with self.dec.cv:
                self.dec.q.appendleft(self.buf[1:])
                if self.dec.off:            # rozečtený kus je teď druhý v pořadí
                    a = self.dec.q[1]
                    self.dec.q[1] = a[self.dec.off:]
                    self.dec.off = 0
                self.dec.frames += len(self.buf) - 1
            self.buf = np.zeros((0, 2), np.float32)
            self.frac = 0.0

    def close(self):
        self.dec.close()


class Plan:
    """Jak přejít na další skladbu. Časy jsou v sekundách ve skladbě."""
    def __init__(self, mode="gapless", out_at=None, length=0.0, beat=0.0, bpm_out=0.0, bpm_in=0.0, style="bass"):
        self.mode, self.out_at, self.length = mode, out_at, length    # mode: gapless | fade | beat | echo
        self.beat, self.bpm_out, self.bpm_in = beat, bpm_out, bpm_in
        self.style = style                                              # beat: bass | smooth | filter | cut


class Transition:
    def __init__(self, out, inc, plan, rate):
        self.out, self.inc, self.plan, self.t, self.rate = out, inc, plan, 0, rate
        self.n = max(BLOCK, int(plan.length * rate))
        self.swapped, self.step = plan.mode != "beat", -1
        self.echo = None
        if plan.mode == "beat":
            inc.speed = plan.bpm_out * out.speed / plan.bpm_in
            if plan.style in ("bass", "filter"):
                inc.eq.set(True, 0, BASS_CUT)
                inc.eq.H, inc.eq.new = inc.eq.new[1], None      # od prvního vzorku bez basů

    @property
    def progress(self):
        return min(1.0, self.t / self.n)

    def mix(self, a, b):
        n = len(a)
        p = np.clip((self.t + np.arange(n, dtype=np.float32)) / self.n, 0, 1)[:, None]
        if self.plan.mode == "beat":
            if not self.swapped and self.progress >= 0.5:
                self.swapped = True             # prohození basů v půlce přechodu
                if self.plan.style in ("bass", "filter"):
                    self.inc.eq.set(False, 0, [])
                if self.plan.style == "bass":
                    self.out.eq.set(True, 0, BASS_CUT)
            if self.plan.style == "filter":     # odcházející skladba postupně „odletí“ do výšek
                k = int(self.progress * 40)
                if k != self.step:
                    self.step = k
                    self.out.eq.curve(channel(0, 0, 0, max(0.0, k / 40 * .95 - .05), self.rate))
            a, b = self.out.eq.process(a), self.inc.eq.process(b)
            if self.plan.style == "smooth":
                ga, gb = np.cos(p * np.pi / 2), np.sin(p * np.pi / 2)
            elif self.plan.style == "cut":      # střih přesně na první dobu v půlce
                gb = np.clip((p - .5) * self.n / 256, 0, 1)
                ga = 1 - gb
            else:
                ga = np.where(p < .5, 1, np.cos((p - .5) * np.pi))
                gb = np.where(p > .5, 1, np.sin(p * np.pi))
            y = a * ga * .92 + b * gb * .92
        elif self.plan.mode == "echo":
            y = a + b
        else:
            y = a * np.cos(p * np.pi / 2) + b * np.sin(p * np.pi / 2)
        self.t += n
        return y.astype(np.float32)


class _NullSink:
    """Počítač bez zvukové karty: čas běží, jen není nic slyšet."""
    def __init__(self, rate, size):
        self.rate, self.size, self.t, self.w, self.run = rate, size, time.monotonic(), 0, True

    def bytesFree(self):
        now = time.monotonic()
        if self.run:
            self.w = max(0, self.w - int((now - self.t) * self.rate) * 8)
        self.t = now
        return self.size - self.w

    def write(self, b):
        self.w += len(b)
        return len(b)

    def bufferSize(self):
        return self.size

    def suspend(self):
        self.bytesFree()
        self.run = False

    def resume(self):
        self.bytesFree()
        self.run = True

    def reset(self):
        self.w = 0

    def setVolume(self, v):
        pass


class Engine(QObject):
    state = pyqtSignal(str)             # playing | paused | stopped | buffering
    advanced = pyqtSignal(object)       # začala hrát další (předem připravená) skladba
    ended = pyqtSignal(object)          # skladba dohrála a není na co navázat
    failed = pyqtSignal(object, str)
    wantNext = pyqtSignal(object)       # blíží se konec, připrav další
    title = pyqtSignal(object, str)     # název skladby z rádia
    info = pyqtSignal(object, dict)
    mixing = pyqtSignal(bool)
    djChanged = pyqtSignal(bool)        # hraje DJ pult místo běžného přehrávače

    def __init__(self, volume=0.8, device=""):
        super().__init__()
        self.cmd = queue.SimpleQueue()
        self.rate = 44100
        self.deck = self.next = self.tr = self.plan = None
        self.playing = self.paused = self.buffering = False
        self.volume, self.balance, self.device_id = volume, 0.0, device
        self.vis = np.zeros((65536, 2), np.float32)
        self.vis_w = 0
        self.asked = None
        self.ramp = None
        self.latency = 0
        self.eq_cfg = (False, 0.0, [0.0] * 10)
        self.dj = self.phones = self.phones_io = None
        self.phones_id = ""
        self.th = QThread()
        self.moveToThread(self.th)
        self.th.started.connect(self._init)
        self.th.start(QThread.Priority.TimeCriticalPriority)

    # --- volá okno (libovolné vlákno) ---
    def load(self, src, plan_auto=False):
        self.cmd.put(("load", src))

    def prepare(self, src, plan=None):
        self.cmd.put(("prepare", src, plan or Plan()))

    def mix_now(self, plan):
        self.cmd.put(("plan", plan))

    def pause(self, on):
        self.cmd.put(("pause", on))

    def stop(self):
        self.cmd.put(("stop",))

    def set_volume(self, v):
        self.volume = v
        self.cmd.put(("volume",))

    def set_eq(self, on, preamp, bands):
        self.eq_cfg = (on, preamp, list(bands))
        self.cmd.put(("eq",))

    def set_dj(self, mixer):
        """Mixpult převezme zvukový výstup; None ho vrátí běžnému přehrávači."""
        self.cmd.put(("dj", mixer))

    def set_phones(self, dev):
        self.phones_id = dev
        self.cmd.put(("phones",))

    def set_device(self, dev):
        self.device_id = dev
        self.cmd.put(("device",))

    def quit(self):
        self.cmd.put(("quit",))
        self.th.wait(3000)

    def main_deck(self):
        tr = self.tr
        if tr:
            return tr.inc if tr.progress >= .5 or tr.plan.mode != "beat" else tr.out
        return self.deck

    def position(self):
        d = self.main_deck()
        return max(0.0, (d.pos - self.latency * d.speed) / self.rate) if d else 0.0

    def buffered(self):
        d = self.deck
        return d.available() / self.rate if d else 0.0

    def visual(self, n):
        """Posledních n vzorků, které jsou právě slyšet."""
        if (not self.playing or self.paused) and not self.dj:
            return None
        e = self.vis_w - self.latency
        idx = np.arange(e - n, e) % len(self.vis)
        return self.vis[idx]

    # --- vlákno zvuku ---
    def _init(self):
        self.master, self.lim = Equalizer(self.rate), Limiter()
        self.sink = self.io = None
        self._open_sink()
        self.timer = QTimer()
        self.timer.setInterval(12)
        self.timer.timeout.connect(self._tick)
        self.timer.start()

    def _open_sink(self):
        if self.sink is not None and not isinstance(self.sink, _NullSink):
            self.sink.stop()
        dev = None
        for d in QMediaDevices.audioOutputs():
            if self.device_id and bytes(d.id()).decode("utf-8", "replace") == self.device_id:
                dev = d
        dev = dev or QMediaDevices.defaultAudioOutput()
        size = int(self.rate * (.055 if self.dj else .18)) * 8      # u gramofonů rozhoduje rychlá odezva
        self.sink, self.io, self.fmt16 = None, None, False
        if isinstance(dev, QAudioDevice) and not dev.isNull():
            f = QAudioFormat()
            f.setSampleRate(self.rate)
            f.setChannelCount(2)
            f.setSampleFormat(QAudioFormat.SampleFormat.Float)
            if not dev.isFormatSupported(f):
                f.setSampleFormat(QAudioFormat.SampleFormat.Int16)
                self.fmt16, size = True, size // 2
            s = QAudioSink(dev, f)
            s.setBufferSize(size)
            self.bufsize = size
            io = s.start()
            if io is not None and s.error() in (QAudio.Error.NoError, QAudio.Error.UnderrunError):
                self.sink, self.io = s, io
        if self.sink is None:
            self.sink = self.io = _NullSink(self.rate, size)
            self.fmt16 = False
        self.sink.setVolume(self._gain())
        if (not self.playing or self.paused) and not self.dj:
            self.sink.suspend()

    def _open_phones(self):
        if self.phones is not None:
            self.phones.stop()
        self.phones = self.phones_io = None
        if not (self.dj and self.phones_id):
            return
        for d in QMediaDevices.audioOutputs():
            if bytes(d.id()).decode("utf-8", "replace") == self.phones_id:
                f = QAudioFormat()
                f.setSampleRate(self.rate)
                f.setChannelCount(2)
                f.setSampleFormat(QAudioFormat.SampleFormat.Int16)
                s = QAudioSink(d, f)
                s.setBufferSize(int(self.rate * .08) * 4)
                io = s.start()
                if io is not None:
                    self.phones, self.phones_io = s, io

    def _dj_mode(self, mixer):
        if mixer is self.dj:
            return
        self.dj = mixer
        if mixer:
            self._drop(self.deck, self.next, *((self.tr.out, self.tr.inc) if self.tr else ()))
            self.deck = self.next = self.tr = self.plan = self.ramp = None
            self.playing = self.paused = False
            self.state.emit("stopped")
        self._open_sink()
        self._open_phones()
        self.timer.setInterval(5 if mixer else 12)
        self.djChanged.emit(mixer is not None)

    def _gain(self):
        return float(self.volume) ** 2        # sluch vnímá hlasitost zhruba logaritmicky

    def _flush(self):
        """Zahodí zvuk čekající ve výstupu, aby skok byl okamžitý."""
        if isinstance(self.sink, _NullSink):
            self.sink.reset()
        else:
            self.sink.stop()
            self.sink.setBufferSize(self.bufsize)       # Qt 6.4 ho při každém spuštění samo zmenší, až zvuk zmlkne
            self.io = self.sink.start()
            if self.io is None:
                self._open_sink()
        self.latency = 0

    def _drop(self, *decks):
        for d in decks:
            if d:
                d.close()

    def _new_deck(self, src):
        t = src.track
        return Deck(src, self.rate, on_title=lambda s: self.title.emit(t, s), on_info=lambda i: self.info.emit(t, i))

    def _do(self, c, *a):
        if c == "dj":
            self._dj_mode(a[0])
        elif c == "phones":
            self._open_phones()
        elif c == "load":
            self._dj_mode(None)
            if self.tr:
                self._drop(self.tr.out, self.tr.inc)
                self.tr = None
                self.mixing.emit(False)
            self._drop(self.deck, self.next)
            self.next = self.plan = self.asked = self.ramp = None
            self.deck = self._new_deck(a[0])
            self.playing, self.paused, self.buffering = True, False, True
            self._flush()
            self.sink.resume()
            self.state.emit("buffering" if a[0].track.kind != "file" else "playing")
        elif c == "prepare":
            self._drop(self.next)
            self.next, self.plan = (self._new_deck(a[0]) if a[0] else None), a[1]
        elif c == "plan":
            self.plan = a[0]
        elif c == "pause" and self.playing:
            self.paused = a[0]
            self.sink.suspend() if self.paused else self.sink.resume()
            self.state.emit("paused" if self.paused else "playing")
        elif c == "stop":
            self._stop()
        elif c == "volume":
            self.sink.setVolume(self._gain())
        elif c == "eq":
            self.master.set(*self.eq_cfg)
        elif c == "device":
            self._open_sink()
        elif c == "quit":
            self.timer.stop()
            self._drop(self.deck, self.next, *((self.tr.out, self.tr.inc) if self.tr else ()))
            if self.phones is not None:
                self.phones.stop()
            if not isinstance(self.sink, _NullSink):
                self.sink.stop()
            self.th.quit()

    def _stop(self):
        if self.dj:
            return
        self._drop(self.deck, self.next, *((self.tr.out, self.tr.inc) if self.tr else ()))
        if self.tr:
            self.mixing.emit(False)
        self.deck = self.next = self.tr = self.plan = None
        self.playing = self.paused = False
        self._flush()
        self.sink.suspend()
        self.state.emit("stopped")

    def _tick(self):
        while not self.cmd.empty():
            self._do(*self.cmd.get())
        if (not self.playing or self.paused) and not self.dj:
            return
        size = 4 if self.fmt16 else 8
        guard, block = 0, 512 if self.dj else BLOCK
        while (self.playing or self.dj) and self.sink.bytesFree() >= block * size and guard < 16:
            guard += 1
            y = self._render_dj(block) if self.dj else self._render()
            if y is None:
                break
            y = self.lim.process(self.master.process(y))
            i = self.vis_w % len(self.vis)
            k = min(len(y), len(self.vis) - i)
            self.vis[i:i + k] = y[:k]
            self.vis[:len(y) - k] = y[k:]
            self.vis_w += len(y)
            if self.balance:
                y = y * np.array([min(1, 1 - self.balance), min(1, 1 + self.balance)], np.float32)
            try:
                self.io.write((y * 32767).astype("<i2").tobytes() if self.fmt16 else y.astype("<f4").tobytes())
            except RuntimeError:        # výstup zmizel (odpojená sluchátka)
                self._open_sink()
                break
        self.latency = max(0, self.sink.bufferSize() - self.sink.bytesFree()) // size

    def _render_dj(self, n):
        y, cue = self.dj.render(n)
        if self.dj.rec:
            self.dj.rec.feed(y)
        if self.phones_io is not None:
            try:
                if self.phones.bytesFree() >= n * 4:
                    self.phones_io.write((np.clip(cue, -1, 1) * 32767).astype("<i2").tobytes())
            except RuntimeError:
                self.phones = self.phones_io = None
        return y

    def _pad(self, x):
        return x if len(x) == BLOCK else np.concatenate((x, np.zeros((BLOCK - len(x), 2), np.float32)))

    def _render(self):
        if self.tr:
            return self._render_tr()
        d = self.deck
        if d is None:
            return None
        if self.buffering:
            # rádio potřebuje zásobu, soubor může hrát skoro hned
            need = self.rate * (1.2 if d.track.live else .5 if d.track.kind != "file" else .06)
            if d.dec.frames < need and not d.dec.eof:
                return np.zeros((BLOCK, 2), np.float32) if d.started else None
            self.buffering = False
            self.state.emit("playing")
        self._ramp()
        n = BLOCK
        pl, nx = self.plan, self.next
        if nx and pl and pl.mode != "gapless" and pl.out_at is not None and nx.available() >= BLOCK * 2:
            left = (pl.out_at * self.rate - d.pos) / d.speed
            if left < BLOCK:
                n = max(0, int(round(left)))
                if left > -self.rate * 0.25 or pl.mode != "beat":
                    x = d.read(n)
                    return self._begin(x, d, nx, pl)
                # promeškaný okamžik (přetočení): na dalším taktu
                bar = pl.beat * 4 or 2
                pl.out_at += math.ceil(-left / self.rate / bar) * bar
                n = BLOCK
        x = d.read(BLOCK)
        if len(x):
            d.started = True
        if self.asked is not d and not d.track.live:
            dur = d.track.duration
            if (dur and dur - d.pos / self.rate < 22) or d.dec.eof:
                self.asked = d
                self.wantNext.emit(d.track)
        if len(x) == BLOCK:
            return x
        if not d.finished and not d.dec.eof:        # dekodér nestíhá (síť)
            self.buffering = True
            self.state.emit("buffering")
            return self._pad(x)
        if not d.finished:
            return self._pad(x)
        return self._finish(x, d)

    def _finish(self, x, d):
        if not d.started and not len(x):
            self.playing = False
            self.deck = None
            d.close()
            self._flush()
            self.sink.suspend()
            self.state.emit("stopped")
            self.failed.emit(d.track, d.dec.error)
            return None
        if self.next:
            nx, self.next, self.plan, self.deck = self.next, None, None, None
            if nx.available() < BLOCK and not nx.dec.eof:
                self.buffering = True
            self.deck = nx
            d.close()
            self.advanced.emit(nx.track)
            y = nx.read(BLOCK - len(x))             # navázání bez mezery
            nx.started = nx.started or len(y) > 0
            return self._pad(np.concatenate((x, y)))
        if self.asked is d and self.sink.bytesFree() < self.sink.bufferSize() and not len(x):
            return None                             # nechá dohrát zásobník
        if len(x):
            return self._pad(x)
        self.playing = False
        self.deck = None
        d.close()
        self.sink.suspend()
        self.state.emit("stopped")
        self.ended.emit(d.track)
        return None

    def _begin(self, x, d, nx, pl):
        """Začátek přechodu s přesností na vzorek."""
        self.tr = Transition(d, nx, pl, self.rate)
        self.next = self.plan = None
        self.deck = nx
        if pl.mode == "echo":
            n = max(BLOCK, int(pl.beat * self.rate))
            e = np.zeros((n * 6, 2), np.float32)
            last = self._last(n)
            for i in range(6):
                e[i * n:(i + 1) * n] = last * .62 ** (i + 1)
            self.tr.echo, self.tr.n = e, n * 6
        self.mixing.emit(True)
        if pl.mode != "beat":
            self.advanced.emit(nx.track)
        return np.concatenate((x, self._render_tr(BLOCK - len(x)))) if len(x) < BLOCK else x

    def _last(self, n):
        n = min(n, len(self.vis))
        return self.vis[np.arange(self.vis_w - n, self.vis_w) % len(self.vis)]

    def _render_tr(self, n=BLOCK):
        tr = self.tr
        before = tr.progress
        if tr.echo is not None:
            a = tr.echo[tr.t:tr.t + n]
        else:
            a = tr.out.read(n)
        b = tr.inc.read(n)
        tr.inc.started = True
        z = np.zeros((n, 2), np.float32)
        a = a if len(a) == n else np.concatenate((a, z[len(a):]))
        b = b if len(b) == n else np.concatenate((b, z[len(b):]))
        y = tr.mix(a, b)
        if tr.plan.mode == "beat" and before < .5 <= tr.progress:
            self.advanced.emit(tr.inc.track)
        if tr.progress >= 1:
            tr.out.close()
            if not tr.inc.eq.H is None:
                tr.inc.eq.set(False, 0, [])
            self.deck, self.tr = tr.inc, None
            if self.deck.speed != 1.0:
                self.ramp = (self.deck, (1.0 - self.deck.speed) / (self.rate * 16 / BLOCK))
            self.mixing.emit(False)
        return y

    def _ramp(self):
        """Po mixu se tempo během 16 s nenápadně vrátí na původní."""
        if self.ramp and self.ramp[0] is self.deck:
            d, st = self.ramp
            d.speed += st
            if (st > 0) == (d.speed >= 1.0):
                d.speed = 1.0
                d.settle()
                self.ramp = None
