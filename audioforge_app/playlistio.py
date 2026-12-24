"""Čtení a zápis playlistů M3U, M3U8 a PLS. Bez Qt."""
import os
import time
import re
import urllib.parse

from .tags import Track

PL_EXT = {".m3u", ".m3u8", ".pls"}


def is_url(s):
    return bool(re.match(r"^https?://", s, re.I))


def _text(b):
    for enc in ("utf-8-sig", "cp1250"):
        try:
            return b.decode(enc)
        except UnicodeDecodeError:
            pass
    return b.decode("latin-1")


def _entry(s, base):
    s = s.strip()
    if is_url(s) or s.startswith("dav://"):
        return s
    if s.lower().startswith("file://"):
        s = urllib.parse.unquote(urllib.parse.urlsplit(s).path)
        return os.path.normpath(s.lstrip("/") if os.name == "nt" else s)
    if os.name != "nt":
        s = s.replace("\\", "/")
    return os.path.normpath(os.path.join(base, s))


def parse(data, base="", ext=".m3u"):
    out = []
    txt = _text(data) if isinstance(data, bytes) else data
    if ext == ".pls" or txt.lstrip().lower().startswith("[playlist]"):
        d = {}
        for ln in txt.splitlines():
            m = re.match(r"\s*(File|Title|Length)(\d+)\s*=\s*(.*)$", ln, re.I)
            if m:
                d.setdefault(int(m.group(2)), {})[m.group(1).lower()] = m.group(3).strip()
        return [_mk(_entry(d[n]["file"], base), d[n].get("title", ""), d[n].get("length", ""))
                for n in sorted(d) if d[n].get("file")]
    title, dur = "", ""
    for ln in txt.splitlines():
        ln = ln.strip()
        m = re.match(r"#EXTINF:\s*(-?[\d.]+)[^,]*,(.*)$", ln, re.I)
        if m:
            dur, title = m.group(1), m.group(2).strip()
        elif ln and not ln.startswith("#"):
            out.append(_mk(_entry(ln, base), title, dur))
            title, dur = "", ""
    return out


def _mk(path, title, dur):
    try:
        d = max(0.0, float(dur))
    except ValueError:
        d = 0.0
    t = Track(path=path, duration=d)
    if is_url(path):
        host = urllib.parse.urlsplit(path).hostname or ""
        t.kind = "sc" if host.endswith("soundcloud.com") else ("url" if d else "radio")
        if t.kind == "radio":
            t.title = title or path
            return t
    elif path.startswith("dav://"):
        t.kind = "dav"
    if " - " in title:
        t.artist, t.title = (x.strip() for x in title.split(" - ", 1))
    else:
        t.title = title or (path if is_url(path) else "")
    return t


def calm(fn, *a):
    """Windows nedovolí smazat ani přejmenovat soubor, který se zrovna čte na pozadí; chvíli počkat a zkusit znovu."""
    for _i in range(20):
        try:
            return fn(*a)
        except PermissionError:
            time.sleep(.05)
    return fn(*a)


def load(path):
    if os.path.getsize(path) > 20_000_000:
        raise ValueError("Playlist je příliš velký")
    with open(path, "rb") as f:
        return parse(f.read(), os.path.dirname(os.path.abspath(path)), os.path.splitext(path)[1].lower())


def save(path, tracks, relative=True):
    base = os.path.dirname(os.path.abspath(path))

    def rel(t):
        if t.kind != "file" or not relative:
            return t.path
        try:
            r = os.path.relpath(t.path, base)
            return t.path if r.startswith("..") else r
        except ValueError:      # jiný disk na Windows
            return t.path

    def name(t):
        s = f"{t.artist} - {t.title}" if t.artist else t.label()
        return s.replace("\n", " ").replace("\r", " ")
    if path.lower().endswith(".pls"):
        ls = ["[playlist]"]
        for i, t in enumerate(tracks, 1):
            ls += [f"File{i}={rel(t)}", f"Title{i}={name(t)}", f"Length{i}={int(t.duration) or -1}"]
        ls += [f"NumberOfEntries={len(tracks)}", "Version=2"]
    else:
        ls = ["#EXTM3U"]
        for t in tracks:
            ls += [f"#EXTINF:{int(t.duration) or -1},{name(t)}", rel(t)]
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(ls) + "\n")
    calm(os.replace, tmp, path)
