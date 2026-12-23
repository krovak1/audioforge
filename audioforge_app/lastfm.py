"""Last.fm: přihlášení, scrobbling s frontou pro práci offline. Bez Qt; volat z pracovního vlákna."""
import hashlib
import json
import os
import threading
import urllib.error
import urllib.parse
import urllib.request

from . import config, store

API = "https://ws.audioscrobbler.com/2.0/"
AUTH = "https://www.last.fm/api/auth/"
RETRY = {11, 16, 29}        # služba mimo provoz, dočasně nedostupné, příliš mnoho dotazů
_lock = threading.Lock()


class LastfmError(Exception):
    def __init__(self, code, msg):
        super().__init__(msg)
        self.code = code


def keys():
    c = store.get("lastfm")
    return (c["key"] or config.LASTFM_KEY).strip(), (c["secret"] or config.LASTFM_SECRET).strip()


def ready():
    return all(keys())


def logged():
    return bool(ready() and store.get("lastfm")["session"])


def sign(params, secret):
    s = "".join(k + str(params[k]) for k in sorted(params) if k not in ("format", "callback"))
    return hashlib.md5((s + secret).encode("utf-8")).hexdigest()


def call(method, signed=False, post=False, auth=False, **p):
    key, secret = keys()
    p = {k: str(v) for k, v in p.items() if v not in (None, "")}
    p.update(method=method, api_key=key)
    if auth:
        p["sk"] = store.get("lastfm")["session"]
    if signed or auth:
        p["api_sig"] = sign(p, secret)
    p["format"] = "json"
    body = urllib.parse.urlencode(p)
    req = urllib.request.Request(API if post else API + "?" + body, data=body.encode() if post else None,
                                 headers={"User-Agent": config.UA})
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            raw = r.read(4_000_000)
    except urllib.error.HTTPError as e:
        raw = e.read(100_000)
        if e.code >= 500 and not raw.strip().startswith(b"{"):
            raise LastfmError(16, f"HTTP {e.code}") from e
    try:
        d = json.loads(raw)
    except ValueError as e:
        raise LastfmError(16, "Neplatná odpověď Last.fm") from e
    if isinstance(d, dict) and "error" in d:
        raise LastfmError(int(d["error"]), d.get("message", ""))
    return d


def get_token():
    return call("auth.getToken", signed=True)["token"]


def auth_url(token):
    return AUTH + "?" + urllib.parse.urlencode({"api_key": keys()[0], "token": token})


def get_session(token):
    """Jméno uživatele, nebo None, když ještě v prohlížeči nepotvrdil přístup."""
    try:
        s = call("auth.getSession", signed=True, token=token)["session"]
    except LastfmError as e:
        if e.code == 14:
            return None
        raise
    c = store.get("lastfm")
    c["session"], c["user"] = s["key"], s["name"]
    store.save()
    return s["name"]


def logout():
    c = store.get("lastfm")
    c["session"] = c["user"] = ""
    store.save()


def _q():
    return os.path.join(store.data_dir(), "scrobbles.json")


def pending():
    return store.read_json(_q(), []) or []


def queue(artist, track, album, duration, ts, chosen=True):
    with _lock:
        q = pending()
        q.append({"artist": artist, "track": track, "album": album, "duration": int(duration or 0),
                  "timestamp": int(ts), "chosenByUser": 1 if chosen else 0})
        store.write_json(_q(), q[-5000:])


def flush():
    """Pošle frontu po 50. Vrací počet odeslaných."""
    sent = 0
    if not logged():
        return 0
    with _lock:
        while True:
            q = pending()
            if not q:
                return sent
            batch = q[:50]
            p = {}
            for i, s in enumerate(batch):
                for k, v in s.items():
                    if v not in ("", None) and not (k == "duration" and not v):
                        p[f"{k}[{i}]"] = v
            try:
                call("track.scrobble", auth=True, post=True, **p)
            except LastfmError as e:
                if e.code == 9:         # uživatel přístup zrušil – frontu necháme na příště
                    logout()
                    raise
                if e.code in RETRY:
                    raise
                # jiné chyby = vadný požadavek, opakování nepomůže
            store.write_json(_q(), q[len(batch):])
            sent += len(batch)


def now_playing(artist, track, album="", duration=0):
    call("track.updateNowPlaying", auth=True, post=True, artist=artist, track=track, album=album,
         duration=int(duration) or None)


def love(artist, track, on=True):
    call("track.love" if on else "track.unlove", auth=True, post=True, artist=artist, track=track)


def _aslist(x):
    return x if isinstance(x, list) else [x] if x else []


def track_info(artist, track):
    """(obal, oblíbené, počet přehrání)"""
    d = call("track.getInfo", artist=artist, track=track, autocorrect=1, username=store.get("lastfm")["user"])["track"]
    imgs = [i.get("#text") for i in _aslist((d.get("album") or {}).get("image"))]
    return next((u for u in reversed(imgs) if u), ""), d.get("userloved") == "1", int(d.get("userplaycount") or 0)


def recent(n=30):
    r = call("user.getRecentTracks", user=store.get("lastfm")["user"], limit=n)["recenttracks"]
    return [{"artist": (t.get("artist") or {}).get("#text", ""), "title": t.get("name", ""),
             "now": (t.get("@attr") or {}).get("nowplaying") == "true",
             "time": int((t.get("date") or {}).get("uts") or 0)} for t in _aslist(r.get("track"))]


def top_artists(period="1month", n=12):
    r = call("user.getTopArtists", user=store.get("lastfm")["user"], period=period, limit=n)["topartists"]
    return [(a["name"], int(a.get("playcount") or 0)) for a in _aslist(r.get("artist"))]


class Scrobbler:
    """Hlídá pravidla Last.fm: skladba nad 30 s, přehraná z poloviny nebo aspoň 4 minuty."""
    RADIO_MIN = 90

    def __init__(self):
        self.reset()

    def reset(self):
        self.cur, self.played, self.done, self.start = None, 0.0, True, 0

    def begin(self, artist, title, album, duration, now, radio=False):
        self.cur = (artist, title, album, duration, radio)
        self.played, self.start = 0.0, now
        self.done = not (artist and title)

    def tick(self, secs):
        """Přičte skutečně přehraný čas; vrátí skladbu, jakmile splní podmínky."""
        if self.done or not self.cur:
            return None
        self.played += secs
        a, t, al, dur, radio = self.cur
        if radio:
            need = self.RADIO_MIN
        elif dur <= 30:
            return None
        else:
            need = min(dur / 2, 240)
        if self.played < need:
            return None
        self.done = True
        return a, t, al, dur, self.start, not radio
