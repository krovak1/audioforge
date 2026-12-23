"""Texty skladeb: soubor .lrc vedle skladby, značky v souboru, databáze LRCLIB (zdarma, bez klíče). Bez Qt."""
import difflib
import hashlib
import json
import os
import re
import time
import urllib.error
import urllib.parse
from dataclasses import dataclass, field

from . import net, store
from .library import fold

API = "https://lrclib.net/api/"
MISS = 7 * 86400            # po týdnu se nenalezený text zkusí hledat znovu
STAMP = re.compile(r"\[(\d{1,3}):(\d{1,2})(?:[.:](\d{1,3}))?\]")
WORD = re.compile(r"<\d{1,3}:\d{1,2}(?:[.:]\d{1,3})?>")
NOISE = re.compile(r"\s*[\(\[][^)\]]*(official|lyric|video|audio|remaster|live|edit|version|visuali)[^)\]]*[\)\]]|\s+-\s+(\d{4} )?remaster\w*.*$", re.I)


@dataclass
class Lyrics:
    lines: list = field(default_factory=list)       # [(čas v s nebo None, řádek)]
    source: str = ""                                # lrc | tag | lrclib
    instrumental: bool = False
    shift: float = 0.0                              # ruční posun časování v s

    @property
    def synced(self):
        return bool(self.lines) and self.lines[0][0] is not None

    def at(self, pos):
        """Index právě zpívaného řádku, -1 před začátkem."""
        i = -1
        if self.synced:
            for n, (t, _s) in enumerate(self.lines):
                if t > pos + self.shift + .05:
                    break
                i = n
        return i

    def lrc(self):
        if not self.synced:
            return "\n".join(s for _t, s in self.lines) + "\n"
        out = []
        for t, s in self.lines:
            c = round(max(0.0, t - self.shift) * 100)
            out.append(f"[{c // 6000:02d}:{c // 100 % 60:02d}.{c % 100:02d}]{s}")
        return "\n".join(out) + "\n"


def parse(text):
    """LRC i prostý text -> řádky. Časované řádky mají přednost, jinak vrátí text bez časů."""
    text = (text or "").replace("\r\n", "\n").replace("\r", "\n").lstrip("\ufeff")
    m = re.search(r"^\[offset:\s*([+-]?\d+)\s*\]", text, re.M | re.I)
    off = int(m.group(1)) / 1000 if m else 0.0
    timed, plain = [], []
    for ln in text.split("\n"):
        ln = ln.strip()
        ts, rest = [], ln
        while (m := STAMP.match(rest)):
            f = m.group(3) or "0"
            ts.append(int(m.group(1)) * 60 + int(m.group(2)) + int(f) / 10 ** len(f))
            rest = rest[m.end():].lstrip()
        rest = WORD.sub("", rest).strip()
        if ts:
            timed += [(max(0.0, t - off), rest) for t in ts]
        elif not re.match(r"^\[[a-z#]+:.*\]$", ln, re.I):
            plain.append((None, rest))
    if timed:
        return sorted(timed, key=lambda x: x[0])
    while plain and not plain[0][1]:
        plain.pop(0)
    while plain and not plain[-1][1]:
        plain.pop()
    return plain


def _decode(b):
    for enc in ("utf-8-sig", "utf-16" if b[:2] in (b"\xff\xfe", b"\xfe\xff") else "cp1250", "cp1250"):
        try:
            return b.decode(enc)
        except UnicodeDecodeError:
            pass
    return b.decode("utf-8", "replace")


def sidecar(path):
    return os.path.splitext(path)[0] + ".lrc"


def _beside(path):
    for p in (sidecar(path), os.path.splitext(path)[0] + ".txt"):
        try:
            if os.path.getsize(p) < 500_000:
                with open(p, "rb") as f:
                    x = parse(_decode(f.read()))
                if x:
                    return Lyrics(x, "lrc")
        except OSError:
            pass
    return None


def embedded(path):
    """Text ze značek: SYLT a USLT (MP3), ©lyr (M4A), LYRICS (FLAC, Ogg)."""
    try:
        import mutagen
        f = mutagen.File(path)
        tg = f.tags if f is not None else None
        if tg is None:
            return None
        s = ""
        if hasattr(tg, "getall"):
            for x in tg.getall("SYLT"):
                if x.format == 2 and x.type in (0, 1, 2) and x.text:
                    return Lyrics(sorted((t / 1000, s.strip()) for s, t in x.text), "tag")
            s = next((x.text for x in tg.getall("USLT") if x.text.strip()), "")
        else:
            for k in ("\xa9lyr", "syncedlyrics", "lyrics", "unsyncedlyrics", "Lyrics", "WM/Lyrics"):
                try:
                    v = tg.get(k)
                except (KeyError, ValueError):
                    continue
                if v:
                    s = str(v[0] if isinstance(v, (list, tuple)) else v)
                    break
        x = parse(s)
        return Lyrics(x, "tag") if x else None
    except Exception:  # noqa: BLE001 – poškozené značky nesmí shodit aplikaci
        return None


def _cache(artist, title):
    k = hashlib.sha1(f"{fold(artist)}\n{fold(title)}".encode()).hexdigest()
    return os.path.join(store.data_dir("lyrics"), k + ".json")


def _load(p):
    try:
        with open(p, encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _keep(artist, title, **kw):
    p = _cache(artist, title)
    d = _load(p)
    d.update(kw)
    store.write_json(p, d)


def _get(path, **q):
    url = API + path + "?" + urllib.parse.urlencode(q)
    for i in (0, 1):
        try:
            return net.fetch_json(url, timeout=15)
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            if e.code in (429, 503) and not i:
                try:
                    w = float(e.headers.get("Retry-After") or 1)
                except ValueError:
                    w = 1
                if w <= 10:
                    time.sleep(max(1, w))
                    continue
            raise
    return None


def _made(d, source="lrclib"):
    return Lyrics(parse(d.get("synced") or d.get("plain") or ""), source, bool(d.get("instrumental")))


def _row(r):
    return {"synced": r.get("syncedLyrics") or "", "plain": r.get("plainLyrics") or "", "instrumental": bool(r.get("instrumental"))}


def search(artist, title):
    """Nabídka z databáze: [(popis, délka, údaje)]"""
    q = {"track_name": title}
    if artist:
        q["artist_name"] = artist
    rs = _get("search", **q) or []
    return [(f"{r.get('artistName') or ''} – {r.get('trackName') or ''}" + (f" ({r['albumName']})" if r.get("albumName") else ""),
             float(r.get("duration") or 0), _row(r)) for r in rs
            if isinstance(r, dict) and (r.get("syncedLyrics") or r.get("plainLyrics") or r.get("instrumental"))]


def _like(a, b):
    return difflib.SequenceMatcher(None, fold(a), fold(b)).ratio()


def online(artist, title, album="", duration=0.0):
    q = {"track_name": title, "artist_name": artist}
    if album:
        q["album_name"] = album
    if 1 <= duration <= 3600:
        q["duration"] = round(duration)
    r = _get("get", **q)
    if r and (r.get("syncedLyrics") or r.get("plainLyrics") or r.get("instrumental")):
        return _row(r)
    best = None
    clean = NOISE.sub("", title).strip() or title
    for name, dur, d in search(artist, clean):
        who, what = name.split(" – ", 1)
        if min(_like(who, artist), _like(re.sub(r" \([^()]*\)$", "", what), clean)) < .6:
            continue
        gap = abs(dur - duration) if duration and dur else 0
        if gap > 5 and d["synced"]:             # jiná verze: časy by neseděly, text ano
            d = {**d, "plain": d["plain"] or "\n".join(s for _t, s in parse(d["synced"])), "synced": ""}
        k = (not d["synced"], gap)
        if best is None or k < best[0]:
            best = (k, d)
    return best[1] if best else None


def find(path, artist, title, album="", duration=0.0, local=True, net_ok=True, again=False):
    """Text skladby, nebo None. Pořadí: vybraný ručně, .lrc vedle, značky, dříve stažený, LRCLIB."""
    c = _load(_cache(artist, title)) if title else {}
    r = _made(c) if c.get("picked") else None
    if r is None and local and path:
        r = _beside(path) or embedded(path)
    if r is None and (c.get("synced") or c.get("plain") or c.get("instrumental")):
        r = _made(c)
    if r is None and net_ok and title and artist and (again or time.time() - c.get("miss", 0) > MISS):
        d = online(artist, title, album, duration)
        _keep(artist, title, **(d or {"miss": time.time()}))
        r = _made(d) if d else None
    if r:
        r.shift = float(c.get("shift") or 0)
    return r


def pick(artist, title, d):
    _keep(artist, title, **d, picked=True, shift=0)
    return _made(d)


def set_shift(artist, title, v):
    _keep(artist, title, shift=round(v, 2))


def saved(artist, title):
    """Text je teď i s posunem v souboru .lrc, ten má přednost."""
    _keep(artist, title, shift=0, picked=False)
