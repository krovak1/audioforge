"""Hudební knihovna v SQLite. Bez Qt."""
import os
import sqlite3
import unicodedata

from . import store, tags
from .tags import Track

COLS = ("path", "title", "artist", "album", "albumartist", "duration", "trackno", "discno", "year", "genre", "gain", "bare")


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
    return db


def _row(t, st):
    s = fold(" ".join((t.title, t.artist, t.album, t.albumartist, t.genre, t.year)))
    return tuple(getattr(t, c) for c in COLS) + (st.st_mtime, st.st_size, s)


def upsert(db, t, st):
    cols = COLS + ("mtime", "size", "search")
    db.execute(f"INSERT INTO tracks({','.join(cols)}) VALUES({','.join('?' * len(cols))}) "
               f"ON CONFLICT(path) DO UPDATE SET {','.join(f'{c}=excluded.{c}' for c in cols[1:])}", _row(t, st))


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
        return n, new
    finally:
        db.close()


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


def _where(q="", artist=None, album=None, genre=None):
    w, a = ["1"], []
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


def tracks(q="", artist=None, album=None, genre=None, order="artist"):
    w, a = _where(q, artist, album, genre)
    db = connect()
    try:
        return [Track(**dict(zip(COLS, r)), tagged=True) for r in
                db.execute(f"SELECT {','.join(COLS)} FROM tracks WHERE {w} ORDER BY {ORDER[order]}", a)]
    finally:
        db.close()


def groups(col, q="", artist=None, genre=None):
    """[(název, počet)] interpretů, alb nebo žánrů."""
    c = {"artist": ARTIST, "album": "album", "genre": "genre"}[col]
    w, a = _where(q, artist, None, genre)
    db = connect()
    try:
        r = db.execute(f"SELECT {c},COUNT(*) FROM tracks WHERE {w} GROUP BY {c}", a).fetchall()
        return sorted(((x or "", n) for x, n in r), key=lambda t: (not t[0], fold(t[0])))
    finally:
        db.close()


def bare():
    """Skladby, kterým v souboru chybí interpret nebo název."""
    db = connect()
    try:
        return [Track(**dict(zip(COLS, r)), tagged=True) for r in
                db.execute(f"SELECT {','.join(COLS)} FROM tracks WHERE bare=1 ORDER BY path")]
    finally:
        db.close()


def stats():
    db = connect()
    try:
        return db.execute(f"SELECT COUNT(*),COUNT(DISTINCT {ARTIST}),COUNT(DISTINCT album),COALESCE(SUM(duration),0) FROM tracks").fetchone()
    finally:
        db.close()


def played(path):
    db = connect()
    db.execute("UPDATE tracks SET plays=plays+1, last=strftime('%s','now') WHERE path=?", (path,))
    db.commit()
    db.close()
