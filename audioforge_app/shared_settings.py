"""Společné nastavení počítače a mobilu a záloha ostatního nastavení tohoto počítače. Bez Qt.

Každé zařízení píše do složky AudioForge jen svůj soubor nastaveni-<zařízení>.json (stejně jako u playlistů):
  shared  {klíč: [čas změny v ms, hodnota]} – platí pro počítač i mobil, vyhrává novější změna
  backup  ostatní nastavení tohoto zařízení, pro obnovu po čisté instalaci na stejném druhu zařízení
Hesla, tokeny, klíče ani účty v něm nikdy nejsou. Stejná pravidla má AudioForge pro Android (Prefs v Shared.kt, Synced.kt).
"""
import json
import os
import platform
import re
import urllib.parse

from . import history, store

VIEWS = ("big", "grid", "small", "list", "compact")
STATION = ("id", "name", "url", "tags", "logo", "country", "cc", "codec", "bitrate", "home")
RADIO = "radio:"
# společný název: (klíč tady, výchozí hodnota)
SHARED = {"home": ("home", []), "view": ("home_view", "grid"), "tags": ("lib_tag", 0), "go_on": ("go_on", True), "lyrics_net": ("lyrics_net", True)}
BACKUP = ("lang", "theme", "shuffle", "repeat", "crossfade", "replaygain", "eq_on", "eq_preamp", "eq_bands", "eq_presets", "library", "tray", "close_to_tray",
          "resume", "notify", "vis", "vis_big", "time_left", "classic_scale", "classic_eq", "classic_pl", "classic_smooth", "radio_logos", "record_dir",
          "lib_src", "home_from", "lyrics_size", "dj")
changed = set()         # co naposledy přišlo odjinud; okno podle toho překreslí stránky
restored = False


# --- čistá logika ---
def keep(old, new):
    """Řady karty Domů, které druhá strana nezná (třeba Stažené do telefonu), zůstanou za stejným předchůdcem. Odebrané žánry se nevracejí."""
    out = list(new)
    ids = [x["id"] for x in out]
    for i, x in enumerate(old):
        if x["id"] in ids or x["id"].startswith("genre:"):
            continue
        at = next((ids.index(p["id"]) + 1 for p in reversed(old[:i]) if p["id"] in ids), 0)
        out.insert(at, x)
        ids.insert(at, x["id"])
    return out


def merge(cur, state, remotes, now, defaults):
    """cur: hodnoty na tomto zařízení, state: {klíč: (čas, hodnota)} poslední společná podoba, remotes: totéž z ostatních zařízení.
    Vrací (nový state, co převzít). Poprvé má přednost to, co už v cloudu je; výchozí hodnoty se neposílají, aby nic nepřepsaly."""
    def same(k, a, b):
        return (a is None) == (b is None) if k.startswith(RADIO) else a == b
    st, take, new = dict(state), {}, {}
    for k in list(cur) + [k for k in state if k.startswith(RADIO) and k not in cur]:
        v = cur.get(k)
        if k in st:
            if not same(k, v, st[k][1]):
                st[k] = (max(now, st[k][0] + 1), v)
        elif not any(k in r for r in remotes) and not same(k, v, defaults.get(k)):
            st[k] = (now, v)
    for r in remotes:
        for k, x in r.items():
            if k not in new or x[0] > new[k][0]:
                new[k] = x
    for k, x in new.items():
        if k not in st or x[0] > st[k][0]:
            st[k] = x
            if not same(k, cur.get(k, defaults.get(k)), x[1]):
                take[k] = x[1]
    return st, take


def clean(k, v):
    """Hodnota z cizího souboru, nebo LookupError, když nedává smysl."""
    if k == "home" and isinstance(v, list) and all(isinstance(x, dict) and isinstance(x.get("id"), str) and x["id"] for x in v):
        seen = {}
        for x in v[:200]:
            seen.setdefault(x["id"], {"id": x["id"], "on": bool(x.get("on"))})
        return list(seen.values())
    if k == "view" and v in VIEWS or k == "tags" and type(v) is int and 0 <= v <= 2 or k in ("go_on", "lyrics_net") and isinstance(v, bool):
        return v
    if k.startswith(RADIO) and k[6:].startswith(("http://", "https://")):
        if v is None:
            return None
        if isinstance(v, dict) and isinstance(v.get("name"), str):
            s = {x: str(v.get(x) or "") for x in STATION}
            s["bitrate"] = v["bitrate"] if type(v.get("bitrate")) is int else 0
            s["url"] = k[6:]
            return s
    raise LookupError(k)


def parse(o):
    out = {}
    d = o.get("shared") if isinstance(o, dict) else None
    for k, x in (d if isinstance(d, dict) else {}).items():
        try:
            out[k] = (int(x[0]), clean(k, x[1]))
        except (LookupError, TypeError, ValueError, KeyError):
            continue
    return out


def defaults():
    return {k: d for k, (_l, d) in SHARED.items()}


# --- soubory ---
def _others():
    """[(id, obsah)] nastavení ostatních zařízení."""
    from . import share
    out = []
    for f in sorted(os.listdir(share.folder())):
        m = re.fullmatch(r"nastaveni-([A-Za-z0-9]+)\.json", f)
        if m and m[1] != history.device():
            o = store.read_json(os.path.join(share.folder(), f))
            if isinstance(o, dict):
                out.append((m[1], o))
    return out


def _mine():
    from . import share
    o = store.read_json(os.path.join(share.folder(), f"nastaveni-{history.device()}.json"))
    return o if isinstance(o, dict) else {}


def _current():
    cur = {k: store.get(l) for k, (l, _d) in SHARED.items()}
    cur["home"] = [{"id": x["id"], "on": bool(x.get("on"))} for x in cur["home"] if isinstance(x, dict) and isinstance(x.get("id"), str)]
    cur.update({RADIO + s["url"]: {x: s.get(x, "") for x in STATION} for s in store.get("radio_fav") if isinstance(s, dict) and s.get("url")})
    return cur


def _prov(acc):
    """Cloud bez jména a hesla: podle něj se po nové instalaci pozná, ke kterému účtu složky patří."""
    if acc.get("type") == "onedrive":
        return "onedrive"
    u = urllib.parse.urlsplit(acc.get("url", ""))
    return "pcloud" if (u.hostname or "").endswith("pcloud.com") else f"dav:{u.hostname or ''}{u.path.rstrip('/')}"


def _backup():
    b = {k: store.get(k) for k in BACKUP}
    b["dj"] = {k: v for k, v in b["dj"].items() if k != "phones"}       # sluchátka patří k tomuto počítači
    b["acoustid"] = {k: store.get("acoustid")[k] for k in ("auto", "cover")}
    acc = {c["id"]: _prov(c) for c in store.get("clouds")}
    b["roots"] = [[acc[r["acc"]], r["path"]] for r in store.get("cloud_library") if r["acc"] in acc] + store.get("roots_back")
    return json.loads(json.dumps(b))


def _write(state):
    from . import share
    old = _mine()
    new = {"shared": {k: list(state[k]) for k in sorted(state)}, "backup": _backup()}
    if json.loads(json.dumps(new)) == {k: old.get(k) for k in new}:
        return
    store.write_json(os.path.join(share.folder(), f"nastaveni-{history.device()}.json"),
                     {"v": 1, "device": platform.node() or "PC", "type": "pc", "ts": share.now_ms(), **new}, private=True)


def _apply(take):
    for k, v in take.items():
        if k.startswith(RADIO):
            continue
        store.put(SHARED[k][0], v, False)
    rad = {k[6:]: v for k, v in take.items() if k.startswith(RADIO)}
    if rad:
        fav = [s for s in store.get("radio_fav") if s.get("url") not in rad or rad[s["url"]] is not None]
        have = {s.get("url") for s in fav}
        store.put("radio_fav", fav + [s for u, s in rad.items() if s and u not in have], False)
    store.save()
    changed.update("radio" if k.startswith(RADIO) else k for k in take)


def note():
    """Zapíše čas právě udělané změny; volá se hned, aby později spojené zařízení nepřebilo novější změnu odjinud."""
    from . import share
    with share._lock:
        if store.get("set_synced"):
            _write(merge(_current(), parse(_mine()), [], share.now_ms(), defaults())[0])


def untouched():
    """Čistá instalace: žádná hudba v knihovně a nic neodehráno."""
    return not store.get("library") and not store.get("cloud_library") and not any(history._load().values())


def exchange():
    """Sloučí stažené soubory a připraví vlastní. Volá share.exchange pod svým zámkem."""
    from . import share
    if not store.get("set_synced"):
        if untouched():
            restore()
        store.put("set_synced", True)
    _roots()
    st, take = merge(_current(), parse(_mine()), [parse(o) for _i, o in _others()], share.now_ms(), defaults())
    if "home" in take:
        take["home"] = keep(_current()["home"], take["home"])
        if take["home"] != st["home"][1]:       # řady, které odesílatel nezná, se mu vrátí
            st["home"] = (max(share.now_ms(), st["home"][0] + 1), take["home"])
    if take:
        _apply(take)
    _write(st)


# --- obnova a přehled zařízení ---
def backup():
    """Nejnovější záloha nastavení z počítače, nebo None."""
    l = [o for _i, o in _others() if o.get("type") == "pc" and isinstance(o.get("backup"), dict)]
    return max(l, key=lambda o: o.get("ts") or 0, default=None)


def restore():
    """Převezme zálohu; složky, které tu nejsou, vynechá. Složky z cloudu se vrátí, jakmile je připojený jejich účet."""
    global restored
    o = backup()
    if o is None:
        return False
    b = o["backup"]
    for k in BACKUP:
        v = b.get(k)
        if k not in b or not store._same_kind(store.DEFAULTS[k], v):
            continue
        if k == "library":
            have = store.get(k)
            v = have + [d for d in v if isinstance(d, str) and os.path.isdir(d) and d not in have]
        elif k == "record_dir" and v and not os.path.isdir(v) or k == "eq_bands" and len(v) != 10:
            continue
        elif k == "dj":
            v = {**store.get(k), **{x: y for x, y in v.items() if x in store.DEFAULTS[k] and x != "phones" and store._same_kind(store.DEFAULTS[k][x], y)}}
        store.put(k, v, False)
    if isinstance(b.get("acoustid"), dict):
        store.get("acoustid").update({k: v for k, v in b["acoustid"].items() if k in ("auto", "cover") and isinstance(v, bool)})
    if isinstance(b.get("roots"), list):
        store.put("roots_back", [r for r in b["roots"] if isinstance(r, list) and len(r) == 2 and all(isinstance(x, str) for x in r)], False)
    store.save()
    _roots()
    restored = True
    changed.add("backup")
    return True


def _roots():
    from . import library
    left = []
    for prov, path in store.get("roots_back"):
        acc = next((c["id"] for c in store.get("clouds") if _prov(c) == prov), None)
        if acc is None:
            left.append([prov, path])
        elif library.add_cloud(acc, path):
            changed.add("roots")
    if left != store.get("roots_back"):
        store.put("roots_back", left)


def devices():
    """[(název, druh, čas poslední změny v ms)] ostatních zařízení, od naposledy použitého. Po nové instalaci má stejný stroj víc souborů, ukáže se jednou."""
    from . import share
    out = {}
    for f in os.listdir(share.folder()):
        m = share.FILE.fullmatch(f)
        o = store.read_json(os.path.join(share.folder(), f)) if m and m[2] != history.device() else None
        if not isinstance(o, dict):
            continue
        k = (str(o.get("device") or m[2]), str(o.get("type") or ""))
        ts = o.get("ts")
        out[k] = max(out.get(k, 0), ts if isinstance(ts, (int, float)) else 0)
    return sorted(((n, t, ts) for (n, t), ts in out.items() if (n, t) != (platform.node() or "PC", "pc")), key=lambda x: -x[2])
