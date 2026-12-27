"""Hlavní okno AudioForge."""
import json
import os
import sys
import time

from PyQt6.QtCore import QEvent, QLibraryInfo, QSize, Qt, QTimer, QTranslator, pyqtSignal
from PyQt6.QtGui import QGuiApplication, QKeySequence, QShortcut
from PyQt6.QtNetwork import QLocalServer, QLocalSocket
from PyQt6.QtWidgets import (QAbstractButton, QApplication, QFileDialog, QHBoxLayout, QInputDialog, QLineEdit, QMainWindow,
                             QMessageBox, QPushButton, QStackedWidget, QStyleFactory, QSystemTrayIcon, QVBoxLayout, QWidget)

from . import i18n, library, lastfm, player, playlistio, saved_lists, share, skins, soundcloud, store, tags, theme, webdav, workers
from .classic import ClassicWindow
from .config import APP_NAME, CHANNEL, VERSION
from .dialogs import IdentifyDialog, JumpDialog, TagDialog
from .dj_page import DjConsole
from .i18n import tr as _
from .mpris import Mpris, WinKeys
from .pages import (CloudPage, DjPage, EqPage, LastfmPage, LibraryPage, PlaylistPage, SkinsPage, SoundCloudPage, VisPage)
from .home_page import HomePage
from .lyrics_page import LyricsPage
from .radio_page import RadioPage
from .settings_page import SettingsPage
from .tracktable import playlist_dir, styled_menu
from .widgets import ClickSlider, Cover, Lcd, Toast, card, fmt, label, tool

EXTS = "*" + " *".join(sorted(tags.AUDIO_EXT | playlistio.PL_EXT))


class DeckBar(QWidget):
    """Horní přístrojová deska: obal, displej, posuvník a tlačítka."""
    def __init__(self, app):
        super().__init__()
        self.app, self.pl = app, app.pl
        o = QVBoxLayout(self)
        o.setContentsMargins(20, 16, 20, 2)
        v = QVBoxLayout()
        v.setContentsMargins(15, 15, 15, 11)
        v.setSpacing(9)
        h = QHBoxLayout()
        h.setSpacing(14)
        self.cover = Cover(132)
        self.cover.clicked.connect(lambda: app.go("vis"))
        self.lcd = Lcd(self.pl)
        self.lcd.clicked.connect(lambda: app.go("vis"))
        h.addWidget(self.cover)
        h.addWidget(self.lcd, 1)
        v.addLayout(h)
        s = QHBoxLayout()
        s.setSpacing(10)
        self.t1, self.t2 = label("0:00", "Muted"), label("0:00", "Muted")
        for t in (self.t1, self.t2):
            t.setFixedWidth(52)
        self.t1.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.seek = ClickSlider(0, 10000, 0, _("Pozice ve skladbě"))
        self.seek.sliderReleased.connect(self.do_seek)
        s.addWidget(self.t1)
        s.addWidget(self.seek, 1)
        s.addWidget(self.t2)
        v.addLayout(s)
        r = QHBoxLayout()
        r.setSpacing(5)
        self.play = tool("play", _("Přehrát / pozastavit"), self.pl.toggle, 24)
        self.play.setObjectName("Play")
        self.play.setFixedSize(46, 46)
        r.addWidget(tool("prev", _("Předchozí"), self.pl.prev, 22, fill=True))
        r.addWidget(self.play)
        r.addWidget(tool("stop", _("Zastavit"), self.pl.stop, 21, fill=True))
        r.addWidget(tool("next", _("Další"), self.pl.next, 22, fill=True))
        r.addWidget(tool("eject", _("Otevřít soubory"), app.open_files, 21))
        r.addSpacing(6)
        self.shuf = tool("shuffle", _("Náhodně"), self.do_shuffle, 21, True)
        self.rep = tool("repeat", _("Opakovat"), self.do_repeat, 21, True)
        self.dj = tool("disc", "Auto DJ", self.do_dj, 21, True)
        self.eq = tool("eq", _("Ekvalizér"), lambda: app.go("eq"), 21)
        self.love = tool("heart", _("Přidat k oblíbeným"), self.pl.love, 21)
        self.addp = tool("plus", _("Přidat hrající skladbu do playlistu"), self.add_playing, 21)
        self.rec = tool("rec", _("Nahrávat rádio do MP3"), app.toggle_rec, 21)
        self.text = tool("lyrics", _("Text skladby a zpět") + " (T)", app.show_lyrics, 21)
        for w in (self.shuf, self.rep, self.dj, self.eq, self.text, self.love, self.addp, self.rec):
            r.addWidget(w)
        r.addStretch(2)
        self.mute = tool("volume", _("Ztlumit"), self.do_mute, 20)
        self.vol = ClickSlider(0, 100, store.get("volume"), _("Hlasitost"))
        self.vol.setMinimumWidth(64)
        self.vol.setMaximumWidth(150)
        self.vol.valueChanged.connect(self.on_vol)
        self.bal = ClickSlider(-100, 100, store.get("balance"), _("Vyvážení vlevo a vpravo"), center=True)
        self.bal.setMinimumWidth(46)
        self.bal.setMaximumWidth(70)
        self.bal.valueChanged.connect(self.pl.set_balance)
        r.addWidget(self.mute)
        r.addWidget(self.vol, 3)
        r.addSpacing(8)
        r.addWidget(label("L", "Version"))
        r.addWidget(self.bal, 1)
        r.addWidget(label("R", "Version"))
        r.addSpacing(6)
        r.addWidget(tool("window", _("Klasické okno"), app.to_classic, 21))
        v.addLayout(r)
        o.addWidget(card(v, "Deck"))
        self.before_mute = 0
        self.pl.changed.connect(self.refresh)
        self.pl.stateChanged.connect(lambda _s: self.refresh())
        self.pl.loved.connect(lambda _b: self.paint_icons())

    def add_playing(self):
        t = self.pl.current
        if t is None:
            return self.app.toast(_("Teď nic nehraje."))
        styled_menu(self, self.app.save_menu([t])).exec(self.addp.mapToGlobal(self.addp.rect().bottomLeft()))

    def do_seek(self):
        t = self.pl.current
        if t and t.duration:
            self.pl.seek(self.seek.value() / 10000 * t.duration)

    def on_vol(self, v):
        self.pl.set_volume(v)
        self.mute.ic = "volume" if v else "mute"
        self.mute.setIcon(theme.tinted(self.mute.ic, 20))
        self.vol.setToolTip(_("Hlasitost") + f": {v} %")

    def do_mute(self):
        v = self.vol.value()
        self.vol.setValue(0 if v else self.before_mute or 70)
        self.before_mute = v

    def do_shuffle(self):
        store.put("shuffle", not store.get("shuffle"))
        self.pl.reprepare()
        self.paint_icons()

    def do_repeat(self):
        o = ("off", "all", "one")
        n = o[(o.index(store.get("repeat")) + 1) % 3 if store.get("repeat") in o else 0]
        store.put("repeat", n)
        self.pl.reprepare()
        self.pl._fill()
        self.app.toast({"off": _("Neopakovat"), "all": _("Opakovat vše"), "one": _("Opakovat skladbu")}[n])
        self.paint_icons()

    def do_dj(self):
        self.pl.set_dj(not self.pl.dj)
        self.app.toast(_("Auto DJ je zapnutý. Skladby se budou mixovat do rytmu.") if self.pl.dj else _("Auto DJ je vypnutý."))
        self.paint_icons()
        self.app.pages["dj"].refresh()

    def paint_icons(self):
        T = theme.T
        off = theme.mix(T["muted"], T["surface"], .25)

        def put(b, ic, on, col=None, fill=False):
            b.setChecked(on) if b.isCheckable() else None
            b.setIcon(theme.tinted(ic, b.sz, fill=fill) if on else theme.icon(ic, off, b.sz))
        put(self.shuf, "shuffle", store.get("shuffle"))
        rp = store.get("repeat")
        put(self.rep, "repeat1" if rp == "one" else "repeat", rp != "off")
        put(self.dj, "disc", self.pl.dj)
        put(self.eq, "eq", store.get("eq_on"))
        put(self.love, "heart", self.pl.is_loved, fill=self.pl.is_loved)
        self.love.setToolTip(_("Odebrat z oblíbených") if self.pl.is_loved else _("Přidat k oblíbeným"))
        put(self.addp, "plus", False)
        t = self.pl.current
        rec = bool(self.app.pages.get("radio") and self.app.pages["radio"].recs)
        put(self.rec, "rec", rec or bool(t and t.live))
        ic = "pause" if self.pl.state in ("playing", "buffering") else "play"
        self.play.setIcon(theme.icon(ic, theme.on_accent(), 24, 2.4, fill=ic == "play"))

    def refresh(self):
        pl, t = self.pl, self.pl.current
        title, artist, album = pl.shown()
        if t is None:
            self.lcd.set_text("AudioForge", _("Přetáhněte hudbu do okna nebo pusťte rádio"), [])
        else:
            b = []
            if pl.info.get("bitrate"):
                b.append((f"{pl.info['bitrate']} KB/S", True))
            if t.live:
                b.append((_("ŽIVĚ"), pl.state == "playing"))
            elif t.kind == "file":
                b.append((os.path.splitext(t.path)[1][1:].upper(), True))
            else:
                b.append(({"sc": "SOUNDCLOUD", "dav": "CLOUD"}.get(t.kind, "WEB"), True))
            b += [("STEREO", True), ("EQ", store.get("eq_on")), ("DJ", pl.dj)]
            st = {"buffering": _("Načítám…"), "paused": _("Pozastaveno")}.get(pl.state)
            sub = " · ".join(x for x in (st, album, t.year if not t.live else "") if x)
            self.lcd.set_text(f"{artist} – {title}" if artist else title, sub, b)
        self.cover.set(pl.cover, {"radio": "radio", "sc": "waves", "dav": "cloud"}.get(t.kind if t else "", "music"))
        self.paint_icons()

    def step(self):
        t = self.pl.current
        pos = self.pl.position() if self.pl.state != "stopped" else 0
        d = t.duration if t else 0
        self.seek.setEnabled(bool(d) and self.pl.state != "stopped")
        if self.seek.isSliderDown():
            pos = self.seek.value() / 10000 * d
        else:
            self.seek.setValue(int(min(1, pos / d) * 10000) if d else 0)
        self.t1.setText(fmt(pos))
        self.t2.setText(fmt(d) if d else _("živě") if t and t.live else "–:––")


class Pages(QStackedWidget):
    """Nejmenší šířka podle všech stránek (okno neposkakuje), výška jen podle té zobrazené."""
    def minimumSizeHint(self):
        w = max(self.widget(i).minimumSizeHint().width() for i in range(self.count()))
        return QSize(w, self.currentWidget().minimumSizeHint().height())


class MainWindow(QMainWindow):
    call = pyqtSignal(object)       # spustí funkci v hlavním vlákně

    def __init__(self):
        super().__init__()
        self.call.connect(lambda f: f())
        self.pl = player.Player()
        self.art, self.really, self.pages = "", False, {}
        self.setWindowTitle(APP_NAME)
        self.setWindowIcon(theme.app_icon())
        self.setAcceptDrops(True)
        root = QWidget()
        root.setObjectName("Root")
        self.setCentralWidget(root)
        h = QHBoxLayout(root)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(0)
        side = QWidget()
        side.setObjectName("Sidebar")
        side.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        side.setFixedWidth(212)
        sv = QVBoxLayout(side)
        sv.setContentsMargins(13, 18, 13, 12)
        sv.setSpacing(2)
        b = QHBoxLayout()
        lg = label("")
        lg.setPixmap(theme.app_pixmap(38))
        b.addWidget(lg)
        b.addSpacing(6)
        c = QVBoxLayout()
        c.setSpacing(0)
        c.addWidget(label(APP_NAME, "Brand"))
        c.addWidget(label(_("hudba, rádia, mix"), "BrandSub"))
        b.addLayout(c)
        b.addStretch()
        sv.addLayout(b)
        sv.addSpacing(14)
        self.stack = Pages()
        self.nav = {}
        for i, (key, name, ic, cls) in enumerate((
                ("home", _("Domů"), "home", HomePage),
                ("list", _("Playlist"), "list", PlaylistPage), ("lib", _("Knihovna"), "library", LibraryPage),
                ("radio", _("Rádia"), "radio", RadioPage), ("sc", "SoundCloud", "waves", SoundCloudPage),
                ("cloud", _("Cloud"), "cloud", CloudPage), ("dj", "Auto DJ", "disc", DjPage),
                ("mix", _("DJ pult"), "turn", DjConsole), ("eq", _("Ekvalizér"), "eq", EqPage), ("vis", _("Vizualizace"), "eye", VisPage),
                ("text", _("Texty"), "lyrics", LyricsPage),
                ("lastfm", "Last.fm", "scrob", LastfmPage), ("skins", _("Skiny"), "palette", SkinsPage),
                ("set", _("Nastavení"), "settings", SettingsPage))):
            if key == "set":
                sv.addStretch()
            w = QPushButton("  " + name)
            w.setObjectName("Nav")
            w.setCheckable(True)
            w.setIconSize(QSize(25, 25))
            w.setCursor(Qt.CursorShape.PointingHandCursor)
            w.clicked.connect(lambda _c=False, k=key: self.go(k))
            w.ic = ic
            sv.addWidget(w)
            self.nav[key] = w
            self.pages[key] = cls(self)
            self.stack.addWidget(self.pages[key])
            if i < 10:
                w.setToolTip(f"{name}  (Ctrl+{i})")
                QShortcut(QKeySequence(f"Ctrl+{i}"), self).activated.connect(lambda k=key: self.go(k))
        sv.addWidget(label(f"v{VERSION} {CHANNEL}".strip(), "Version"))
        h.addWidget(side)
        r = QVBoxLayout()
        r.setSpacing(0)
        self.deck = DeckBar(self)
        r.addWidget(self.deck)
        r.addWidget(self.stack, 1)
        h.addLayout(r, 1)
        self._toast = Toast(root)
        self.pl.toast.connect(self.toast)
        self.classic = ClassicWindow(self.pl)
        # Styl a barvy se nastavují jen vlastním oknům. Kdyby platily pro celou aplikaci, přebarvily by i systémové
        # dialogy KDE (výběr souborů), které běží uvnitř programu.
        fusion = QStyleFactory.create("Fusion")
        for w in (self, self.classic):
            w.setStyle(fusion)
        self.classic.leave.connect(self.to_modern)
        self.classic.openFiles.connect(self.open_files)
        self.classic.menuAt.connect(self.classic_menu)
        self.classic.dropped.connect(self.add_paths)
        self.classic.closed.connect(self.classic_closed)
        self.classic.setWindowIcon(theme.app_icon())
        self.tray = None
        self.set_skin(store.get("theme"), first=True)
        self.apply_tray()
        self.shortcuts()
        self.go("home")
        self.anim = QTimer(self)
        self.anim.setTimerType(Qt.TimerType.PreciseTimer)
        self.anim.timeout.connect(self.frame)
        self.anim.start(33)
        self.last = time.monotonic()
        self.pl.changed.connect(self.on_change)
        self.mpris = Mpris(self)
        self.keys = None
        if os.name == "nt":
            try:
                from .smtc import Smtc
                self.keys = Smtc(self)
            except Exception:  # noqa: BLE001 – chybí součást Windows, zůstanou aspoň multimediální klávesy
                self.keys = WinKeys(self)
                QApplication.instance().installNativeEventFilter(self.keys)
        g = store.get("geometry")
        if isinstance(g, list) and len(g) == 4 and all(isinstance(x, int) for x in g):
            self.resize(max(900, g[2]), max(600, g[3]))
        else:
            self.resize(1200, 820)
        self.pl.load_queue()
        self.deck.refresh()
        # fronta se ukládá i průběžně, aby ji nesebral výpadek proudu
        self.save_t = QTimer(self)
        self.save_t.setSingleShot(True)
        self.save_t.timeout.connect(self.pl.save_queue)
        self.pl.listChanged.connect(lambda: self.save_t.start(4000))
        self.pl.changed.connect(lambda: self.save_t.start(4000))
        self.cli_buf, self.cli_mode = [], None
        self.cli_t = QTimer(self)
        self.cli_t.setSingleShot(True)
        self.cli_t.timeout.connect(self.cli_flush)
        QTimer.singleShot(2500, lambda: self.pages["lib"].scan(quiet=True))
        if lastfm.logged():
            QTimer.singleShot(4000, self.pl.flush_scrobbles)
        QTimer.singleShot(6000, self.pl.sync_history)
        self.pl.settingsChanged.connect(self.settings_came)
        self.sync_t = QTimer(self)
        self.sync_t.timeout.connect(self.pl.sync_history)
        self.sync_t.start(60_000)       # do cloudu se sáhne nejvýš jednou za pět minut

    def changeEvent(self, e):
        super().changeEvent(e)
        if e.type() == QEvent.Type.ActivationChange and self.isActiveWindow() and hasattr(self, "sync_t"):
            self.pl.sync_history(wait=60)       # třeba se mezitím něco změnilo v mobilu

    def settings_came(self, c):
        """Nastavení převzaté z mobilu, jiného počítače nebo ze zálohy se ukáže hned."""
        p = self.pages
        if "backup" in c:
            self.set_skin(store.get("theme"))
            self.apply_tray()
            p["eq"].fill()
            p["eq"].shown()
            p["lib"].src.setCurrentIndex(max(0, p["lib"].src.findData(store.get("lib_src"))))
            self.toast(_("Nastavení je obnovené ze zálohy. Celé se projeví po novém spuštění."))
        if c & {"backup", "view"}:
            p["home"].show_view()
        if c & {"backup", "home"}:
            p["home"].dirty()
        if "tags" in c:
            p["lib"].tag.setCurrentIndex(store.get("lib_tag"))
            if p["lib"].loaded:
                p["lib"].reload()
        if "radio" in c:
            p["radio"].favs_changed()
        if c & {"backup", "roots"}:
            p["lib"].scan(quiet=True)
        p["set"].refresh()

    # --- vzhled ---
    def set_skin(self, sid, first=False):
        if sid not in [s[0] for s in skins.names()]:
            sid = "dark"
        store.put("theme", sid)
        theme.set_colors(skins.colors(sid))
        self.classic.set_skin(skins.SkinSet(sid))
        self.apply_style()
        if not first and self.pages["skins"].isVisible():
            self.pages["skins"].refresh()

    def paint_colors(self, c):
        theme.set_colors(c)
        self.apply_style()

    def apply_style(self):
        css = theme.stylesheet()
        self.setStyleSheet(css)
        self.classic.setStyleSheet(css)
        for w in self.nav.values():
            w.setIcon(theme.QIcon(theme.tile(w.ic, 25)))
        for b in self.findChildren(QAbstractButton):
            ic = getattr(b, "ic", None)
            if ic and b.objectName() != "Nav":
                b.setIcon(theme.icon(ic, theme.on_accent()) if b.objectName() == "Primary" else
                          theme.icon(ic, "#ffffff") if b.objectName() == "Danger" else
                          theme.tinted(ic, getattr(b, "sz", 20), fill=getattr(b, "fill", False)))
        self.deck.paint_icons()

    def go(self, key):
        if key != "text":
            self.back = key         # sem se vrací z textu
        for k, b in self.nav.items():
            b.setChecked(k == key)
        if key == "home" and self.pages[key].isVisible():
            self.pages[key].back()          # druhé klepnutí zavře otevřené album
        self.deck.setVisible(key != "mix")      # pult má vlastní ovládání a potřebuje místo
        self.stack.setCurrentWidget(self.pages[key])
        self.stack.updateGeometry()
        self.pages[key].shown()

    def toast(self, s):
        if self.classic.isVisible():
            self.classic.say(s)
        else:
            self._toast.show_text(s)

    def frame(self):
        now = time.monotonic()
        dt, self.last = min(.2, now - self.last), now
        if self.classic.isVisible() and not self.classic.isMinimized():
            self.classic.step(dt)
        big = self.pages["vis"].vis
        if big.isVisible():
            big.step(dt)
        self.pages["text"].step(dt)
        if not self.isVisible() or self.isMinimized():
            return
        self.deck.lcd.step(dt)
        self.deck.step()
        if self.pages["dj"].isVisible():
            self.pages["dj"].step()
        if self.pages["mix"].isVisible():
            self.pages["mix"].step()

    # --- přidávání hudby ---
    def open_files(self):
        ps, _f = QFileDialog.getOpenFileNames(self, _("Otevřít hudbu"), store.get("library")[0] if store.get("library") else
                                              os.path.expanduser("~"), _("Hudba a playlisty") + f" ({EXTS})")
        if ps:
            self.add_paths(ps, play=self.pl.state == "stopped")

    def open_folder(self):
        d = QFileDialog.getExistingDirectory(self, _("Přidat složku"), os.path.expanduser("~"))
        if d:
            self.add_paths([d], play=self.pl.state == "stopped")

    def add_url(self):
        u, ok = QInputDialog.getText(self, _("Přidat adresu"), _("Adresa souboru, rádia, playlistu nebo SoundCloudu:"),
                                     text=QGuiApplication.clipboard().text() if playlistio.is_url(QGuiApplication.clipboard().text()) else "")
        if ok and playlistio.is_url(u.strip()):
            self.add_paths([u.strip()], play=self.pl.state == "stopped")

    def add_paths(self, paths, play=False, at=None, replace=False):
        sk = [p for p in paths if p.lower().endswith((".wsz", ".afskin"))]
        if sk:
            self.pages["skins"].install(sk)
        paths = [p for p in paths if p and p not in sk]
        if not paths:
            return

        def done(ts):
            if not ts:
                self.toast(_("Nenašla se žádná hudba."))
            elif replace:
                self.pl.replace(ts)
            else:
                self.pl.add(ts, play, at)

        def fail(e):
            self.toast(_("Chybí modul yt-dlp. Stáhnete ho na stránce SoundCloud.") if isinstance(e, soundcloud.Missing) else str(e)[-250:])
        workers.run(lambda: player.collect(paths), done, fail)

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        self.add_paths([u.toLocalFile() or u.toString() for u in e.mimeData().urls()], play=self.pl.state == "stopped")

    def save_menu(self, ts, name=""):
        """Uložené playlisty, do kterých jde skladby přidat. ts: skladby, nebo funkce, která je najde; name: návrh názvu nového."""
        def put(path=None):
            title = None if path else saved_lists.ask_name(self, _("Nový playlist"), name)
            if path or title:
                if callable(ts):
                    workers.run(ts, lambda l: self.pages["list"].add_to_saved(l, path, title), lambda e: self.toast(str(e)))
                else:
                    self.pages["list"].add_to_saved(ts, path, title)
        return [("plus", _("Nový playlist…"), put)] + [(None, n, lambda p=p: put(p)) for n, p in saved_lists.files()]

    def track_menu(self, ts, pos, where, remove=None):
        if not ts:
            return
        files = [t for t in ts if t.kind == "file"]
        m = []
        if where == "playlist":
            m.append(("play", _("Přehrát"), lambda: self.pl.play(ts[0])))
        else:
            m += [("play", _("Přehrát"), lambda: self.pl.replace(ts)), ("plus", _("Přidat do fronty"), lambda: self.pl.add(ts)),
                  ("next", _("Přehrát jako další"), lambda: self.pl.add(ts, at=self.pl.index() + 1))]
        m.append(("list", _("Přidat do playlistu"), self.save_menu(ts)))
        songs = [t for t in ts if not t.live]
        if songs:
            m.append(("heart", _("Odebrat z oblíbených") if all(share.is_fav(t) for t in songs) else _("Přidat k oblíbeným"), lambda: self.pl.love(songs)))
        m.append(None)
        if any(t.kind == "sc" for t in ts):
            m.append(("save", _("Uložit do složky a do knihovny"), lambda: self.pages["sc"].save(ts)))
        if ts[0].kind in ("file", "dav", "sc"):
            m.append(("turn", _("Do DJ pultu"), [(None, f"Deck {n}", lambda i=i: self.to_deck(i, ts[0])) for i, n in enumerate("AB")]))
        if files:
            m += [("edit", _("Upravit značky (ID3)…"), lambda: self.edit_tags(files)),
                  ("search", _("Rozpoznat a doplnit značky…"), lambda: self.identify(files)),
                  ("folder", _("Otevřít složku"), lambda: open_folder_of(files[0].path))]
        if where == "playlist":
            m += [None, ("x", _("Odebrat z fronty"), lambda: self.pl.remove(ts))]
        if remove:
            m += [None, ("x", _("Odebrat z playlistu"), remove)]
        styled_menu(self, m).exec(pos)

    def to_deck(self, i, t):
        self.go("mix")
        self.pages["mix"].load(i, t)

    def edit_tags(self, ts):
        d = TagDialog(self, ts)
        if d.exec():
            self.tags_changed(d.done_paths)

    def identify(self, ts):
        d = IdentifyDialog(self, ts[:500])
        if not d.exec():
            return
        self.tags_changed(d.done_paths)
        if not d.done_paths:
            self.toast(_("V souborech už to tak je, nebylo co měnit."))

        def covers():
            from . import identify
            ok = []
            for p, rg in d.covers:
                if self.pages["lib"].stop:
                    break
                try:
                    if identify.add_cover(p, rg):
                        ok.append(p)
                except Exception:  # noqa: BLE001 – bez obalu se dá žít
                    pass
            library.refresh(ok)
            return ok
        if d.covers:
            workers.run(covers, lambda ok: self.tags_changed(ok, _("Doplněno obalů: {n}")), pool="identify-auto")

    def tags_changed(self, paths, text=None):
        """Přečte znovu značky změněných souborů všude, kde se ukazují."""
        if paths:
            ch = set(paths)
            for t in self.pl.items:
                if t.path in ch:
                    t.tagged = False
                    for k in tags.FIELDS:
                        setattr(t, k, type(getattr(t, k))())
            self.pl.fill_tags(self.pl.items)
            if self.pl.current and self.pl.current.path in ch:
                self.pl._load_cover(self.pl.current)
            if self.pages["lib"].loaded:
                self.pages["lib"].reload()
            self.pages["home"].dirty()
            self.toast((text or _("Značky uloženy: {n}")).format(n=len(ch)))

    def dj_sort(self):
        self.toast(_("Zjišťuju tempo a tóninu skladeb…"))
        self.pl.dj_sort(lambda: self.toast(_("Playlist je srovnaný podle tempa a tóniny.")))

    def toggle_rec(self):
        r, t = self.pages["radio"], self.pl.current
        if t is None or not t.live:
            self.go("radio")
            self.toast(_("Pusťte stanici, nebo na ni klikněte pravým a zvolte Nahrávat do MP3."))
        elif t.path in r.recs:
            r.stop_rec(t.path)
        else:
            r.record(r.find(t.path) or {"id": "", "name": t.title, "url": t.path, "tags": "", "logo": t.cover, "bitrate": 128})

    def update_rec(self):
        self.deck.paint_icons()

    def set_volume(self, v):
        self.deck.vol.setValue(v)

    # --- změna skladby ---
    def on_change(self):
        title, artist, _al = self.pl.shown()
        s = f"{artist} – {title}" if artist else title
        self.setWindowTitle(f"{s} – {APP_NAME}" if s else APP_NAME)
        self.classic.setWindowTitle(self.windowTitle())
        if self.pl.cover:
            self.art = os.path.join(store.data_dir(), "cover.img")
            try:
                with open(self.art, "wb") as f:
                    f.write(self.pl.cover)
            except OSError:
                self.art = ""
        else:
            self.art = ""
        if self.tray:
            self.tray.setToolTip(s or APP_NAME)
            if store.get("notify") and s and s != getattr(self, "told", "") and self.pl.state != "stopped" \
                    and not self.isActiveWindow() and not self.classic.isActiveWindow() \
                    and (not self.isVisible() or self.isMinimized()) and not self.classic.isVisible():
                self.told = s
                self.tray.showMessage(title, artist or APP_NAME, theme.app_icon(), 4000)

    # --- klasické okno, lišta, ukončení ---
    def to_classic(self):
        store.put("classic", True)
        self.classic.relayout()
        self.classic.show()
        self.hide()

    def to_modern(self):
        store.put("classic", False)
        self.show()
        self.deck.vol.setValue(store.get("volume"))
        self.deck.bal.setValue(store.get("balance"))
        self.deck.refresh()
        self.classic.hide()
        self.raise_()

    def classic_closed(self):
        if not self.isVisible() and not self.really:
            self.quit_app()

    def classic_menu(self, pos):
        def eq(v):
            store.put("eq_bands", [float(x) for x in v], False)
            store.put("eq_on", any(v))
            self.pl.apply_eq()
        from .dsp import PRESETS
        saved = [(None, f[:-5], lambda f=f: self.pl.replace(playlistio.load(os.path.join(playlist_dir(), f))))
                 for f in sorted(os.listdir(playlist_dir())) if f.endswith(".m3u8")]
        favs = [(None, s["name"], lambda s=s: self.pages["radio"].activate({"s": s})) for s in store.get("radio_fav")[:30]]
        styled_menu(self.classic, [
            ("eject", _("Otevřít soubory"), self.open_files), ("folder", _("Přidat složku"), self.open_folder),
            ("search", _("Skočit na skladbu"), self.jump), None] + ([("list", _("Uložené playlisty"), saved)] if saved else [])
            + ([("radio", _("Oblíbená rádia"), favs)] if favs else [])
            + [("palette", _("Skiny"), [(None, _(n) if k == "builtin" else n, lambda s=s: self.set_skin(s)) for s, n, k in skins.names()]),
               ("eq", _("Předvolba"), [(None, _(n), lambda v=v: eq(v)) for n, v in PRESETS.items()]), None,
               ("window", _("Moderní okno"), self.to_modern), ("power", _("Ukončit"), self.quit_app)]).exec(pos)

    def apply_tray(self):
        if store.get("tray") and QSystemTrayIcon.isSystemTrayAvailable():
            if self.tray is None:
                self.tray = QSystemTrayIcon(theme.app_icon(), self)
                self.tray_menu = styled_menu(self, [
                    ("play", _("Přehrát / pozastavit"), self.pl.toggle), ("next", _("Další"), self.pl.next),
                    ("prev", _("Předchozí"), self.pl.prev), ("stop", _("Zastavit"), self.pl.stop), None,
                    ("window", _("Otevřít AudioForge"), self.show_up), ("power", _("Ukončit"), self.quit_app)])
                self.tray.setContextMenu(self.tray_menu)
                self.tray.activated.connect(self.tray_click)
                self.tray.setToolTip(APP_NAME)
            self.tray.show()
        elif self.tray:
            self.tray.hide()
            self.tray = None

    def tray_click(self, why):
        if why == QSystemTrayIcon.ActivationReason.MiddleClick:
            self.pl.toggle()
        elif why == QSystemTrayIcon.ActivationReason.Trigger:
            w = self.classic if store.get("classic") else self
            w.hide() if w.isVisible() and w.isActiveWindow() else self.show_up()

    def show_up(self):
        w = self.classic if store.get("classic") else self
        w.showNormal() if w.isMinimized() else w.show()
        w.raise_()
        w.activateWindow()

    def closeEvent(self, e):
        if not self.really and store.get("close_to_tray") and self.tray:
            e.ignore()
            self.hide()
            return
        r = self.pages["radio"].recs
        if self.pages["mix"].mix.rec:
            self.pages["mix"].toggle_rec()
        if r and not self.really and QMessageBox.question(self, APP_NAME, _("Zrovna se nahrává rádio. Opravdu skončit?")) \
                != QMessageBox.StandardButton.Yes:
            e.ignore()
            return
        e.accept()
        self.really = True
        self.shutdown()

    def quit_app(self):
        self.really = True
        if self.isVisible():
            self.close()
        else:
            self.shutdown()

    def shutdown(self):
        if getattr(self, "down", False):
            return
        self.down = True
        self.anim.stop()
        self.save_t.stop()
        store.put("geometry", [self.x(), self.y(), self.width(), self.height()], False)
        self.hide()
        self.classic.hide()
        for r in list(self.pages["radio"].recs.values()):
            r.stop()
        self.pages["lib"].stop = self.pages["lib"].cloud_stop = True
        if self.keys:
            self.keys.off()
        self.pl.quit()
        QApplication.quit()

    # --- klávesy ---
    def shortcuts(self):
        d = self.deck

        def key(k, fn, wins=(self, self.classic)):
            for w in wins:
                s = QShortcut(QKeySequence(k), w)
                s.activated.connect(lambda fn=fn: self._key(fn))
        for k, fn in (("Z", self.pl.prev), ("X", lambda: self.pl.play()), ("C", self.pl.toggle), ("V", self.pl.stop), ("B", self.pl.next),
                      ("Space", self.pl.toggle), ("J", self.jump), ("L", self.open_files), ("S", d.do_shuffle), ("R", d.do_repeat),
                      ("M", self.pl.mix_now), ("Left", lambda: self.pl.seek(self.pl.position() - 5)),
                      ("Right", lambda: self.pl.seek(self.pl.position() + 5)),
                      ("+", lambda: d.vol.setValue(store.get("volume") + 4)), ("-", lambda: d.vol.setValue(store.get("volume") - 4)),
                      ("T", self.show_lyrics), ("F11", lambda: self.pages["vis"].full())):
            key(k, fn)
        QShortcut(QKeySequence("Ctrl+W"), self).activated.connect(self.to_classic)
        QShortcut(QKeySequence("Ctrl+W"), self.classic).activated.connect(self.to_modern)
        QShortcut(QKeySequence("Ctrl+Q"), self).activated.connect(self.quit_app)
        for k, fn in ((Qt.Key.Key_MediaTogglePlayPause, self.pl.toggle), (Qt.Key.Key_MediaPlay, self.pl.toggle),
                      (Qt.Key.Key_MediaNext, self.pl.next), (Qt.Key.Key_MediaPrevious, self.pl.prev), (Qt.Key.Key_MediaStop, self.pl.stop)):
            if os.name != "nt" and not QGuiApplication.platformName().startswith("wayland"):
                QShortcut(QKeySequence(k), self).activated.connect(fn)

    def _key(self, fn):
        # na DJ pultu by mezerník a spol. pustily běžný přehrávač do setu
        if not isinstance(QApplication.focusWidget(), QLineEdit) and not self.pages["mix"].isVisible():
            fn()

    def show_lyrics(self):
        if self.classic.isVisible():
            self.to_modern()
            self.go("text")
        else:
            self.go(self.back if self.pages["text"].isVisible() else "text")

    def jump(self):
        JumpDialog(self if self.isVisible() else self.classic, self.pl).exec()

    # --- volání z nabídky v Dolphinu a Průzkumníku ---
    def command(self, mode, paths):
        """Průzkumník spustí program zvlášť pro každý označený soubor, proto se chvilku sbírají."""
        if not paths:
            return self.show_up()
        if self.cli_mode not in (None, mode):
            self.cli_flush()
        self.cli_mode = mode
        self.cli_buf += paths
        self.cli_t.start(350)
        return None

    def cli_flush(self):
        self.cli_t.stop()
        ps, mode = self.cli_buf, self.cli_mode
        self.cli_buf, self.cli_mode = [], None
        if not ps:
            return
        ps = sorted(dict.fromkeys(ps), key=str.lower) if len(ps) > 1 else ps
        if mode in ("tags", "identify"):
            def done(ts):
                ts = [t for t in ts if t.kind == "file"][:2000]
                if ts:
                    self.show_up()
                    self.edit_tags(ts) if mode == "tags" else self.identify(ts)

            def job():
                return [tags.read(t.path) if t.kind == "file" else t for t in player.collect(ps)]
            workers.run(job, done)
        elif mode == "enqueue":
            self.add_paths(ps, play=self.pl.state == "stopped")
        else:
            self.add_paths(ps, replace=True)
            self.show_up()


def open_folder_of(path):
    import subprocess
    if os.name == "nt":
        subprocess.Popen(f'explorer /select,"{os.path.normpath(path)}"')
        return
    from PyQt6.QtCore import QUrl
    from PyQt6.QtGui import QDesktopServices
    try:
        from PyQt6.QtDBus import QDBusConnection, QDBusMessage
        m = QDBusMessage.createMethodCall("org.freedesktop.FileManager1", "/org/freedesktop/FileManager1",
                                          "org.freedesktop.FileManager1", "ShowItems")
        m.setArguments([[QUrl.fromLocalFile(path).toString()], ""])
        if QDBusConnection.sessionBus().call(m, timeout=2500).type() != QDBusMessage.MessageType.ErrorMessage:
            return
    except (ImportError, TypeError):
        pass
    QDesktopServices.openUrl(QUrl.fromLocalFile(os.path.dirname(path)))


def server_name():
    return "audioforge-" + (os.environ.get("USERNAME", "") if os.name == "nt" else str(os.getuid()))


def hand_over(mode, paths):
    """Běžící okno převezme soubory; vrací True, když nějaké běží."""
    s = QLocalSocket()
    s.connectToServer(server_name())
    if not s.waitForConnected(400):
        return False
    s.write(json.dumps([mode, paths]).encode() + b"\n")
    s.flush()
    s.waitForBytesWritten(1000)
    s.disconnectFromServer()
    return True


_alive = []         # okno a zvuk musí přežít až do konce procesu, viz konec audioforge.py


def main(mode, paths, selftest=False):
    if os.name == "nt":
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("krovak1.AudioForge")
    QGuiApplication.setDesktopFileName("audioforge")
    app = QApplication(sys.argv[:1])
    app.setApplicationName(APP_NAME)
    app.setQuitOnLastWindowClosed(False)
    if not selftest and hand_over(mode, paths):
        return 0
    if i18n.language() == "cs":
        tr = QTranslator(app)
        if tr.load("qtbase_cs", QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)):
            app.installTranslator(tr)
    library.connect().close()
    w = MainWindow()
    srv = QLocalServer(app)
    _alive.extend((app, w, srv))
    srv.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)

    def incoming():
        while c := srv.nextPendingConnection():
            def read(c=c):
                if c.canReadLine():
                    try:
                        m, ps = json.loads(bytes(c.readLine()).decode())
                        w.command(str(m), [str(p) for p in ps])
                    except (ValueError, TypeError):
                        pass
            c.readyRead.connect(read)
            c.disconnected.connect(c.deleteLater)
            read()
    srv.newConnection.connect(incoming)
    if not selftest and not srv.listen(server_name()):
        QLocalServer.removeServer(server_name())
        srv.listen(server_name())
    if store.get("classic"):
        w.to_classic()
    else:
        w.show()
    if paths:
        w.command(mode, paths)
    elif not selftest:
        def resume():
            if store.get("resume") and w.pl.current and w.pl.state == "stopped" and store.get("last_pos") > 0:
                w.pl.play(w.pl.current, max(0.0, store.get("last_pos") - 1))
                w.pl.engine.pause(True)

        def unlocked():
            t = w.pl.current
            if t and t.kind == "dav":       # dokud je klíčenka zamčená, přehrávač by se serveru nedočkal
                if store.get("resume") and w.pl.state == "stopped" and not w.pl.resume_at:
                    w.pl.resume_at = store.get("last_pos")      # aby místo mezitím nepřepsalo průběžné ukládání
                workers.run(lambda: webdav.unlock(t.path), lambda _r: w.pl.current is t and resume(), lambda _e: None)
            else:
                resume()
        w.pl.pull_queue(unlocked, 4000)       # nejdřív se podívat, jestli se mezitím nehrálo v mobilu
        app.applicationStateChanged.connect(lambda s: s == Qt.ApplicationState.ApplicationActive and w.pl.pull_queue())
    if not selftest:
        return app.exec()
    return run_selftest(app, w)


def run_selftest(app, w):
    """Ověří nainstalovaný balíček: moduly, ffmpeg a skutečné přehrání tónu. Návratový kód 0 = v pořádku."""
    import subprocess
    import tempfile
    from . import identify
    from .streams import NOWIN, ffmpeg
    bad = []
    sys.excepthook = lambda t, e, _tb: bad.append(f"{t.__name__}: {e}")
    d = tempfile.mkdtemp()
    f = os.path.join(d, "ton.flac")
    r = subprocess.run([ffmpeg() or "ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "sine=440:duration=5", f],
                       capture_output=True, **NOWIN)
    if r.returncode:
        bad.append("ffmpeg: " + r.stderr.decode("utf-8", "replace"))
    if os.name == "nt" and isinstance(w.keys, WinKeys):
        bad.append("SMTC: nejde načíst")
    for k in w.pages:
        w.go(k)
    w.pl.play(tags.read(f))

    end = time.monotonic() + 15         # první spuštění po instalaci bývá pomalé
    sound = "umí"
    try:
        identify.fingerprint(f)
    except Exception:  # noqa: BLE001
        sound = "neumí"
        if os.name == "nt":             # tady je fpcalc součástí balíčku
            bad.append("otisk zvuku nejde vytvořit")

    def check():
        if not (w.pl.state == "playing" and w.pl.position() >= .3):
            if time.monotonic() < end and w.pl.state == "playing":
                QTimer.singleShot(200, check)
                return
            bad.append(f"nehraje: {w.pl.state} {w.pl.position():.2f}")
        w.quit_app()
    QTimer.singleShot(1500, check)
    app.exec()
    with open(os.environ.get("AUDIOFORGE_SELFTEST_LOG", os.devnull), "w", encoding="utf-8") as h:
        h.write("\n".join(bad) + f"\nyt-dlp {soundcloud.version() or 'chybí'}\notisk zvuku: {sound}\n")
    if bad and sys.stderr:
        print("\n".join(bad), file=sys.stderr)
    return 3 if bad else 0
