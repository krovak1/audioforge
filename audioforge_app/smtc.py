"""Windows: hlášení skladby systému (přehrávací panel, zamykací obrazovka, scrobblery) a multimediální klávesy."""
from PyQt6.QtCore import QObject, QTimer, pyqtSignal


class Smtc(QObject):
    pressed = pyqtSignal(int)       # tlačítka chodí z cizího vlákna

    def __init__(self, win):
        super().__init__(win)
        from winrt.windows.media import (MediaPlaybackStatus, MediaPlaybackType, SystemMediaTransportControlsButton as B)
        from winrt.windows.media.playback import MediaPlayer
        self.pl, self.S, self.kind = win.pl, MediaPlaybackStatus, MediaPlaybackType.MUSIC
        self.player = MediaPlayer()             # jen kvůli ovládání, sám nic nepřehrává
        self.player.command_manager.is_enabled = False
        self.c = c = self.player.system_media_transport_controls
        c.is_play_enabled = c.is_pause_enabled = c.is_stop_enabled = True
        c.is_next_enabled = c.is_previous_enabled = True
        self.acts = {int(B.PLAY): self._play, int(B.PAUSE): self.pl.pause, int(B.STOP): self.pl.stop,
                     int(B.NEXT): self.pl.next, int(B.PREVIOUS): self.pl.prev}
        self.pressed.connect(lambda b: self.acts.get(b, lambda: None)())
        self.token = c.add_button_pressed(lambda _s, a: self.pressed.emit(int(a.button)))
        self.t = QTimer(self)
        self.t.setSingleShot(True)
        self.t.timeout.connect(self._send)
        self.pl.changed.connect(lambda: self.t.start(60))
        self.pl.stateChanged.connect(lambda _s: self.t.start(60))

    def _play(self):
        if self.pl.state in ("paused", "stopped"):
            self.pl.toggle()

    def _send(self):
        st = self.pl.state
        self.c.is_enabled = self.pl.current is not None
        self.c.playback_status = (self.S.PLAYING if st in ("playing", "buffering") else
                                  self.S.PAUSED if st == "paused" else self.S.STOPPED)
        title, artist, album = self.pl.shown()
        d = self.c.display_updater
        d.type = self.kind
        d.music_properties.title, d.music_properties.artist, d.music_properties.album_title = title, artist, album
        d.update()
        self._timeline()

    def _timeline(self):
        from datetime import timedelta
        from winrt.windows.media import SystemMediaTransportControlsTimelineProperties
        t = self.pl.current
        p = SystemMediaTransportControlsTimelineProperties()
        end = timedelta(seconds=t.duration if t and not t.live else 0)
        p.start_time = p.min_seek_time = timedelta(0)
        p.end_time = p.max_seek_time = end
        p.position = min(end, timedelta(seconds=self.pl.position()))
        self.c.update_timeline_properties(p)

    def off(self):
        self.c.remove_button_pressed(self.token)
        self.c.is_enabled = False
        self.player.close()
