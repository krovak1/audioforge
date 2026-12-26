"""Rádio, nahrávání a WebDAV proti místním serverům."""
from common import TMP, tone, run
import base64
import email.utils
import glob
import http.server
import os
import threading
import time
import urllib.parse
import urllib.request
from audioforge_app import recorder, store, streams, tags, webdav


def serve(handler):
    s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    s.daemon_threads = True
    threading.Thread(target=s.serve_forever, daemon=True).start()
    return s.server_port


SONGS = [("a", "Rozjetá - Načatá"), ("b", "Kabát - Ocelová"), ("c", "Znělka"), ("d", "Olympic - Žlutá")]


def make_icy(ext, ct, codec):
    data = [open(tone(f"icy/{n}.{ext}", 6, 300 + 100 * i, *codec), "rb").read() for i, (n, _t) in enumerate(SONGS)]

    class H(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            if self.path.endswith(".m3u"):
                self.send_response(200)
                self.send_header("Content-Type", "audio/x-mpegurl")
                self.end_headers()
                self.wfile.write(b"#EXTM3U\nhttp://127.0.0.1:%d/s\n" % self.server.server_port)
                return
            self.send_response(200)
            self.send_header("Content-Type", ct)
            self.send_header("icy-metaint", "1000")
            self.send_header("icy-br", "128")
            self.end_headers()
            try:
                for d, (_n, t) in zip(data, SONGS):
                    m = f"StreamTitle='{t}';".encode("cp1250")
                    m = m.ljust((len(m) + 15) // 16 * 16, b"\0")
                    for i in range(0, len(d) // 1000):
                        self.wfile.write(d[i * 1000:i * 1000 + 1000] + bytes([len(m) // 16]) + m)
                        time.sleep(.002)
                time.sleep(3)
            except OSError:
                pass
    return serve(H)


def test_icy_and_rip():
    for ext, ct, codec in (("mp3", "audio/mpeg", ("-b:a", "128k")), ("aac", "audio/aac", ("-b:a", "128k"))):
        port = make_icy(ext, ct, codec)
        ev, out = [], os.path.join(TMP, "rip-" + ext)
        r = recorder.Recorder({"name": "Rádio: Test/1", "url": f"http://127.0.0.1:{port}/x.m3u", "tags": "rock,pop"},
                              min_len=0, notify=lambda *a: ev.append(a), folder=out)
        r.OVERLAP = .3
        time.sleep(2.4)
        r.stop()
        fs = sorted(os.path.basename(p) for p in glob.glob(out + "/*/*"))
        assert fs == ["Kabát - Ocelová.mp3", "Olympic - Žlutá (neúplné).mp3", "Rozjetá - Načatá (neúplné).mp3"], (fs, ev)
        t = tags.read(glob.glob(out + "/*/Kab*")[0])
        assert (t.artist, t.title, t.album, t.genre) == ("Kabát", "Ocelová", "Rádio: Test/1", "rock")
        assert 5.5 < t.duration < 9, t.duration


def test_names():
    assert recorder.safe_name("AC/DC: Back?") == "AC_DC_ Back_" and recorder.safe_name("CON") == "_CON"
    assert recorder.safe_name("..") == "_"
    assert streams.split_title("A - B - C") == ("A", "B - C")


def make_dav(root, user="u", pw="h€slo", prefix="/dav"):
    auth = "Basic " + base64.b64encode(f"{user}:{pw}".encode()).decode()
    seen = []

    class H(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def file(self):
            if self.headers.get("Authorization") != auth:
                self.send_response(401)
                self.end_headers()
                return None
            return os.path.join(root, urllib.parse.unquote(self.path)[len(prefix):].strip("/"))

        def do_PROPFIND(self):
            self.rfile.read(int(self.headers.get("Content-Length") or 0))
            p = self.file()
            if p is None:
                return
            rel = urllib.parse.unquote(self.path).rstrip("/")
            x = '<?xml version="1.0"?><D:multistatus xmlns:D="DAV:">'
            if not os.path.isdir(p):
                self.send_response(404)
                self.send_header("Content-Length", "0")
                return self.end_headers()
            for n in [""] + sorted(os.listdir(p)):
                q = os.path.join(p, n)
                x += (f'<D:response><D:href>{urllib.parse.quote(rel + "/" + n)}</D:href><D:propstat><D:prop>'
                      + ("<D:resourcetype><D:collection/></D:resourcetype>" if os.path.isdir(q) else
                         f"<D:resourcetype/><D:getcontentlength>{os.path.getsize(q)}</D:getcontentlength>"
                         f"<D:getlastmodified>{email.utils.formatdate(os.path.getmtime(q), usegmt=True)}</D:getlastmodified>")
                      + "</D:prop></D:propstat></D:response>")
            b = (x + "</D:multistatus>").encode()
            self.send_response(207)
            self.send_header("Content-Length", str(len(b)))
            self.end_headers()
            self.wfile.write(b)

        def do_MKCOL(self):
            p = self.file()
            if p is None:
                return
            self.send_response(405 if os.path.isdir(p) else 201)
            os.makedirs(p, exist_ok=True)
            self.end_headers()

        def do_DELETE(self):
            p = self.file()
            if p is None:
                return
            os.rmdir(p) if os.path.isdir(p) else os.remove(p)       # neprázdnou složku smazat nejde, to by byla chyba aplikace
            self.send_response(204)
            self.end_headers()

        def do_PUT(self):
            b = self.rfile.read(int(self.headers["Content-Length"]))
            p = self.file()
            if p is None:
                return
            with open(p, "wb") as f:
                f.write(b)
            self.send_response(201)
            self.end_headers()

        def do_GET(self):
            p = self.file()
            if p is None:
                return
            seen.append(self.headers.get("Range"))
            d = open(p, "rb").read()
            r = self.headers.get("Range")
            a, b = 0, len(d) - 1
            if r:
                s = r.split("=")[1].split("-")
                a, b = int(s[0]), min(int(s[1]) if s[1] else b, b)
            self.send_response(206 if r else 200)
            if r:
                self.send_header("Content-Range", f"bytes {a}-{b}/{len(d)}")
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Length", str(b - a + 1))
            self.end_headers()
            self.wfile.write(d[a:b + 1])
    return serve(H), seen


def test_webdav():
    p = tone("dav/Hudba/Žlutá složka/01 pí #1.flac", 60)
    tags.write(p, {"title": "Pí", "artist": "Já"})
    port, seen = make_dav(os.path.join(TMP, "dav"))
    url = f"http://127.0.0.1:{port}/dav"
    try:
        webdav.add_account("x", url, "u", "špatně")
        raise SystemExit("mělo odmítnout heslo")
    except webdav.DavError as e:
        assert str(e) == "auth"
    acc = webdav.add_account("x", url, "u", "h€slo")
    assert [x[:3] for x in webdav.listdir(acc, "/")] == [("Hudba", "/Hudba", True)]
    ts = webdav.walk(acc, "/")
    assert len(ts) == 1 and ts[0].kind == "dav"
    t, _c = webdav.read_tags(ts[0].path)
    assert (t.title, t.artist, round(t.duration)) == ("Pí", "Já", 60)
    # přehrání s přetočením jde přes most a heslo v příkazu není
    u = webdav.local_url(ts[0].path)
    args = streams.decode_args(u, 44100, 50)
    assert "h€" not in " ".join(args) and "h%E2" not in " ".join(args) and "Authorization" not in " ".join(args)
    n = len(streams.popen(args, stdout=-1).communicate()[0]) / 8 / 44100
    assert abs(n - 10) < .2, n
    try:
        urllib.request.urlopen(u.replace(u.split("/")[3], "x" * 24))
        raise SystemExit("most musí chtít token")
    except urllib.error.HTTPError as e:
        assert e.code == 403
    cfg = open(os.path.join(store.conf_dir(), "config.json"), encoding="utf-8").read()
    assert "h€slo" not in cfg
    webdav.remove_account(acc["id"])
    assert not store.get_secret("dav-" + acc["id"])


def test_history():
    """Dvě zařízení si přes cloud vymění historii, každé píše jen svůj soubor."""
    import datetime
    import json
    from audioforge_app import history
    now = datetime.date.today()
    m, y = f"{now:%Y-%m}", f"{now:%Y}"
    root = os.path.join(TMP, "dav2")
    os.makedirs(root, exist_ok=True)
    port, _seen = make_dav(root)
    acc = webdav.add_account("x", f"http://127.0.0.1:{port}/dav", "u", "h€slo")
    history.reset()
    t = tags.Track(path="/a.mp3", title="Pí", artist="Já", album="Čísla", duration=200)
    history.add(t, 0, 50)                       # nezapočítaná se nezapíše
    assert history.data() == {}
    history.add(t, 1, 110)
    history.add(t, 0, 90)
    history.add(tags.Track(path="http://x", title="R", artist="R", kind="radio"), 1, 10)
    assert history.data() == {m: [history.Song("Já", "Pí", "Čísla", 1, 200)]}
    history.reset()                             # nové spuštění programu
    assert history.data()[m][0].sec == 200
    assert history.target() is acc and history.due()          # připojený cloud se použije sám
    store.get("clouds").append({"id": "p", "name": "pCloud", "url": "https://ewebdav.pcloud.com/", "user": "x"})
    assert history.target()["id"] == "p"
    store.get("clouds").pop()
    store.get("clouds").append({"id": "o", "name": "OneDrive", "url": "", "user": "x", "type": "onedrive"})
    assert history.target() is acc                              # starší přihlášení k OneDrivu zápis nedovoluje
    store.get("clouds")[-1]["write"] = True
    assert history.target()["id"] == "o"
    store.get("clouds").pop()
    phone = f"historie-telefon1-{y}.json"
    os.makedirs(os.path.join(root, "Databáze", "audioforge"))
    with open(os.path.join(root, "Databáze", "audioforge", phone), "w", encoding="utf-8") as f:
        json.dump({"v": 1, "device": "Telefon", "months": {m: [["JÁ feat. Host", "pi", "", 4, 700], ["Ona", "Dva", "", 2, 300]]}}, f)
    with open(os.path.join(root, "Databáze", "audioforge", f"historie-rozbite1-{int(y) - 3}.json"), "w") as f:
        f.write('{"months": {"2020-01": 5}}')
    assert history.sync() == (True, 2) and history.sync() == (False, 2)                 # poškozený cizí soubor ostatní nezdrží
    mine = [f for f in os.listdir(os.path.join(root, "Databáze", "audioforge")) if f.startswith("historie-") and history.device() in f]
    assert mine == [f"historie-{history.device()}-{y}.json"] and not store.get("hist_dirty")
    got = {s.title.lower(): (s.n, s.sec) for s in history.merge(history.data()[m])}
    assert got == {"pi": (5, 900), "dva": (2, 300)}, got
    n = os.path.getmtime(os.path.join(root, "Databáze", "audioforge", mine[0]))
    history.sync()
    assert os.path.getmtime(os.path.join(root, "Databáze", "audioforge", mine[0])) == n             # beze změny se nic nenahrává
    store.put("hist_acc", history.OFF)
    assert history.sync() == (True, 1) and len(history.data()[m]) == 1 and history.sync() == (False, 1)      # vypnutím zmizí cizí data
    store.put("hist_acc", "")
    webdav.remove_account(acc["id"])


def test_share():
    """Dvě zařízení (dvě složky dat) si přes jeden cloud vymění mixy, playlisty a frontu."""
    import datetime
    import json
    from audioforge_app import history, home, library, playlistio, share, tracktable
    R, P = share.Ref, share.PL
    a, b, c, d = (R("Já", x, "", 100, "") for x in "ABCD")
    K = share.rkey
    # skladba, která tu není, zůstane na svém místě i po úpravě
    assert share.weave([c, a], [a, b, c], [K(a), K(c)]) == [c, a, b] and share.weave([a, c, d], [b, a, c], [K(a), K(c)]) == [b, a, c, d]
    has = lambda r: r.title != "B"          # noqa: E731
    st, sh, w, gone, ren = share.step({"Můj": [a, b]}, {}, {}, [], has, 10, "PC")
    assert st["muj"] == P("Můj", 10, False, [a, b]) and not w and not ren
    assert share.step({"Můj": [a, b]}, st, sh, [], has, 20, "PC")[0] == st                      # beze změny se nic nemění
    # telefon ho dostane, „B“ nemá, přidá „D“ a „B“ se neztratí
    s2, h2, w2, _g, _r = share.step({}, {}, {}, [st], has, 30, "mobil")
    assert w2 == {"Můj": [a]}
    s3, h3, w3, _g, _r = share.step({"Můj": [a, d]}, s2, h2, [st], has, 40, "mobil")
    assert s3["muj"].songs == [a, b, d] and s3["muj"].ts == 40 and not w3
    st, sh, w, gone, ren = share.step({"Můj": [a, b]}, st, sh, [s3], lambda r: True, 50, "PC")
    assert w == {"Můj": [a, b, d]} and st["muj"].ts == 40
    # smazání na jednom zařízení smaže i druhé, stejný název s jiným obsahem se nepřepíše
    s4, h4, _w, _g, _r = share.step({}, s3, h3, [], has, 60, "mobil")
    assert s4["muj"].gone
    st, sh, w, gone, ren = share.step({"Můj": [a, b, d]}, st, {"muj": {"cur": sh["muj"]["cur"], "pk": sh["muj"]["pk"]}}, [s4], has, 70, "PC")
    assert gone == ["Můj"] and "muj" not in sh
    st, sh, w, gone, ren = share.step({"X": [a]}, {}, {}, [{"x": P("X", 5, False, [c, d])}], has, 80, "PC")
    assert ren == {"X": "X (PC)"} and w == {"X": [c, d]} and st["x (pc)"].songs == [a]

    # srdíčka: rozhoduje poslední klepnutí a stejná skladba se pozná i bez značek
    F = lambda *m: share.Favs(share.join_favs(m))         # noqa: E731
    one, raw = R("Já", "A", "", 100, "", "H/K/D/a.mp3"), R("", "a", "", 100, "", "K/D/a.mp3")
    pc = F().toggled(one, 10)
    assert pc.on(one) and pc.on(raw) and pc.list() == [one] and not pc.on(R("", "a", "", 100, "", "Jiný/E/a.mp3")._replace(sec=300))
    assert not pc.on(R("Jiný", "B", "", 100, "", "H/K/D/a.mp3"))       # stejný soubor, ale jiná skladba
    tel = F(pc.songs).toggled(raw, 20)
    assert not tel.on(one) and not F(pc.songs, tel.songs).on(one) and F(tel.songs, pc.songs).list() == []
    assert F(tel.songs).toggled(one, 5).on(one)               # hodiny pozadu nevadí
    two = F(F().toggled(raw, 10).songs, F().toggled(one, 30).songs)
    assert len(two.songs) == 2 and two.toggled(raw, 40).list() == [] and share.fid(raw) != share.fid(one)

    # celé kolo přes server
    S = os.path.abspath(os.path.join(os.sep, "s"))
    root = os.path.join(TMP, "dav3")
    os.makedirs(root, exist_ok=True)
    port, _seen = make_dav(root)
    acc = webdav.add_account("x", f"http://127.0.0.1:{port}/dav", "u", "h€slo")
    db = library.connect()
    for n in range(40):
        db.execute("INSERT INTO tracks(path,title,artist,album,duration,genre,mtime) VALUES(?,?,?,?,200,'Rock',1)", (os.path.join(S, f"{n}.mp3"), f"Píseň - {n}", f"Kapela {n // 2}", f"Deska {n}"))
    db.commit()
    db.close()
    rows = [r for r in home.load() if r.path.startswith(S)]
    tp = os.path.join(root, "Databáze", "audioforge")
    os.makedirs(tp)
    today = datetime.date.today().isoformat()
    sg = lambda ns: [[f"KAPELA {n // 2}", f"píseň - {n}", "", 200, "pcloud:/x"] for n in ns]           # noqa: E731

    def put(kind, **o):
        with open(os.path.join(tp, f"{kind}-telefon1.json"), "w", encoding="utf-8") as f:
            json.dump({"v": 1, "device": "Telefon", **o}, f)
    put("mixy", day=today, ts=5, mixes=[{"name": "Rock · Telefon", "songs": sg(range(3, 33))}])
    put("playlisty", lists={"auto": {"name": "Do/auta", "ts": 7, "del": False, "songs": sg([1, 2]) + [["Nikdo", "Nemám", "", 1, ""]]}})
    history.reset()
    playlistio.save(os.path.join(tracktable.playlist_dir(), "Domácí.m3u8"), home.tracks(rows[:3]), relative=False)
    assert history.sync()[0] and history.lists_changed
    assert [m["sub"].split(" · ")[1] for m in home.daily(home.load())] == ["Telefon"]                   # mixy z telefonu, složil je první
    got = playlistio.load(os.path.join(tracktable.playlist_dir(), "Do_auta.m3u8"))
    assert [t.path for t in got] == [os.path.join(S, "1.mp3"), os.path.join(S, "2.mp3")], got
    mine = json.load(open(os.path.join(tp, f"playlisty-{history.device()}.json"), encoding="utf-8"))["lists"]
    assert mine["domaci"]["songs"][0][:2] == ["Kapela 0", "Píseň - 0"] and len(mine["do/auta"]["songs"]) == 3
    history.lists_changed = False
    n = os.path.getmtime(os.path.join(tp, f"playlisty-{history.device()}.json"))
    history.sync()
    assert not history.lists_changed and os.path.getmtime(os.path.join(tp, f"playlisty-{history.device()}.json")) == n
    os.remove(os.path.join(tracktable.playlist_dir(), "Do_auta.m3u8"))
    history.sync()
    mine = json.load(open(os.path.join(tp, f"playlisty-{history.device()}.json"), encoding="utf-8"))["lists"]
    assert mine["do/auta"]["del"] and not os.path.exists(os.path.join(tracktable.playlist_dir(), "Do_auta.m3u8"))
    put("srdce", songs={"kapela 2|pisen - 4": [9, True, *sg([4])[0], ""]})
    share.toggle_fav(home.tracks(rows)[0])
    history.sync()
    mine = json.load(open(os.path.join(tp, f"srdce-{history.device()}.json"), encoding="utf-8"))["songs"]
    assert len(mine) == 2 and {r.title for r in home.load() if r.fav} == {"Píseň - 4", rows[0].title}, mine
    assert {t.path for t in share.fav_tracks()[0]} == {os.path.join(S, "4.mp3"), rows[0].path}
    # fronta: z telefonu sem, ale jen když je novější a tam už se nehraje
    now = share.now_ms()
    q = dict(index=2, pos=61500, flow=False, songs=sg([5]) + [["Nikdo", "Nemám", "", 1, ""]] + sg([6, 7]) + [["Cloud", "C", "", 9, "dav:127.0.0.1/a/č.mp3"]])
    put("fronta", ts=now, playing=True, **q)
    assert share.pull_queue() is None
    put("fronta", ts=now + 1, playing=False, **q)
    ts, i, pos, flow, dev, _t = share.pull_queue()
    assert [t.path for t in ts] == [*(os.path.join(S, f"{n}.mp3") for n in (5, 6, 7)), f"dav://{acc['id']}/a/č.mp3"] and (i, pos, dev) == (1, 61.5, "Telefon")
    store.put("q_ts", now + 2)
    assert share.pull_queue() is None
    # tlačítko: bere i starší místo, dopočítá čas a skladbu najde podle složky a souboru, i když má jiné značky
    put("fronta", ts=share.now_ms() - 20_000, playing=True, index=0, pos=60_000, flow=False, songs=[["", "neznámá", "", 200, "", "Hudba/s/9.mp3"], *sg([10])])
    ts, i, pos, *_x = share.pull_queue(True)
    assert ts[0].path == os.path.join(S, "9.mp3") and i == 0 and 79 < pos < 90, (ts, pos)
    put("fronta", ts=1, playing=False, index=0, pos=0, flow=False, songs=[["Nikdo", "Nemám", "", 1, ""]])
    try:
        share.pull_queue(True)
        raise AssertionError("mělo říct, že skladby chybí")
    except LookupError as e:
        assert "knihovně" in str(e)
    f = share.Files()
    f.add("A/Album 1/CD1/01.mp3", 100, "x", 1)
    f.add("A/Album 2/CD1/01.mp3", 150, "y", 2)
    g = lambda p, s: f.find(R("", "?", "", s, "", p))           # noqa: E731
    assert g("pCloud/Á/Album 2/CD1/01.mp3", 0) == 2 and g("B/Jiné/CD1/01.mp3", 300) is None and g("B/Jiné/CD2/01.mp3", 0) is None
    assert share.tail("C:\\Users\\M\\Hudba\\A\\B\\c.mp3") == "Hudba/A/B/c.mp3"
    share.queue_file(home.tracks(rows), 30, 12.5, False, True, now + 3)
    share.push_queue()
    o = json.load(open(os.path.join(tp, f"fronta-{history.device()}.json"), encoding="utf-8"))
    assert (o["index"], o["pos"], o["flow"], len(o["songs"]), o["songs"][30][1]) == (30, 12500, True, 40, rows[30].title)
    webdav.remove_account(acc["id"])
    history.sync()
    assert not [f for f in os.listdir(share.folder()) if "telefon1" in f]
    os.remove(os.path.join(tracktable.playlist_dir(), "Domácí.m3u8"))
    db = library.connect()
    db.execute("DELETE FROM tracks WHERE album LIKE 'Deska %'")
    db.commit()
    db.close()
    os.remove(os.path.join(store.data_dir(), "daily.json"))
    store.put("q_ts", 0)


def test_old_folder():
    """Soubory ze složky AudioForge v kořenu se přesunou do Databáze/audioforge; cizí zůstanou a novější se nepřepíše."""
    root = os.path.join(TMP, "dav6")
    old, new = os.path.join(root, "AudioForge"), os.path.join(root, "Databáze", "audioforge")
    os.makedirs(old)
    port, _seen = make_dav(root)
    acc = webdav.add_account("x", f"http://127.0.0.1:{port}/dav", "u", "h€slo")

    def put(d, n, text, age=0):
        with open(os.path.join(d, n), "w", encoding="utf-8") as f:
            f.write(text)
        os.utime(os.path.join(d, n), (time.time() - age,) * 2)

    def get(n):
        with open(os.path.join(new, n), encoding="utf-8") as f:
            return f.read()
    try:
        put(old, "historie-telefon1-2026.json", "{1}", 50)
        put(old, "srdce-telefon1.json", "{2}", 50)
        put(old, "poznámky.txt", "moje")
        assert sorted(n for n, _s in webdav.history_list(acc)) == ["historie-telefon1-2026.json", "srdce-telefon1.json"]
        assert get("srdce-telefon1.json") == "{2}" and os.listdir(old) == ["poznámky.txt"]           # cizí soubor zůstal, i se složkou
        os.remove(os.path.join(old, "poznámky.txt"))
        put(old, "srdce-telefon1.json", "{stará}", 500)             # v nové složce je novější
        put(old, "historie-telefon1-2026.json", "{čerstvá}", -100)  # starší verze v mobilu píše dál do staré
        webdav.history_list(acc)
        assert get("srdce-telefon1.json") == "{2}" and get("historie-telefon1-2026.json") == "{čerstvá}" and not os.path.exists(old)
        assert len(webdav.history_list(acc)) == 2 and sorted(os.listdir(root)) == ["Databáze"]
    finally:
        webdav.remove_account(acc["id"])


def test_shared_settings():
    """Společné nastavení s mobilem, záloha nastavení počítače a obnova po čisté instalaci."""
    import json
    from audioforge_app import history, shared_settings as ss, share
    H = lambda *l: [{"id": x.strip("-"), "on": x[0] != "-"} for x in l]         # noqa: E731
    assert ss.keep(H("daily", "offline", "genre:rock", "best"), H("best", "daily")) == H("best", "daily", "offline")
    D = ss.defaults()
    base = {**D, "home": []}
    assert ss.merge(base, {}, [], 10, D) == ({}, {})                                        # výchozí hodnoty se neposílají
    st, take = ss.merge({**base, "view": "big"}, {}, [{"view": (5, "small")}], 10, D)       # poprvé platí, co už je v cloudu
    assert take == {"view": "small"} and st == {"view": (5, "small")}
    st, take = ss.merge({**base, "view": "list"}, st, [{"view": (5, "small")}], 10, D)      # vlastní změna je novější
    assert not take and st["view"] == (10, "list")
    st, take = ss.merge({**base, "view": "list"}, st, [{"view": (20, "grid")}, {"view": (15, "big")}], 30, D)
    assert take == {"view": "grid"}
    assert ss.merge({**base, "view": "big"}, {"view": (99, "list")}, [], 10, D)[0]["view"] == (100, "big")      # hodiny pozadu
    r = "radio:http://a"
    st, _t = ss.merge({**base, r: {"name": "A"}}, {}, [], 10, D)
    assert ss.merge(base, st, [], 20, D)[0][r] == (20, None) and ss.merge({**base, r: {"name": "B"}}, st, [], 20, D)[0] == st
    assert ss.parse({"shared": {"view": [1, "obří"], "tags": [1, True], "go_on": [2, False], "home": [1, [5]], "radio:file:///x": [1, {"name": "x"}], "cizi": [1, 2], "x": 3}}) == {"go_on": (2, False)}

    # celé kolo přes server
    root = os.path.join(TMP, "dav5")
    tp = os.path.join(root, "Databáze", "audioforge")
    os.makedirs(tp)
    port, _seen = make_dav(root)
    keep = json.loads(json.dumps(store.cfg()))
    old_id, music = history.device(), os.path.join(TMP, "moje hudba")
    os.makedirs(music, exist_ok=True)

    def phone(ts, **shared):
        with open(os.path.join(tp, "nastaveni-telefon1.json"), "w", encoding="utf-8") as f:
            json.dump({"v": 1, "device": "Telefon", "type": "android", "ts": ts, "shared": shared, "backup": {"theme": "neon"}}, f)

    def mine():
        with open(os.path.join(tp, f"nastaveni-{history.device()}.json"), encoding="utf-8") as f:
            return json.load(f)
    try:
        for k in ("home", "home_view", "lib_tag", "go_on", "lyrics_net", "radio_fav", "set_synced", "roots_back", "cloud_library", "library"):
            store.put(k, json.loads(json.dumps(store.DEFAULTS[k])))
        acc = webdav.add_account("x", f"http://127.0.0.1:{port}/dav", "u", "h€slo")
        history.reset()
        store.put("library", [music, os.path.join(TMP, "neni")])
        store.put("cloud_library", [{"acc": acc["id"], "path": "/Hudba"}])
        store.put("theme", "amber")
        store.put("home_from", "local")
        store.put("eq_bands", [1.0] * 10)
        store.put("home", H("daily", "-best", "genre:rock"))
        station = {"id": "1", "name": "Moje", "url": "http://m/", "bitrate": 128, "home": "http://w"}
        store.put("radio_fav", [station])
        phone(7, home=[7, H("saved", "-offline", "daily")], view=[7, "small"], **{"radio:http://t/": [7, {"name": "Z mobilu", "url": "http://t/", "bitrate": 64}]})
        ss.changed.clear()
        history.sync()
        assert store.get("home") == H("saved", "-offline", "daily", "-best") and store.get("home_view") == "small", store.get("home")
        assert [s["name"] for s in store.get("radio_fav")] == ["Moje", "Z mobilu"] and ss.changed == {"home", "view", "radio"}
        assert store.get("theme") == "amber"                    # vzhled mobilu se nepřebírá
        o = mine()
        assert o["shared"]["home"][1] == store.get("home") and o["shared"]["home"][0] > 7 and o["shared"]["view"] == [7, "small"]
        assert o["backup"]["roots"] == [["dav:127.0.0.1/dav", "/Hudba"]] and "h€slo" not in json.dumps(o, ensure_ascii=False) and acc["id"] not in json.dumps(o)
        assert not {"clouds", "lastfm", "device", "hist_id"} & set(o["backup"]) and "app" not in o["backup"]["acoustid"]
        n = os.path.getmtime(os.path.join(tp, f"nastaveni-{old_id}.json"))
        ss.changed.clear()
        history.sync()
        assert not ss.changed and os.path.getmtime(os.path.join(tp, f"nastaveni-{old_id}.json")) == n       # beze změny klid
        store.put("home_view", "list")
        store.put("radio_fav", store.get("radio_fav")[1:])
        ss.note()
        at = share.now_ms()
        phone(8, view=[8, "big"])
        history.sync()
        assert mine()["shared"]["view"][1] == "list" and mine()["shared"]["view"][0] <= at and mine()["shared"]["radio:http://m/"][1] is None
        assert [d[:2] for d in ss.devices()] == [("Telefon", "android")]

        # čistá instalace: jiné zařízení, nic v knihovně
        store._cfg = json.loads(json.dumps(store.DEFAULTS))
        store._cfg["clouds"] = []
        history.reset()
        for d in (history.folder(), share.folder()):
            for f in os.listdir(d):
                os.remove(os.path.join(d, f))
        assert ss.untouched() and history.device() != old_id
        acc = webdav.add_account("x", f"http://127.0.0.1:{port}/dav", "u", "h€slo")
        ss.restored = False
        history.sync()
        assert ss.restored and "backup" in ss.changed
        assert store.get("theme") == "amber" and store.get("home_from") == "local" and store.get("eq_bands") == [1.0] * 10
        assert store.get("library") == [music] and store.get("cloud_library") == [{"acc": acc["id"], "path": "/Hudba"}] and not store.get("roots_back")
        assert store.get("home") == H("saved", "-offline", "daily", "-best") and store.get("home_view") == "list"
        assert [s["name"] for s in store.get("radio_fav")] == ["Z mobilu"]
        ss.changed.clear()
        store.put("theme", "dark")
        history.sync()
        assert store.get("theme") == "dark" and not ss.changed                      # podruhé se nic nevnucuje
        webdav.remove_account(acc["id"])
        history.sync()
    finally:
        store._cfg = keep
        store._cfg["clouds"] = []
        store.save()
        history.reset()
        ss.changed.clear()


def test_cloud_library():
    """Složka z cloudu v knihovně: značky z místní kopie i ze sítě, duplicity, přednost, výpadek a odebrání."""
    import shutil
    from audioforge_app import home, library
    root = os.path.join(TMP, "dav4")
    a = tone("dav4/Hudba/Deska/1 - a.mp3", 2)
    tags.write(a, {"title": "Áčko", "artist": "Kapela", "album": "Deska", "year": "1999", "genre": "Rock"})
    tone("dav4/Hudba/Deska/2 - b.mp3", 3)
    c = tone("dav4/Hudba/Jiná/Někdo - Céčko.mp3", 2)
    tags.write(c, {"title": "Céčko", "artist": "Někdo", "album": "Jiná"})
    tone("dav4/Mimo/x.mp3", 2)
    with open(os.path.join(root, "Hudba", "Deska", "cover.jpg"), "wb") as f:
        f.write(b"obal")
    # stejně pojmenovaný a stejně velký soubor jiného interpreta není duplicita
    for who in ("AAAA", "BBBB"):
        tags.write(tone(f"dav4/Mimo/{who}/{who}/1 - Píseň.mp3", 2), {"title": "Píseň", "artist": who, "album": who})
    shutil.copytree(os.path.join(root, "Mimo", "AAAA"), os.path.join(TMP, "mistni2", "AAAA"))
    here = os.path.join(TMP, "mistni", "Deska")
    shutil.copytree(os.path.join(root, "Hudba", "Deska"), here)
    port, seen = make_dav(root)
    acc = webdav.add_account("x", f"http://127.0.0.1:{port}/dav", "u", "h€slo")
    cid = acc["id"]
    try:
        library.scan([os.path.dirname(here)])
        assert library.add_cloud(cid, "/Hudba/Deska/") and library.add_cloud(cid, "/Hudba") and not library.add_cloud(cid, "/Hudba/Jiná")
        assert store.get("cloud_library") == [{"acc": cid, "path": "/Hudba"}]
        steps = []
        assert library.scan_cloud(lambda *x: steps.append(x)) == (3, 3, "")
        assert steps[-1] == ("tags", 0, 1), steps                   # jen jedna není v počítači, z cloudu se čte jen ona
        assert library.scan_cloud() == (3, 0, "")
        pre = f"dav://{cid}/Hudba/"
        cl = {t.path: t for t in library.tracks(src="cloud")}
        assert set(cl) == {pre + "Deska/1 - a.mp3", pre + "Deska/2 - b.mp3", pre + "Jiná/Někdo - Céčko.mp3"}
        assert all(t.kind == "dav" for t in cl.values()) and cl[pre + "Deska/1 - a.mp3"].title == "Áčko" and cl[pre + "Jiná/Někdo - Céčko.mp3"].album == "Jiná"
        assert [t.kind for t in library.tracks(src="local")] == ["file"] * 2 and library.stats("cloud")[0] == 3
        assert sorted(t.kind for t in library.tracks()) == ["dav", "file", "file"]
        assert sorted(r.kind for r in home.load()) == ["dav", "file", "file"]
        store.put("home_from", "cloud_first")
        assert [t.kind for t in library.tracks()] == ["dav"] * 3
        store.put("home_from", "local")
        assert [r.kind for r in home.source(home.chosen())] == ["file"] * 2
        store.put("home_from", "local_first")
        assert webdav.cover(pre + "Deska/1 - a.mp3") == b"obal"
        assert len(library.bare()) == 1                             # rozpoznávat jde jen soubory v počítači
        # poměr: hlavní zdroj celý, z druhého nejvýš čtvrtina
        R = home.Row
        mk = lambda p, n: [R(f"{p}{i}", f"t{i}", "a", f"al{i // 10}", "", 200, 1, 1, "", "", None, 0, 0, 0, 0, 0) for i in range(n)]    # noqa: E731
        got = home.source(mk("/l/", 2000) + mk("dav://q/", 3000), "2026-01-01")
        assert sum(r.kind == "file" for r in got) == 2000 and 400 < sum(r.kind == "dav" for r in got) <= 500
        # změna a smazání v cloudu; výpadek nic nemaže
        os.remove(c)
        tone("dav4/Hudba/Nová/nova.mp3", 2)
        assert library.scan_cloud()[:2] == (3, 1) and library.stats("cloud")[0] == 3
        url, acc["url"] = acc["url"], "http://127.0.0.1:9/dav/"
        n, new, err = library.scan_cloud()
        assert (n, new) == (0, 0) and err and library.stats("cloud")[0] == 3
        acc["url"] = url
        library.remove_cloud(cid, "/Hudba")
        assert library.stats("cloud")[0] == 0 and library.stats()[0] == 2 and not store.get("cloud_library")
        library.add_cloud(cid, "/")
        library.scan([os.path.join(TMP, "mistni2")])
        assert library.scan_cloud()[0] == 6
        got = {(t.artist, t.kind) for t in library.tracks("Píseň")}
        assert got == {("AAAA", "file"), ("BBBB", "dav")}, got
    finally:
        webdav.remove_account(cid)
        store.put("home_from", "local_first")
        library.remove_root(os.path.join(TMP, "mistni"))
        library.remove_root(os.path.join(TMP, "mistni2"))
    assert library.stats()[0] == 0 and not store.get("cloud_library")


def test_soundcloud_save():
    """Skutečný yt-dlp nad podvrženými odpověďmi SoundCloudu: povolené se uloží do cloudu i počítače, ostatní se odmítne."""
    from audioforge_app import home, library, sc_save, soundcloud
    try:
        import yt_dlp  # noqa: F401
    except ImportError:
        print("yt-dlp tu není, přeskočeno")
        return
    soundcloud._module()
    from yt_dlp.extractor import soundcloud as ex
    root = os.path.join(TMP, "dav5")
    os.makedirs(os.path.join(root, "Hudba", "Něco"))
    tone("sc/a.mp3", 3)
    with open(os.path.join(TMP, "sc", "a.jpg"), "wb") as f:
        f.write(b"\xff\xd8\xff" + b"o" * 50)

    class F(http.server.SimpleHTTPRequestHandler):
        def __init__(self, *a):
            super().__init__(*a, directory=os.path.join(TMP, "sc"))

        def log_message(self, *a):
            pass
    media = serve(F)
    asked = []

    def item(n, **o):
        return {"id": n, "title": f"Písnička {n}", "duration": 3000, "uri": f"https://api.soundcloud.com/tracks/{n}", "permalink_url": f"https://soundcloud.com/kapela/p{n}",
                "user": {"username": "Kapela"}, "genre": "Rock", "license": "all-rights-reserved", "artwork_url": f"http://127.0.0.1:{media}/a.jpg",
                "media": {"transcodings": [{"url": f"https://api-v2.soundcloud.com/media/{n}/stream/progressive", "preset": "mp3_1_0",
                                            "format": {"protocol": "progressive", "mime_type": "audio/mpeg"}, "snipped": n == 4}]}, **o}
    items = {1: item(1, downloadable=True), 2: item(2), 3: item(3, license="cc-by"), 4: item(4, downloadable=True)}

    def api(self, url, *a, **k):
        asked.append(url)
        if "search/tracks" in url:
            return {"collection": list(items.values())}
        if "/media/" in url:
            return {"url": f"http://127.0.0.1:{media}/a.mp3"}
        return items[int(url.split("resolve?url=")[-1].rstrip("/")[-1])]
    keep = ex.SoundcloudBaseIE._call_api, ex.SoundcloudBaseIE._extract_thumbnails
    ex.SoundcloudBaseIE._call_api = api
    init, ex.SoundcloudBaseIE._initialize_pre_login = ex.SoundcloudBaseIE._initialize_pre_login, lambda self: setattr(self, "_CLIENT_ID", "x")
    dl, ex.SoundcloudBaseIE._download_json = ex.SoundcloudBaseIE._download_json, lambda self, *a, **k: None      # původní soubor jen pro přihlášené
    ex.SoundcloudBaseIE._extract_thumbnails = lambda self, i: [{"id": "large", "url": i["artwork_url"]}]
    port, _seen = make_dav(root)
    acc = webdav.add_account("pCloud", f"http://127.0.0.1:{port}/dav", "u", "h€slo")
    p = "https://soundcloud.com/kapela/p"
    try:
        ts = soundcloud.search("x", 4)
        assert [soundcloud.may.get(t.path) for t in ts] == [True, False, True, True], (soundcloud.may, ts)
        # výchozí místo: složka Hudba v kořeni cloudu
        assert sc_save.text(*sc_save.place()) == "pCloud: /Hudba/SoundCloud"
        r = sc_save.put(p + "1")
        assert r[1] is True and "Písnička 1" in r[0], r
        f = os.path.join(root, "Hudba", "SoundCloud", "Kapela - Písnička 1.mp3")
        t = tags.read(f)
        assert (t.title, t.artist, t.genre) == ("Písnička 1", "Kapela", "Rock") and tags.cover(f)
        assert store.get("cloud_library") == [{"acc": acc["id"], "path": "/Hudba/SoundCloud"}]
        got = library.tracks("Písnička")
        assert [(x.kind, x.title) for x in got] == [("dav", "Písnička 1")] and home.load(), got
        r = sc_save.put(p + "1")
        assert r[1] is False, (r, os.listdir(os.path.dirname(f)), store.get("cloud_library"), sc_save.place())         # podruhé se nic nepřepíše
        assert library.scan_cloud()[:2] == (1, 0)                       # procházení cloudu ho už zná
        # nepovolená: zvuk se vůbec nestáhne
        asked.clear()
        try:
            sc_save.put(p + "2")
            raise AssertionError("mělo odmítnout")
        except soundcloud.NotAllowed:
            pass
        assert os.listdir(os.path.dirname(f)) == ["Kapela - Písnička 1.mp3"]
        try:
            sc_save.put(p + "4")
            raise AssertionError("ukázka se nemá ukládat")
        except ValueError:
            pass
        # vlastní složka v cloudu i v počítači
        store.put("sc_dir", {"acc": acc["id"], "path": "/Hudba/Něco/Nové"})
        assert sc_save.put(p + "3")[1] and os.listdir(os.path.join(root, "Hudba", "Něco", "Nové")) == ["Kapela - Písnička 3.mp3"]
        here = os.path.join(TMP, "moje sc")
        store.put("sc_dir", {"acc": "", "path": here})
        assert sc_save.put(p + "3")[1] and os.listdir(here) == ["Kapela - Písnička 3.mp3"] and here in store.get("library")
        assert [x.kind for x in library.tracks("Písnička 3")] == ["file"] and len(library.tracks("Písnička 3", src="cloud")) == 1
        library.remove_root(here)
    finally:
        ex.SoundcloudBaseIE._call_api, ex.SoundcloudBaseIE._extract_thumbnails = keep
        ex.SoundcloudBaseIE._initialize_pre_login = init
        ex.SoundcloudBaseIE._download_json = dl
        store.put("sc_dir", {})
        webdav.remove_account(acc["id"])


def test_onedrive():
    from audioforge_app import onedrive
    import hashlib
    import json
    root = os.path.join(TMP, "dav")
    st = {"n": 0, "expired": False, "auth": [], "write": False}
    app = {}

    class H(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def out(self, d, code=200):
            b = json.dumps(d).encode()
            self.send_response(code)
            self.send_header("Content-Length", str(len(b)))
            self.end_headers()
            self.wfile.write(b)

        def do_POST(self):
            raw = self.rfile.read(int(self.headers["Content-Length"])).decode()
            if self.path.startswith("/me/"):
                return self.graph_post(json.loads(raw))
            q = {k: v[0] for k, v in urllib.parse.parse_qs(raw).items()}
            if q["grant_type"] == "authorization_code":
                h = base64.urlsafe_b64encode(hashlib.sha256(q["code_verifier"].encode()).digest()).rstrip(b"=").decode()
                if h != st["challenge"] or q["code"] != "K0D":
                    return self.out({"error": "invalid_grant"}, 400)
            elif q["refresh_token"] != f"rt{st['n']}":
                return self.out({"error": "invalid_grant"}, 400)
            st["scope"] = q["scope"]
            st["n"] += 1
            return self.out({"scope": st.get("give") or q["scope"], "access_token": f"at{st['n']}", "refresh_token": f"rt{st['n']}", "expires_in": 3600})

        def do_PUT(self):
            b = self.rfile.read(int(self.headers["Content-Length"]))
            if self.path == "/up":
                assert not self.headers["Authorization"]
                a = int(self.headers["Content-Range"].split()[1].split("-")[0])
                st["parts"] = st.get("parts", 0) + 1
                if st["parts"] == 2:            # výpadek uprostřed nahrávání
                    return self.out({}, 503)
                with open(st["up"], "r+b" if a else "wb") as f:
                    f.seek(a)
                    f.write(b)
                return self.out({}, 202)
            assert self.headers["Authorization"] == f"Bearer at{st['n']}"
            app[urllib.parse.unquote(self.path).split(":/")[1].rstrip(":")] = b
            self.out({}, 201)

        def graph_post(self, b):
            assert self.headers["Authorization"] == f"Bearer at{st['n']}"
            if "Files.ReadWrite " not in st["scope"]:
                return self.out({}, 403)
            rel = urllib.parse.unquote(self.path)[len("/me/drive/root"):].strip(":/")
            if rel.endswith("createUploadSession"):
                st["up"] = os.path.join(root, rel[:-len("createUploadSession")].strip(":/"))
                return self.out({"uploadUrl": f"http://127.0.0.1:{self.server.server_port}/up"})
            p = os.path.join(root, rel[:-len("children")].strip(":/"), b["name"])
            if os.path.isdir(p):
                return self.out({}, 409)
            os.mkdir(p)
            return self.out({}, 201)

        def do_GET(self):
            u = urllib.parse.urlsplit(self.path)
            p = urllib.parse.unquote(u.path)
            if p.startswith("/dl/"):
                st["auth"].append(self.headers.get("Authorization"))
                if st["expired"]:
                    st["expired"] = False
                    return self.out({}, 403)
                with open(os.path.join(root, p[4:]), "rb") as f:
                    d = f.read()
                a, _s, b = (self.headers.get("Range") or "bytes=0-").split("=")[1].partition("-")
                a, b = int(a), min(int(b) if b else len(d) - 1, len(d) - 1)
                self.send_response(206 if self.headers.get("Range") else 200)
                self.send_header("Content-Range", f"bytes {a}-{b}/{len(d)}")
                self.send_header("Content-Length", str(b - a + 1))
                self.end_headers()
                self.wfile.write(d[a:b + 1])
                return None
            if self.headers.get("Authorization") != f"Bearer at{st['n']}":
                return self.out({}, 401)
            if p == "/me/drive":
                return self.out({"id": st.get("drive", "d1"), "owner": {"user": {"displayName": "Marek"}}})
            if p.startswith("/me/drive/special/approot"):
                f = p.partition(":/")[2]
                if not f:
                    return self.out({"value": [{"name": n, "size": len(b)} for n, b in app.items()]})
                open(os.path.join(root, f), "wb").write(app[f])
                return self.out({"@microsoft.graph.downloadUrl": f"http://127.0.0.1:{self.server.server_port}/dl/{f}"})
            rel = p[len("/me/drive/root"):].strip(":/")
            if rel.endswith("children"):
                rel = rel[:-len("children")].strip(":/")
                names = sorted(os.listdir(os.path.join(root, rel)))
                v = [{"name": n, "size": os.path.getsize(os.path.join(root, rel, n)), **({"folder": {}} if os.path.isdir(os.path.join(root, rel, n)) else {"file": {}})} for n in names]
                return self.out({"value": v})
            return self.out({"@microsoft.graph.downloadUrl": f"http://127.0.0.1:{self.server.server_port}/dl/{urllib.parse.quote(rel)}"})
    port = serve(H)
    onedrive.AUTHORITY = onedrive.GRAPH = f"http://127.0.0.1:{port}"

    def browser(url):
        q = {k: v[0] for k, v in urllib.parse.parse_qs(urllib.parse.urlsplit(url).query).items()}
        assert q["scope"] == st.get("want", "Files.Read Files.ReadWrite.AppFolder offline_access")
        st["challenge"] = q["code_challenge"]
        back = f"{q['redirect_uri']}/?" + urllib.parse.urlencode({"code": "K0D", "state": q["state"]})
        threading.Thread(target=lambda: urllib.request.urlopen(back).read()).start()
    acc = onedrive.connect(browser, timeout=10)
    assert acc["user"] == "Marek" and webdav.account(acc["id"])
    ts = webdav.walk(acc, "/")
    assert [t.title for t in ts] == ["pí #1"], ts
    t, _c = webdav.read_tags(ts[0].path)
    assert (t.title, round(t.duration)) == ("Pí", 60)
    onedrive._access.clear()                    # nový start aplikace: přihlásí se sama uloženým tokenem
    st["expired"] = True                        # a adresa souboru mezitím vypršela
    n = len(streams.popen(streams.decode_args(webdav.local_url(ts[0].path), 44100, 50), stdout=-1).communicate()[0]) / 8 / 44100
    assert abs(n - 10) < .2 and not any(st["auth"]), n
    # historie poslechu: jednou povolit vlastní složku aplikace
    st["write"] = True
    assert onedrive.connect(browser, timeout=10, old=acc) is acc and webdav.account(acc["id"])["write"] and len(store.get("clouds")) == 1
    webdav.history_put(acc, "historie-aaaa1111-2026.json", b"{}")
    assert webdav.history_list(acc) == [("historie-aaaa1111-2026.json", 2)] and webdav.history_get(acc, "historie-aaaa1111-2026.json") == b"{}"
    os.remove(os.path.join(root, "historie-aaaa1111-2026.json"))
    onedrive._access.clear()
    assert webdav.history_list(acc)
    # ukládání hudby: zápis se povolí až na vyžádání, jen pro stejný účet a jen když ho uživatel opravdu odsouhlasil
    big = os.path.join(TMP, "velky.bin")
    with open(big, "wb") as f:
        f.write(os.urandom(onedrive.PART * 2 + 12345))
    assert not webdav.writable(acc)
    st["want"] = onedrive.SCOPES_M
    for k, v in (("drive", "jiny"), ("give", "Files.Read Files.ReadWrite.AppFolder")):
        keep = dict(onedrive._access), store.get_secret("od-" + acc["id"]), st["n"]
        orig = onedrive._post

        def post(url, data):
            if k == "give":
                st[k] = v
            r = orig(url, data)
            st[k] = v
            return r
        onedrive._post = post
        try:
            onedrive.connect(browser, timeout=10, old=acc, music=True)
            raise SystemExit("nemělo projít: " + k)
        except onedrive.OneDriveError:
            pass
        onedrive._post = orig
        del st[k]
        assert not webdav.writable(acc) and store.get_secret("od-" + acc["id"]) == keep[1]
        onedrive._access.clear()
        onedrive._access.update(keep[0])
        st["n"] = keep[2]
    assert onedrive.connect(browser, timeout=10, old=acc, music=True) is acc and webdav.writable(acc)
    p, new, s = webdav.upload(acc, "/Hudba č/SoundCloud", "Kapela - Píseň #1.mp3", big)
    f = os.path.join(root, "Hudba č", "SoundCloud", "Kapela - Píseň #1.mp3")
    assert (p, new, s.st_size) == ("/Hudba č/SoundCloud/Kapela - Píseň #1.mp3", True, os.path.getsize(big))
    assert open(f, "rb").read() == open(big, "rb").read() and st["parts"] == 4
    assert webdav.upload(acc, "/Hudba č/SoundCloud", "Kapela - Píseň #1.mp3", big)[1] is False and st["parts"] == 4
    onedrive._access.clear()                    # po restartu si zápis drží
    webdav.upload(acc, "/", "x.mp3", big)
    st["scope"] = "Files.Read"                  # povolení zrušené jinde: program to pozná a příště se zeptá znovu
    try:
        webdav.upload(acc, "/", "y.mp3", big)
        webdav.upload(acc, "/Nová", "y.mp3", big)
        raise SystemExit("mělo odmítnout")
    except webdav.DavError as e:
        assert "OneDrive" in str(e) and not webdav.writable(acc)
    st["n"] += 5                                # uživatel přístup zrušil
    onedrive._access.clear()
    try:
        webdav.listdir(acc, "/")
        raise SystemExit("mělo chtít nové přihlášení")
    except webdav.DavError as e:
        assert str(e) == "auth"
    webdav.remove_account(acc["id"])
    assert not store.get_secret("od-" + acc["id"])


def test_identify():
    from audioforge_app import config, identify, library
    import gzip
    import json
    R1, RG = "11111111-1111-4111-8111-111111111111", "22222222-2222-4222-8222-222222222222"
    st = {"code": None, "q": [], "busy": 1}
    rels = [{"title": "Best Of", "status": "Official", "date": "2001", "release-group": {"id": "x", "primary-type": "Album", "secondary-types": ["Compilation"]}},
            {"title": "Prázdniny na Zemi", "status": "Official", "date": "1980-05", "artist-credit": [{"name": "Olympic"}],
             "release-group": {"id": RG, "primary-type": "Album", "secondary-types": [], "first-release-date": "1980"}, "media": []}]

    class H(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def out(self, b, code=200):
            b = b if isinstance(b, bytes) else json.dumps(b).encode()
            self.send_response(code)
            self.send_header("Content-Length", str(len(b)))
            self.end_headers()
            self.wfile.write(b)

        def do_POST(self):
            q = {k: v[0] for k, v in urllib.parse.parse_qs(gzip.decompress(self.rfile.read(int(self.headers["Content-Length"]))).decode()).items()}
            st["q"].append(q)
            if st["code"]:
                return self.out({"status": "error", "error": {"code": st["code"], "message": "x"}}, 400)
            return self.out({"status": "ok", "results": [{"score": .97, "id": "a", "recordings": [
                {"id": "zzz", "title": "Jasna zprava (live)", "duration": 500, "artists": [{"name": "Olympic"}]},
                {"id": R1, "title": "Jasná zpráva", "duration": 20, "sources": 9, "artists": [{"name": "Olympic", "joinphrase": " & "}, {"name": "Host"}],
                 "releasegroups": [{"id": "x", "title": "Výběr", "type": "Album", "secondarytypes": ["Compilation"], "releases": [{"date": {"year": 1970}}]},
                                   {"id": RG, "title": "Prázdniny na Zemi", "type": "Album", "artists": [{"name": "Olympic"}], "releases": [
                                       {"id": "r2", "date": {"year": 1995}}, {"id": "r1", "date": {"year": 1980, "month": 5},
                                        "mediums": [{"position": 1, "tracks": [{"position": 4}]}]}]}]}]}]})

        def do_GET(self):
            assert "AudioForge/" in self.headers["User-Agent"] and "http" in self.headers["User-Agent"]
            u = urllib.parse.urlsplit(self.path)
            if st["busy"]:
                st["busy"] -= 1
                return self.out({}, 503)
            if u.path.endswith("front-500"):
                return self.out(b"\xff\xd8obal" if RG in u.path else b"", 200 if RG in u.path else 404)
            if u.path.endswith("/recording"):
                q = urllib.parse.parse_qs(u.query)["query"][0]
                r = {"id": R1, "score": 100, "title": "Jasná zpráva", "length": 20000, "artist-credit": [{"name": "Olympic"}],
                     "releases": [{**rels[1], "media": [{"position": 1, "track": [{"id": "t", "number": "3", "title": "Jasná zpráva"}]}]}]}
                if "recording:(" in q:
                    return self.out({"recordings": [{**r, "title": "Něco jiného"}, r] if "olympic" in q else []})
                return self.out({"recordings": [r] if "Jasn" in q and "Olympic" in q else []})
            assert R1 in u.path
            return self.out({"id": R1, "title": "Jasná zpráva", "length": 20000, "artist-credit": [{"name": "Olympic", "joinphrase": " & "}, {"name": "Host"}],
                             "genres": [{"name": "rock", "count": 5}, {"name": "pop", "count": 1}],
                             "releases": [rels[0], {**rels[1], "media": [{"position": 1, "tracks": [{"position": 4, "number": "A4"}]}]}]})
    b = f"http://127.0.0.1:{serve(H)}/"
    identify.ACOUSTID, identify.MB, identify.COVERS = b + "lookup", b + "ws/2/", b + "rg/"
    identify._mb.gap = identify._ac.gap = 0
    identify.PAUSES = (0, 0, 0, 0)
    assert tags.guess("/x/-1 - Rock This Party.mp3") == ("", "Rock This Party", 1)
    # bez klíče: podle názvu souboru
    config.ACOUSTID_KEY = ""
    p = tone("id/02 - Olympic - Jasna zprava (Official Video).mp3", 20)
    r = identify.identify(p)
    assert (r["title"], r["artist"], r["album"], r["year"], r["trackno"], r["how"]) == \
        ("Jasná zpráva", "Olympic", "Prázdniny na Zemi", "1980", 3, "name") and r["score"] > .9, r
    r = identify.identify(tone("id/Olympic  Jasna zprava.mp3", 20))         # bez pomlčky
    assert (r["artist"], r["title"]) == ("Olympic", "Jasná zpráva") and r["score"] > .9, r
    assert identify.identify(tone("id/Track 07.mp3", 5)) is None           # nic neříkající název se nehádá
    # s klíčem: podle zvuku
    config.ACOUSTID_KEY = "app"
    store.get("acoustid")["user"] = "me"
    x = tone("id/Track 08.mp3", 20)
    r = identify.identify(x)
    assert (r["title"], r["artist"], r["album"], r["trackno"], r["genre"], r["how"]) == \
        ("Jasná zpráva", "Olympic & Host", "Prázdniny na Zemi", 4, "Rock", "sound"), r
    q = st["q"][-1]
    assert q["client"] == "app" and q["user"] == "me" and q["duration"] == "20" and len(q["fingerprint"]) > 50
    # MusicBrainz přetížený: to, co poznal AcoustID, se neztratí
    st["busy"] = 99
    r = identify.identify(x)
    assert (r["title"], r["artist"], r["album"], r["year"], r["trackno"], r["rg"]) == \
        ("Jasná zpráva", "Olympic & Host", "Prázdniny na Zemi", "1980", 4, RG), r
    n = st["busy"]
    identify.identify(x)
    assert st["busy"] == n                      # a chvíli se tam zbytečně nechodí
    config.ACOUSTID_KEY = ""
    try:
        identify.identify(p)
        raise SystemExit("měla být chyba")
    except identify.IdentifyError as e:
        assert str(e) == "busy MusicBrainz", e
    config.ACOUSTID_KEY = "app"
    st["busy"] = 3                              # krátké přetížení se přečká
    identify._down.clear()
    assert identify._mbget("recording/" + R1)["title"] == "Jasná zpráva" and not st["busy"]
    # zápis nepřepíše, co v souboru je
    tags.write(x, {"album": "Moje album"})
    library.scan([os.path.join(TMP, "id")])
    assert {os.path.basename(t.path) for t in library.bare()} >= {"Track 08.mp3"}
    assert identify.apply(x, r)
    t = tags.read(x)
    assert (t.title, t.artist, t.album, t.year, t.bare) == ("Jasná zpráva", "Olympic & Host", "Moje album", "1980", False)
    assert tags.embedded_cover(x) == b"\xff\xd8obal"
    assert not identify.apply(x, r)
    assert identify.apply(x, r, overwrite=True) and tags.read(x).album == "Prázdniny na Zemi"
    library.refresh([x])
    assert "Track 08.mp3" not in {os.path.basename(t.path) for t in library.bare()}
    # od roku 2027 bez osobního klíče: srozumitelná chyba, ale podle názvu se hledá dál
    st["code"] = 21
    assert identify.identify(p)["how"] == "name"
    try:
        identify.identify(tone("id/Track 09.mp3", 5))
        raise SystemExit("měla být chyba")
    except identify.IdentifyError as e:
        assert str(e) == "user", e


def test_lyrics():
    from audioforge_app import lyrics
    import json
    import mutagen
    from mutagen.id3 import ID3, SYLT, USLT
    L = lyrics.parse("[ar:x]\n[offset:500]\n[00:03.50][00:01.5]opakuje <00:01.60>se\n[00:02:25]druhý\n[01:00]\n")
    assert L == [(1.0, "opakuje se"), (1.75, "druhý"), (3.0, "opakuje se"), (59.5, "")], L
    assert lyrics.parse("\n\nprvní\n\n[Refrén]\ndruhý\n") == [(None, "první"), (None, ""), (None, "[Refrén]"), (None, "druhý")]
    y = lyrics.Lyrics(L)
    assert [y.at(x) for x in (0, 1, 1.8, 10, 99)] == [-1, 0, 1, 2, 3]
    y.shift = .5
    assert y.at(.5) == 0 and lyrics.parse(y.lrc())[0] == (.5, "opakuje se")
    assert lyrics.parse(lyrics.Lyrics([(59.999, "a")]).lrc()) == [(60.0, "a")]
    st = {"n": [], "busy": 1}
    row = {"id": 1, "trackName": "Moje píseň", "artistName": "Někdo", "albumName": "Deska", "duration": 200, "instrumental": False,
           "plainLyrics": "řádek a\nřádek b", "syncedLyrics": "[00:01.00] řádek a\n[00:02.00] řádek b"}

    class H(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            u = urllib.parse.urlsplit(self.path)
            q = {k: v[0] for k, v in urllib.parse.parse_qs(u.query).items()}
            st["n"].append((u.path, q))
            code, o = 200, None
            assert "AudioForge/" in self.headers["User-Agent"]
            if st["busy"]:
                st["busy"] -= 1
                code, o = 503, {}
            elif u.path.endswith("/get"):
                ok = q["track_name"] == "Moje píseň" and abs(int(q.get("duration", 200)) - 200) <= 2
                code, o = (200, row) if ok else (404, {"name": "TrackNotFound"})
                if q["track_name"] == "Beze slov":
                    code, o = 200, {**row, "instrumental": True, "plainLyrics": None, "syncedLyrics": None}
            else:
                o = [{**row, "artistName": "Úplně jiný", "trackName": "Moje píseň"}, row] if "Moje" in q["track_name"] else []
            b = json.dumps(o).encode()
            self.send_response(code)
            self.send_header("Content-Length", str(len(b)))
            self.end_headers()
            self.wfile.write(b)
    lyrics.API = f"http://127.0.0.1:{serve(H)}/"
    r = lyrics.find("", "Někdo", "Moje píseň", "Deska", 201)
    assert r.synced and r.lines[1] == (2.0, "řádek b") and r.source == "lrclib"
    n = len(st["n"])
    lyrics.set_shift("Někdo", "Moje píseň", -.5)
    assert lyrics.find("", "NĚKDO", "moje píseň").shift == -.5 and len(st["n"]) == n        # podruhé z disku
    r = lyrics.find("", "Někdo", "Moje píseň (Official Video)", "", 240)                    # jiná délka: text bez časů
    assert not r.synced and [s for _t, s in r.lines] == ["řádek a", "řádek b"]
    assert lyrics.find("", "Někdo", "Neznámá", "", 100) is None
    n = len(st["n"])
    assert lyrics.find("", "Někdo", "Neznámá", "", 100) is None and len(st["n"]) == n
    r = lyrics.find("", "Někdo", "Beze slov")
    assert r.instrumental and not r.lines
    assert lyrics.find("", "", "Moje píseň") is None and lyrics.find("", "X", "Y", net_ok=False) is None and len(st["n"]) == n + 1
    # ze souboru: značky, potom .lrc vedle, nakonec ručně vybraný text
    p = tone("ly/a.mp3", 3)
    g = ID3()
    g.add(USLT(encoding=3, lang="ces", desc="", text="ze značky"))
    g.save(p)
    assert lyrics.find(p, "A", "B", net_ok=False).lines == [(None, "ze značky")]
    g.add(SYLT(encoding=3, lang="ces", format=2, type=1, desc="", text=[("raz", 500), ("dva", 1500)]))
    g.save(p)
    assert lyrics.find(p, "A", "B", net_ok=False).lines == [(.5, "raz"), (1.5, "dva")]
    tags.write(p, {"title": "B"})
    assert lyrics.embedded(p).synced                                                       # editor značek text nesmaže
    fl = tone("ly/b.flac", 3)
    f = mutagen.File(fl)
    f["lyrics"] = "[00:01.00]flac"
    f.save()
    assert lyrics.find(fl, "A", "C", net_ok=False).lines == [(1.0, "flac")]
    with open(lyrics.sidecar(p), "wb") as h:
        h.write("[00:01.00]žluťoučký".encode("cp1250"))
    assert lyrics.find(p, "A", "B", net_ok=False).lines == [(1.0, "žluťoučký")]
    lyrics.pick("A", "B", lyrics.search("Někdo", "Moje")[1][2])
    assert lyrics.find(p, "A", "B", net_ok=False).lines[0][1] == "řádek a"
    lyrics.saved("A", "B")
    assert lyrics.find(p, "A", "B", net_ok=False).source == "lrc"


run(globals())
