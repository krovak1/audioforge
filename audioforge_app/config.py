"""Konstanty aplikace."""
VERSION = "1.4.0"
CHANNEL = ""          # u ostrého vydání nechat prázdné
APP_NAME = "AudioForge"
APP_ID = "audioforge"
REPO = "krovak1/audioforge"
UA = f"AudioForge/{VERSION} ( https://github.com/{REPO} )"

# Klíč aplikace pro Last.fm (https://www.last.fm/api/account/create, vyžaduje předplatné Last.fm Pro).
# Když je vyplníte tady, uživatelé se jen přihlásí a žádný klíč neřeší.
LASTFM_KEY = ""
LASTFM_SECRET = ""

# Klíč aplikace pro rozpoznávání hudby (zdarma pro nekomerční aplikace: https://acoustid.org/new-application).
# Není tajný. Každý uživatel si k němu přidá svůj osobní klíč, ten je od 1. 1. 2027 povinný.
ACOUSTID_KEY = "5tcNxIBiEt"
