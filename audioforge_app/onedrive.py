"""OneDrive přes Microsoft Graph, hudba jen pro čtení. Přihlášení proběhne v prohlížeči (PKCE). Bez Qt."""
import base64
import datetime
import hashlib
import http.server
import json
import secrets
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from . import store
from .config import UA

# Vlastní registrace Marka Chromého v Microsoft Entra (veřejný klient, stejná jako OneDrive Klient). Tajný klíč nemá.
CLIENT_ID = "e42f2a6e-a6ac-4eb8-8a51-2e8083291ecc"
AUTHORITY = "https://login.microsoftonline.com/common/oauth2/v2.0"
GRAPH = "https://graph.microsoft.com/v1.0"
SCOPES = "Files.Read offline_access"        # hudbu stačí číst, nic se na OneDrivu nemění
SCOPES_W = "Files.Read Files.ReadWrite.AppFolder offline_access"     # navíc vlastní složka aplikace pro historii poslechu
APPROOT = "/me/drive/special/approot"
_lock = threading.RLock()
_access, _links = {}, {}


class OneDriveError(Exception):
    pass


def _b64(b):
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def _post(url, data):
    req = urllib.request.Request(url, data=urllib.parse.urlencode(data).encode(), headers={"User-Agent": UA})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return json.loads(r.read(500_000))
    except urllib.error.HTTPError as e:
        try:
            d = json.loads(e.read(100_000))
        except ValueError:
            d = {}
        if d.get("error") in ("invalid_grant", "interaction_required"):
            raise OneDriveError("auth") from e
        raise OneDriveError((d.get("error_description") or f"HTTP {e.code}").splitlines()[0]) from e


class _Back(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        q = {k: v[0] for k, v in urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query).items()}
        if "code" not in q and "error" not in q:
            return self.send_error(404)
        ok = "code" in q
        b = ("<!doctype html><meta charset=utf-8><title>AudioForge</title><body style='font:18px sans-serif;"
             "background:#0d1014;color:#e8ebf0;display:grid;place-items:center;height:90vh'><div><h2>"
             + ("Hotovo, OneDrive je připojený." if ok else "Přihlášení se nepovedlo.")
             + "</h2>Můžete se vrátit do AudioForge.</div>").encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)
        self.server.result = q
        self.server.done.set()
        return None


def connect(open_url, cancel=None, timeout=300, old=None):
    """Přihlásí uživatele v prohlížeči a uloží účet. Vrací ho ve stejné podobě jako WebDAV.
    old: už připojený účet, kterému se jen přidá zápis do vlastní složky aplikace."""
    scopes = SCOPES_W
    verifier, state = _b64(secrets.token_bytes(48)), _b64(secrets.token_bytes(16))
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Back)
    srv.daemon_threads = True
    srv.done, srv.result = threading.Event(), {}
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    redirect = f"http://localhost:{srv.server_port}"
    try:
        open_url(AUTHORITY + "/authorize?" + urllib.parse.urlencode({
            "client_id": CLIENT_ID, "response_type": "code", "redirect_uri": redirect, "response_mode": "query",
            "scope": scopes, "state": state, "code_challenge": _b64(hashlib.sha256(verifier.encode()).digest()),
            "code_challenge_method": "S256", "prompt": "select_account"}))
        end = time.monotonic() + timeout
        while not srv.done.wait(.3):
            if time.monotonic() > end or cancel is not None and cancel.is_set():
                raise OneDriveError("cancel")
        time.sleep(.2)              # ať prohlížeč stihne dostat odpověď
    finally:
        srv.shutdown()
        srv.server_close()
    q = srv.result
    if not secrets.compare_digest(q.get("state", ""), state):
        raise OneDriveError("Neplatná odpověď přihlášení")
    if "error" in q:
        raise OneDriveError(q.get("error_description") or q["error"])
    code = {"client_id": CLIENT_ID, "grant_type": "authorization_code", "code": q["code"], "redirect_uri": redirect,
            "code_verifier": verifier, "scope": scopes}
    if old:
        _keep(old["id"], _post(AUTHORITY + "/token", code))
        old["write"] = True
        store.save()
        return old
    acc = {"id": secrets.token_hex(4), "name": "OneDrive", "url": "", "user": "", "type": "onedrive", "write": True}
    _keep(acc["id"], _post(AUTHORITY + "/token", code))
    try:
        o = (_get(acc, "/me/drive?$select=owner").get("owner") or {}).get("user") or {}
        acc["user"] = o.get("displayName") or o.get("email") or "OneDrive"
    except OneDriveError:
        store.del_secret("od-" + acc["id"])
        raise
    store.get("clouds").append(acc)
    store.save()
    return acc


def _keep(cid, t):
    if t.get("refresh_token"):
        store.set_secret("od-" + cid, t["refresh_token"])
    _access[cid] = (t["access_token"], time.time() + int(t.get("expires_in", 3600)) - 120)


def token(cid):
    with _lock:
        a = _access.get(cid)
        if a and time.time() < a[1]:
            return a[0]
        rt = store.get_secret("od-" + cid)
        if not rt:
            raise OneDriveError("auth")
        wide = any(c["id"] == cid and c.get("write") for c in store.get("clouds"))
        _keep(cid, _post(AUTHORITY + "/token", {"client_id": CLIENT_ID, "grant_type": "refresh_token",
                                                "refresh_token": rt, "scope": SCOPES_W if wide else SCOPES}))
        return _access[cid][0]


def _get(acc, url, again=True):
    u = url if url.startswith(GRAPH) else GRAPH + url
    req = urllib.request.Request(u, headers={"User-Agent": UA, "Authorization": "Bearer " + token(acc["id"])})
    try:
        with urllib.request.urlopen(req, timeout=25) as r:
            return json.loads(r.read(30_000_000))
    except urllib.error.HTTPError as e:
        if e.code == 401 and again:
            _access.pop(acc["id"], None)
            return _get(acc, url, False)
        if e.code in (429, 503) and again:
            time.sleep(min(20, int(e.headers.get("Retry-After") or 2)))
            return _get(acc, url, False)
        raise OneDriveError("auth" if e.code in (401, 403) else f"HTTP {e.code}") from e
    except (OSError, ValueError) as e:
        raise OneDriveError(str(getattr(e, "reason", e))) from e


def _item(path):
    p = path.strip("/")
    return "/me/drive/root:/" + urllib.parse.quote(p) + ":" if p else "/me/drive/root"


def _time(s):
    try:
        return datetime.datetime.fromisoformat((s or "").replace("Z", "+00:00")).timestamp()
    except ValueError:
        return 0.0


def listing(acc, path="/"):
    """[(jméno, cesta, složka?, velikost, čas změny)] – složky první."""
    out, url = [], _item(path) + "/children?$top=200&$select=name,size,folder,file,lastModifiedDateTime"
    base = "/" + path.strip("/")
    while url:
        d = _get(acc, url)
        for i in d.get("value", []):
            out.append((i["name"], base.rstrip("/") + "/" + i["name"], "folder" in i, int(i.get("size") or 0), _time(i.get("lastModifiedDateTime"))))
        url = d.get("@odata.nextLink")
    return sorted(out, key=lambda x: (not x[2], x[0].lower()))


def link(acc, path, fresh=False):
    """Přímá adresa souboru. Platí asi hodinu a je bez přihlašovacích údajů účtu."""
    k = (acc["id"], path)
    with _lock:
        c = _links.get(k)
        if c and time.time() < c[1] and not fresh:
            return c[0]
    u = _get(acc, _item(path)).get("@microsoft.graph.downloadUrl")
    if not u:
        raise OneDriveError("Soubor nejde stáhnout")
    _links[k] = (u, time.time() + 2400)
    return u


def app_list(acc):
    return [(i["name"], int(i.get("size") or 0)) for i in _get(acc, APPROOT + "/children?$top=200&$select=name,size,folder").get("value", []) if "folder" not in i]


def app_put(acc, name, data):
    req = urllib.request.Request(f"{GRAPH}{APPROOT}:/{name}:/content", data=data, method="PUT",
                                 headers={"User-Agent": UA, "Content-Type": "application/json", "Authorization": "Bearer " + token(acc["id"])})
    urllib.request.urlopen(req, timeout=30).close()


def app_get(acc, name):
    u = _get(acc, f"{APPROOT}:/{name}").get("@microsoft.graph.downloadUrl")
    if not u:
        raise OneDriveError("Soubor nejde stáhnout")
    with urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": UA}), timeout=30) as r:
        return r.read(20_000_000)


def forget(cid):
    store.del_secret("od-" + cid)
    _access.pop(cid, None)
    for k in [k for k in _links if k[0] == cid]:
        _links.pop(k)
