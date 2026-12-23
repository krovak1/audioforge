"""SoundCloud přes yt-dlp: hledání, odkazy na skladby, playlisty a profily. Bez Qt; volat z pracovního vlákna."""
import hashlib
import os
import re
import sys
import threading

from . import store
from .net import fetch
from .tags import Track

REL = "https://github.com/yt-dlp/yt-dlp/releases/latest/download/"
_lock = threading.Lock()
_mod = None


class Missing(Exception):
    pass


def _own():
    return os.path.join(store.data_dir(), "yt-dlp.zip")


def _module():
    """Vlastní stažená verze má přednost před systémovou, protože bývá novější."""
    global _mod
    with _lock:
        if _mod is None:
            p = _own()
            if os.path.exists(p) and p not in sys.path:
                sys.path.insert(0, p)
            try:
                import yt_dlp
            except Exception as e:  # noqa: BLE001 – chybí nebo je stažený soubor poškozený
                if p in sys.path:
                    sys.path.remove(p)
                try:
                    import yt_dlp
                except ImportError:
                    raise Missing("Chybí modul yt-dlp") from e
            _mod = yt_dlp
        return _mod


def version():
    try:
        return _module().version.__version__
    except Missing:
        return ""


def update():
    """Stáhne aktuální yt-dlp z GitHubu a ověří kontrolní součet. Nová verze platí po restartu."""
    sums = fetch(REL + "SHA2-256SUMS", timeout=30).decode()
    want = next((ln.split()[0] for ln in sums.splitlines() if ln.split()[1:] == ["yt-dlp"]), None)
    data = fetch(REL + "yt-dlp", timeout=120, limit=30_000_000)
    if not want or hashlib.sha256(data).hexdigest() != want.lower():
        raise ValueError("Kontrolní součet nesouhlasí")
    tmp = _own() + ".tmp"
    with open(tmp, "wb") as f:
        f.write(data)
    os.replace(tmp, _own())
    return _mod is None     # True = použije se hned, jinak až po restartu


class _Quiet:
    def debug(self, m):
        pass
    info = warning = error = debug


def _extract(what, **opts):
    y = _module()
    o = {"quiet": True, "no_warnings": True, "logger": _Quiet(), "socket_timeout": 15, "skip_download": True,
         "cachedir": os.path.join(store.data_dir(), "yt-dlp-cache"), **opts}
    with y.YoutubeDL(o) as d:
        return d.extract_info(what, download=False)


def is_link(s):
    return bool(re.match(r"^https?://([\w-]+\.)?soundcloud\.com/\S+", s.strip(), re.I))


def _cover(e):
    th = [t for t in e.get("thumbnails") or [] if t.get("url")]
    for t in th:
        if t.get("id") in ("t300x300", "crop", "large"):
            return t["url"]
    return (th[-1]["url"] if th else e.get("thumbnail")) or ""


def track(e):
    title, artist = e.get("title") or e.get("track") or "", e.get("uploader") or ""
    page = e.get("webpage_url") or e.get("url") or ""
    if not title:       # stručný výpis některých playlistů obsahuje jen adresu
        title = page.rstrip("/").split("/")[-1].replace("-", " ")
    if " - " in title:
        artist, title = (x.strip() for x in title.split(" - ", 1))
    return Track(path=page, title=title, artist=artist, duration=float(e.get("duration") or 0), kind="sc",
                 cover=_cover(e), genre=(e.get("genres") or [""])[0] if e.get("genres") else "", tagged=True)


def search(q, n=40):
    r = _extract(f"scsearch{n}:{q}", extract_flat=True)
    return [track(e) for e in r.get("entries") or [] if e]


def link(url, limit=300):
    r = _extract(url.strip(), extract_flat="in_playlist", playlistend=limit, format="bestaudio/best",
                 ignore_no_formats_error=True)
    if "entries" in r:
        return [track(e) for e in r["entries"] if e and "/sets/" not in (e.get("url") or "")]
    return [track(r)]


def resolve(page):
    """(adresa zvuku, hlavičky, jen ukázka?, Track) – adresa platí jen krátce, získává se těsně před přehráním."""
    r = _extract(page, format="bestaudio/best", noplaylist=True)
    if r.get("entries"):
        r = r["entries"][0]
    preview = "preview" in (r.get("format_id") or "")
    return r["url"], r.get("http_headers") or {}, preview, track(r)
