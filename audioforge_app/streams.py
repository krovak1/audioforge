"""ffmpeg a internetové proudy (Icecast/SHOUTcast včetně názvů skladeb). Bez Qt."""
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request

from .config import UA
from .playlistio import parse

NOWIN = {"creationflags": 0x08000000} if os.name == "nt" else {}
_ff = None


def ffmpeg():
    global _ff
    if _ff is None:
        exe = "ffmpeg.exe" if os.name == "nt" else "ffmpeg"
        here = getattr(sys, "_MEIPASS", None) or os.path.dirname(os.path.abspath(sys.argv[0]))
        p = os.path.join(here, exe)
        _ff = p if os.path.isfile(p) else shutil.which("ffmpeg")
        if not _ff:
            try:
                import imageio_ffmpeg
                _ff = imageio_ffmpeg.get_ffmpeg_exe()
            except Exception:  # noqa: BLE001
                _ff = ""
    return _ff


def decode_args(src, rate, start=0.0, headers=None, precise=False, extra=()):
    a = [ffmpeg(), "-nostdin", "-hide_banner", "-v", "error"]
    seek = ["-ss", f"{start:.4f}"] if start > 0.001 else []
    if src.startswith(("http://", "https://")):
        a += ["-user_agent", (headers or {}).get("User-Agent", UA), "-reconnect", "1", "-reconnect_streamed", "1",
              "-reconnect_delay_max", "5", "-rw_timeout", "20000000"]
        h = "".join(f"{k}: {v}\r\n" for k, v in (headers or {}).items()
                    if k.lower() not in ("user-agent", "accept-encoding") and "\n" not in str(v))
        if h:
            a += ["-headers", h]
    if src == "pipe:0":
        a.remove("-nostdin")
        a += ["-probesize", "65536", "-analyzeduration", "1500000"]
    if not precise:
        a += seek
    a += ["-i", src]
    if precise:         # přesné, ale pomalejší: dekóduje od začátku
        a += seek
    return a + ["-map", "0:a:0", "-vn", "-sn", "-dn", *extra, "-ac", "2", "-ar", str(rate), "-f", "f32le", "pipe:1"]


def popen(args, **kw):
    return subprocess.Popen(args, **{**NOWIN, **kw})


def fix_title(b):
    for enc in ("utf-8", "cp1250"):
        try:
            return b.decode(enc)
        except UnicodeDecodeError:
            pass
    return b.decode("latin-1")


def split_title(s):
    """„Interpret - Skladba“ → (interpret, skladba)."""
    s = re.sub(r"\s+", " ", s).strip(" -–\t")
    for sep in (" - ", " – ", " — "):
        if sep in s:
            a, t = s.split(sep, 1)
            return a.strip(), t.strip()
    return "", s


class IcyStream:
    """Čte proud, odděluje názvy skladeb a po výpadku se znovu připojí.

    on_data(bytes), on_title(str), on_info(dict), on_end(chyba nebo None)
    """
    MAX_TRIES = 8

    def __init__(self, url, on_data, on_title=None, on_info=None, on_end=None, on_hls=None):
        self.url, self.stop_ev = url, threading.Event()
        self.on_data, self.on_title, self.on_info = on_data, on_title or (lambda t: None), on_info or (lambda i: None)
        self.on_end, self.on_hls = on_end or (lambda e: None), on_hls
        self.resp = None
        self.th = threading.Thread(target=self._run, daemon=True)
        self.th.start()

    def stop(self):
        self.stop_ev.set()

    def _open(self, url, depth=0):
        if urllib.parse.urlsplit(url).scheme not in ("http", "https"):
            raise ValueError("Nepodporovaná adresa")
        r = urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": UA, "Icy-MetaData": "1"}),
                                   timeout=12)
        ct = (r.headers.get("Content-Type") or "").lower().split(";")[0]
        ext = os.path.splitext(urllib.parse.urlsplit(url).path)[1].lower()
        if "mpegurl" in ct or "scpls" in ct or (ext in (".m3u", ".m3u8", ".pls") and not ct.startswith("audio/mpeg")):
            b = r.read(200_000)
            r.close()
            if b"#EXT-X-" in b:
                return "hls", url
            items = [t for t in parse(b, "", ext) if t.path.startswith("http")]
            if not items or depth > 3:
                raise ValueError("Prázdný seznam stanice")
            return self._open(items[0].path, depth + 1)
        return "ok", r

    def _run(self):
        tries, err = 0, None
        while not self.stop_ev.is_set():
            t0 = time.monotonic()
            try:
                kind, r = self._open(self.url)
                if kind == "hls":
                    if self.on_hls:
                        self.on_hls(r)
                        return
                    raise ValueError("HLS")
                self._pump(r)
                err = None
            except Exception as e:  # noqa: BLE001 – síť může selhat jakkoli
                err = e
                if isinstance(e, ValueError):
                    break
            if time.monotonic() - t0 > 30:
                tries = 0
            tries += 1
            if tries >= self.MAX_TRIES or self.stop_ev.wait(min(1.5 * tries, 10)):
                break
        if not self.stop_ev.is_set():
            self.on_end(err)

    def _pump(self, r):
        h = r.headers
        step = int(h.get("icy-metaint") or 0) if (h.get("icy-metaint") or "").isdigit() else 0
        br = re.match(r"\d+", h.get("icy-br") or "")
        self.on_info({"type": (h.get("Content-Type") or "").split(";")[0].lower(),
                      "bitrate": int(br.group()) if br else 0, "name": h.get("icy-name") or ""})
        last, left = None, step
        with r:
            while not self.stop_ev.is_set():
                b = r.read1(min(8192, left) if step else 8192)
                if not b:
                    return
                self.on_data(b)
                if step:
                    left -= len(b)
                    if left == 0:
                        left = step
                        n = r.read(1)
                        meta = r.read(n[0] * 16) if n and n[0] else b""
                        m = re.search(rb"StreamTitle='(.*?)';", meta, re.S)
                        if m:
                            t = fix_title(m.group(1)).strip()
                            if t != last:
                                last = t
                                self.on_title(t)
