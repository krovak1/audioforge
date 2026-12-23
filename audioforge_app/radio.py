"""Internetová rádia celého světa z otevřené databáze radio-browser.info. Bez Qt."""
import random
import socket
import urllib.parse

from .net import fetch, fetch_json
from .stations_cz import STATIONS

FALLBACK = ["de1.api.radio-browser.info", "de2.api.radio-browser.info", "fi1.api.radio-browser.info"]
_servers = []

COUNTRY_CS = {
    "CZ": "Česko", "SK": "Slovensko", "PL": "Polsko", "DE": "Německo", "AT": "Rakousko", "HU": "Maďarsko",
    "GB": "Spojené království", "US": "USA", "FR": "Francie", "IT": "Itálie", "ES": "Španělsko", "PT": "Portugalsko",
    "NL": "Nizozemsko", "BE": "Belgie", "CH": "Švýcarsko", "SE": "Švédsko", "NO": "Norsko", "FI": "Finsko",
    "DK": "Dánsko", "IS": "Island", "IE": "Irsko", "GR": "Řecko", "HR": "Chorvatsko", "SI": "Slovinsko",
    "RS": "Srbsko", "BA": "Bosna a Hercegovina", "ME": "Černá Hora", "MK": "Severní Makedonie", "AL": "Albánie",
    "BG": "Bulharsko", "RO": "Rumunsko", "MD": "Moldavsko", "UA": "Ukrajina", "RU": "Rusko", "BY": "Bělorusko",
    "LT": "Litva", "LV": "Lotyšsko", "EE": "Estonsko", "LU": "Lucembursko", "MT": "Malta", "CY": "Kypr",
    "TR": "Turecko", "IL": "Izrael", "CA": "Kanada", "MX": "Mexiko", "BR": "Brazílie", "AR": "Argentina",
    "CL": "Chile", "CO": "Kolumbie", "PE": "Peru", "CU": "Kuba", "JM": "Jamajka", "AU": "Austrálie",
    "NZ": "Nový Zéland", "JP": "Japonsko", "KR": "Jižní Korea", "CN": "Čína", "TW": "Tchaj-wan", "IN": "Indie",
    "ID": "Indonésie", "TH": "Thajsko", "VN": "Vietnam", "PH": "Filipíny", "ZA": "Jižní Afrika", "EG": "Egypt",
    "MA": "Maroko", "TN": "Tunisko", "KE": "Keňa", "NG": "Nigérie", "AE": "Spojené arabské emiráty",
    "VE": "Venezuela", "UY": "Uruguay", "EC": "Ekvádor", "GE": "Gruzie", "AM": "Arménie", "KZ": "Kazachstán",
}
ORDERS = ("clickcount", "votes", "name", "bitrate", "clicktrend", "country")   # názvy v UI


def servers():
    global _servers
    if not _servers:
        found = set()
        try:
            for a in socket.getaddrinfo("all.api.radio-browser.info", 443, proto=socket.IPPROTO_TCP):
                h = socket.gethostbyaddr(a[4][0])[0]
                if h.endswith(".api.radio-browser.info"):
                    found.add(h)
        except OSError:
            pass
        lst = list(found) or list(FALLBACK)
        random.shuffle(lst)
        _servers = lst + [f for f in FALLBACK if f not in lst]
    return _servers


def api(path, **params):
    q = urllib.parse.urlencode({k: v for k, v in params.items() if v not in (None, "")})
    err = None
    for s in list(servers()):
        try:
            return fetch_json(f"https://{s}/json/{path}" + (f"?{q}" if q else ""), timeout=10, limit=20_000_000)
        except (OSError, ValueError) as e:
            err = e
            _servers.remove(s)      # příště zkusit nejdřív jiný server
            _servers.append(s)
    raise err


def station(d):
    try:
        br = int(d.get("bitrate") or 0)
    except (TypeError, ValueError):
        br = 0
    return {"id": d.get("stationuuid", ""), "name": (d.get("name") or "").strip()[:120] or "?",
            "url": d.get("url_resolved") or d.get("url") or "", "tags": d.get("tags") or "",
            "logo": d.get("favicon") or "", "country": d.get("country") or "", "cc": d.get("countrycode") or "",
            "codec": d.get("codec") if d.get("codec") not in ("UNKNOWN", None) else "",
            "bitrate": br if br < 5000 else br // 1000, "home": d.get("homepage") or "",
            "votes": d.get("votes") or 0, "clicks": d.get("clickcount") or 0}


def builtin():
    return [{"id": i, "name": n, "url": u, "tags": t, "logo": "", "country": "Czechia", "cc": "CZ", "codec": c,
             "bitrate": b, "home": "", "votes": 0, "clicks": 0} for n, u, t, c, b, i in STATIONS]


def search(name="", cc="", tag="", language="", codec="", min_bitrate=0, order="clickcount", limit=200, offset=0):
    r = api("stations/search", name=name, countrycode=cc, tag=tag, language=language, codec=codec,
            bitrateMin=min_bitrate or None, order=order, reverse="false" if order in ("name", "country") else "true",
            hidebroken="true", limit=limit, offset=offset)
    out, seen = [], set()
    for d in r:
        s = station(d)
        if s["url"].startswith(("http://", "https://")) and s["url"] not in seen:
            seen.add(s["url"])
            out.append(s)
    return out, len(r) >= limit


def countries():
    r = api("countries", order="name")
    out = {}
    for d in r:
        cc = d.get("iso_3166_1") or ""
        if len(cc) == 2:
            n, c = out.get(cc, (d.get("name") or cc, 0))
            out[cc] = (n, c + int(d.get("stationcount") or 0))
    return [(cc, n, c) for cc, (n, c) in out.items()]


def names(kind, limit=150):
    """Nejčastější žánry (tags) nebo jazyky (languages)."""
    r = api(kind, order="stationcount", reverse="true", limit=limit, hidebroken="true")
    return sorted({d["name"].strip() for d in r if d.get("name", "").strip()}, key=str.lower)


def click(uuid):
    """Databáze prosí o započtení poslechu – z toho se počítá oblíbenost stanic."""
    if uuid:
        try:
            fetch(f"https://{servers()[0]}/json/url/{urllib.parse.quote(uuid)}", timeout=6)
        except (OSError, ValueError):
            pass
