"""Hudební knihovna v SQLite. Bez Qt."""
import os
import posixpath
import re
import sqlite3
import time
import unicodedata
from collections import namedtuple
from concurrent.futures import ThreadPoolExecutor

from . import store, tags
from .tags import Track

COLS = ("path", "title", "artist", "album", "albumartist", "duration", "trackno", "discno", "year", "genre", "gain", "bare")


CLOUD = "path LIKE 'dav://%'"
Stat = namedtuple("Stat", "st_mtime st_size")


def is_cloud(path):
    return path.startswith("dav://")


def fold(s):
    """Bez diakritiky a malými písmeny – „Zluty kun“ najde „Žlutý kůň“."""
    return "".join(c for c in unicodedata.normalize("NFD", s or "") if not unicodedata.combining(c)).lower()


def connect():
    db = sqlite3.connect(os.path.join(store.data_dir(), "library.db"), timeout=15)
    db.execute("PRAGMA journal_mode=WAL")
    db.execute("""CREATE TABLE IF NOT EXISTS tracks(path TEXT PRIMARY KEY, title TEXT, artist TEXT, album TEXT,
        albumartist TEXT, duration REAL, trackno INT, discno INT, year TEXT, genre TEXT, gain REAL,
        mtime REAL, size INT, search TEXT, added REAL DEFAULT (strftime('%s','now')), plays INT DEFAULT 0, bare INT DEFAULT 0, last REAL DEFAULT 0)""")
    have = {r[1] for r in db.execute("PRAGMA table_info(tracks)")}
    if "last" not in have:
        db.execute("ALTER TABLE tracks ADD COLUMN last REAL DEFAULT 0")
        db.commit()
    if "bare" not in have:
        db.execute("ALTER TABLE tracks ADD COLUMN bare INT DEFAULT 0")
        db.execute("UPDATE tracks SET mtime=0")         # starší knihovna: při příštím skenu se značky přečtou znovu
        db.commit()
    if "tagged" not in have:            # tagged: značky už jsou přečtené, dup: stejná skladba je v počítači i v cloudu
        db.execute("ALTER TABLE tracks ADD COLUMN tagged INT DEFAULT 1")
        db.execute("ALTER TABLE tracks ADD COLUMN dup INT DEFAULT 0")
        db.commit()
    if "fav" not in have:
        db.execute("ALTER TABLE tracks ADD COLUMN fav INT DEFAULT 0")
        db.commit()
    return db


def visible(src, tag=0):
    """Podmínka SQL: „all“ ukáže každou skladbu jednou, podle toho, co má v nastavení přednost.
    tag: 0 všechno, 1 jen s ID3 (interpret a název), 2 jen bez ID3. Soubor, který se z cloudu teprve čte, je zatím jen ve „všechno“."""
    if tag:
        return f"{visible(src)} AND tagged=1 AND COALESCE(bare,0)={int(tag == 2)}"
    if src == "all":
        return f"NOT (dup=1 AND {'NOT ' if store.get('home_from').startswith('cloud') else ''}{CLOUD})"
    return CLOUD if src == "cloud" else f"NOT {CLOUD}"


def track(r):
    return Track(**dict(zip(COLS, r)), tagged=True, kind="dav" if is_cloud(r[0]) else "file")


def _row(t, st):
    s = fold(" ".join((t.title, t.artist, t.album, t.albumartist, t.genre, t.year)))
    return tuple(getattr(t, c) for c in COLS) + (st.st_mtime, st.st_size, s)


def upsert(db, t, st, tagged=1):
    cols = COLS + ("mtime", "size", "search", "tagged")
    db.execute(f"INSERT INTO tracks({','.join(cols)}) VALUES({','.join('?' * len(cols))}) "
               f"ON CONFLICT(path) DO UPDATE SET {','.join(f'{c}=excluded.{c}' for c in cols[1:])}", _row(t, st) + (tagged,))


def _esc(root):
    r = os.path.join(root, "")
    return r.replace("!", "!!").replace("%", "!%").replace("_", "!_") + "%"


def scan(roots, progress=None, stop=lambda: False):
    """Přidá nové a změněné soubory, odebere smazané. Nedostupnou složku (odpojený disk) nechá být."""
    db = connect()
    try:
        known = {p: (m, s) for p, m, s in db.execute("SELECT path,mtime,size FROM tracks")}
        n = new = 0
        for root in roots:
            if not os.path.isdir(root):
                continue
            seen = set()
            for p in tags.walk(root):
                if stop():
                    db.commit()
                    return n, new
                try:
                    st = os.stat(p)
                except OSError:
                    continue
                seen.add(p)
                n += 1
                if known.get(p) != (st.st_mtime, st.st_size):
                    upsert(db, tags.read(p), st)
                    new += 1
                    if new % 100 == 0:
                        db.commit()
                if progress and n % 25 == 0:
                    progress(n)
            gone = [(p,) for (p,) in db.execute("SELECT path FROM tracks WHERE path LIKE ? ESCAPE '!'", (_esc(root),))
                    if p not in seen]
            # prázdná složka se známými skladbami = nejspíš odpojené úložiště
            if seen or not gone:
                db.executemany("DELETE FROM tracks WHERE path=?", gone)
            db.commit()
        pair(db)
        return n, new
    finally:
        db.close()


def mark_favs(db=None):
    """Zapíše srdíčka ke skladbám knihovny, aby podle nich šlo vybírat."""
    from . import share
    own, f = db is None, share.favs()
    db = db or connect()
    try:
        rows = db.execute("SELECT path,title,artist,duration,fav FROM tracks").fetchall()
        on = {r[0] for r in rows if f.on(share.Ref(r[2] or "", r[1] or "", "", int(r[3] or 0), "", share.file_of(r[0])))} if f.songs else set()
        db.executemany("UPDATE tracks SET fav=? WHERE path=?", [(int(r[0] in on), r[0]) for r in rows if bool(r[4]) != (r[0] in on)])
        db.commit()
    finally:
        if own:
            db.close()


# --- složky z cloudu ---
def _sub(cid, root):
    """Vzor LIKE pro všechno pod složkou v cloudu."""
    r = f"dav://{cid}/" + (root.strip("/") + "/" if root.strip("/") else "")
    return r.replace("!", "!!").replace("%", "!%").replace("_", "!_") + "%"


def in_cloud_library(cid, path):
    """Složka knihovny, do které cesta patří, nebo None."""
    p = path.strip("/") + "/"
    return next((r for r in store.get("cloud_library") if r["acc"] == cid and (not r["path"].strip("/") or p.startswith(r["path"].strip("/") + "/"))), None)


def add_cloud(cid, path):
    p = "/" + path.strip("/")
    if in_cloud_library(cid, p):
        return False
    inner = p.rstrip("/") + "/"         # nadřazená složka nahradí svoje podsložky
    store.put("cloud_library", [r for r in store.get("cloud_library") if r["acc"] != cid or not (r["path"] + "/").startswith(inner)] + [{"acc": cid, "path": p}])
    store.put("cloud_scan", 0)
    return True


def remove_cloud(cid, path):
    store.put("cloud_library", [r for r in store.get("cloud_library") if (r["acc"], r["path"]) != (cid, path)])
    db = connect()
    try:
        db.execute("DELETE FROM tracks WHERE path LIKE ? ESCAPE '!'", (_sub(cid, path),))
        db.commit()
        pair(db)
    finally:
        db.close()


def add_file(t, path, st):
    """Právě uložený soubor hned do knihovny, bez procházení složek."""
    db = connect()
    try:
        t = Track.from_dict(t.to_dict())
        t.path, t.kind = path, "dav" if is_cloud(path) else "file"
        upsert(db, t, st)
        db.commit()
        pair(db)
    finally:
        db.close()


def _name(path):
    """Album a soubor: „1 - Intro.mp3“ má kdekdo, i se složkou už je to ono."""
    return fold("/".join([x for x in path.replace("\\", "/").split("/") if x][-2:]))


def pair(db):
    """Označí skladby, které jsou v počítači i v cloudu: stejný soubor podle složky a názvu, nebo stejný interpret, název, album a délka."""
    from . import share
    rows = db.execute("SELECT path,title,artist,album,duration,size,dup FROM tracks").fetchall()
    here, there = [r for r in rows if not is_cloud(r[0])], [r for r in rows if is_cloud(r[0])]
    dup = set()
    if here and there:
        files, song = share.Files(2), {}

        def ref(r):
            return share.Ref(r[2] or "", r[1] or "", "", int(r[4] or 0), "", share.file_of(r[0]))
        for r in here:
            x = ref(r)
            files.add(x.file, x.sec, share.rkey(x), r[0])
            if r[1] and r[2]:
                song.setdefault((fold(r[2]), fold(r[1]), fold(r[3])), (r[0], r[4] or 0))
        for r in there:
            s = song.get((fold(r[2]), fold(r[1]), fold(r[3]))) if r[1] and r[2] else None
            p = (s[0] if s and abs(s[1] - (r[4] or 0)) <= 3 else None) or files.find(ref(r))
            if p:
                dup |= {p, r[0]}
    db.executemany("UPDATE tracks SET dup=? WHERE path=?", [(int(r[0] in dup), r[0]) for r in rows if bool(r[6]) != (r[0] in dup)])
    db.commit()
    mark_favs(db)


def scan_cloud(progress=lambda stage, n, total: None, stop=lambda: False):
    """Projde složky z cloudu a pak dočte značky. Nedostupný cloud nechá být a pokračuje dalším. Vrací (skladeb, nových, chyba)."""
    from . import webdav
    db, err, total, new = connect(), "", 0, 0
    try:
        with ThreadPoolExecutor(4) as pool:
            for root in list(store.get("cloud_library")):
                acc = webdav.account(root["acc"])
                if acc is None:
                    continue
                found, todo = {}, [root["path"]]
                try:
                    while todo and not stop():
                        nxt = []
                        for d, items in zip(todo, pool.map(lambda d, a=acc: webdav.listing(a, d), todo)):
                            for name, p, isdir, size, mtime in items:
                                if isdir:
                                    if not name.startswith("."):
                                        nxt.append(p)
                                elif tags.is_audio(name):
                                    found[f"dav://{acc['id']}{p}"] = (p, "" if d == root["path"] else posixpath.basename(d), Stat(mtime, size))
                        progress("list", total + len(found), 0)
                        todo = nxt
                except (webdav.DavError, OSError) as e:
                    err = f"{acc['name']}: {_text(e)}"
                    continue
                if stop() or root not in store.get("cloud_library"):
                    break
                total += len(found)
                known = {p: (m, s) for p, m, s in db.execute("SELECT path,mtime,size FROM tracks WHERE path LIKE ? ESCAPE '!'", (_sub(root["acc"], root["path"]),))}
                # stejný soubor v počítači: značky se vezmou odtud a z cloudu se nic nestahuje
                own = {(_name(r[0]), r[1]): r for r in db.execute(f"SELECT path,size,{','.join(COLS[1:])} FROM tracks WHERE NOT {CLOUD}")}
                for path, (p, album, st) in found.items():
                    if known.get(path) == tuple(st):
                        continue
                    o = own.get((_name(p), st.st_size))
                    if o:
                        t = Track(**dict(zip(COLS, (path,) + tuple(x if x is not None else getattr(Track, c) for c, x in zip(COLS[1:], o[2:])))))
                    else:
                        a, title, no = tags.guess(p)
                        t = Track(path=path, title=title, artist=a, album=album, trackno=no, bare=True)
                    upsert(db, t, st, int(bool(o)))
                    new += 1
                if found or not known:
                    db.executemany("DELETE FROM tracks WHERE path=?", [(p,) for p in known if p not in found])
                db.commit()
        if not stop():
            pair(db)
            progress("listed", total, 0)
            err = _read_tags(db, progress, stop) or err
            pair(db)
            if not err and not stop():
                store.put("cloud_scan", time.time())
        return total, new, err
    finally:
        db.close()


def _text(e):
    from .i18n import tr as _
    return _("Heslo už neplatí, připojte účet znovu.") if str(e) == "auth" else str(e)


def _read_tags(db, progress, stop):
    """Značky z cloudu po částech; přerušené čtení příště pokračuje."""
    from . import webdav
    todo = db.execute(f"SELECT path,mtime,size,album FROM tracks WHERE tagged=0 AND {CLOUD} ORDER BY path").fetchall()
    bad = 0

    def one(r):
        if stop():
            return None
        try:
            t = webdav.read_tags(r[0])[0]
            t.album = t.album or r[3] or ""
            return t
        except Exception as e:  # noqa: BLE001 – jeden nečitelný soubor ostatní nezdrží
            return e
    with ThreadPoolExecutor(5) as pool:
        for i in range(0, len(todo), 20):
            if stop():
                return ""
            progress("tags", i, len(todo))
            part, last = todo[i:i + 20], None
            got = list(pool.map(one, part))
            for (path, mtime, size, _a), t in zip(part, got):
                if isinstance(t, Track):
                    # složka mohla mezitím z knihovny zmizet
                    if db.execute("SELECT 1 FROM tracks WHERE path=?", (path,)).fetchone():
                        upsert(db, t, Stat(mtime, size))
                elif t is not None:
                    last = t
            db.commit()
            bad = 0 if any(isinstance(t, Track) for t in got) else bad + 1
            if bad >= 3 and last is not None:
                return _text(last)
    return ""


def refresh(paths):
    db = connect()
    try:
        for p in paths:
            if db.execute("SELECT 1 FROM tracks WHERE path=?", (p,)).fetchone() and os.path.exists(p):
                upsert(db, tags.read(p), os.stat(p))
        db.commit()
    finally:
        db.close()


def remove_root(root):
    db = connect()
    db.execute("DELETE FROM tracks WHERE path LIKE ? ESCAPE '!'", (_esc(root),))
    db.commit()
    db.close()


def by_path(paths):
    """{cesta: skladba} pro skladby, které v knihovně jsou, i když je jejich dvojče schované jako duplicita."""
    db, out = connect(), {}
    try:
        for i in range(0, len(paths), 500):
            p = paths[i:i + 500]
            out |= {r[0]: track(r) for r in db.execute(f"SELECT {','.join(COLS)} FROM tracks WHERE path IN ({','.join('?' * len(p))})", p)}
        return out
    finally:
        db.close()


SEP = re.compile(r"[\\/]" if os.name == "nt" else "/")


def _like(prefix):
    return prefix.replace("!", "!!").replace("%", "!%").replace("_", "!_") + "%"


def folders(q="", genre=None, src="all", tag=0):
    """Strom složek knihovny: [{name, prefix, n, kids}]; nahoře jsou složky přidané do knihovny. n počítá i podsložky."""
    from . import webdav
    w, a = _where(q, None, None, genre, src, tag)
    db = connect()
    try:
        paths = [r[0] for r in db.execute(f"SELECT path FROM tracks WHERE {w}", a)]
    finally:
        db.close()
    roots = [(os.path.join(r, ""), os.path.basename(r.rstrip("/\\")) or r) for r in store.get("library")]
    for r in store.get("cloud_library"):
        acc, p = webdav.account(r["acc"]), r["path"].strip("/")
        roots.append((f"dav://{r['acc']}/" + (p + "/" if p else ""), (acc["name"] if acc else "Cloud") + (": " + p if p else "")))
    roots.sort(key=lambda x: -len(x[0]))
    top = {}
    for path in paths:
        pre, name = next(((r, n) for r, n in roots if path.startswith(r)), (None, None))
        if pre is None:         # skladba mimo složky knihovny
            m = list(SEP.finditer(path))
            pre = path[:m[-1].end()] if m else ""
            name = pre
        node = top.setdefault(pre, {"name": name, "prefix": pre, "n": 0, "kids": {}})
        node["n"] += 1
        at = len(pre)
        for m in SEP.finditer(path, at):
            node = node["kids"].setdefault(path[at:m.start()], {"name": path[at:m.start()], "prefix": path[:m.end()], "n": 0, "kids": {}})
            node["n"] += 1
            at = m.end()

    def tidy(d):
        out = sorted(d.values(), key=lambda x: natural(x["name"]))
        for x in out:
            x["kids"] = tidy(x["kids"])
        return out
    return tidy(top)


def natural(s):
    """2 je před 10."""
    return [(0, int(x), "") if x.isdigit() else (1, 0, x) for x in re.split(r"(\d+)", fold(s)) if x]


def in_folders(prefixes, q="", genre=None, src="all", tag=0):
    """Skladby ve složkách i podsložkách v pořadí na disku."""
    w, a = _where(q, None, None, genre, src, tag)
    db, out = connect(), {}
    try:
        for p in prefixes:
            for r in db.execute(f"SELECT {','.join(COLS)} FROM tracks WHERE {w} AND path LIKE ? ESCAPE '!'", a + [_like(p)]):
                out[r[0]] = r
    finally:
        db.close()
    return [track(out[p]) for p in sorted(out, key=lambda p: [natural(x) for x in SEP.split(p)])]


def _where(q="", artist=None, album=None, genre=None, src="all", tag=0):
    w, a = [visible(src, tag)], []
    for word in fold(q).split():
        w.append("search LIKE ? ESCAPE '!'")
        a.append("%" + word.replace("!", "!!").replace("%", "!%").replace("_", "!_") + "%")
    if artist is not None:
        w.append(f"{ARTIST}=?")
        a.append(artist)
    if album is not None:
        w.append("album=?")
        a.append(album)
    if genre:
        w.append("genre=?")
        a.append(genre)
    return " AND ".join(w), a


ARTIST = "COALESCE(NULLIF(albumartist,''),artist)"
ORDER = {"artist": f"{ARTIST} COLLATE NOCASE, year, album COLLATE NOCASE, discno, trackno, title",
         "title": "title COLLATE NOCASE", "added": "added DESC", "plays": "plays DESC, title", "year": "year DESC, album, trackno"}


def tracks(q="", artist=None, album=None, genre=None, order="artist", src="all", tag=0):
    w, a = _where(q, artist, album, genre, src, tag)
    db = connect()
    try:
        return [track(r) for r in
                db.execute(f"SELECT {','.join(COLS)} FROM tracks WHERE {w} ORDER BY {ORDER[order]}", a)]
    finally:
        db.close()


def groups(col, q="", artist=None, genre=None, src="all", tag=0):
    """[(název, počet)] interpretů, alb nebo žánrů."""
    c = {"artist": ARTIST, "album": "album", "genre": "genre"}[col]
    w, a = _where(q, artist, None, genre, src, tag)
    db = connect()
    try:
        r = db.execute(f"SELECT {c},COUNT(*) FROM tracks WHERE {w} GROUP BY {c}", a).fetchall()
        return sorted(((x or "", n) for x, n in r), key=lambda t: (not t[0], fold(t[0])))
    finally:
        db.close()


def bare():
    """Skladby v počítači, kterým v souboru chybí interpret nebo název. Do cloudu se značky nezapisují."""
    db = connect()
    try:
        return [Track(**dict(zip(COLS, r)), tagged=True) for r in
                db.execute(f"SELECT {','.join(COLS)} FROM tracks WHERE bare=1 AND NOT {CLOUD} ORDER BY path")]
    finally:
        db.close()


def stats(src="all", tag=0):
    db = connect()
    try:
        return db.execute(f"SELECT COUNT(*),COUNT(DISTINCT {ARTIST}),COUNT(DISTINCT album),COALESCE(SUM(duration),0) FROM tracks WHERE {visible(src, tag)}").fetchone()
    finally:
        db.close()


def played(path):
    db = connect()
    db.execute("UPDATE tracks SET plays=plays+1, last=strftime('%s','now') WHERE path=?", (path,))
    db.commit()
    db.close()
