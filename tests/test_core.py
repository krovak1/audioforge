from common import TMP, tone, run
import os
import sys
import time
from audioforge_app import dsp, lastfm, library, playlistio, store, tags
import numpy as np

PNG = (b"\x89PNG\r\n\x1a\n\0\0\0\rIHDR\0\0\0\x01\0\0\0\x01\x08\x06\0\0\0\x1f\x15\xc4\x89\0\0\0\rIDATx\x9cc\xf8\xff\xff?"
       b"\0\x05\xfe\x02\xfe\xa75\x81\x84\0\0\0\0IEND\xaeB`\x82")
V = {"title": "Žluťoučký kůň", "artist": "Škvor", "album": "Příliš", "albumartist": "Různí", "year": "2024",
     "genre": "Rock", "trackno": "3", "discno": "1"}

def test_keyring():
    """Klíčenka v odděleném procesu: víc vláken, jeden dotaz, čekání na odemčení a odmítnutí."""
    import threading
    from audioforge_app import store
    if store.WIN:
        return
    d = os.path.join(TMP, "falesna")
    os.makedirs(d)
    with open(os.path.join(d, "keyring.py"), "w", encoding="utf-8") as f:
        f.write("""import os
D = os.path.dirname(__file__)
def _n():
    with open(D + "/volani", "a") as f:
        f.write("x")
    return os.path.getsize(D + "/volani")
def get_password(s, n):
    k = _n()
    if n == "ne":
        raise RuntimeError("Failed to unlock the keyring!")
    if k == 1:
        raise RuntimeError("org.freedesktop.DBus.Error.NoReply: zamčeno")
    return s + n + "ž"
def set_password(s, n, v): _n()
def delete_password(s, n): _n()
""")
    old, env = sys.modules.pop("keyring", 0), os.environ.get("PYTHONPATH")
    sys.path.insert(0, d)
    os.environ["PYTHONPATH"] = d

    def calls():
        return os.path.getsize(os.path.join(d, "volani"))
    try:
        got = []
        ts = [threading.Thread(target=lambda: got.append(store.get_secret("a"))) for _i in range(6)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        assert got == ["audioforgeaž"] * 6 and calls() == 2, (got, calls())      # poprvé zamčeno, pak jediný dotaz pro všechny
        assert store.set_secret("b", "tajné") == "keyring" and store.get_secret("b") == "tajné" and calls() == 3
        store.del_secret("b")
        assert calls() == 4
        assert store.get_secret("ne") == store.get_secret("ne") == "" and calls() == 5     # odmítnuto: neptá se pořád dokola
        assert "keyring" not in sys.modules
    finally:
        store._refused[0] = None
        store._known.clear()
        sys.path.remove(d)
        os.environ.pop("PYTHONPATH") if env is None else os.environ.__setitem__("PYTHONPATH", env)
        if old != 0:
            sys.modules["keyring"] = old


def test_tags_roundtrip():
    for ext in ("mp3", "flac", "ogg", "opus", "m4a", "wav", "wv"):
        p = tone(f"t/a.{ext}", 2)
        tags.write(p, V, PNG)
        t = tags.read(p)
        got = {k: str(getattr(t, k)) for k in V}
        assert got == V, (ext, got)
        assert abs(t.duration - 2) < .2, (ext, t.duration)
        if ext != "wv":
            assert tags.cover(p) == PNG, ext
        tags.write(p, {"genre": ""}, b"")         # vymazání žánru nesmí sáhnout na zbytek
        t = tags.read(p)
        assert t.genre == "" and t.title == V["title"], ext
        assert tags.embedded_cover(p) is None, ext

def test_guess():
    assert tags.guess("/x/03 - Olympic - Jasná zpráva.mp3") == ("Olympic", "Jasná zpráva", 3)
    assert tags.guess("/x/99 Luftballons.mp3")[1] == "Luftballons"
    assert tags.guess("/x/1999.mp3") == ("", "1999", 0)

def test_playlists():
    d = os.path.join(TMP, "pl")
    f = tone("pl/hudba/x.mp3", 2)
    ts = [tags.Track(path=f, title="A", artist="B", duration=2),
          tags.Track(path="https://radio.cz/s", title="Rádio - Živě", kind="radio"),
          tags.Track(path="dav://abc/Hudba/y z.mp3", title="Y", kind="dav")]
    for ext in ("m3u8", "pls"):
        p = os.path.join(d, "a." + ext)
        playlistio.save(p, ts)
        r = playlistio.load(p)
        assert [t.path for t in r] == [t.path for t in ts], ext
        assert [t.kind for t in r] == ["file", "radio", "dav"]
        assert (r[0].artist, r[0].title) == ("B", "A") and r[1].title == "Rádio - Živě"
    assert playlistio.parse("C:\\x\\y.mp3".encode("cp1250"))[0].path

def test_library():
    a = tone("lib/a.mp3", 2)
    tone("lib/100%_mix/b.mp3", 2)
    tags.write(a, V)
    root = os.path.join(TMP, "lib")
    assert library.scan([root]) == (2, 2)
    assert library.scan([root]) == (2, 0)
    assert [t.title for t in library.tracks("zlutoucky skvor")] == [V["title"]]
    assert library.groups("artist")[0][0] == "Různí"
    os.remove(a)
    library.scan([root])
    assert library.stats()[0] == 1
    os.rename(root, root + "x")         # odpojený disk nesmí knihovnu smazat
    library.scan([root])
    assert library.stats()[0] == 1
    library.remove_root(root)
    assert library.stats()[0] == 0

def test_lastfm():
    # příklad podpisu podle dokumentace: abecedně, bez oddělovačů, na konec tajný klíč
    import hashlib
    want = hashlib.md5("api_keyxxxmethodauth.getSessiontokenyyyzed".encode()).hexdigest()
    assert lastfm.sign({"token": "yyy", "method": "auth.getSession", "api_key": "xxx", "format": "json"}, "zed") == want
    s = lastfm.Scrobbler()
    s.begin("A", "B", "", 200, 1000)
    assert not s.tick(99) and s.tick(1)[:2] == ("A", "B") and not s.tick(500)
    s.begin("A", "B", "", 29, 0)
    assert not s.tick(29)
    s.begin("A", "B", "", 3000, 0)
    assert not s.tick(239) and s.tick(1)
    c = store.get("lastfm")
    c.update(key="k", secret="s", session="x")
    calls, err = [], [None]

    def fake(method, **p):
        calls.append(p)
        if err[0]:
            raise lastfm.LastfmError(err[0], "")
    real, lastfm.call = lastfm.call, fake
    for i in range(70):
        lastfm.queue("A", str(i), "", 100, i)
    err[0] = 11
    try:
        lastfm.flush()
    except lastfm.LastfmError:
        pass
    assert len(lastfm.pending()) == 70          # výpadek služby = nic se neztratí
    err[0] = None
    calls.clear()
    assert lastfm.flush() == 70 and len(calls) == 2 and "artist[49]" in calls[0] and "artist[50]" not in calls[0]
    lastfm.call = real

def test_config_damaged():
    p = os.path.join(store.conf_dir(), "config.json")
    store.save()
    assert os.name == "nt" or os.stat(p).st_mode & 0o77 == 0
    with open(p, "w") as f:
        f.write('{"volume": "x", "eq_bands": [1], "lastfm": 5, "crossfade": 4}')
    store._cfg = None
    assert store.get("volume") == 80 and len(store.get("eq_bands")) == 10 and store.get("crossfade") == 4
    assert store.get("lastfm")["scrobble"] is True

def test_dsp():
    H = dsp.response([6, 0, 0, 0, -6, 0, 0, 0, 0, 12], 0, 44100)
    f = np.fft.rfftfreq(dsp.NFFT, 1 / 44100)
    for hz, db in ((60, 6), (600, 0), (1000, -6), (16000, 12)):
        assert abs(20 * np.log10(abs(H[np.argmin(abs(f - hz)), 0])) - db) < .5
    x = np.ones((1024, 2), np.float32) * 3
    assert np.abs(dsp.Limiter().process(x)).max() <= 1
    sp = dsp.Spectrum()
    v = sp.bars(np.sin(np.arange(2048) * 2 * np.pi * 1000 / 44100).astype(np.float32), 44100, 30)
    assert 14 < v.argmax() < 19

t0 = time.time()
run(globals())
