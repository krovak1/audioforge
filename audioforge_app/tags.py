"""Skladba, čtení a zápis značek (ID3, Vorbis, MP4 … přes mutagen). Bez Qt."""
import base64
import os
import re
import uuid
from dataclasses import dataclass, field, asdict

AUDIO_EXT = {".mp3", ".flac", ".ogg", ".oga", ".opus", ".m4a", ".m4b", ".aac", ".wav", ".wma", ".ape", ".wv",
             ".aif", ".aiff", ".mka", ".mpc", ".ac3", ".dts", ".tta", ".mp2", ".alac", ".spx", ".amr", ".webm"}
FIELDS = ("title", "artist", "album", "albumartist", "year", "genre", "trackno", "discno")


@dataclass
class Track:
    path: str = ""
    title: str = ""
    artist: str = ""
    album: str = ""
    albumartist: str = ""
    duration: float = 0.0
    trackno: int = 0
    discno: int = 0
    year: str = ""
    genre: str = ""
    kind: str = "file"          # file | radio | sc | dav | url
    gain: float = None          # ReplayGain v dB
    cover: str = ""             # adresa obalu (rádio, SoundCloud)
    tagged: bool = False
    bare: bool = False          # v souboru chybí interpret nebo název
    uid: str = field(default_factory=lambda: uuid.uuid4().hex, compare=False)

    def label(self):
        t = self.title or (os.path.splitext(os.path.basename(self.path))[0]
                           if self.kind in ("file", "dav") else self.path)
        return f"{self.artist} – {t}" if self.artist else t

    @property
    def live(self):
        return self.kind == "radio"

    def to_dict(self):
        d = asdict(self)
        d.pop("uid")
        return {k: v for k, v in d.items() if v not in ("", None, 0, False)} | {"path": self.path}

    @classmethod
    def from_dict(cls, d):
        names = set(cls.__dataclass_fields__) - {"uid"}
        return cls(**{k: v for k, v in d.items() if k in names})


def _first(t, *keys):
    for k in keys:
        try:
            v = t.get(k)
        except (KeyError, ValueError):
            v = None
        if v:
            v = v[0] if isinstance(v, (list, tuple)) else v
            s = str(v).strip()
            if s:
                return s
    return ""


def _num(s):
    m = re.match(r"\s*(\d+)", str(s))
    return int(m.group(1)) if m else 0


def guess(path):
    """Interpret a název z názvu souboru, když chybí značky."""
    stem = os.path.splitext(os.path.basename(path))[0].replace("_", " ").strip()
    no = 0
    m = re.match(r"^[-–\s]*(\d{1,3})(?:\s*[.\-]\s*|\s+)(?=\D)(.+)$", stem)
    if m:
        no, stem = int(m.group(1)), m.group(2).strip()
    if " - " in stem:
        a, t = stem.split(" - ", 1)
        return a.strip(), t.strip(), no
    return "", stem, no


def read(path, fobj=None):
    """Značky souboru; fobj = otevřený (třeba vzdálený) soubor místo cesty."""
    t = Track(path=path, tagged=True)
    ga, gt, gn = guess(path)
    try:
        import mutagen
        f = mutagen.File(fobj or path, easy=True)
    except Exception:  # noqa: BLE001 – poškozené značky nesmí shodit aplikaci
        f = None
    if f is not None:
        t.duration = float(getattr(f.info, "length", 0) or 0)
        g = f.tags if f.tags is not None else {}
        t.title = _first(g, "title", "Title", "TIT2", "WM/Title")
        t.artist = _first(g, "artist", "Artist", "TPE1", "Author")
        t.album = _first(g, "album", "Album", "TALB", "WM/AlbumTitle")
        t.albumartist = _first(g, "albumartist", "Album Artist", "TPE2", "WM/AlbumArtist")
        t.genre = _first(g, "genre", "Genre", "TCON", "WM/Genre")
        t.year = _first(g, "date", "Year", "TDRC", "WM/Year")[:4]
        t.trackno = _num(_first(g, "tracknumber", "Track", "TRCK", "WM/TrackNumber"))
        t.discno = _num(_first(g, "discnumber", "Disc", "TPOS", "WM/PartOfSet"))
        t.gain = _gain(g)
    t.bare = not (t.title and t.artist)
    if not t.title:
        t.title, t.artist, t.trackno = gt, t.artist or ga, t.trackno or gn
    return t


def raw(path):
    """Jen to, co je v souboru opravdu zapsané (bez odhadu z názvu)."""
    t = read(path)
    d = {k: getattr(t, k) for k in FIELDS}
    if t.bare:
        import mutagen
        f = mutagen.File(path, easy=True)
        g = f.tags if f is not None and f.tags is not None else {}
        for k, names in (("title", ("title", "Title", "TIT2")), ("artist", ("artist", "Artist", "TPE1", "Author")),
                         ("trackno", ("tracknumber", "Track", "TRCK"))):
            d[k] = _first(g, *names)
    return d


def _gain(g):
    v = _first(g, "replaygain_track_gain", "REPLAYGAIN_TRACK_GAIN", "TXXX:replaygain_track_gain",
               "TXXX:REPLAYGAIN_TRACK_GAIN")
    if not v:
        raw = getattr(g, "_EasyID3__id3", None)
        if raw is not None:
            for fr in raw.getall("RVA2"):
                if fr.desc.lower() == "track":
                    v = str(fr.gain)
            for fr in raw.getall("TXXX"):
                if fr.desc.lower() == "replaygain_track_gain" and fr.text:
                    v = str(fr.text[0])
    m = re.match(r"\s*([-+]?\d+(\.\d+)?)", v or "")
    return max(-24.0, min(24.0, float(m.group(1)))) if m else None


def embedded_cover(path, fobj=None):
    try:
        import mutagen
        f = mutagen.File(fobj or path)
        if f is None:
            return None
        if getattr(f, "pictures", None):
            return f.pictures[0].data
        tg = f.tags
        if tg is None:
            return None
        if hasattr(tg, "getall"):
            a = tg.getall("APIC")
            return a[0].data if a else None
        if "covr" in tg:
            return bytes(tg["covr"][0])
        if "metadata_block_picture" in tg:
            from mutagen.flac import Picture
            return Picture(base64.b64decode(tg["metadata_block_picture"][0])).data
    except Exception:  # noqa: BLE001
        pass
    return None


def cover(path):
    """Obal ze značek, jinak obrázek ze složky alba. Vrací bajty nebo None."""
    b = embedded_cover(path)
    if b:
        return b
    d = os.path.dirname(path)
    try:
        names = {n.lower(): n for n in os.listdir(d)}
    except OSError:
        return None
    for n in ("cover", "folder", "front", "album", "albumartsmall"):
        for e in ("jpg", "jpeg", "png", "webp"):
            p = names.get(f"{n}.{e}")
            if p and os.path.getsize(os.path.join(d, p)) < 20_000_000:
                with open(os.path.join(d, p), "rb") as fh:
                    return fh.read()
    return None


def _mime(b):
    return "image/png" if b[:4] == b"\x89PNG" else "image/webp" if b[8:12] == b"WEBP" else "image/jpeg"


def write(path, values, cover_data=None):
    """Zapíše jen předaná pole. cover_data: bajty = nový obal, b"" = odstranit, None = beze změny."""
    import mutagen
    from mutagen.id3 import ID3
    f = mutagen.File(path)
    if f is None:
        raise ValueError("Tento formát neumí značky")
    if f.tags is None and hasattr(f, "add_tags"):
        f.add_tags()
    tg = f.tags
    kind = type(f).__name__
    vals = {k: str(v).strip() for k, v in values.items() if k in FIELDS}
    for k in ("trackno", "discno"):
        if k in vals and vals[k] in ("0", ""):
            vals[k] = ""
    if isinstance(tg, ID3):
        from mutagen import id3
        frames = {"title": "TIT2", "artist": "TPE1", "album": "TALB", "albumartist": "TPE2", "year": "TDRC",
                  "genre": "TCON", "trackno": "TRCK", "discno": "TPOS"}
        for k, v in vals.items():
            fid = frames[k]
            old = str(tg[fid].text[0]) if fid in tg and tg[fid].text else ""
            tg.delall(fid)
            if k in ("trackno", "discno") and v and "/" in old and "/" not in v:
                v += "/" + old.split("/", 1)[1]     # zachovat „3/12“
            if v:
                tg.add(getattr(id3, fid)(encoding=3, text=[v]))
        if cover_data is not None:
            tg.delall("APIC")
            if cover_data:
                tg.add(id3.APIC(encoding=3, mime=_mime(cover_data), type=3, desc="Cover", data=cover_data))
        # v2.3 čte i Průzkumník Windows a starší autorádia
        if kind == "MP3":
            f.save(v2_version=3)
        else:
            f.save()
        return
    if kind == "MP4":
        keys = {"title": "\xa9nam", "artist": "\xa9ART", "album": "\xa9alb", "albumartist": "aART",
                "year": "\xa9day", "genre": "\xa9gen"}
        for k, v in vals.items():
            if k in keys:
                tg.pop(keys[k], None)
                if v:
                    tg[keys[k]] = [v]
            else:
                key = "trkn" if k == "trackno" else "disk"
                total = (tg.get(key) or [(0, 0)])[0][1]
                tg.pop(key, None)
                if v:
                    tg[key] = [(_num(v), total)]
        if cover_data is not None:
            tg.pop("covr", None)
            if cover_data:
                from mutagen.mp4 import MP4Cover
                fmt = MP4Cover.FORMAT_PNG if _mime(cover_data) == "image/png" else MP4Cover.FORMAT_JPEG
                tg["covr"] = [MP4Cover(cover_data, imageformat=fmt)]
        f.save()
        return
    if kind == "ASF":
        keys = {"title": "Title", "artist": "Author", "album": "WM/AlbumTitle", "albumartist": "WM/AlbumArtist",
                "year": "WM/Year", "genre": "WM/Genre", "trackno": "WM/TrackNumber", "discno": "WM/PartOfSet"}
    elif kind in ("APEv2File", "MonkeysAudio", "WavPack", "Musepack", "TrueAudio", "OptimFROG"):
        keys = {"title": "Title", "artist": "Artist", "album": "Album", "albumartist": "Album Artist",
                "year": "Year", "genre": "Genre", "trackno": "Track", "discno": "Disc"}
    else:
        keys = {"title": "title", "artist": "artist", "album": "album", "albumartist": "albumartist",
                "year": "date", "genre": "genre", "trackno": "tracknumber", "discno": "discnumber"}
    for k, v in vals.items():
        if keys[k] in tg:
            del tg[keys[k]]
        if v:
            tg[keys[k]] = [v]
    if cover_data is not None:
        from mutagen.flac import Picture
        pic = None
        if cover_data:
            pic = Picture()
            pic.type, pic.mime, pic.desc, pic.data = 3, _mime(cover_data), "Cover", cover_data
        if hasattr(f, "clear_pictures"):
            f.clear_pictures()
            if pic:
                f.add_picture(pic)
        elif kind.startswith("Ogg"):
            if "metadata_block_picture" in tg:
                del tg["metadata_block_picture"]
            if pic:
                tg["metadata_block_picture"] = [base64.b64encode(pic.write()).decode()]
    f.save()


def is_audio(p):
    return os.path.splitext(p)[1].lower() in AUDIO_EXT


def walk(root):
    for d, dirs, files in os.walk(root):
        dirs[:] = sorted(x for x in dirs if not x.startswith("."))
        for f in sorted(files, key=str.lower):
            if is_audio(f) and not f.startswith("."):
                yield os.path.join(d, f)
