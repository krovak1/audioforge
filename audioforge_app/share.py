"""Společné Daily Mixy, playlisty a místo přehrávání mezi počítačem a mobilem. Bez Qt.

Ve složce Databáze/audioforge v cloudu má každé zařízení svoje soubory mixy-, playlisty-, fronta-, srdce-, nastaveni- a hrano-<zařízení>.json, píše jen
do nich a cizí jen čte. Stejný formát i pravidla má AudioForge pro Android (Share.kt, Shared.kt).
Skladba je [interpret, název, album, sekundy, umístění, konec cesty k souboru]; umístění je „pcloud:/cesta“, „onedrive:/cesta“, „dav:server/cesta“ nebo „radio:adresa“.
"""
import hashlib
import json
import os
import platform
import re
import threading
import time
import urllib.parse
from collections import namedtuple

from . import history, home, library, playlistio, store, webdav
from .i18n import tr as _
from .library import fold
from .tags import Track

FILE = re.compile(r"(mixy|playlisty|fronta|srdce|nastaveni|hrano)-([A-Za-z0-9]+)\.json")
Ref = namedtuple("Ref", "artist title album sec ref file", defaults=("",))
PL = namedtuple("PL", "name ts gone songs")         # playlist ve společném tvaru
QUEUE = 300
_lock = threading.RLock()
_heard = threading.Lock()


def now_ms():
    return int(time.time() * 1000)


def folder():
    return store.data_dir("sdilene")


# --- čistá logika ---
def rkey(r):
    if r.ref.startswith("radio:"):
        return r.ref
    return history.key(r.artist, r.title) if r.artist else "|" + fold(r.title)


def keys(l):
    return [rkey(r) for r in l]


def weave(cur, old, pk):
    """Místní podoba playlistu doplněná o skladby, které toto zařízení nemá; zůstanou za stejným předchůdcem."""
    out, ks, shown = list(cur), keys(cur), set(pk)
    ok = keys(old)
    for i, r in enumerate(old):
        if ok[i] in shown or ok[i] in ks:
            continue
        at = 0
        for k in reversed(ok[:i]):
            if k in ks:
                at = ks.index(k) + 1
                break
        out.insert(at, r)
        ks.insert(at, ok[i])
    return out


def step(local, state, shown, remotes, can, now, tag):
    """Sloučí playlisty. local: {název: [Ref]}, state: {klíč: PL} poslední společná podoba, shown: {klíč: {"cur", "pk"}} co je na tomto
    zařízení vidět, remotes: [{klíč: PL}] ostatní zařízení. Vrací (state, shown, zápisy {název: [Ref]}, smazané názvy, přejmenování {starý: nový})."""
    st, sh, new = dict(state), dict(shown), {}
    for m in remotes:
        for k, p in m.items():
            if k not in new or p.ts > new[k].ts:
                new[k] = p
    writes, gone, ren, here = {}, [], {}, set()
    for name, l in local.items():
        k, cur = fold(name), keys(l)
        s, r = st.get(k), new.get(k)
        if s is None and r is not None and not r.gone:
            if [x for x in keys(r.songs) if x in set(cur)] == cur or keys([x for x in r.songs if can(x)]) == cur:
                st[k], sh[k] = r, {"cur": cur, "pk": cur}       # stejný playlist už tam je
            else:                                               # stejný název, jiný obsah: nechat oba
                n = f"{name} ({tag})"
                ren[name], k = n, fold(n)
                st[k], sh[k] = PL(n, now, False, l), {"cur": cur, "pk": cur}
        elif s is None or s.gone:
            if s is None or k not in sh:
                st[k], sh[k] = PL(name, now, False, l), {"cur": cur, "pk": cur}
        elif k not in sh or cur != sh[k]["cur"]:
            st[k] = PL(name, now, False, weave(l, s.songs, sh[k]["pk"] if k in sh else cur))
            sh[k] = {"cur": cur, "pk": cur}
        here.add(k)
    for k in [k for k in sh if k not in here]:                  # playlist tu byl a uživatel ho smazal
        if k in st:
            st[k] = PL(st[k].name, now, True, [])
        del sh[k]
    nm = {fold(ren.get(n, n)): ren.get(n, n) for n in local}
    for k, r in new.items():
        if k not in st or r.ts > st[k].ts:
            st[k] = r
            if r.gone and k in sh:
                gone.append(nm.get(k, r.name))
                del sh[k]
    for k, s in st.items():
        if s.gone:
            continue
        old = set(sh[k]["pk"]) if k in sh else set()
        l = [r for r in s.songs if rkey(r) in old or can(r)]
        pk = keys(l)
        if k in sh and pk != sh[k]["pk"] or k not in sh and pk:
            writes[nm.get(k, s.name)] = l
            sh[k] = {"cur": pk, "pk": pk}
    return st, sh, writes, gone, ren


# --- skladby ---
def tail(path):
    """Poslední čtyři části cesty; podle nich se pozná stejný soubor v počítači a v cloudu."""
    return "/".join([x for x in path.replace("\\", "/").split("/") if x][-4:])


def file_of(path):
    """tail pro soubor v počítači i pro dav://účet/cesta."""
    return tail(webdav.split(path)[1] if path.startswith("dav://") else path)


class Files:
    """Hledá soubor podle konce cesty: stejná složka s hudbou v počítači i v cloudu má jiný začátek, ale stejný konec.
    least: kolik částí cesty se musí shodovat, když nesedí značky; strict: známé a různé značky se nespojí nikdy."""
    def __init__(self, least=1, strict=False):
        self.by, self.least, self.strict = {}, least, strict

    def add(self, file, sec, key, x):
        p = fold(file).split("/")
        self.by.setdefault(p[-1], []).append((p, sec, key, x))

    def all(self, r):
        """Všechny záznamy téhož souboru od nejpodobnějšího."""
        p, k = fold(r.file).split("/"), rkey(r)
        c = self.by.get(p[-1], []) if p[-1] else []

        def same(q):
            n = 0
            while n < min(len(p), len(q)) and p[-1 - n] == q[-1 - n]:
                n += 1
            return n
        out = []
        for q, sec, key, x in c:
            n, near = same(q), r.sec > 0 and sec > 0 and abs(r.sec - sec) <= 3
            if key != k and (n < self.least or key[:1] != "|" != k[:1] and (self.strict or n < 3)):
                continue
            if n >= 3 or key == k or n == 2 and (near or not r.sec or not sec) or len(c) == 1 and near:
                out.append((n, key == k, x))
        return [x for _n, _k, x in sorted(out, key=lambda e: e[:2], reverse=True)]

    def find(self, r):
        return next(iter(self.all(r)), None)


def _kind(acc):
    if acc.get("type") == "onedrive":
        return "onedrive:"
    u = urllib.parse.urlsplit(acc.get("url", ""))
    return "pcloud:" if (u.hostname or "").endswith("pcloud.com") else "dav:" + (u.hostname or "")


def ref(t):
    """Track nebo Row → společný tvar."""
    kind, r, f = getattr(t, "kind", "file"), "", ""
    if kind == "dav":
        cid, p = webdav.split(t.path)
        acc = webdav.account(cid)
        r, f = _kind(acc) + p if acc else "", tail(p)
    elif kind == "radio":
        return Ref("", t.title or t.path, t.cover or "", 0, "radio:" + t.path)
    elif kind != "file":
        r = kind + ":" + t.path
    else:
        f = tail(t.path)
    return Ref(t.artist or "", t.title or os.path.splitext(os.path.basename(t.path))[0], t.album or "", int(t.duration or 0), r, f)


def _mk(x):
    if not isinstance(x, list) or len(x) < 5 or not x[1]:
        return None
    r = str(x[4])
    return Ref(str(x[0]), str(x[1]), str(x[2]), int(x[3]), r, str(x[5]) if len(x) > 5 else tail(r.partition(":")[2]) if r.startswith(("pcloud:", "onedrive:", "dav:")) else "")


def _refs(l):
    return [r for r in map(_mk, l if isinstance(l, list) else []) if r]


class Index:
    """Hledá společnou skladbu tady: nejdřív v knihovně, pak v připojeném cloudu."""
    def __init__(self, rows):
        self.by, self.files = {}, Files()
        for r in rows:
            k = rkey(Ref(r.artist or "", r.title or "", "", 0, ""))
            self.files.add(file_of(r.path), int(r.duration or 0), k, r)
            if r.title:
                self.by.setdefault(k, r)
        self.acc = {}
        for a in store.get("clouds"):
            self.acc.setdefault(_kind(a), a)

    def row(self, r):
        return self.files.find(r) or self.by.get(rkey(r))

    def track(self, r):
        x = self.row(r)
        if x is not None:
            return home.tracks([x])[0]
        k, _s, p = r.ref.partition(":")
        if k == "radio":
            return Track(path=p, title=r.title, kind="radio", cover=r.album)
        if k in ("sc", "url"):
            return Track(path=p, title=r.title, artist=r.artist, duration=r.sec, kind=k)
        if k == "dav":
            h, _s, p = p.partition("/")
            k, p = "dav:" + h, "/" + p
        else:
            k += ":"
        a = self.acc.get(k)
        return Track(path=f"dav://{a['id']}{p}", title=r.title, artist=r.artist, album=r.album, duration=r.sec, kind="dav", tagged=bool(r.artist)) if a and p else None


# --- soubory ---
def _path(name):
    return os.path.join(folder(), name)


def own(kind):
    return f"{kind}-{history.device()}.json"


def _others(kind):
    out = []
    for f in sorted(os.listdir(folder())):
        m = FILE.fullmatch(f)
        if m and m[1] == kind and m[2] != history.device():
            d = store.read_json(_path(f), {})
            if isinstance(d, dict):
                out.append(d)
    return out


def _head():
    return {"v": 1, "device": platform.node() or "PC", "type": "pc"}


def forget():
    """Jiný cloud než minule: cizí soubory pryč a vlastní nahrát znovu."""
    for f in os.listdir(folder()):
        m = FILE.fullmatch(f)
        if m and m[2] != history.device():
            os.remove(_path(f))
    store.put("share_up", {})


def _upload(acc, kind):
    try:
        with open(_path(own(kind)), "rb") as f:
            b = f.read()
    except OSError:
        return
    h = hashlib.sha1(b).hexdigest()
    if store.get("share_up").get(kind) != h:
        webdav.history_put(acc, own(kind), b)
        store.put("share_up", {**store.get("share_up"), kind: h})


def _fetch(acc, there, kinds):
    changed = False
    for name, size in there:
        m = FILE.fullmatch(name)
        if not m or m[2] == history.device() or m[1] not in kinds or size > 20_000_000:
            continue
        b = webdav.history_get(acc, name)
        try:
            if not isinstance(json.loads(b.decode("utf-8")), dict):
                continue
        except ValueError:
            continue
        try:
            with open(_path(name), "rb") as f:
                if f.read() == b:
                    continue
        except OSError:
            pass
        with open(_path(name) + ".tmp", "wb") as f:
            f.write(b)
        os.replace(_path(name) + ".tmp", _path(name))
        changed = True
    return changed


def exchange(acc, there):
    """Daily Mixy a playlisty. Vrací (změna na kartě Domů, změna playlistů)."""
    with _lock:
        from . import shared_settings
        a = _fetch(acc, there, ("mixy", "playlisty", "srdce"))
        _fetch(acc, there, ("nastaveni",))
        shared_settings.exchange()
        _upload(acc, "nastaveni")
        _fetch(acc, there, ("hrano",))
        _upload(acc, "hrano")
        f = merge_favs()
        if f:
            library.mark_favs()
        _upload(acc, "srdce")
        rows = home.load()
        home.daily(home.source(rows))
        publish_mixes(rows)
        _upload(acc, "mixy")
        b = lists(rows)
        _upload(acc, "playlisty")
        return a or b or f, b or f


# --- Daily Mixy ---
def publish_mixes(rows):
    d = store.read_json(os.path.join(store.data_dir(), "daily.json"), {})
    if not isinstance(d, dict) or not d.get("ts"):
        return
    by = {r.path: r for r in rows}
    store.write_json(_path(own("mixy")), {**_head(), "day": d["day"], "ts": d["ts"], "mixes": [
        {"name": home.theme_name(m["style"], m["decade"]), "songs": [list(ref(by[p])) for p in m["paths"] if p in by]} for m in d["mixes"]]})


def mixes(rows, today, ts):
    """Dnešní mixy ze zařízení, které je složilo první, pokud je tu z nich dost skladeb: [(název, řádky)]."""
    c = [d for d in _others("mixy") if d.get("day") == today and isinstance(d.get("ts"), int) and d["ts"] < ts and isinstance(d.get("mixes"), list)]
    if not c:
        return None
    ix, out = Index(rows), []
    for m in min(c, key=lambda d: d["ts"])["mixes"]:
        l = _refs(m.get("songs"))
        got = list({r.path: r for r in map(ix.row, l) if r is not None}.values())
        if len(got) < min(15, len(l)):
            return None             # knihovny se moc liší, zůstanou vlastní mixy
        out.append((str(m.get("name") or ""), got))
    return out or None


# --- playlisty ---
def _dump(p):
    return {"name": p.name, "ts": p.ts, "del": p.gone, "songs": [list(r) for r in p.songs]}


def _lists_of(d):
    out = {}
    for k, p in (d.get("lists") or {}).items():
        if isinstance(p, dict) and p.get("name"):
            out[fold(str(p["name"]))] = PL(str(p["name"]), int(p.get("ts") or 0), bool(p.get("del")), _refs(p.get("songs")))
    return out


def _local(rows, names):
    """Playlisty z disku; names vrací původní název tam, kde ho jméno souboru nesmí mít (třeba lomítko)."""
    from .tracktable import playlist_dir
    by, out = {r.path: r for r in rows}, {}
    for f in sorted(os.listdir(playlist_dir()), key=str.lower):
        if f.lower().endswith(".m3u8"):
            # nečitelný soubor vyhodí výjimku a synchronizace se zopakuje příště; jinak by vypadal jako smazaný playlist
            out[names.get(f[:-5], f[:-5])] = [by.get(t.path, t) for t in playlistio.load(os.path.join(playlist_dir(), f))]
    return out


def lists(rows):
    """Sloučí uložené playlisty s ostatními zařízeními. Vrací, jestli se tu něco změnilo."""
    from .recorder import safe_name
    from .tracktable import playlist_dir
    f = _path(own("playlisty"))
    old = store.read_json(f, {})
    old = old if isinstance(old, dict) else {}
    state, shown = _lists_of(old), store.read_json(_path("videne.json"), {})
    loc, ix = _local(rows, {safe_name(s.name): s.name for s in state.values() if not s.gone}), Index(rows)
    st, sh, writes, gone, ren = step({n: [ref(t) for t in l] for n, l in loc.items()}, state, shown if isinstance(shown, dict) else {},
                                     [_lists_of(d) for d in _others("playlisty")], lambda r: ix.track(r) is not None, now_ms(), "PC")

    def p(n):
        return os.path.join(playlist_dir(), safe_name(n) + ".m3u8")
    for a, b in ren.items():
        playlistio.calm(os.replace, p(a), p(b))
        loc[b] = loc.pop(a)
    for n in gone:
        if os.path.exists(p(n)):
            playlistio.calm(os.remove, p(n))
    for n, l in writes.items():
        have = {rkey(ref(t)): t for t in loc.get(n, [])}
        ts = [have.get(rkey(r)) or ix.track(r) for r in l]
        playlistio.save(p(n), [t if isinstance(t, Track) else home.tracks([t])[0] for t in ts if t is not None], relative=False)
    if writes:                      # soubor si nepamatuje všechno, porovnávat se bude s tím, co se z něj přečte
        back = _local(rows, {safe_name(n): n for n in writes})
        for n in writes:
            if n in back and fold(n) in sh:
                sh[fold(n)]["cur"] = keys([ref(t) for t in back[n]])
    if st != state:
        store.write_json(f, {**_head(), "lists": {k: _dump(v) for k, v in sorted(st.items())}})
    store.write_json(_path("videne.json"), sh)
    return bool(writes or gone or ren)


# --- co kdy hrálo, aby se Proud neopakoval ani mezi zařízeními ---
def note_heard(t):
    """Skladba začala hrát (i když ji pak posluchač přeskočí). Pamatuje se měsíc. Volat z pracovního vlákna."""
    if not t.artist or not t.title:
        return
    with _heard:
        o = store.read_json(_path(own("hrano")), {})
        now = int(time.time())
        l = {k: v for k, v in _times(o).items() if v > now - home.MONTH}
        l[home.song(t)] = now
        store.write_json(_path(own("hrano")), {"v": 1, "device": platform.node() or "PC", "type": "pc", "songs": dict(sorted(l.items(), key=lambda x: -x[1])[:4000])})


def _times(o):
    d = o.get("songs") if isinstance(o, dict) else None
    return {k: int(v) for k, v in d.items() if isinstance(v, (int, float))} if isinstance(d, dict) else {}


def heard():
    """{klíč skladby: kdy naposledy hrála} ze všech zařízení."""
    out = {}
    for f in os.listdir(folder()):
        if f.startswith("hrano-") and FILE.fullmatch(f):
            for k, v in _times(store.read_json(_path(f))).items():
                out[k] = max(out.get(k, 0), v)
    return out


# --- srdíčka: oblíbené skladby, jen pro AudioForge ---
def fid(r):
    """Klíč oblíbené skladby. Bez interpreta by se „Track 01“ pletlo, proto rozhoduje složka a soubor."""
    return rkey(r) if r.artist or not r.file else "f:" + fold("/".join(r.file.split("/")[-2:]))


class Favs:
    """{klíč: (čas, zapnuto, Ref)}; vypnuté srdíčko se pamatuje, aby se z jiného zařízení nevrátilo."""
    def __init__(self, songs):
        self.songs, self.files = songs, Files(2, True)
        for i, (_ts, _on, r) in songs.items():
            if r.file:
                self.files.add(r.file, r.sec, rkey(r), i)

    def match(self, r):
        """Klíče téže skladby; víc jich je, když ji jedno zařízení znalo jen podle souboru."""
        return [x for x in dict.fromkeys([fid(r)] + self.files.all(r)) if x in self.songs]

    def on(self, r):
        m = self.match(r)
        return bool(m) and max(self.songs[i][:2] for i in m)[1]

    def toggled(self, r, now):
        m = self.match(r)
        ts = max([now] + [self.songs[i][0] + 1 for i in m])
        return Favs({**self.songs, **{i: (ts, not self.on(r), self.songs[i][2] if i in self.songs else r) for i in m or [fid(r)]}})

    def list(self):
        """Oblíbené od nejnovější."""
        return [r for _ts, on, r in sorted(self.songs.values(), key=lambda x: -x[0]) if on and self.on(r)]


def join_favs(maps):
    out = {}
    for m in maps:
        for i, x in m.items():
            if i not in out or x[:2] > out[i][:2]:
                out[i] = x
    return out


_fav, _fl = None, threading.RLock()


def _fav_map(d):
    out = {}
    for i, x in (d.get("songs") or {}).items() if isinstance(d.get("songs"), dict) else ():
        r = _mk(x[2:]) if isinstance(x, list) and len(x) > 6 else None
        if r and isinstance(x[0], int):
            out[i] = (x[0], bool(x[1]), r)
    return out


def favs():
    global _fav
    with _fl:
        if _fav is None:
            d = store.read_json(_path(own("srdce")), {})
            _fav = Favs(_fav_map(d if isinstance(d, dict) else {}))
        return _fav


def _set_favs(f):
    global _fav
    with _fl:
        _fav = f
        store.write_json(_path(own("srdce")), {**_head(), "songs": {i: [ts, on, *r] for i, (ts, on, r) in sorted(f.songs.items())}})


def merge_favs():
    """Přidá srdíčka z ostatních zařízení; vlastní soubor pak obsahuje všechno. Vrací, jestli se něco změnilo."""
    with _fl:
        old = favs().songs
        new = join_favs([old] + [_fav_map(d) for d in _others("srdce")])
        if new == old:
            return False
        _set_favs(Favs(new))
        return True


def is_fav(t):
    return t is not None and not getattr(t, "live", False) and favs().on(ref(t))


def toggle_fav(t):
    with _fl:
        _set_favs(favs().toggled(ref(t), now_ms()))
        return favs().on(ref(t))


def fav_tracks(rows=None):
    """Oblíbené, které jdou na tomto počítači přehrát: (skladby, řádky knihovny)."""
    l = favs().list()
    if not l:
        return [], []
    ix = Index(home.load() if rows is None else rows)
    ts = {t.path: t for t in map(ix.track, l) if t is not None}
    rs = {r.path: r for r in map(ix.row, l) if r is not None}
    return list(ts.values()), list(rs.values())


# --- pokračování tam, kde se skončilo ---
def queue_file(items, index, pos, playing, flow, ts):
    a = max(0, index - 40)
    store.write_json(_path(own("fronta")), {**_head(), "ts": ts, "playing": playing, "flow": flow, "index": index - a, "pos": int(pos * 1000),
                                            "songs": [list(ref(t)) for t in items[a:a + QUEUE]]})


def push_queue():
    acc = history.target()
    if acc is not None:
        webdav.history_list(acc) if not store.get("share_up") else None      # poprvé případně založit složku
        _upload(acc, "fronta")


def pull_queue(force=False):
    """Fronta z jiného zařízení: (skladby, index, sekundy, proud, zařízení, ts). Sama od sebe jen když je novější a jinde se už nehraje, jinak None.
    S force (tlačítko Pokračovat) poslední známá vždy; když to nejde, LookupError s vysvětlením."""
    acc = history.target()
    if acc is None:
        if force:
            raise LookupError(_("Nejdřív na kartě Cloud připojte stejný cloud jako v mobilu."))
        return None
    _fetch(acc, webdav.history_list(acc), ("fronta",))
    c = [d for d in _others("fronta") if isinstance(d.get("ts"), int)]
    if not c:
        if force:
            raise LookupError(_("V cloudu „{c}“ zatím není nic z mobilu. Pusťte tam hudbu a zkontrolujte, že je připojený stejný cloud.").format(c=acc.get("name", "")))
        return None
    d = max(c, key=lambda x: x["ts"])
    age = now_ms() - d["ts"]
    if not force and (d["ts"] <= store.get("q_ts") or d.get("playing") and age < 180_000):
        return None                 # tady se hrálo později, nebo to tam ještě hraje
    l, i, pos = _refs(d.get("songs")), int(d.get("index") or 0), (d.get("pos") or 0) / 1000
    ix = Index(home.load())
    got = [(n, t) for n, t in ((n, ix.track(r)) for n, r in enumerate(l)) if t is not None]
    if not got:
        if force:
            raise LookupError(_("Skladby z mobilu tu v knihovně nejsou. Přidejte do ní stejnou složku s hudbou."))
        return None
    at = next((j for j, (n, _t) in enumerate(got) if n >= i), len(got) - 1)
    if got[at][0] != i:
        pos = 0.0
    elif d.get("playing") and 0 < age < 120_000 and l[i].sec > 10:
        pos = min(pos + age / 1000, l[i].sec - 5)       # v mobilu mezitím hrálo dál
    return [t for _n, t in got], at, pos, bool(d.get("flow")), str(d.get("device") or ""), d["ts"]
