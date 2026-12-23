"""Rádio, nahrávání a WebDAV proti místním serverům."""
from common import TMP, tone, run
import base64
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
            for n in [""] + sorted(os.listdir(p)):
                q = os.path.join(p, n)
                x += (f'<D:response><D:href>{urllib.parse.quote(rel + "/" + n)}</D:href><D:propstat><D:prop>'
                      + ("<D:resourcetype><D:collection/></D:resourcetype>" if os.path.isdir(q) else
                         f"<D:resourcetype/><D:getcontentlength>{os.path.getsize(q)}</D:getcontentlength>")
                      + "</D:prop></D:propstat></D:response>")
            b = (x + "</D:multistatus>").encode()
            self.send_response(207)
            self.send_header("Content-Length", str(len(b)))
            self.end_headers()
            self.wfile.write(b)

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


run(globals())
