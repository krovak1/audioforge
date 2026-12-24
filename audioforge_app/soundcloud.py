"""SoundCloud přes yt-dlp: hledání, odkazy na skladby, playlisty a profily. Bez Qt; volat z pracovního vlákna."""
import hashlib
import os
import re
import subprocess
import sys
import threading

from . import store, tags
from .i18n import tr as _
from .net import fetch
from .streams import NOWIN, ffmpeg
from .tags import Track

REL = "https://github.com/yt-dlp/yt-dlp/releases/latest/download/"
_lock = threading.Lock()
_mod = None


class Missing(Exception):
    pass


class NotAllowed(Exception):
    """Autor stažení skladby nepovolil."""


may = {}        # {adresa skladby: povolil autor stažení?}, plní se při hledání


def _watch():
    """yt-dlp údaj „autor povolil stažení“ zná, ale nepředává ho dál; tohle ho přidá k výsledku."""
    try:
        from yt_dlp.extractor.soundcloud import SoundcloudBaseIE as Base
        orig = Base._extract_info_dict

        def info(self, i, *a, **k):
            r = orig(self, i, *a, **k)
            r["af_downloadable"] = bool(i.get("downloadable"))
            return r
        Base._extract_info_dict = info
    except (ImportError, AttributeError):       # jiná verze modulu: zbude licence a původní soubor mezi formáty
        pass


def allowed(e):
    """Povolil autor stažení? Buď ho u skladby zapnul, nebo ji dal pod volnou licenci. None = z výsledku se to nepozná."""
    lic = e.get("license") or ""
    if e.get("af_downloadable") or lic.startswith("cc-") or lic == "no-rights-reserved" or any(f.get("format_id") == "download" for f in e.get("formats") or []):
        return True
    return False if "af_downloadable" in e or lic else None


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
            _watch()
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
    ok = allowed(e)
    if page and ok is not None:
        may[page] = ok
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


def save(page, folder):
    """Stáhne skladbu do složky i se značkami a obalem, když to její autor povolil. Vrací (cesta, Track)."""
    y = _module()
    full = "[format_id!*=preview]"
    o = {"quiet": True, "no_warnings": True, "noprogress": True, "logger": _Quiet(), "socket_timeout": 20, "noplaylist": True,
         "cachedir": os.path.join(store.data_dir(), "yt-dlp-cache"), "outtmpl": os.path.join(folder, "zvuk.%(ext)s"),
         "format": f"download/bestaudio[ext=mp3]{full}/bestaudio{full}", "max_filesize": 600_000_000, "ignore_no_formats_error": True}
    if ffmpeg():
        o["ffmpeg_location"] = ffmpeg()
    # nejdřív jen údaje; když autor stažení nepovolil, nic se nestahuje
    r = _extract(page, noplaylist=True, ignore_no_formats_error=True, format="bestaudio/best")
    if r.get("entries"):
        r = r["entries"][0]
    t = track(r)
    if not allowed(r):
        raise NotAllowed(t.label())
    if not any("preview" not in (f.get("format_id") or "") for f in r.get("formats") or []):
        raise ValueError(_("SoundCloud dává jen ukázku, celou skladbu stáhnout nejde."))
    with y.YoutubeDL(o) as d:
        d.extract_info(page, download=True)
    f = next((os.path.join(folder, n) for n in sorted(os.listdir(folder)) if n.startswith("zvuk.") and not n.endswith((".part", ".ytdl"))), None)
    if f is None:
        raise ValueError(_("Skladbu se nepovedlo stáhnout."))
    ext = os.path.splitext(f)[1].lower()
    if ext not in (".mp3", ".flac", ".m4a", ".ogg", ".opus"):       # WAV a AIFF značky nedrží spolehlivě
        to = os.path.join(folder, "hotovo.flac" if ext in (".wav", ".aif", ".aiff") else "hotovo.mp3")
        subprocess.run([ffmpeg(), "-nostdin", "-v", "error", "-y", "-i", f, "-vn", *(["-q:a", "0"] if to.endswith("mp3") else []), to],
                       check=True, timeout=600, creationflags=NOWIN)
        f = to
    old, img = tags.read(f), None
    if t.cover and not tags.cover(f):
        for u in dict.fromkeys((re.sub(r"-(large|t300x300|crop)\.", "-t500x500.", t.cover), t.cover)):
            try:
                img = fetch(u, limit=5_000_000)
                break
            except (OSError, ValueError):
                pass
    # značky, které do původního souboru dal autor, mají přednost
    vals = {k: getattr(t, k) for k in ("title", "artist", "genre") if getattr(t, k) and (old.bare or not getattr(old, k))}
    try:
        tags.write(f, vals, img)
    except Exception:  # noqa: BLE001 – i bez značek je to celá skladba
        pass
    n = tags.read(f)
    n.title, n.artist, n.genre, n.bare = n.title or t.title, n.artist or t.artist, n.genre or t.genre, False
    return f, n
