"""Zápis poslechu samostatným programem mpris-scrobbler (Linux). K Last.fm se hlásí on, ne AudioForge. Bez Qt."""
import configparser
import os
import shutil
import subprocess

SIGNON, UNIT = "mpris-scrobbler-signon", "mpris-scrobbler.service"


class ScrobError(Exception):
    pass


def installed():
    return os.name != "nt" and bool(shutil.which(SIGNON))


def installable():
    """Balíček je v repozitářích Fedory."""
    return os.name != "nt" and all(map(shutil.which, ("dnf", "pkexec")))


def install():
    r = subprocess.run(["pkexec", "dnf", "install", "-y", "mpris-scrobbler"], capture_output=True, text=True, timeout=900,
                       stdin=subprocess.DEVNULL)
    if r.returncode or not installed():
        raise ScrobError((r.stderr or r.stdout).strip()[-200:])


def _env():
    # služba čte vždy ~/.local/share, tak ať tam zapisuje i přihlášení
    return {**os.environ, "XDG_DATA_HOME": os.path.expanduser("~/.local/share")}


def active():
    """Je přihlášený k Last.fm? Zjišťuje jen, že přihlášení existuje, jeho obsah nikam nepředává."""
    c = configparser.ConfigParser(strict=False, interpolation=None)
    try:
        c.read(os.path.expanduser("~/.local/share/mpris-scrobbler/credentials"), encoding="utf-8")
        s = c["lastfm"]
    except (configparser.Error, KeyError, UnicodeDecodeError):
        return False
    return s.get("enabled", "").strip().lower() in ("1", "true", "enabled") and bool(s.get("session", "").strip())


def _run(*a):
    r = subprocess.run(a, capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL, env=_env())
    if r.returncode:
        raise ScrobError((r.stderr or r.stdout).strip()[-200:])


def login():
    """Otevře prohlížeč s potvrzením přístupu."""
    _run(SIGNON, "token", "lastfm")


def finish():
    _run(SIGNON, "session", "lastfm")
    if not active():
        raise ScrobError("session")
    _run("systemctl", "--user", "enable", UNIT)
    _run("systemctl", "--user", "restart", UNIT)


def logout():
    _run(SIGNON, "disable", "lastfm")
