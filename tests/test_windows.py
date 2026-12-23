"""Windows: AudioForge hlásí skladbu systému a jiný program (scrobbler) si ji přečte."""
from common import run
import asyncio
import os
import sys
import time

if os.name != "nt":
    print("přeskočeno (jen Windows)")
    sys.exit(0)

from PyQt6.QtCore import QObject, pyqtSignal
from PyQt6.QtWidgets import QApplication, QWidget
from audioforge_app.smtc import Smtc
from audioforge_app.tags import Track

app = QApplication([])


class FakePlayer(QObject):
    changed = pyqtSignal()
    stateChanged = pyqtSignal(str)
    state = "playing"
    current = Track(path="x", title="Žlutá", artist="Kovadlina", album="Forge", duration=100)

    def shown(self):
        return "Žlutá", "Kovadlina", "Forge"

    def position(self):
        return 12.0

    def toggle(self):
        self.state = "paused"

    pause = stop = next = prev = toggle


def test_smtc():
    from winrt.windows.media.control import GlobalSystemMediaTransportControlsSessionManager as M
    w = QWidget()
    w.pl = FakePlayer()
    s = Smtc(w)
    w.pl.changed.emit()
    t = time.monotonic()
    while time.monotonic() - t < 3:
        app.processEvents()
        time.sleep(.02)

    async def read():
        m = await M.request_async()
        out = []
        for x in m.get_sessions():
            p = await x.try_get_media_properties_async()
            out.append((p.title, p.artist, p.album_title, int(x.get_playback_info().playback_status)))
        return out
    got = asyncio.run(read())
    print(got)
    assert ("Žlutá", "Kovadlina", "Forge", 4) in got
    s.off()


run(globals())
os._exit(0)
