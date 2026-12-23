"""Stahování přes HTTP(S) s limitem velikosti."""
import json
import urllib.parse
import urllib.request

from .config import UA


def fetch(url, data=None, timeout=12, limit=8_000_000, headers=None):
    if urllib.parse.urlsplit(url).scheme not in ("http", "https"):
        raise ValueError("Nepodporovaná adresa")
    if isinstance(data, dict):
        data = urllib.parse.urlencode(data).encode()
    req = urllib.request.Request(url, data=data, headers={"User-Agent": UA, **(headers or {})})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        b = r.read(limit + 1)
    if len(b) > limit:
        raise ValueError("Odpověď je příliš velká")
    return b


def fetch_json(url, **kw):
    return json.loads(fetch(url, **kw).decode("utf-8", "replace"))
