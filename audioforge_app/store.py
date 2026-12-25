"""Nastavení (JSON), složky aplikace a hesla. Bez Qt."""
import json
import os
import sys
import threading

WIN = os.name == "nt"

DEFAULTS = {
    "lang": "auto", "theme": "dark", "geometry": None, "volume": 80, "balance": 0,
    "shuffle": False, "repeat": "off", "device": "", "crossfade": 0, "replaygain": True,
    "eq_on": False, "eq_preamp": 0.0, "eq_bands": [0.0] * 10, "eq_presets": {},
    "library": [], "tray": True, "close_to_tray": False, "resume": True, "notify": True,
    "vis": "bars", "vis_big": "bars", "time_left": False, "classic": False, "classic_scale": 2, "classic_plw": 275, "classic_plh": 174,
    "classic_eq": False, "classic_pl": True, "classic_smooth": True,
    "radio_fav": [], "radio_logos": True, "radio_filter": {}, "record_dir": "",
    "lastfm": {"key": "", "secret": "", "session": "", "user": "", "scrobble": True, "radio": False},
    "acoustid": {"app": "", "user": "", "auto": False, "cover": True},
    "flow": False, "hist_id": "", "hist_acc": "", "hist_used": "", "share_up": {}, "q_ts": 0, "hist_dirty": [], "cloud_library": [], "cloud_scan": 0, "lib_src": "all", "go_on": True, "sc_dir": {}, "lib_tag": 0, "home_from": "local_first", "best_seen": "", "home": [], "home_view": "grid", "set_synced": False, "roots_back": [], "lyrics_net": True, "lyrics_size": 100,
    "clouds": [], "dj": {"style": "auto", "beats": 16, "limit": 8, "play": 0, "smart": False, "phones": "", "sharp": True}, "last_index": -1, "last_pos": 0.0,
}
_cfg = None
_lock = threading.RLock()


def portable():
    """Složka pro nastavení vedle AudioForge-…-portable.exe, jinak prázdné."""
    if getattr(sys, "frozen", False) and "portable" in os.path.basename(sys.executable).lower():
        d = os.path.join(os.path.dirname(sys.executable), "AudioForge-data")
        try:
            os.makedirs(d, exist_ok=True)
            if os.access(d, os.W_OK):
                return d
        except OSError:         # třeba CD nebo zamčený disk
            pass
    return ""


def conf_dir():
    if portable():
        return portable()
    if WIN:
        return os.path.join(os.environ.get("APPDATA") or os.path.expanduser(r"~\AppData\Roaming"), "AudioForge")
    return os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"), "audioforge")


def data_dir(*sub):
    if portable():
        d = portable()
    elif WIN:
        d = os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser(r"~\AppData\Local"), "AudioForge")
    else:
        d = os.path.join(os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share"), "audioforge")
    d = os.path.join(d, *sub)
    os.makedirs(d, exist_ok=True)
    return d


def write_json(path, obj, private=False):
    """Zápis přes dočasný soubor, aby pád uprostřed nezničil původní data."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600 if private else 0o644)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def read_json(path, default=None):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def _same_kind(default, v):
    if default is None:
        return True
    if isinstance(default, bool):
        return isinstance(v, bool)
    if isinstance(default, (int, float)):
        return isinstance(v, (int, float)) and not isinstance(v, bool)
    return isinstance(v, type(default))


def cfg():
    global _cfg
    with _lock:
        if _cfg is None:
            _cfg = json.loads(json.dumps(DEFAULTS))
            d = read_json(os.path.join(conf_dir(), "config.json"), {})
            for k, v in (d if isinstance(d, dict) else {}).items():
                if k not in DEFAULTS or not _same_kind(DEFAULTS[k], v):
                    continue        # poškozená hodnota – zůstane výchozí
                if isinstance(DEFAULTS[k], dict):
                    _cfg[k].update(v)
                else:
                    _cfg[k] = v
            if len(_cfg["eq_bands"]) != 10:
                _cfg["eq_bands"] = [0.0] * 10
        return _cfg


def get(key):
    return cfg()[key]


def put(key, value, save_now=True):
    with _lock:
        cfg()[key] = value
        if save_now:
            save()
    if save_now and watch and key in SHARED:
        watch()


SHARED = ("home", "home_view", "lib_tag", "go_on", "lyrics_net", "radio_fav")      # společné s mobilem, viz shared_settings.py
watch = None            # zavolá se po změně společného nastavení uživatelem


def save():
    with _lock:
        # soubor obsahuje i přihlášení k Last.fm, proto jen pro vlastníka
        write_json(os.path.join(conf_dir(), "config.json"), cfg(), private=True)


# --- hesla: systémová klíčenka, jinak soubor čitelný jen pro vlastníka ---

def _secrets_file():
    return os.path.join(conf_dir(), "secrets.json")


def set_secret(name, value):
    try:
        import keyring
        keyring.set_password("audioforge", name, value)
        return "keyring"
    except Exception:  # noqa: BLE001 – klíčenka není nainstalovaná nebo ji uživatel odmítl
        d = read_json(_secrets_file(), {}) or {}
        d[name] = value
        write_json(_secrets_file(), d, private=True)
        return "file"


def get_secret(name):
    d = read_json(_secrets_file(), {}) or {}
    if name in d:
        return d[name]
    try:
        import keyring
        return keyring.get_password("audioforge", name) or ""
    except Exception:  # noqa: BLE001
        return ""


def del_secret(name):
    d = read_json(_secrets_file(), {}) or {}
    if d.pop(name, None) is not None:
        write_json(_secrets_file(), d, private=True)
    try:
        import keyring
        keyring.delete_password("audioforge", name)
    except Exception:  # noqa: BLE001
        pass
