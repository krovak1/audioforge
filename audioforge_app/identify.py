"""Rozpoznání hudby a doplnění značek: otisk zvuku (Chromaprint/AcoustID) a databáze MusicBrainz. Bez Qt.

Bez klíče AcoustID se hledá podle názvu souboru a délky, na to žádný klíč není potřeba.
"""
import difflib
import gzip
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from . import config, store, tags
from .library import fold
from .streams import NOWIN, ffmpeg

ACOUSTID = "https://api.acoustid.org/v2/lookup"
MB = "https://musicbrainz.org/ws/2/"
COVERS = "https://coverartarchive.org/release-group/"
AUTO = .9           # od téhle jistoty se výsledek zaškrtne sám
JUNK = re.compile(r"\s*[\(\[](official|lyrics?|audio|video|hd|hq|4k|remaster(ed)?|full|visuali[sz]er|clip)[^\)\]]*[\)\]]"
                  r"|\s*\b(www\.\S+|\d{2,3} ?kbps)\b", re.I)


class IdentifyError(Exception):
    pass


class _Limiter:
    """Databáze jsou zdarma, když se neptáme častěji, než povolují."""
    def __init__(self, gap):
        self.gap, self.t, self.lock = gap, 0.0, threading.Lock()

    def wait(self):
        with self.lock:
            d = self.t + self.gap - time.monotonic()
            if d > 0:
                time.sleep(d)
            self.t = time.monotonic()


_mb, _ac = _Limiter(1.1), _Limiter(.4)


def keys():
    c = store.get("acoustid")
    return (c["app"] or config.ACOUSTID_KEY).strip(), c["user"].strip()


def by_sound():
    """Jde rozpoznávat podle zvuku? Osobní klíč je od 1. 1. 2027 povinný."""
    return bool(keys()[0])


PAUSES = (1.5, 3, 5, 8)      # čekání, když je server přetížený
_down = {}                  # služba -> do kdy ji už tolik nezkoušet


def _fetch(req, limit, name, tries=0):
    """tries: 0 = u přetíženého serveru trpělivě, 1 = jen jednou."""
    if not tries:
        tries = 2 if _down.get(name, 0) > time.monotonic() else len(PAUSES) + 1
    slow = 0
    for i in range(tries):
        limit.wait()
        try:
            with urllib.request.urlopen(req, timeout=12) as r:
                b = r.read(8_000_000)
                _down.pop(name, None)
                return gzip.decompress(b) if r.headers.get("Content-Encoding") == "gzip" else b
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            if e.code not in (429, 500, 502, 503, 504):
                raise IdentifyError(_message(e, name)) from e
            err = "busy " + name
        except OSError as e:
            err, slow = f"{name}: {getattr(e, 'reason', e)}", slow + 1
            if slow == 2:
                break
        if i + 1 < tries:
            time.sleep(PAUSES[min(i, len(PAUSES) - 1)])
    _down[name] = time.monotonic() + 60
    raise IdentifyError(err)


CODES = {4: "key", 5: "key", 6: "key", 21: "user"}


def _message(e, name):
    try:
        x = json.loads(e.read(20_000)).get("error") or {}
        if isinstance(x, dict):
            return CODES.get(x.get("code"), f"{name}: {x.get('message') or e.code}")
    except (ValueError, OSError, AttributeError):
        pass
    return f"{name}: HTTP {e.code}"


def fpcalc():
    """Přibalený (Windows) nebo systémový fpcalc."""
    p = os.path.join(getattr(sys, "_MEIPASS", ""), "fpcalc.exe")
    return p if getattr(sys, "_MEIPASS", None) and os.path.isfile(p) else shutil.which("fpcalc")


def fingerprint(path):
    """(délka v s, otisk prvních dvou minut)"""
    dur = tags.read(path).duration
    r = subprocess.run([ffmpeg(), "-nostdin", "-v", "error", "-i", path, "-map", "0:a:0", "-t", "120", "-ac", "2", "-ar", "44100",
                        "-f", "chromaprint", "-fp_format", "base64", "pipe:1"], capture_output=True, timeout=120, **NOWIN)
    fp = r.stdout.decode("ascii", "ignore").strip()
    if (r.returncode or not fp) and fpcalc():       # ffmpeg bez podpory otisků
        r = subprocess.run([fpcalc(), "-json", path], capture_output=True, timeout=120, **NOWIN)
        try:
            d = json.loads(r.stdout)
            fp, dur = d["fingerprint"], dur or d["duration"]
        except (ValueError, KeyError):
            fp = ""
    if not fp:
        raise IdentifyError("fingerprint")
    return dur, fp


def _credit(a):
    return "".join((x.get("name") or (x.get("artist") or {}).get("name", "")) + (x.get("joinphrase") or "") for x in a or []).strip()


def lookup(dur, fp):
    """[(skóre, počet zdrojů, nahrávka ve tvaru jako z MusicBrainz)] podle otisku."""
    app, user = keys()
    q = {"client": app, "duration": int(round(dur)), "fingerprint": fp, "format": "json",
         "meta": "recordings releasegroups releases tracks sources"}
    if user:
        q["user"] = user
    req = urllib.request.Request(ACOUSTID, data=gzip.compress(urllib.parse.urlencode(q).encode()), headers={
        "User-Agent": config.UA, "Content-Encoding": "gzip", "Content-Type": "application/x-www-form-urlencoded"})
    d = json.loads(_fetch(req, _ac, "AcoustID") or b"{}")
    if d.get("status") != "ok":
        x = d.get("error") or {}
        raise IdentifyError(CODES.get(x.get("code"), "AcoustID: " + str(x.get("message", "?"))))
    out = []
    for r in d.get("results") or []:
        for x in r.get("recordings") or []:
            if x.get("title"):
                gap = abs((x.get("duration") or dur) - dur)
                out.append((float(r.get("score") or 0) - min(.3, gap / 60), int(x.get("sources") or 1), _record(x)))
    return sorted(out, key=lambda t: (-t[0], -t[1]))


def _people(arts):
    arts = arts or []
    return [{"name": a.get("name", ""), "joinphrase": a.get("joinphrase") or ("" if i == len(arts) - 1 else ", ")}
            for i, a in enumerate(arts)]


def _record(x):
    """Nahrávka z AcoustID ve tvaru MusicBrainz, album se pak vybírá stejně."""
    rels = []
    for g in x.get("releasegroups") or []:
        rs = g.get("releases") or []
        years = [str(r["date"]["year"]) for r in rs if isinstance(r.get("date"), dict) and r["date"].get("year")]
        year = min(years, default="")
        tr = [t for r in rs for m in r.get("mediums") or [] for t in m.get("tracks") or []]
        rels.append({"title": g.get("title") or (rs[0].get("title") if rs else "") or "", "date": year,
                     "artist-credit": _people(g.get("artists") or (rs[0].get("artists") if rs else None)),
                     "release-group": {"id": g.get("id", ""), "primary-type": g.get("type"), "first-release-date": year,
                                       "secondary-types": g.get("secondarytypes") or []},
                     "media": [{"tracks": tr[:1]}]})
    return {"id": x["id"], "title": x["title"], "artist-credit": _people(x.get("artists")), "releases": [r for r in rels if r["title"]]}


def _mbget(path, tries=0, **q):
    q["fmt"] = "json"
    b = _fetch(urllib.request.Request(MB + path + "?" + urllib.parse.urlencode(q), headers={"User-Agent": config.UA}), _mb, "MusicBrainz", tries)
    return json.loads(b) if b else {}


def _release(rec):
    """Nejvhodnější album nahrávky: řadové album, potom EP a singl; výběry a koncerty až nakonec; nejstarší vydání."""
    best = None
    for r in rec.get("releases") or []:
        g = r.get("release-group") or {}
        sec = g.get("secondary-types") or []
        rank = ({"Album": 0, "EP": 1, "Single": 2}.get(g.get("primary-type"), 3) + (4 if sec else 0)
                + (2 if r.get("status") not in (None, "Official") else 0))
        va = _credit(r.get("artist-credit")).lower() == "various artists"
        k = (rank + (3 if va else 0), (r.get("date") or "9999")[:4], r.get("date") or "9999")
        if best is None or k < best[0]:
            best = (k, r)
    return best[1] if best else None


def _result(rec, score, how):
    art = _credit(rec.get("artist-credit"))
    out = {"title": rec.get("title", ""), "artist": art, "album": "", "albumartist": "", "year": "", "trackno": 0, "genre": "",
           "rg": "", "score": round(max(0.0, min(1.0, score)), 2), "how": how}
    r = _release(rec)
    if r:
        g = r.get("release-group") or {}
        out.update(album=r.get("title", ""), rg=g.get("id", ""),
                   year=(g.get("first-release-date") or r.get("date") or rec.get("first-release-date") or "")[:4],
                   albumartist=_credit(r.get("artist-credit")) or art)
        for m in r.get("media") or []:
            for t in m.get("tracks") or m.get("track") or []:
                n = re.match(r"\d+", str(t.get("position") or t.get("number") or ""))
                if n and (not t.get("recording") or t["recording"].get("id") == rec.get("id")):
                    out["trackno"] = out["trackno"] or int(n.group())
    gs = sorted(rec.get("genres") or rec.get("tags") or [], key=lambda x: -(x.get("count") or 0))
    if gs:
        out["genre"] = gs[0]["name"].capitalize()
    return out


def _alike(a, b):
    a, b = (re.sub(r"[^\w]+", " ", fold(x)).strip() for x in (a, b))
    if not a or not b:
        return 0.0
    return difflib.SequenceMatcher(None, a, b).ratio()


def _esc(s):
    return re.sub(r'([+\-&|!(){}\[\]^"~*?:\\/])', r"\\\1", s)


def _by_words(t):
    """„Interpret Název“ bez pomlčky: slova se hledají v interpretovi i v názvu."""
    text = JUNK.sub("", t.title).strip()
    ws = [w for w in re.findall(r"\w+", text) if w.lower() not in ("feat", "ft", "vs", "and", "or", "not")][:10]
    if len(ws) < 2:
        return None
    q = " ".join(w.lower() for w in ws)
    best = None
    for r in _mbget("recording", query=f"recording:({q}) AND artist:({q})", limit=25).get("recordings") or []:
        a, n = _credit(r.get("artist-credit")), r.get("title", "")
        s = max(_alike(text, f"{a} {n}"), _alike(text, f"{n} {a}"))
        gap = abs(r["length"] / 1000 - t.duration) if r.get("length") and t.duration else 8
        s -= min(.45, max(0, gap - 3) / 40)
        if best is None or s > best[0] + 1e-9:
            best = (s, r)
    return best if best and best[0] > .6 else None


def by_name(t):
    """Hledání podle názvu souboru (nebo neúplných značek) a délky."""
    title, artist = JUNK.sub("", t.title).strip(), JUNK.sub("", t.artist).strip()
    if not title or re.fullmatch(r"(track|stopa|skladba|audiotrack)? ?\d*", title, re.I):
        return None
    q = f'recording:"{_esc(title)}"'
    if artist:
        q += f' AND artist:"{_esc(artist)}"'
    recs = _mbget("recording", query=q, limit=12).get("recordings") or []
    if not recs and artist:         # „Skladba - Interpret“ obráceně
        title, artist = artist, title
        recs = _mbget("recording", query=f'recording:"{_esc(title)}" AND artist:"{_esc(artist)}"', limit=12).get("recordings") or []
    best = None
    for r in recs:
        s = _alike(title, r.get("title", "")) * .5
        s += (_alike(artist, _credit(r.get("artist-credit"))) if artist else .35) * .5
        gap = abs(r["length"] / 1000 - t.duration) if r.get("length") and t.duration else 8
        s -= min(.45, max(0, gap - 3) / 40)
        if best is None or s > best[0] + 1e-9:
            best = (s, r)
    if not artist and (best is None or best[0] < .6):
        best = _by_words(t) or best
    return _result(best[1], best[0], "name") if best and best[0] > .45 else None


def identify(path, t=None, step=lambda s: None):
    """Návrh značek, nebo None. Klíče: title, artist, album, albumartist, year, trackno, genre, rg, score, how."""
    t = t or tags.read(path)
    err = None
    if by_sound():
        try:
            step("print")
            dur, fp = fingerprint(path)
            step("acoustid")
            hits = lookup(dur, fp)
            if hits:
                top = [h for h in hits if h[0] > hits[0][0] - .02]
                most = max(h[1] for h in top)
                # stejně dobré shody: rozhodne název souboru a počet lidí, kteří otisk potvrdili
                h = max(top, key=lambda h: _alike(t.title, h[2]["title"]) + _alike(t.artist, _credit(h[2]["artist-credit"]))
                        + h[1] / most)
                rec = h[2]
                if _down.get("MusicBrainz", 0) < time.monotonic():      # žánr a přesnější album, když server zrovna stíhá
                    step("mb")
                    try:
                        full = _mbget("recording/" + rec["id"], 1, inc="artist-credits+releases+release-groups+media+genres")
                        rec = full if full.get("title") else rec
                    except (IdentifyError, ValueError):
                        pass
                return _result(rec, h[0], "sound")
        except IdentifyError as e:
            err = e
    step("name")
    r = by_name(t)
    if r is None and err is not None:
        raise err
    return r


def cover(rg):
    """Obal alba z Cover Art Archive."""
    if not re.fullmatch(r"[0-9a-f-]{36}", rg or ""):
        return None
    try:
        b = _fetch(urllib.request.Request(COVERS + rg + "/front-500", headers={"User-Agent": config.UA}), _mb, "Cover Art Archive", 2)
    except IdentifyError:
        return None
    return b if b and (b[:2] == b"\xff\xd8" or b[:4] == b"\x89PNG") else None


def apply(path, r, overwrite=False, with_cover=True, cov=None):
    """Zapíše návrh a ověří ho v souboru. Bez overwrite doplní jen to, co chybí. Vrací, jestli se něco změnilo."""
    have = tags.raw(path)
    vals = {k: r[k] for k in ("title", "artist", "album", "year") if r.get(k) and str(r[k]) != str(have.get(k) or "")
            and (overwrite or not have.get(k))}
    for k in ("albumartist", "trackno", "genre"):       # v okně vidět nejsou: s novým albem patří k němu, jinak jen doplnit
        if r.get(k) and (not have.get(k) or k != "genre" and "album" in vals):
            vals[k] = r[k]
    if vals:
        _save(path, vals)
        now = tags.raw(path)
        for k in ("title", "artist", "album"):
            if k in vals and now.get(k) != str(vals[k]).strip():
                raise IdentifyError("unsaved")
    # obal až nakonec: pomalý server nesmí zdržet nebo zmařit zápis značek
    return add_cover(path, r.get("rg"), cov) or bool(vals) if with_cover else bool(vals)


def _save(path, vals, c=None):
    st = os.stat(path)
    tags.write(path, vals, c)
    try:
        os.utime(path, (st.st_atime, time.time()))
    except OSError:             # některé síťové disky čas měnit nedovolí
        pass


def add_cover(path, rg, cov=None):
    """Doplní obal, když v souboru žádný není."""
    if tags.embedded_cover(path):
        return False
    c = cov or cover(rg)
    if c:
        _save(path, {}, c)
    return bool(c)
