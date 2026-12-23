#!/usr/bin/env python3
"""AudioForge – přehrávač hudby a internetových rádií.

  audioforge [SOUBOR|SLOŽKA|ADRESA ...]   přehraje
  audioforge --enqueue ...                přidá do playlistu
  audioforge --tags ...                   otevře editor značek ID3
  audioforge --toggle|--next|--prev|--stop   ovládá běžící okno (Linux, přes MPRIS)
"""
import argparse
import os
import sys
import threading

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from audioforge_app.config import VERSION  # noqa: E402


def main():
    ap = argparse.ArgumentParser(prog="audioforge", description="AudioForge – přehrávač hudby a rádií")
    ap.add_argument("paths", nargs="*", help="soubory, složky, playlisty nebo adresy")
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--play", action="store_const", dest="mode", const="play", help="přehrát (výchozí)")
    g.add_argument("--enqueue", action="store_const", dest="mode", const="enqueue", help="přidat do playlistu")
    g.add_argument("--tags", action="store_const", dest="mode", const="tags", help="upravit značky")
    g.add_argument("--identify", action="store_const", dest="mode", const="identify", help="rozpoznat hudbu a doplnit značky")
    for k, m in (("toggle", "PlayPause"), ("next", "Next"), ("prev", "Previous"), ("stop", "Stop")):
        g.add_argument("--" + k, action="store_const", dest="mode", const=m)
    ap.add_argument("--selftest", action="store_true", help=argparse.SUPPRESS)
    ap.add_argument("--version", action="version", version=VERSION)
    a = ap.parse_args()
    mode = a.mode or "play"
    if mode in ("PlayPause", "Next", "Previous", "Stop"):
        from PyQt6.QtCore import QCoreApplication
        from PyQt6.QtDBus import QDBusConnection, QDBusMessage
        _app = QCoreApplication(sys.argv[:1])  # noqa: F841
        QDBusConnection.sessionBus().call(QDBusMessage.createMethodCall(
            "org.mpris.MediaPlayer2.audioforge", "/org/mpris/MediaPlayer2", "org.mpris.MediaPlayer2.Player", mode))
        return 0
    from audioforge_app import i18n, store
    i18n.set_language(i18n.detect(store.get("lang")))
    paths = [p if "://" in p else os.path.abspath(p) for p in a.paths]
    from audioforge_app.ui import main as gui
    r = gui(mode, paths, a.selftest)
    for t in threading.enumerate():         # ukládání nahrávek z rádia
        if t is not threading.current_thread() and not t.daemon:
            t.join(60)
    for f in (sys.stdout, sys.stderr):
        if f:
            f.flush()
    # Všechno je uložené a zastavené. Python by teď rušil okna a zvuk v náhodném pořadí a Qt při tom občas spadlo.
    os._exit(r)


if __name__ == "__main__":
    sys.exit(main())
