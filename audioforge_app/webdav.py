"""Cloudy (WebDAV pro pCloud, Nextcloud, NAS a OneDrive): procházení složek a místní most pro přehrávání.

Přehrávač čte vzdálené soubory přes http://127.0.0.1:PORT/TOKEN/…, takže se heslo nikdy
neobjeví v příkazové řádce ffmpegu a funguje přetáčení (Range). Bez Qt.
"""
import base64
import email.utils
import http.server
import io
import os
import posixpath
import re
import secrets
import threading
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

from . import store
from .config import UA
from .tags import Track, embedded_cover, is_audio, read

PRESETS = [("pCloud (Evropa)", "https://ewebdav.pcloud.com/"), ("pCloud (USA)", "https://webdav.pcloud.com/"),
           ("Nextcloud / ownCloud", "https://server/remote.php/dav/files/uzivatel/"), ("Jiný WebDAV", "https://")]


class DavError(Exception):
    pass


class _SameHost(urllib.request.HTTPRedirectHandler):
    """Heslo se při přesměrování pošle dál jen na stejný server, nikdy jinam."""
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        n = super().redirect_request(req, fp, code, msg, headers, newurl)
        if n is not None:
            a, b = urllib.parse.urlsplit(req.full_url), urllib.parse.urlsplit(newurl)
            if (a.scheme, a.netloc) == (b.scheme, b.netloc):
                n.add_unredirected_header("Authorization", req.unredirected_hdrs.get("Authorization", ""))
        return n


_open = urllib.request.build_opener(_SameHost).open


def account(cid):
    return next((c for c in store.get("clouds") if c["id"] == cid), None)


def _req(acc, path, method="GET", headers=None, data=None, password=None, timeout=20):
    if acc.get("type") == "onedrive":
        return _onedrive(acc, path, method, headers, timeout)
    base = acc["url"].rstrip("/")
    r = urllib.request.Request(base + urllib.parse.quote(path, safe="/"), data=data, method=method,
                               headers={"User-Agent": UA, **(headers or {})})
    pw = password if password is not None else _password(acc["id"])
    r.add_unredirected_header("Authorization",
                              "Basic " + base64.b64encode(f"{acc['user']}:{pw}".encode()).decode())
    return _open(r, timeout=timeout)


def _onedrive(acc, path, method, headers, timeout):
    from . import onedrive
    for fresh in (False, True):
        try:
            u = onedrive.link(acc, path, fresh)
            return urllib.request.urlopen(urllib.request.Request(u, method=method, headers={"User-Agent": UA, **(headers or {})}),
                                          timeout=timeout)
        except urllib.error.HTTPError as e:
            if fresh or e.code not in (401, 403, 404, 410):     # vypršelá adresa: vyžádat novou
                raise
        except onedrive.OneDriveError as e:
            raise DavError(str(e)) from e
    return None


_pw = {}


def unlock(path):
    """Počká, až bude k cestě dav://účet/… po ruce heslo (klíčenka může být zamčená). Volat z pracovního vlákna."""
    from . import onedrive
    cid = path.split("/")[2]
    acc = next((c for c in store.get("clouds") if c["id"] == cid), None)
    if acc:
        onedrive.token(cid) if acc.get("type") == "onedrive" else _password(cid)


def _password(cid):
    if not _pw.get(cid):            # prázdné si nepamatovat, klíčenka se mohla mezitím odemknout
        _pw[cid] = store.get_secret("dav-" + cid)
    return _pw[cid]


def listdir(acc, path="/", password=None):
    """[(jméno, cesta, složka?, velikost)] – složky první."""
    return [x[:4] for x in listing(acc, path, password)]


def _time(s):
    try:
        return email.utils.parsedate_to_datetime(s).timestamp() if s else 0.0
    except (TypeError, ValueError):
        return 0.0


def listing(acc, path="/", password=None):
    """[(jméno, cesta, složka?, velikost, čas změny)] – složky první."""
    if acc.get("type") == "onedrive":
        from . import onedrive
        try:
            return onedrive.listing(acc, path)
        except onedrive.OneDriveError as e:
            raise DavError(str(e)) from e
    body = (b'<?xml version="1.0"?><d:propfind xmlns:d="DAV:"><d:prop><d:resourcetype/>'
            b'<d:getcontentlength/><d:getlastmodified/></d:prop></d:propfind>')
    path = "/" + path.strip("/") + ("/" if path.strip("/") else "")
    try:
        with _req(acc, path, "PROPFIND", {"Depth": "1", "Content-Type": "application/xml"}, body, password) as r:
            root = ET.fromstring(r.read(30_000_000))
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):
            raise DavError("auth") from e
        raise DavError(f"HTTP {e.code}") from e
    except (OSError, ET.ParseError) as e:
        raise DavError(str(getattr(e, "reason", e))) from e
    prefix = urllib.parse.unquote(urllib.parse.urlsplit(acc["url"]).path).rstrip("/")
    out = []
    for resp in root.iter("{DAV:}response"):
        href = resp.findtext("{DAV:}href") or ""
        p = urllib.parse.unquote(urllib.parse.urlsplit(href).path)
        if prefix and p.startswith(prefix):
            p = p[len(prefix):]
        p = "/" + p.strip("/")
        if p == ("/" + path.strip("/")):
            continue
        isdir = resp.find(".//{DAV:}resourcetype/{DAV:}collection") is not None
        size = resp.findtext(".//{DAV:}getcontentlength") or "0"
        out.append((posixpath.basename(p), p, isdir, int(size) if size.isdigit() else 0, _time(resp.findtext(".//{DAV:}getlastmodified"))))
    return sorted(out, key=lambda x: (not x[2], x[0].lower()))


def make_track(acc, path):
    from .tags import guess
    a, t, n = guess(path)
    return Track(path=f"dav://{acc['id']}{path}", title=t, artist=a, trackno=n, kind="dav")


def walk(acc, path, limit=5000):
    out, todo = [], [path]
    while todo and len(out) < limit:
        sub = []
        for name, p, isdir, _s in listdir(acc, todo.pop(0)):
            if isdir and not name.startswith("."):
                sub.append(p)
            elif not isdir and is_audio(name):
                out.append(make_track(acc, p))
        todo = sub + todo
    return out[:limit]


def split(path):
    cid, _s, p = path[len("dav://"):].partition("/")
    return cid, "/" + p


class RangeFile(io.RawIOBase):
    """Vzdálený soubor pro mutagen: čte po blocích jen to, co je potřeba."""
    BLOCK = 128 * 1024

    def __init__(self, path):
        cid, self.p = split(path)
        self.acc = account(cid)
        if self.acc is None:
            raise DavError("Účet už neexistuje")
        self.name, self.pos, self.cache = self.p, 0, {}
        with _req(self.acc, self.p, headers={"Range": "bytes=0-%d" % (self.BLOCK - 1)}) as r:
            self.cache[0] = r.read(self.BLOCK)
            cr = r.headers.get("Content-Range", "")
            self.size = int(cr.rsplit("/", 1)[1]) if "/" in cr and cr.rsplit("/", 1)[1].isdigit() \
                else int(r.headers.get("Content-Length") or len(self.cache[0]))
            self.ranges = r.status == 206

    def readable(self):
        return True

    def seekable(self):
        return True

    def tell(self):
        return self.pos

    def seek(self, off, whence=0):
        self.pos = max(0, off + (0, self.pos, self.size)[whence])
        return self.pos

    def _block(self, i):
        if i not in self.cache:
            if not self.ranges or len(self.cache) > 80:     # ochrana před stažením celého souboru
                raise OSError("Vzdálený soubor nelze číst po částech")
            a = i * self.BLOCK
            with _req(self.acc, self.p, headers={"Range": f"bytes={a}-{a + self.BLOCK - 1}"}) as r:
                self.cache[i] = r.read(self.BLOCK)
        return self.cache[i]

    def read(self, n=-1):
        if n is None or n < 0:
            n = self.size - self.pos
        n = max(0, min(n, self.size - self.pos))
        out = b""
        while n > 0:
            i, o = divmod(self.pos, self.BLOCK)
            b = self._block(i)[o:o + n]
            if not b:
                break
            out += b
            self.pos += len(b)
            n -= len(b)
        return out


def read_tags(path):
    """(Track, obal) vzdáleného souboru."""
    f = RangeFile(path)
    t = read(split(path)[1], f)
    t.path, t.kind = path, "dav"
    f.seek(0)
    return t, embedded_cover(path, f)


_dirs = {}       # obrázky ve složkách, aby se kvůli každé skladbě alba nevypisovala složka znovu


def cover(path):
    """Obal ze značek, jinak obrázek ze složky alba. Vrací bajty nebo None; výpadek sítě vyhodí."""
    b = read_tags(path)[1]
    if b:
        return b
    cid, p = split(path)
    d = (cid, posixpath.dirname(p))
    if d not in _dirs:
        if len(_dirs) > 500:
            _dirs.clear()
        _dirs[d] = {n.lower(): f for n, f, isdir, size in listdir(account(cid), d[1]) if not isdir and 0 < size < 15_000_000}
    for n in ("cover", "folder", "front", "album", "albumartsmall"):
        for e in ("jpg", "jpeg", "png", "webp"):
            f = _dirs[d].get(f"{n}.{e}")
            if f:
                with _req(account(cid), f) as r:
                    return r.read(15_000_000)
    return None


# --- místní most ---

_srv = None
_token = secrets.token_urlsafe(18)
_slock = threading.Lock()


class _Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.0"

    def log_message(self, *a):
        pass

    def do_HEAD(self):
        self.go("HEAD")

    def do_GET(self):
        self.go("GET")

    def go(self, method):
        parts = self.path.split("/", 3)
        if len(parts) < 4 or not secrets.compare_digest(parts[1], _token):
            return self.send_error(403)
        acc = account(parts[2])
        if acc is None:
            return self.send_error(404)
        h = {"Range": self.headers["Range"]} if self.headers.get("Range") else {}
        try:
            with _req(acc, "/" + urllib.parse.unquote(parts[3]), method, h, timeout=30) as r:
                self.send_response(r.status)
                for k in ("Content-Type", "Content-Length", "Content-Range", "Accept-Ranges"):
                    if r.headers.get(k):
                        self.send_header(k, r.headers[k])
                self.end_headers()
                while method == "GET":
                    b = r.read(65536)
                    if not b:
                        break
                    self.wfile.write(b)
        except urllib.error.HTTPError as e:
            self.send_error(e.code)
        except (BrokenPipeError, ConnectionError):
            pass            # ffmpeg zavřel spojení (přetočení, další skladba)
        except (OSError, DavError):
            try:
                self.send_error(502)
            except OSError:
                pass


def local_url(path):
    global _srv
    with _slock:
        if _srv is None:
            _srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
            _srv.daemon_threads = True
            threading.Thread(target=_srv.serve_forever, daemon=True).start()
    cid, p = split(path)
    return f"http://127.0.0.1:{_srv.server_port}/{_token}/{cid}/{urllib.parse.quote(p.lstrip('/'))}"


# --- ukládání hudby do cloudu ---
def writable(acc):
    """OneDrive má program povolený jen ke čtení hudby, dokud si uživatel nevybere, že na něj chce ukládat."""
    return acc.get("type") != "onedrive" or bool(acc.get("music"))


def upload(acc, folder, name, file):
    """Nahraje soubor do složky (založí ji) a ověří velikost. Existující soubor nepřepíše. Vrací (cesta, nahráno?, Stat)."""
    from .library import Stat

    def there():
        return next((x for x in listing(acc, folder) if x[0].lower() == name.lower()), None)

    def go(od):
        one = acc.get("type") == "onedrive"
        if one:
            od.mkdirs(acc, folder)
        at = ""
        for part in [] if one else [x for x in folder.split("/") if x]:
            at += "/" + part
            try:
                _req(acc, at + "/", "MKCOL").close()
            except urllib.error.HTTPError as e:
                if e.code == 401:
                    raise
                e.close()       # složka už existuje, nebo ji server nedovolí založit a chybu ohlásí nahrávání
        x = there()
        if x:
            return x[1], False, Stat(x[4], x[3])
        size = os.path.getsize(file)
        if one:
            od.put_file(acc, f"{folder.rstrip('/')}/{name}", file)
        else:
            with open(file, "rb") as f:
                _req(acc, f"{folder.rstrip('/')}/{name}", "PUT", {"Content-Type": "application/octet-stream", "Content-Length": str(size)}, f, timeout=300).close()
        x = there()
        if not x or x[3] != size:
            raise DavError("Soubor se nenahrál celý")
        return x[1], True, Stat(x[4], x[3])
    return _history(acc, go)


# --- historie poslechu ---
def _history(acc, fn):
    from . import onedrive
    try:
        return fn(onedrive)
    except onedrive.OneDriveError as e:
        raise DavError(str(e)) from e
    except urllib.error.HTTPError as e:
        raise DavError("auth" if e.code in (401, 403) else f"HTTP {e.code}") from e
    except OSError as e:
        raise DavError(str(getattr(e, "reason", e))) from e


def history_list(acc):
    """[(jméno, velikost)]; složku případně založí."""
    from .history import DIR

    def go(od):
        if acc.get("type") == "onedrive":
            return od.app_list(acc)
        parts = DIR.split("/")
        for i in range(len(parts)):
            try:
                _req(acc, "/" + "/".join(parts[:i + 1]) + "/", "MKCOL").close()
            except urllib.error.HTTPError as e:
                if e.code in (401, 403):
                    raise
                e.close()           # 405: složka už existuje
        there = listing(acc, "/" + DIR)
        if _move_old(acc, there):
            there = listing(acc, "/" + DIR)
        return [(n, size) for n, _p, isdir, size, _t in there if not isdir]
    return _history(acc, go)


OURS = re.compile(r"(historie|mixy|playlisty|fronta|srdce|nastaveni|hrano)-[A-Za-z0-9]+(-\d{4})?\.json")


def _move_old(acc, there):
    """Do verze 1.8.0 byly soubory ve složce AudioForge přímo v kořenu cloudu. Přesune je a prázdnou složku smaže; cizích souborů se nedotkne.
    Kontroluje se pokaždé, starší verze na jiném zařízení tam totiž píše dál."""
    from .history import DIR, OLD_DIR
    try:
        old = listing(acc, "/" + OLD_DIR)
    except DavError:
        return False            # stará složka není
    have, moved, left = {n: t for n, _p, _d, _s, t in there}, False, False
    try:
        for n, _p, isdir, size, t in old:
            if isdir or not OURS.fullmatch(n) or size > 20_000_000:
                left = True
                continue
            if n not in have or t > have[n]:
                with _req(acc, f"/{OLD_DIR}/{n}") as r:
                    b = r.read(20_000_001)
                _req(acc, f"/{DIR}/{n}", "PUT", {"Content-Type": "application/json"}, b).close()
                moved = True
            _req(acc, f"/{OLD_DIR}/{n}", "DELETE").close()
        if not left and not listing(acc, "/" + OLD_DIR):
            _req(acc, f"/{OLD_DIR}/", "DELETE").close()
    except (OSError, DavError):
        pass                    # zbytek příště, synchronizaci to nezdrží
    return moved


def history_put(acc, name, data):
    from .history import DIR

    def go(od):
        if acc.get("type") == "onedrive":
            return od.app_put(acc, name, data)
        return _req(acc, f"/{DIR}/{name}", "PUT", {"Content-Type": "application/json"}, data).close()
    _history(acc, go)


def history_get(acc, name):
    from .history import DIR

    def go(od):
        if acc.get("type") == "onedrive":
            return od.app_get(acc, name)
        with _req(acc, f"/{DIR}/{name}") as r:
            return r.read(20_000_000)
    return _history(acc, go)


def add_account(name, url, user, password):
    acc = {"id": secrets.token_hex(4), "name": name, "url": url.rstrip("/") + "/", "user": user}
    listdir(acc, "/", password)         # vyhodí DavError, když přihlášení nesedí
    store.set_secret("dav-" + acc["id"], password)
    _pw[acc["id"]] = password
    store.get("clouds").append(acc)
    store.save()
    return acc


def remove_account(cid):
    from . import onedrive
    onedrive.forget(cid)
    store.del_secret("dav-" + cid)
    _pw.pop(cid, None)
    from . import library
    for r in [r for r in store.get("cloud_library") if r["acc"] == cid]:
        library.remove_cloud(cid, r["path"])
    store.put("clouds", [c for c in store.get("clouds") if c["id"] != cid])
