"""Ovládání ze systému: MPRIS (panel a multimediální klávesy v KDE/GNOME), na Windows multimediální klávesy."""
import os

from PyQt6.QtCore import QAbstractNativeEventFilter, QMetaType, QObject, QTimer, QUrl, QVariant, pyqtClassInfo, pyqtProperty, pyqtSlot

from . import store

try:
    from PyQt6.QtDBus import QDBusAbstractAdaptor, QDBusConnection, QDBusMessage, QDBusObjectPath
except ImportError:         # Windows
    QDBusAbstractAdaptor = QDBusConnection = None



def _typed(value, kind):
    """D-Bus chce přesné typy (seznam textů, 64bitové číslo), jinak si scrobblery údaje nepřečtou."""
    v = QVariant(value)
    v.convert(QMetaType(kind.value))
    return v


PATH = "/org/mpris/MediaPlayer2"

if QDBusConnection is not None:
    @pyqtClassInfo("D-Bus Interface", "org.mpris.MediaPlayer2")
    class _Root(QDBusAbstractAdaptor):
        def __init__(self, host, win):
            super().__init__(host)
            self.win = win

        @pyqtSlot()
        def Raise(self):
            self.win.show_up()

        @pyqtSlot()
        def Quit(self):
            self.win.quit_app()

        CanQuit = pyqtProperty(bool, lambda s: True)
        CanRaise = pyqtProperty(bool, lambda s: True)
        HasTrackList = pyqtProperty(bool, lambda s: False)
        Identity = pyqtProperty(str, lambda s: "AudioForge")
        DesktopEntry = pyqtProperty(str, lambda s: "audioforge")
        SupportedUriSchemes = pyqtProperty("QStringList", lambda s: ["file", "http", "https"])
        SupportedMimeTypes = pyqtProperty("QStringList", lambda s: ["audio/mpeg", "audio/flac", "audio/ogg", "audio/mp4"])

    @pyqtClassInfo("D-Bus Interface", "org.mpris.MediaPlayer2.Player")
    class _Play(QDBusAbstractAdaptor):
        def __init__(self, host, win):
            super().__init__(host)
            self.win, self.pl = win, win.pl

        @pyqtSlot()
        def Next(self):
            self.pl.next()

        @pyqtSlot()
        def Previous(self):
            self.pl.prev()

        @pyqtSlot()
        def Pause(self):
            self.pl.pause()

        @pyqtSlot()
        def PlayPause(self):
            self.pl.toggle()

        @pyqtSlot()
        def Stop(self):
            self.pl.stop()

        @pyqtSlot()
        def Play(self):
            if self.pl.state in ("paused", "stopped"):
                self.pl.toggle()

        @pyqtSlot("qlonglong")
        def Seek(self, us):
            self.pl.seek(self.pl.position() + us / 1e6)

        @pyqtSlot(QDBusObjectPath, "qlonglong")
        def SetPosition(self, _id, us):
            self.pl.seek(us / 1e6)

        @pyqtSlot(str)
        def OpenUri(self, u):
            self.win.add_paths([QUrl(u).toLocalFile() or u], play=True)

        def status(self):
            return {"playing": "Playing", "buffering": "Playing", "paused": "Paused"}.get(self.pl.state, "Stopped")

        def meta(self):
            t = self.pl.current
            if t is None:
                return {"mpris:trackid": QDBusObjectPath(PATH + "/TrackList/NoTrack")}
            title, artist, album = self.pl.shown()
            m = {"mpris:trackid": QDBusObjectPath("/audioforge/track/" + t.uid), "xesam:title": title,
                 "xesam:album": album, "xesam:url": QUrl.fromLocalFile(t.path).toString() if t.kind == "file" else t.path}
            if artist:
                m["xesam:artist"] = _typed([artist], QMetaType.Type.QStringList)
            if t.duration:
                m["mpris:length"] = _typed(int(t.duration * 1e6), QMetaType.Type.LongLong)
            if self.win.art:
                m["mpris:artUrl"] = QUrl.fromLocalFile(self.win.art).toString()
            return m

        def _setvol(self, v):
            self.win.set_volume(round(max(0.0, min(1.0, v)) * 100))

        PlaybackStatus = pyqtProperty(str, lambda s: s.status())
        Metadata = pyqtProperty("QVariantMap", lambda s: s.meta())
        Volume = pyqtProperty(float, lambda s: store.get("volume") / 100, _setvol)
        Position = pyqtProperty("qlonglong", lambda s: int(s.pl.position() * 1e6))
        Rate = pyqtProperty(float, lambda s: 1.0, lambda s, v: None)
        MinimumRate = pyqtProperty(float, lambda s: 1.0)
        MaximumRate = pyqtProperty(float, lambda s: 1.0)
        CanGoNext = pyqtProperty(bool, lambda s: bool(s.pl.items))
        CanGoPrevious = pyqtProperty(bool, lambda s: bool(s.pl.items))
        CanPlay = pyqtProperty(bool, lambda s: bool(s.pl.items or s.pl.current))
        CanPause = pyqtProperty(bool, lambda s: True)
        CanSeek = pyqtProperty(bool, lambda s: bool(s.pl.current and not s.pl.current.live))
        CanControl = pyqtProperty(bool, lambda s: True)


class Mpris(QObject):
    def __init__(self, win):
        super().__init__(win)
        self.ok = False
        if QDBusConnection is None:
            return
        self.bus = QDBusConnection.sessionBus()
        if not self.bus.isConnected():
            return
        self.root, self.play = _Root(self, win), _Play(self, win)
        self.bus.registerObject(PATH, self, QDBusConnection.RegisterOption.ExportAdaptors)
        self.ok = self.bus.registerService("org.mpris.MediaPlayer2.audioforge") or \
            self.bus.registerService(f"org.mpris.MediaPlayer2.audioforge.instance{os.getpid()}")
        self.t = QTimer(self)
        self.t.setSingleShot(True)
        self.t.timeout.connect(self._send)
        win.pl.changed.connect(self.touch)
        win.pl.stateChanged.connect(lambda _s: self.touch())
        win.pl.listChanged.connect(self.touch)

    def touch(self):
        if self.ok:
            self.t.start(60)

    def _send(self):
        p = self.play
        m = QDBusMessage.createSignal(PATH, "org.freedesktop.DBus.Properties", "PropertiesChanged")
        m.setArguments(["org.mpris.MediaPlayer2.Player",
                        {"PlaybackStatus": p.status(), "Metadata": p.meta(), "CanGoNext": bool(p.pl.items),
                         "CanGoPrevious": bool(p.pl.items), "CanPlay": True,
                         "CanSeek": bool(p.pl.current and not p.pl.current.live)}, []])
        self.bus.send(m)


class WinKeys(QAbstractNativeEventFilter):
    """Multimediální klávesy na Windows fungují, i když je okno na pozadí."""
    KEYS = {1: 0xB3, 2: 0xB0, 3: 0xB1, 4: 0xB2}        # play/pause, další, předchozí, stop

    def __init__(self, win):
        super().__init__()
        self.pl = win.pl
        import ctypes
        self.u = ctypes.windll.user32
        for i, vk in self.KEYS.items():
            self.u.RegisterHotKey(None, i, 0x4000, vk)

    def nativeEventFilter(self, _t, msg):
        import ctypes.wintypes
        m = ctypes.wintypes.MSG.from_address(int(msg))
        if m.message == 0x0312 and m.wParam in self.KEYS:
            {1: self.pl.toggle, 2: self.pl.next, 3: self.pl.prev, 4: self.pl.stop}[m.wParam]()
            return True, 0
        return False, 0

    def off(self):
        for i in self.KEYS:
            self.u.UnregisterHotKey(None, i)
