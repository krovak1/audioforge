"""Historie poslechu po měsících a z ní přehledy Best of. Bez Qt.

Každé zařízení píše jen svůj soubor historie-<zařízení>-<rok>.json a čte všechny, takže se ve společném cloudu
nic nepřepíše. Stejné soubory používá AudioForge pro Android (History.kt, Best.kt).
"""
import datetime
import functools
import json
import os
import platform
import re
import secrets
import threading
import time
from collections import Counter, defaultdict, namedtuple

from . import home, store
from .library import fold

DIR = "Databáze/audioforge"      # v cloudu; na OneDrivu má aplikace svou složku Aplikace/AudioForge
OLD_DIR = "AudioForge"           # do verze 1.8.0
NAME = re.compile(r"historie-([A-Za-z0-9]+)-(\d{4})\.json")
MIN = 5
MONTHS = ["leden", "únor", "březen", "duben", "květen", "červen", "červenec", "srpen", "září", "říjen", "listopad", "prosinec"]
Song = namedtuple("Song", "artist title album n sec")
_A = namedtuple("_A", "artist album path")
_lock = threading.RLock()
_sync = threading.Lock()
_mine = None
_last = 0.0


def folder():
    return store.data_dir("historie")


def device():
    if not store.get("hist_id"):
        store.put("hist_id", secrets.token_hex(4))
    return store.get("hist_id")


def month():
    return f"{datetime.date.today():%Y-%m}"


def _name(year):
    return f"historie-{device()}-{year}.json"


@functools.lru_cache(20000)
def _artist(a):
    return home.lead(_A(a, "", ""))


def key(artist, title):
    return _artist(artist) + "|" + fold(title)


def parse(text):
    out = {}
    d = json.loads(text)
    for m, l in (d.get("months") or {}).items():
        out[m] = [Song(str(x[0]), str(x[1]), str(x[2]), int(x[3]), int(x[4])) for x in l if isinstance(x, list) and len(x) >= 5 and x[1] and x[3] > 0]
    return out


def _read(name):
    try:
        with open(os.path.join(folder(), name), encoding="utf-8") as f:
            return parse(f.read())
    except (OSError, ValueError, TypeError, AttributeError):
        return {}


def _files(own):
    return [f for f in sorted(os.listdir(folder())) if (m := NAME.fullmatch(f)) and (m[1] == device()) == own]


def _load():
    global _mine
    if _mine is None:
        _mine = {m: {key(s.artist, s.title): s for s in l} for f in _files(True) for m, l in _read(f).items()}
    return _mine


def reset():
    """Zahodí načtené údaje (jiná složka dat, zkoušky)."""
    global _mine, _last
    _mine, _last = None, 0.0


def add(t, n, sec):
    """n = 1 při započítání skladby, 0 jen přidá dobu poslechu."""
    if t.kind == "radio" or not (t.artist and t.title):
        return
    with _lock:
        m = _load().setdefault(month(), {})
        k = key(t.artist, t.title)
        s = m.get(k)
        if s is None:
            if not n:
                return
            s = Song(t.artist, t.title, t.album, 0, 0)
        m[k] = s._replace(n=s.n + n, sec=s.sec + int(sec))
        y = month()[:4]
        store.write_json(os.path.join(folder(), _name(y)), {"v": 1, "device": platform.node() or "PC", "months": {
            a: [list(x) for x in l.values()] for a, l in sorted(_mine.items()) if a[:4] == y}})
        _dirty(y, True)


def _dirty(year, on):
    with _lock:
        d = set(store.get("hist_dirty"))
        (d.add if on else d.discard)(year)
        store.put("hist_dirty", sorted(d))


def data():
    """{měsíc: [Song]} ze všech zařízení."""
    out = defaultdict(list)
    with _lock:
        for m, l in _load().items():
            if l:
                out[m] += l.values()
        for f in _files(False):
            for m, l in _read(f).items():
                out[m] += l
    return dict(out)


# --- přehledy ---
def merge(songs):
    g = defaultdict(list)
    for s in songs:
        g[key(s.artist, s.title)].append(s)
    out = [max(l, key=lambda s: s.n)._replace(n=sum(s.n for s in l), sec=sum(s.sec for s in l)) for l in g.values()]
    return sorted(out, key=lambda s: (-s.n, -s.sec, fold(s.title)))


def periods(months, now):
    """Od nejnovějšího: rozjetý měsíc, hotové měsíce a roky; rok stojí před svým prosincem."""
    m = {x for x in months if re.fullmatch(r"\d{4}-\d\d", x) and x <= now}
    return sorted(m | {x[:4] for x in m if x[:4] < now[:4]}, key=lambda x: x + "-13" if len(x) == 4 else x, reverse=True)


def title(k, now, text):
    if len(k) == 4:
        return text["best"].format(n=k)
    n = f"{text['months'][int(k[5:7]) - 1]} {k[:4]}"
    return text["so_far"].format(n=n[0].upper() + n[1:]) if k == now else text["best"].format(n=n)


TEXT = {"best": "Best of {n}", "so_far": "{n} zatím", "months": MONTHS, "info": "{t} · {p} přehrání · interpretů: {a}"}


def hours(sec):
    return f"{sec // 3600} h {sec % 3600 // 60} min" if sec >= 3600 else f"{sec // 60} min"


def recaps(d, rows, now=None, text=TEXT):
    """Přehledy, ke kterým je v knihovně dost skladeb, jako položky pro kartu Domů."""
    if not d:
        return []
    now, lib, out = now or month(), {}, []
    for r in home.told(rows):
        k = key(r.artist, r.title)
        if k not in lib or (r.plays or 0) > (lib[k].plays or 0):
            lib[k] = r
    st = home.styles(list(lib.values()))
    for p in periods(d, now):
        l = merge(s for m, x in d.items() if m.startswith(p) for s in x)
        got = [(lib[k], s.n) for s in l if (k := key(s.artist, s.title)) in lib][:100 if len(p) == 4 else 50]
        if len(got) < MIN:
            continue
        who, nm, styles_ = Counter(), {}, Counter()
        for s in l:         # seřazené podle počtu, první zápis jména je nejčastější
            who[_artist(s.artist)] += s.n
            nm.setdefault(_artist(s.artist), s.artist)
        for r, n in got:
            if st[r.path]:
                styles_[st[r.path]] += n
        rows_ = [r for r, _n in got]
        sec, plays = sum(s.sec for s in l), sum(s.n for s in l)
        it = home.item("best", p, title(p, now, text), text["info"].format(t=hours(sec), p=plays, a=len(who)), rows_, home.mosaic(rows_))
        it.update(counts=[n for _r, n in got], plays=plays, sec=sec, artists=[(nm[a], n) for a, n in who.most_common(5)],
                  style=styles_.most_common(1)[0][0] if styles_ else "")
        out.append(it)
    return out


# --- společná historie v cloudu ---
OFF = "off"


def target():
    """Kam se historie ukládá: vybraný účet, jinak ten připojený; pCloud má přednost před OneDrivem a WebDAVem, stejně jako v mobilu."""
    c = store.get("clouds")
    if store.get("hist_acc") == OFF:
        return None
    one = next((x for x in c if x["id"] == store.get("hist_acc")), None)
    ok = [x for x in c if x.get("type") != "onedrive" or x.get("write")]
    return one or min(ok, key=lambda x: 0 if "pcloud.com" in x.get("url", "") else 1 if x.get("type") == "onedrive" else 2, default=None)


def _moved(cid):
    """Jiný cloud než minule: nahraje se do něj všechno znovu a cizí soubory z toho starého se zahodí."""
    from . import share
    if store.get("hist_used") == cid:
        return False
    with _lock:
        for f in _files(False):
            os.remove(os.path.join(folder(), f))
        store.put("hist_used", cid)
        share.forget()
        store.put("hist_dirty", sorted({NAME.fullmatch(f)[2] for f in _files(True)}))
    return True


def due(wait=300):
    return _last == 0 or time.monotonic() - _last > wait


lists_changed = False


def sync():
    """Nahraje vlastní změny a stáhne soubory ostatních zařízení. Vrací (změna, počet zařízení). Volat z pracovního vlákna."""
    global _last, lists_changed
    from . import webdav
    acc = target()
    other = _moved(acc["id"] if acc else "")
    if acc is None:
        _last = time.monotonic() or 1e-9
        return other, 1
    with _sync:
        _last = time.monotonic() or 1e-9
        there = webdav.history_list(acc)
        for y in list(store.get("hist_dirty")):
            f = os.path.join(folder(), _name(y))
            _dirty(y, False)
            if not os.path.exists(f):
                continue
            try:
                with _lock, open(f, "rb") as h:
                    b = h.read()
                webdav.history_put(acc, _name(y), b)
            except Exception:
                _dirty(y, True)
                raise
        changed, year = other, datetime.date.today().year
        for name, size in there:
            m = NAME.fullmatch(name)
            if not m or m[1] == device() or size > 20_000_000:
                continue
            f = os.path.join(folder(), name)
            if os.path.exists(f) and os.path.getsize(f) == size and int(m[2]) < year - 1:
                continue
            b = webdav.history_get(acc, name)
            old = b""
            if os.path.exists(f):
                with open(f, "rb") as h:
                    old = h.read()
            if b != old:
                try:
                    parse(b.decode("utf-8"))
                except (ValueError, TypeError, AttributeError):
                    continue        # poškozený soubor jiného zařízení ostatní nezdrží
                with _lock:
                    with open(f + ".tmp", "wb") as h:
                        h.write(b)
                    os.replace(f + ".tmp", f)
                changed = True
        from . import share
        a, b = share.exchange(acc, there)
        lists_changed = lists_changed or b
        return changed or a, 1 + len({NAME.fullmatch(f)[1] for f in _files(False)})
