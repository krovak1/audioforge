"""Nahrávání rádia do MP3: rozdělí proud podle skladeb a vyplní ID3. Bez Qt."""
import os
import re
import subprocess
import tempfile
import threading
import time

from . import store, tags
from .streams import NOWIN, IcyStream, ffmpeg, split_title

BAD = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
RESERVED = {"con", "prn", "aux", "nul"} | {f"{a}{i}" for a in ("com", "lpt") for i in range(1, 10)}


def safe_name(s, limit=120):
    s = BAD.sub("_", s).strip(" .")[:limit].strip(" .")
    return "_" + s if s.split(".")[0].lower() in RESERVED else s or "_"


def unique(path):
    b, e = os.path.splitext(path)
    n = 2
    while os.path.exists(path):
        path, n = f"{b} ({n}){e}", n + 1
    return path


def out_dir():
    d = store.get("record_dir")
    if not d:
        base = os.path.expanduser("~/Music")
        try:
            if os.name != "nt":
                r = subprocess.run(["xdg-user-dir", "MUSIC"], capture_output=True, text=True, timeout=3).stdout.strip()
                if r and os.path.normpath(r) != os.path.expanduser("~"):
                    base = r
        except (OSError, subprocess.SubprocessError):
            pass
        d = os.path.join(base, "AudioForge")
    return d


def frame_start(b):
    """Začátek prvního celého rámce MP3 (dvě platné hlavičky za sebou)."""
    br1 = (0, 32, 40, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320, 0)
    br2 = (0, 8, 16, 24, 32, 40, 48, 56, 64, 80, 96, 112, 128, 144, 160, 0)

    def size(i):
        if i + 4 > len(b) or b[i] != 0xFF or b[i + 1] & 0xE0 != 0xE0:
            return 0
        ver, layer = b[i + 1] >> 3 & 3, b[i + 1] >> 1 & 3
        if ver == 1 or layer != 1:
            return 0
        kbps = (br1 if ver == 3 else br2)[b[i + 2] >> 4]
        sr = (44100, 48000, 32000, 0)[b[i + 2] >> 2 & 3]
        if not kbps or not sr:
            return 0
        sr //= {3: 1, 2: 2, 0: 4}[ver]
        return (144 if ver == 3 else 72) * kbps * 1000 // sr + (b[i + 2] >> 1 & 1)
    i = b.find(b"\xff")
    while 0 <= i < len(b) - 4:
        n = size(i)
        if n and size(i + n):
            return i
        i = b.find(b"\xff", i + 1)
    return 0


class Recorder:
    """Jedna nahrávaná stanice. Běží vedle přehrávání na vlastním spojení."""
    OVERLAP = 2.0           # stanice posílají název o chvilku vedle, kraje se proto překryjí

    def __init__(self, station, split=True, minutes=0, min_len=45, notify=lambda *a: None, logo=None, folder=None):
        self.station, self.split, self.min_len = station, split, min_len
        self.notify, self.logo = notify, logo
        self.dir = os.path.join(folder or out_dir(), safe_name(station["name"]))
        os.makedirs(self.dir, exist_ok=True)
        self.tmp = tempfile.mkdtemp(prefix=".nahravani-", dir=self.dir)
        self.t0, self.until = time.time(), time.time() + minutes * 60 if minutes else 0
        self.bytes = self.saved = 0
        self.title, self.type, self.bitrate = "", "audio/mpeg", station.get("bitrate") or 128
        self.seg = None                 # [soubor, cesta, název, začátek, úplný?]
        self.tail = None                # předchozí skladba, která dobírá překryv
        self.pre = bytearray()
        self.jobs, self.stopped, self.lock = [], False, threading.RLock()
        self.icy = IcyStream(station["url"], self._data, self._title, self._info, self._end, self._hls)

    def _info(self, i):
        self.type = i["type"] or self.type
        self.bitrate = i["bitrate"] or self.bitrate

    def _hls(self, url):
        """HLS: ffmpeg přebalí na souvislé MP3, názvy skladeb tu nejsou."""
        self.split, self.type = False, "audio/mpeg"
        self.p = subprocess.Popen([ffmpeg(), "-nostdin", "-v", "error", "-i", url, "-vn", "-c:a", "libmp3lame", "-b:a",
                                   "192k", "-f", "mp3", "pipe:1"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                  **NOWIN)
        while not self.stopped:
            b = self.p.stdout.read(8192)
            if not b:
                break
            self._data(b)
        self.p.kill()
        if not self.stopped:
            self._end(None)

    def _new(self, title, whole):
        fd, p = tempfile.mkstemp(dir=self.tmp)
        self.seg = [os.fdopen(fd, "wb"), p, title, time.time(), whole]
        self.seg[0].write(self.pre)

    def _data(self, b):
        with self.lock:
            if self.stopped:
                return
            if self.until and time.time() > self.until:
                threading.Thread(target=self.stop, daemon=True).start()
                return
            self.bytes += len(b)
            if self.seg is None:
                self._new(self.title, False)
            self.seg[0].write(b)
            if self.tail:
                self.tail[1] -= len(b)
                self.tail[0][0].write(b)
                if self.tail[1] <= 0:
                    self._close(self.tail[0])
                    self.tail = None
            self.pre += b
            keep = int(self.OVERLAP * self.bitrate * 125)
            if len(self.pre) > keep:
                del self.pre[:len(self.pre) - keep]

    def _title(self, t):
        with self.lock:
            if self.stopped or t == self.title:
                return
            old, self.title = self.title, t
            if self.split and self.seg is not None:
                if self.tail:
                    self._close(self.tail[0])
                # první skladba po spuštění je načatá, proto se neoznačí jako celá
                self.tail = [self.seg, int(self.OVERLAP * self.bitrate * 125)]
                self._new(t, bool(old))
            elif self.seg is not None and not self.seg[2]:
                self.seg[2] = t
        self.notify("title", t)

    def _close(self, seg, last=False):
        seg[0].close()
        th = threading.Thread(target=self._finish, args=(seg[1], seg[2], time.time() - seg[3], seg[4] and not last))
        self.jobs.append(th)
        th.start()

    def _finish(self, tmp, title, secs, whole):
        try:
            artist, song = split_title(title)
            st = self.station["name"]
            stamp = time.strftime("%Y-%m-%d %H.%M", time.localtime(time.time() - secs))
            if not self.split:
                artist, song = st, f"{st} {stamp}"
            elif not (artist and song) or secs < self.min_len:
                return                  # znělka, reklama nebo zprávy
            name = safe_name(f"{artist} - {song}" if self.split else song)
            if self.split and not whole:
                name += " (neúplné)"
            mp3 = tmp + ".mp3"
            if self.type in ("audio/mpeg", "audio/mp3", "audio/mpg"):
                with open(tmp, "rb") as f, open(mp3, "wb") as o:      # beze ztráty kvality, jen přesný střih
                    b = f.read(65536)
                    o.write(b[frame_start(b):])
                    while b := f.read(1 << 20):
                        o.write(b)
            else:
                r = subprocess.run([ffmpeg(), "-nostdin", "-v", "error", "-y", "-i", tmp, "-vn", "-c:a", "libmp3lame",
                                    "-b:a", f"{max(128, min(320, int(self.bitrate * 1.5)))}k", mp3],
                                   stderr=subprocess.PIPE, **NOWIN)
                if r.returncode:
                    raise OSError(r.stderr.decode("utf-8", "replace")[-200:])
            tags.write(mp3, {"title": song, "artist": artist, "album": st, "year": time.strftime("%Y"),
                             "genre": (self.station.get("tags") or "").split(",")[0]}, self.logo or None)
            with self.lock:
                dst = unique(os.path.join(self.dir, name + ".mp3"))
                os.replace(mp3, dst)
                self.saved += 1
            self.notify("saved", dst)
        except Exception as e:  # noqa: BLE001
            self.notify("error", str(e))
        finally:
            for p in (tmp, tmp + ".mp3"):
                if os.path.exists(p):
                    os.remove(p)

    def _end(self, err):
        self.stop()
        if err is not None:
            self.notify("error", str(err))

    def stop(self):
        with self.lock:
            if self.stopped:
                return
            self.stopped = True
            self.icy.stop()
            if self.tail:
                self._close(self.tail[0])
            if self.seg:
                self._close(self.seg, last=True)
            self.seg = self.tail = None
        for j in self.jobs:
            j.join(60)
        try:
            os.rmdir(self.tmp)
        except OSError:
            pass
        self.notify("stopped", self.saved)
