"""Jednoduchá lokalizace: zdrojové texty jsou česky, angličtina ze slovníku EN."""
import os

_lang = "cs"


def detect(pref="auto"):
    if pref in ("cs", "en"):
        return pref
    if os.name == "nt":
        import ctypes
        return "cs" if ctypes.windll.kernel32.GetUserDefaultUILanguage() & 0x3FF in (0x05, 0x1B) else "en"
    for var in ("LC_ALL", "LC_MESSAGES", "LANGUAGE", "LANG"):
        v = os.environ.get(var, "")
        if v:
            return "cs" if v.lower().startswith(("cs", "sk")) else "en"
    return "en"


def set_language(code):
    global _lang
    _lang = code if code in ("cs", "en") else "cs"


def language():
    return _lang


def tr(text):
    return EN.get(text, text) if _lang == "en" else text


try:
    from .i18n_en import EN
except ImportError:
    EN = {}
