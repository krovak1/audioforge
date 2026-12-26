"""Stránky: Playlist, Knihovna, Cloud, SoundCloud, Auto DJ, Ekvalizér, Vizualizace, Last.fm, Skiny."""
import os
import threading
import time
import webbrowser

from PyQt6.QtCore import QTimer, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QPainter, QPixmap
from PyQt6.QtWidgets import (QCheckBox, QComboBox, QFileDialog, QGridLayout, QHBoxLayout, QInputDialog, QLineEdit,
                             QListWidget, QListWidgetItem, QMessageBox, QScrollArea, QSplitter, QStackedWidget, QTabBar, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from . import autodj, dsp, lastfm, library, mscrob, playlistio, sc_save, share, skins, soundcloud, store, theme, webdav, workers
from .cloud_pick import CloudPick
from .dialogs import CloudDialog, SkinDialog
from .djwidgets import MixBar, Platter
from .i18n import tr as _
from .recorder import safe_name, unique
from .saved_lists import FAV, SavedLists
from .tags import Track
from .tracktable import TrackTable, playlist_dir, sort_key, styled_menu
from .widgets import (BigVis, DeckView, EqSlider, Flow, RowList, button, card, fmt, label, tool)


class Page(QWidget):
    ICON = "music"

    def __init__(self, app, title, sub=""):
        super().__init__()
        self.app, self.pl = app, app.pl
        self.v = QVBoxLayout(self)
        self.v.setContentsMargins(24, 12, 24, 16)
        self.v.setSpacing(11)
        h = QHBoxLayout()
        h.setSpacing(12)
        self.h1 = label(title, "H1")
        h.addWidget(self.h1)
        self.sub = label(sub, "Muted")
        h.addWidget(self.sub, 0, Qt.AlignmentFlag.AlignBottom)
        h.addStretch()
        self.head = h
        self.v.addLayout(h)

    def shown(self):
        pass


def search_box(hint, fn, delay=250):
    e = QLineEdit()
    e.setPlaceholderText(hint)
    e.setClearButtonEnabled(True)
    e.setMinimumWidth(220)
    t = QTimer(e)
    t.setSingleShot(True)
    t.timeout.connect(fn)
    e.textChanged.connect(lambda _s: t.start(delay))
    e.returnPressed.connect(lambda: (t.stop(), fn()))
    return e


def ask(parent, text):
    return QMessageBox.question(parent, "AudioForge", text) == QMessageBox.StandardButton.Yes


class PlaylistPage(Page):
    def __init__(self, app):
        super().__init__(app, _("Playlist"))
        self.share_t = QTimer(self)
        self.share_t.setSingleShot(True)
        self.share_t.timeout.connect(lambda: self.pl.sync_history(True))
        self.pl.listsChanged.connect(lambda: self.load_saved(self.saved.currentText(), False))
        self.pl.favs.connect(lambda: self.load_saved(self.saved.currentText(), False))
        self.saved = QComboBox()
        self.saved.setMinimumWidth(190)
        self.saved.activated.connect(self.open_saved)
        self.head.addWidget(self.saved)
        self.head.addWidget(button(_("Uložit"), "save", self.save_as, tip=_("Uložit jako playlist")))
        self.q = search_box(_("Hledat v playlistu"), self.refresh, 120)
        self.q.setMinimumWidth(120)
        self.v.addLayout(self._bar())
        self.table = TrackTable(["n", "title", "artist", "album", "duration"], drag=True)
        self.table.empty = _("Přetáhněte sem hudbu nebo složky, případně klikněte na Přidat soubory.")
        self.table.play.connect(self.pl.play)
        self.table.delete.connect(self.pl.remove)
        self.table.menu.connect(lambda ts, p: app.track_menu(ts, p, "playlist"))
        self.table.m.moved.connect(self.move)
        self.table.m.dropped.connect(lambda ps, at: app.add_paths(ps, at=at))
        self.table.horizontalHeader().setSectionsClickable(True)
        self.table.horizontalHeader().sectionClicked.connect(self.head_sort)
        self.asc = {}
        self.v.addWidget(self.table, 1)
        self.pl.listChanged.connect(self.refresh)
        self.pl.changed.connect(lambda: self.table.m.set_now(self.pl.current))
        self.load_saved()
        self.refresh()

    def _bar(self):
        a = self.app
        more = button(_("Další"), "menu")
        more.clicked.connect(lambda: styled_menu(self, [
            ("link", _("Přidat adresu…"), a.add_url),
            ("folder", _("Otevřít playlist (M3U, PLS)…"), self.open_file),
            ("export", _("Exportovat do souboru…"), self.export),
            None,
            ("list", _("Seřadit"), [(None, _("Podle názvu"), lambda: self.sort("title")),
                                    (None, _("Podle interpreta"), lambda: self.sort("artist")),
                                    (None, _("Podle alba"), lambda: self.sort("album")),
                                    (None, _("Podle délky"), lambda: self.sort("duration")),
                                    (None, _("Podle umístění"), lambda: self.sort("path")),
                                    (None, _("Zamíchat"), self.mix), (None, _("Obrátit pořadí"), self.flip)]),
            ("disc", _("Srovnat podle tempa a tóniny"), a.dj_sort),
            ("x", _("Odebrat chybějící soubory"), self.missing),
            ("x", _("Odebrat duplicity"), self.dups),
            None,
            ("trash", _("Smazat uložený playlist"), self.del_saved)]).exec(more.mapToGlobal(more.rect().bottomLeft())))
        self.stat = self.sub
        return Flow(button(_("Přidat soubory"), "plus", a.open_files, "Primary"), button(_("Přidat složku"), "folder", a.open_folder),
                    button(_("Vyčistit"), "trash", self.clear), more, self.q, stretch=False)

    def shown(self):
        self.table.show_track(self.pl.current)

    def refresh(self):
        w = library.fold(self.q.text()).split()
        rows = [t for t in self.pl.items if not w or all(x in library.fold(f"{t.label()} {t.album}") for x in w)]
        self.table.m.now = self.pl.current
        self.table.set(list(rows))
        n = len(self.pl.items)
        self.stat.setText(f"{n} {plural(n)} · {fmt(self.pl.total())}" if n else "")

    def move(self, rows, at):
        if self.q.text():
            return
        items = self.pl.items
        ch = [items[r] for r in rows if r < len(items)]
        pick = set(rows)
        self.pl.reorder([t for i, t in enumerate(items[:at]) if i not in pick] + ch
                        + [t for i, t in enumerate(items[at:], at) if i not in pick])

    def head_sort(self, i):
        c = self.table.m.cols[i]
        if c != "n":
            self.asc[c] = not self.asc.get(c, False)
            self.sort(c, not self.asc[c])

    def sort(self, key, rev=False):
        self.pl.reorder(sorted(self.pl.items, key=sort_key(key), reverse=rev))

    def mix(self):
        import random
        self.pl.reorder(random.sample(self.pl.items, len(self.pl.items)))

    def flip(self):
        self.pl.reorder(self.pl.items[::-1])

    def missing(self):
        self.pl.remove([t for t in self.pl.items if t.kind == "file" and not os.path.exists(t.path)])

    def dups(self):
        seen, bad = set(), []
        for t in self.pl.items:
            (bad.append(t) if t.path in seen else seen.add(t.path))
        self.pl.remove(bad)
        self.app.toast(_("Odebráno duplicit: {n}").format(n=len(bad)))

    def clear(self):
        if self.pl.items and (len(self.pl.items) < 5 or ask(self, _("Vyprázdnit celý playlist?"))):
            self.pl.replace([], play=False)

    # uložené playlisty
    def load_saved(self, pick=None, sync=True):
        if sync:
            self.share_t.start(5000)        # společné playlisty s mobilem
        self.app.pages["home"].dirty()
        self.saved.clear()
        self.saved.addItem(_("Uložené playlisty"))
        if share.favs().list():
            self.saved.addItem("♥ " + _("Oblíbené"), FAV)
        for f in sorted(os.listdir(playlist_dir()), key=str.lower):
            if f.lower().endswith(".m3u8"):
                self.saved.addItem(f[:-5], os.path.join(playlist_dir(), f))
        self.saved.setCurrentIndex(max(0, self.saved.findText(pick or "")))

    def open_saved(self, i):
        p = self.saved.itemData(i)
        if p == FAV:
            workers.run(lambda: share.fav_tracks()[0], lambda ts: self.pl.replace(ts, play=False))
        elif p:
            self.pl.replace(playlistio.load(p), play=False)

    def save_as(self):
        if not self.pl.items:
            return
        cur = self.saved.currentText() if self.saved.currentIndex() > 0 and self.saved.currentData() != FAV else ""
        n, ok = QInputDialog.getText(self, _("Uložit playlist"), _("Název playlistu:"), text=cur)
        n = safe_name(n) if n.strip() else ""
        if ok and n:
            p = os.path.join(playlist_dir(), n + ".m3u8")
            if n != cur and os.path.exists(p) and not ask(self, _("Playlist „{n}“ už existuje. Přepsat?").format(n=n)):
                return
            playlistio.save(p, self.pl.items, relative=False)
            self.load_saved(n)
            self.pl.savedChanged.emit(p)
            self.app.toast(_("Playlist „{n}“ je uložený.").format(n=n))

    def add_to_saved(self, tracks, path=None, name=None):
        """Přidá skladby do uloženého playlistu, nebo z nich založí nový."""
        if path is None:
            n = name
            if not n:
                n, ok = QInputDialog.getText(self, _("Nový playlist"), _("Název playlistu:"))
                if not ok or not n.strip():
                    return
            path = unique(os.path.join(playlist_dir(), safe_name(n) + ".m3u8"))
        old = playlistio.load(path) if os.path.exists(path) else []
        playlistio.save(path, old + tracks, relative=False)
        self.load_saved()
        self.pl.savedChanged.emit(path)
        self.app.toast(_("Přidáno do playlistu „{n}“, skladeb: {k}").format(n=os.path.basename(path)[:-5], k=len(tracks)))

    def del_saved(self):
        p = self.saved.currentData()
        if p == FAV:
            self.app.toast(_("Oblíbené se skládají ze srdíček. Skladbu odeberete klepnutím na srdíčko."))
        elif p and ask(self, _("Smazat uložený playlist „{n}“? Hudba zůstane.").format(n=self.saved.currentText())):
            playlistio.calm(os.remove, p)
            self.load_saved()
            self.pl.savedChanged.emit("")
        elif not p:
            self.app.toast(_("Nejdřív vyberte uložený playlist vpravo nahoře."))

    def open_file(self):
        p, _f = QFileDialog.getOpenFileName(self, _("Otevřít playlist"), "", "Playlist (*.m3u *.m3u8 *.pls)")
        if p:
            self.app.add_paths([p])

    def export(self):
        p, _f = QFileDialog.getSaveFileName(self, _("Exportovat playlist"), "playlist.m3u8", "M3U8 (*.m3u8);;M3U (*.m3u);;PLS (*.pls)")
        if p:
            playlistio.save(p if os.path.splitext(p)[1] else p + ".m3u8", self.pl.items)


def plural(n):
    return _("skladba") if n == 1 else _("skladby") if n < 5 else _("skladeb")


class LibraryPage(Page):
    ORDER = [("artist", "Interpret a album"), ("title", "Název"), ("added", "Naposledy přidané"),
             ("plays", "Nejhranější"), ("year", "Nejnovější rok")]

    def __init__(self, app):
        super().__init__(app, _("Knihovna"))
        self.stop, self.busy, self.gen, self.tried = False, False, 0, set()
        self.q = search_box(_("Hledat interpreta, album, skladbu…"), self.reload)
        self.genre, self.order = QComboBox(), QComboBox()
        self.genre.setMinimumWidth(150)
        self.q.setMinimumWidth(170)
        for k, n in self.ORDER:
            self.order.addItem(_(n), k)
        self.genre.activated.connect(lambda _i: self.reload())
        self.order.activated.connect(lambda _i: self.load_tracks())
        # stejná hudba bývá v počítači i v cloudu: „Vše“ ukáže každou skladbu jednou
        self.src = QComboBox()
        for k, n in (("all", "Vše"), ("local", "Počítač"), ("cloud", "Cloud")):
            self.src.addItem(_(n), k)
        self.src.setCurrentIndex(max(0, self.src.findData(store.get("lib_src"))))
        self.src.setToolTip(_("Skladba, která je v počítači i v cloudu, se ve „Vše“ ukáže jen jednou."))
        self.src.activated.connect(lambda _i: (store.put("lib_src", self.src.currentData()), self.reload()))
        self.tag = QComboBox()
        for k, n in enumerate(("Všechny skladby", "Jen s ID3 tagy", "Jen bez ID3 tagů")):
            self.tag.addItem(_(n), k)
        self.tag.setCurrentIndex(max(0, self.tag.findData(store.get("lib_tag"))))
        self.tag.setToolTip(_("S ID3 tagy znamená, že má soubor vyplněného interpreta i název."))
        self.tag.activated.connect(lambda _i: (store.put("lib_tag", self.tag.currentData()), self.reload()))
        self.cloud_busy, self.cloud_again, self.cloud_stop = False, False, False
        self.scanb = button(_("Aktualizovat"), "update", self.scan)
        self.idb = button(_("Rozpoznat"), "search", self.identify, tip=_("Doplní značky skladbám, kterým chybí interpret nebo název"))
        self.toplist = button(_("Do playlistu"), "plus", self.shown_to_list, tip=_("Uloží vybrané skladby, nebo všechno, co je právě v tabulce, do playlistu"))
        self.head.addWidget(self.toplist)
        self.head.addSpacing(6)
        self.head.addWidget(self.idb)
        self.v.addLayout(Flow(button(_("Přidat složku"), "folder", self.add_menu, "Primary"), self.scanb,
                              button(_("Zdroje hudby"), "list", self.roots, tip=_("Které složky z počítače a z cloudu v knihovně jsou")), None, self.src, self.genre, self.order, stretch=False))
        h = QHBoxLayout()
        h.setSpacing(8)
        self.tabs = QTabBar()
        self.tabs.setDrawBase(False)
        self.tabs.setExpanding(False)
        for n in ("Interpreti", "Složky", "Playlisty"):
            self.tabs.addTab(_(n))
        self.tabs.currentChanged.connect(self.switch)
        h.addWidget(self.tabs)
        h.addWidget(self.q, 1)
        h.addWidget(self.tag)
        self.v.addLayout(h)
        self.artists, self.albums = QListWidget(), QListWidget()
        self.artists.currentRowChanged.connect(lambda _i: self.load_albums())
        self.albums.currentRowChanged.connect(lambda _i: self.load_tracks())
        self.table = TrackTable(["n", "title", "artist", "album", "year", "genre", "duration"])
        self.table.empty = _("Přidejte složku s hudbou a AudioForge z ní podle značek ID3 poskládá knihovnu.")
        self.table.play.connect(self.play)
        self.table.menu.connect(lambda ts, p: app.track_menu(ts, p, "library"))
        for w in (self.artists, self.albums):
            w.itemDoubleClicked.connect(lambda _i: self.play(None))
            w.setTextElideMode(Qt.TextElideMode.ElideRight)
            w.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            w.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.artists.customContextMenuRequested.connect(lambda p: self.list_menu(self.artists, p))
        self.albums.customContextMenuRequested.connect(lambda p: self.list_menu(self.albums, p))
        two = QSplitter()
        for w, n in ((self.artists, 180), (self.albums, 190)):
            two.addWidget(w)
        # složky: jako na disku, i s podsložkami
        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.setIndentation(16)
        self.tree.setSelectionMode(QTreeWidget.SelectionMode.ExtendedSelection)
        self.tree.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self.tree_menu)
        self.tree.itemSelectionChanged.connect(self.load_tracks)
        self.tree.itemExpanded.connect(self.grow)
        self.lists = SavedLists(self)
        self.left, self.right = QStackedWidget(), QStackedWidget()
        for w in (two, self.tree, self.lists.left):
            self.left.addWidget(w)
        for w in (self.table, self.lists):
            self.right.addWidget(w)
        s = QSplitter()
        s.addWidget(self.left)
        s.addWidget(self.right)
        s.setStretchFactor(0, 4)
        s.setStretchFactor(1, 7)
        s.setSizes([370, 640])
        self.v.addWidget(s, 1)
        self.pl.listsChanged.connect(lambda: self.loaded and self.lists.reload())
        self.pl.favs.connect(lambda: self.loaded and self.lists.reload())
        self.pl.savedChanged.connect(lambda _p: self.loaded and self.lists.reload())
        self.pl.changed.connect(lambda: self.table.m.set_now(self.pl.current))
        self.loaded = False

    def shown(self):
        if not self.loaded:
            self.loaded = True
            self.reload()
            self.lists.reload()

    @staticmethod
    def plural(n):
        return plural(n)

    def switch(self, i):
        """Interpreti a alba, složky, nebo playlisty."""
        self.left.setCurrentIndex(i)
        self.right.setCurrentIndex(int(i == 2))
        for w in (self.q, self.tag, self.genre, self.toplist):
            w.setVisible(i != 2)
        self.order.setVisible(i == 0)
        self.src.setVisible(i != 2 and bool(store.get("cloud_library")))
        if i == 1:
            self.load_tree()
        elif i == 2:
            self.lists.reload()
        else:
            self.load_tracks()

    def shown_to_list(self):
        """Vybrané skladby, jinak celá tabulka (otevřená složka, album, interpret, výsledek hledání)."""
        sel = self.table.selected()
        ts = sel if len(sel) > 1 else list(self.table.m.rows)
        if not ts:
            return self.app.toast(_("V tabulce nejsou žádné skladby."))
        if self.tabs.currentIndex() == 1:
            ds = [x.data(0, Qt.ItemDataRole.UserRole)["name"] for x in self.tree.selectedItems()]
            name = ds[0].split(": ")[-1].split("/")[-1] if len(ds) == 1 else ""
        else:
            name = self._sel(self.albums) or self._sel(self.artists) or ""
        b = self.toplist
        styled_menu(self, self.app.save_menu(ts, name)).exec(b.mapToGlobal(b.rect().bottomLeft()))

    # --- složky ---
    def load_tree(self):
        self.tgen = getattr(self, "tgen", 0) + 1
        gen, a = self.tgen, (self.q.text(), self.genre.currentData(), self.source(), self.tag.currentData())

        def done(top):
            if gen != self.tgen:
                return
            keep = {x.data(0, Qt.ItemDataRole.UserRole)["prefix"] for x in self.tree.selectedItems()}
            opened = self.opened()
            self.tree.blockSignals(True)
            self.tree.clear()
            for x in top:
                self.tree.addTopLevelItem(self.node(x, "cloud" if library.is_cloud(x["prefix"]) else "library"))
            self.tree.blockSignals(False)

            def walk(it):           # otevřené a vybrané složky zůstanou i po obnovení
                d = it.data(0, Qt.ItemDataRole.UserRole)
                if d["prefix"] in opened or it.parent() is None and len(top) == 1:
                    it.setExpanded(True)
                    self.grow(it)
                if d["prefix"] in keep:
                    it.setSelected(True)
                for i in range(it.childCount()):
                    if it.child(i).data(0, Qt.ItemDataRole.UserRole):
                        walk(it.child(i))
            for i in range(self.tree.topLevelItemCount()):
                walk(self.tree.topLevelItem(i))
            self.load_tracks()
        workers.run(lambda: library.folders(*a), done, lambda e: self.app.toast(str(e)))

    def opened(self):
        out, todo = set(), [self.tree.topLevelItem(i) for i in range(self.tree.topLevelItemCount())]
        while todo:
            it = todo.pop()
            if it.isExpanded():
                out.add(it.data(0, Qt.ItemDataRole.UserRole)["prefix"])
                todo += [it.child(i) for i in range(it.childCount())]
        return out

    def node(self, d, ic="folder"):
        it = QTreeWidgetItem([f"{d['name']}  ({d['n']})"])
        it.setData(0, Qt.ItemDataRole.UserRole, d)
        it.setIcon(0, theme.tinted(ic, 16))
        it.setToolTip(0, d["name"])
        if d["kids"]:
            it.addChild(QTreeWidgetItem([""]))      # podsložky se doplní až při otevření
        return it

    def grow(self, it):
        d = it.data(0, Qt.ItemDataRole.UserRole)
        if d and it.childCount() == 1 and it.child(0).data(0, Qt.ItemDataRole.UserRole) is None:
            it.takeChildren()
            it.addChildren([self.node(x) for x in d["kids"]])

    def tree_menu(self, pos):
        it = self.tree.itemAt(pos)
        if it is None:
            return
        if not it.isSelected():
            self.tree.setCurrentItem(it)
        ds = [x.data(0, Qt.ItemDataRole.UserRole) for x in self.tree.selectedItems()]
        a = [d["prefix"] for d in ds]
        src, tag, g, q = self.source(), self.tag.currentData(), self.genre.currentData(), self.q.text()
        self.group_menu(lambda: library.in_folders(a, q, g, src, tag), ds[0]["name"].split(": ")[-1].split("/")[-1] if len(ds) == 1 else "", self.tree.viewport().mapToGlobal(pos))

    def list_menu(self, w, pos):
        """Pravé tlačítko na interpretovi nebo albu."""
        i = w.itemAt(pos)
        if i is None:
            return
        w.setCurrentItem(i)
        a = (self.q.text(), self._sel(self.artists), self._sel(self.albums) if w is self.albums else None, self.genre.currentData(), self.order.currentData(), self.source(),
             self.tag.currentData())
        self.group_menu(lambda: library.tracks(*a), i.data(Qt.ItemDataRole.UserRole) or "", w.viewport().mapToGlobal(pos))

    def group_menu(self, find, name, pos):
        """Co jde s celou složkou, albem nebo interpretem: přehrát, do fronty, do playlistu. find najde skladby na pozadí."""
        def then(f):
            workers.run(find, f, lambda e: self.app.toast(str(e)))

        def fav(ts):
            if ts:
                self.pl.love(ts)
        styled_menu(self, [("play", _("Přehrát"), lambda: then(self.pl.replace)), ("plus", _("Přidat do fronty"), lambda: then(self.pl.add)), None,
                           ("save", _("Vytvořit z toho playlist"), lambda: self.app.save_menu(find, name)[0][2]()),
                           ("list", _("Přidat do playlistu"), self.app.save_menu(find, name)),
                           ("heart", _("Přidat k oblíbeným nebo odebrat"), lambda: then(fav))]).exec(pos)

    def _fill(self, w, rows, all_text):
        w.blockSignals(True)
        cur = w.currentItem().data(Qt.ItemDataRole.UserRole) if w.currentItem() else None
        w.clear()
        w.addItem(QListWidgetItem(f"{all_text} ({len(rows)})"))
        for n, c in rows:
            i = QListWidgetItem(f"{n or _('Neznámé')}")
            i.setToolTip(f"{n}: {c} {plural(c)}")
            i.setData(Qt.ItemDataRole.UserRole, n)
            w.addItem(i)
            if n == cur:
                w.setCurrentItem(i)
        if w.currentRow() < 0:
            w.setCurrentRow(0)
        w.blockSignals(False)

    def _sel(self, w):
        return w.currentItem().data(Qt.ItemDataRole.UserRole) if w.currentItem() else None

    def reload(self):
        q = self.q.text()
        src, tag = self.source(), self.tag.currentData()
        self.src.setVisible(self.tabs.currentIndex() != 2 and bool(store.get("cloud_library")))
        n, a, al, d = library.stats(src, tag)
        self.sub.setText(_("{n} skladeb, {a} interpretů, {b} alb, {t}").format(n=n, a=a, b=al, t=fmt(d)) if n else "")
        g = self.genre.currentData()
        self.genre.clear()
        self.genre.addItem(_("Všechny žánry"), None)
        for x, _c in library.groups("genre", src=src, tag=tag):
            if x:
                self.genre.addItem(x, x)
        self.genre.setCurrentIndex(max(0, self.genre.findData(g) if g else 0))
        self._fill(self.artists, library.groups("artist", q, genre=self.genre.currentData(), src=src, tag=tag), _("Všichni interpreti"))
        self.load_albums()
        if self.tabs.currentIndex() == 1:
            self.load_tree()

    def load_albums(self):
        self._fill(self.albums, library.groups("album", self.q.text(), self._sel(self.artists), self.genre.currentData(), self.source(), self.tag.currentData()),
                   _("Všechna alba"))
        self.load_tracks()

    def load_tracks(self):
        self.gen += 1
        gen = self.gen
        a = (self.q.text(), self._sel(self.artists), self._sel(self.albums), self.genre.currentData(), self.order.currentData(), self.source(), self.tag.currentData())

        def done(r):
            if gen == self.gen:
                self.table.m.now = self.pl.current
                self.table.set(r)
        if self.tabs.currentIndex() == 1:
            p = [x.data(0, Qt.ItemDataRole.UserRole)["prefix"] for x in self.tree.selectedItems()]
            b = (a[0], a[3], a[5], a[6])
            if not p:       # nic vybraného: celá knihovna po složkách
                p = [self.tree.topLevelItem(i).data(0, Qt.ItemDataRole.UserRole)["prefix"] for i in range(self.tree.topLevelItemCount())]
            return workers.run(lambda: library.in_folders(p, *b), done)
        workers.run(lambda: library.tracks(*a), done)

    def play(self, t):
        rows = self.table.m.rows
        if t is None:       # dvojklik na interpreta nebo album
            QTimer.singleShot(150, lambda: self.pl.replace(self.table.m.rows))
        elif rows:
            self.pl.replace(rows, start=t)

    def source(self):
        """Co ukázat: vše, počítač, nebo cloud. Bez složek z cloudu není co přepínat."""
        return self.src.currentData() if store.get("cloud_library") else "all"

    def add_menu(self):
        b = self.sender()
        styled_menu(self, [("folder", _("Z počítače…"), self.add_root), ("cloud", _("Z cloudu…"), self.add_cloud)]).exec(b.mapToGlobal(b.rect().bottomLeft()))

    def add_cloud(self):
        self.app.go("cloud")
        self.app.toast(_("Otevřete složku s hudbou a klepněte na Přidat do knihovny."))

    def add_root(self):
        d = QFileDialog.getExistingDirectory(self, _("Složka s hudbou"), os.path.expanduser("~"))
        if d and d not in store.get("library"):
            store.put("library", store.get("library") + [d])
        if d:
            self.scan()

    def roots(self):
        r = store.get("library")
        c = [(x, webdav.account(x["acc"])) for x in store.get("cloud_library")]
        if not r and not c:
            return self.add_menu()
        b = self.sender()
        styled_menu(self, [("folder", p, [("trash", _("Odebrat z knihovny"), lambda p=p: self.del_root(p))]) for p in r]
                    + [("cloud", f"{a['name'] if a else 'Cloud'}: {x['path']}", [("trash", _("Odebrat z knihovny"), lambda x=x: self.del_cloud(x["acc"], x["path"]))]) for x, a in c]
                    + [None, ("plus", _("Přidat složku s hudbou"), self.add_root), ("cloud", _("Přidat složku z cloudu"), self.add_cloud)]).exec(b.mapToGlobal(b.rect().bottomLeft()))

    def del_root(self, p):
        store.put("library", [x for x in store.get("library") if x != p])
        library.remove_root(p)
        self.reload()
        self.app.pages["home"].dirty()

    def del_cloud(self, cid, path):
        library.remove_cloud(cid, path)
        self.changed_cloud()

    def changed_cloud(self):
        self.reload()
        self.app.pages["home"].dirty()

    def put_cloud(self, cid, path):
        """Přidá složku z cloudu do knihovny a začne ji procházet."""
        if library.add_cloud(cid, path):
            self.app.toast(_("Složka {p} je v knihovně. Hudba se v ní teď hledá na pozadí.").format(p=path))
            self.scan_cloud()
        else:
            self.app.toast(_("Tahle složka už v knihovně je."))

    def scan_cloud(self, quiet=False):
        if self.cloud_busy:
            self.cloud_again = self.cloud_again or not quiet
            return
        if not store.get("cloud_library") or quiet and time.time() - store.get("cloud_scan") < 6 * 3600:
            return
        self.cloud_busy, self.cloud_again, now, told = True, False, [None], [None, 0.0]

        def show():
            x = now[0]
            if x is None or self.busy:
                return
            k, n, m = x
            if k == "list":
                self.sub.setText(_("Procházím cloud, nalezeno {n}…").format(n=n))
            elif k == "tags":
                self.sub.setText(_("Čtu značky z cloudu: {n} z {m}…").format(n=n, m=m))
            # nalezené skladby ukázat hned, značky doplňovat průběžně
            if k != "list" and (told[0] == "list" or told[0] is None or time.monotonic() - told[1] > 45):
                told[1] = time.monotonic()
                if self.loaded:
                    self.reload()
                self.app.pages["home"].dirty()
            told[0] = k
        t = QTimer(self)
        t.timeout.connect(show)
        t.start(500)

        def fin(r):
            t.stop()
            self.cloud_busy = False
            if self.loaded:
                self.reload()
            self.app.pages["home"].dirty()
            if isinstance(r, Exception) or r[2]:
                self.app.toast(_("Cloud se nepovedlo projít celý: {e}").format(e=r if isinstance(r, Exception) else r[2]))
            elif not quiet or r[1]:
                self.app.toast(_("Cloud je v knihovně aktuální, nových nebo změněných: {n}").format(n=r[1]))
            if self.cloud_again:
                self.scan_cloud()
        workers.run(lambda: library.scan_cloud(lambda *x: now.__setitem__(0, x), lambda: self.cloud_stop), fin, fin, pool="cloud-scan")

    def identify(self):
        ts = library.bare()
        if ts:
            self.app.identify(ts)
        else:
            self.app.toast(_("Všechny skladby v knihovně mají interpreta i název. Jiné rozpoznáte pravým tlačítkem."))

    def auto_identify(self):
        """Volitelně po skenu: doplní jen jisté shody a jen souborům bez značek."""
        ts = [t for t in library.bare() if t.path not in self.tried][:200]
        self.tried |= {t.path for t in ts}

        def job():
            from . import identify
            ok = []
            for t in ts:
                if self.stop:
                    break
                try:
                    r = identify.identify(t.path)
                    if r and r["score"] >= identify.AUTO and identify.apply(t.path, r, with_cover=store.get("acoustid")["cover"]):
                        ok.append(t.path)
                except Exception:  # noqa: BLE001 – co nejde, zůstane beze změny
                    pass
            library.refresh(ok)
            return ok

        def done(ok):
            if ok:
                self.app.tags_changed(ok)
                self.app.toast(_("Rozpoznáno a doplněno skladeb: {n}").format(n=len(ok)))
        if ts:
            workers.run(job, done, pool="identify-auto")

    def scan(self, quiet=False):
        if self.busy:
            return None
        if not store.get("library"):
            if store.get("cloud_library"):
                self.scan_cloud(quiet)
            elif not quiet:
                self.add_menu()
            return None
        self.busy, self.stop = True, False
        self.scanb.setEnabled(False)
        prog = [0]
        t = QTimer(self)
        t.timeout.connect(lambda: self.sub.setText(_("Prohledáno {n} skladeb…").format(n=prog[0])))
        t.start(300)

        def fin(r=None):
            t.stop()
            self.busy = False
            self.scanb.setEnabled(True)
            if self.loaded:
                self.reload()
            self.app.pages["home"].dirty()
            if store.get("acoustid")["auto"] and not isinstance(r, Exception):
                self.auto_identify()
            if isinstance(r, tuple) and (r[1] or not quiet):
                self.app.toast(_("Knihovna je aktuální, nových nebo změněných: {n}").format(n=r[1]))
            elif isinstance(r, Exception):
                self.app.toast(str(r))
            self.scan_cloud(quiet)          # až po počítači: značky stejných souborů se převezmou odtud
        workers.run(lambda: library.scan(list(store.get("library")), lambda n: prog.__setitem__(0, n), lambda: self.stop),
                    fin, fin)
        return None


class CloudPage(Page):
    def __init__(self, app):
        super().__init__(app, _("Cloud"), _("OneDrive, pCloud, Nextcloud a další"))
        self.acc, self.path, self.gen = None, "/", 0
        self.cb = QComboBox()
        self.cb.setMinimumWidth(200)
        self.cb.activated.connect(lambda _i: self.go("/"))
        self.where = label("", "Muted")
        self.addb = button(_("Připojit cloud"), "plus", None, "Primary")
        self.addb.clicked.connect(lambda: styled_menu(self, [
            ("cloud", "OneDrive", self.add_onedrive), ("cloud", "pCloud", lambda: self.add(0)),
            ("cloud", "Nextcloud / ownCloud", lambda: self.add(2)), ("cloud", _("Jiný WebDAV"), lambda: self.add(3))])
            .exec(self.addb.mapToGlobal(self.addb.rect().bottomLeft())))
        self.cancel = None
        self.libb = button(_("Přidat do knihovny"), "library", lambda: self.to_library(self.path), tip=_("Hudba z téhle složky bude v Knihovně, na Domů i ve výběrech"))
        self.v.addLayout(Flow(self.addb, self.cb,
                              tool("trash", _("Odpojit účet"), self.remove), tool("up", _("O složku výš"), self.up),
                              self.where, None, stretch=False))
        self.v.addLayout(Flow(self.libb, button(_("Přehrát složku"), "play", lambda: self.whole(True)),
                              button(_("Přidat do fronty"), "plus", lambda: self.whole(False)), None, stretch=False))
        self.ls = RowList(lambda d: d.get("obj") is not None and self.pl.current is not None
                          and d["obj"].path == self.pl.current.path)
        self.ls.activated_.connect(self.open)
        self.ls.menu.connect(self.menu)
        self.v.addWidget(self.ls, 1)
        self.pl.changed.connect(self.ls.viewport().update)
        self.fill()

    def fill(self, pick=None):
        self.cb.clear()
        for a in store.get("clouds"):
            self.cb.addItem(f"{a['name']} – {a['user']}", a["id"])
        self.cb.setCurrentIndex(max(0, self.cb.findData(pick)) if self.cb.count() else -1)
        self.cb.setVisible(self.cb.count() > 0)
        self.ls.empty = "" if self.cb.count() else _("Připojte OneDrive, pCloud nebo jiné úložiště a hudbu z něj přehrávejte bez stahování.") + "\n" + _("Do složky Databáze/audioforge se tam ukládají playlisty, historie a nastavení společné s mobilem, jde to vypnout v Nastavení.")
        self.ls.m.set([])
        self.done_first = False
        self.acc = webdav.account(self.cb.currentData())
        self.mark()

    def shown(self):
        if self.cb.count() and not self.done_first:
            self.go("/")

    def add_onedrive(self):
        """Přihlášení v prohlížeči; heslo AudioForge nikdy nevidí."""
        from . import onedrive
        if self.cancel:
            self.cancel.set()
        ev = self.cancel = threading.Event()
        self.ls.m.set([])
        self.ls.empty = _("Přihlaste se v prohlížeči k účtu Microsoft. Pak se tu složky objeví samy.")
        self.ls.viewport().update()

        def done(a):
            if self.cancel is ev:
                self.cancel = None
            self.fill(a["id"])
            self.go("/")
            self.app.toast(_("OneDrive je připojený: {n}").format(n=a["user"]))
            self.pl.sync_history(True)

        def fail(e):
            if self.cancel is ev:
                self.cancel = None
                self.fill()
                self.shown()
                self.app.toast(_("Přihlášení vypršelo, zkuste to znovu.") if str(e) == "cancel" else
                               _("Přihlášení se nepovedlo: {e}").format(e=e))
        workers.run(lambda: onedrive.connect(lambda u: self.app.call.emit(lambda: webbrowser.open(u)), ev), done, fail, pool="login")

    def add(self, kind=0):
        d = CloudDialog(self, kind)
        if d.exec() and d.acc:
            self.fill(d.acc["id"])
            self.go("/")
            self.pl.sync_history(True)

    def remove(self):
        if self.cb.currentData() and ask(self, _("Odpojit účet {n}?").format(n=self.cb.currentText())):
            webdav.remove_account(self.cb.currentData())
            self.app.pages["lib"].changed_cloud()
            self.fill()
            self.shown()
            self.pl.sync_history(True)

    def up(self):
        if self.path.strip("/"):
            self.go("/" + "/".join(self.path.strip("/").split("/")[:-1]))

    def go(self, path):
        self.acc = webdav.account(self.cb.currentData())
        if not self.acc:
            return
        self.done_first, self.path = True, path
        self.gen += 1
        gen, acc = self.gen, self.acc
        self.where.setText(path)
        self.mark()
        self.ls.m.set([])
        self.ls.empty = _("Načítám…")

        def done(r):
            if gen != self.gen:
                return
            rows = []
            from .tags import is_audio
            for n, p, isdir, size in r:
                if isdir:
                    rows.append({"title": n, "sub": _("Složka v knihovně") if library.in_cloud_library(acc["id"], p) else _("Složka"), "tile": "folder", "dir": p})
                elif is_audio(n):
                    t = webdav.make_track(acc, p)
                    rows.append({"title": n, "sub": f"{size / 1e6:.1f} MB", "tile": "music", "obj": t})
            self.ls.empty = _("V této složce není žádná hudba.")
            self.ls.m.set(rows)

        def fail(e):
            if gen == self.gen:
                self.ls.empty = _("Heslo už neplatí, připojte účet znovu.") if str(e) == "auth" else _("Nejde se připojit: {e}").format(e=e)
                self.ls.viewport().update()
        workers.run(lambda: webdav.listdir(acc, path), done, fail)

    def open(self, d):
        if d.get("dir"):
            self.go(d["dir"])
        else:
            ts = [r["obj"] for r in self.ls.m.rows if r.get("obj")]
            self.pl.replace(ts, start=d["obj"])

    def menu(self, rows, pos):
        def use(play):
            files = [r["obj"] for r in rows if r.get("obj")]
            if files:
                self.pl.add(files, play)
            for r in rows:
                if r.get("dir"):
                    self.folder(r["dir"], play and not files)
        m = [("play", _("Přehrát"), lambda: use(True)), ("plus", _("Přidat do fronty"), lambda: use(False))]
        d = next((r["dir"] for r in rows if r.get("dir")), None)
        if d and self.acc:
            r = library.in_cloud_library(self.acc["id"], d)
            if not r or r["path"] == d:
                m.append(("trash", _("Odebrat z knihovny"), lambda: self.to_library(d)) if r else ("library", _("Přidat do knihovny"), lambda: self.to_library(d)))
        styled_menu(self, m).exec(pos)

    def mark(self):
        """Tlačítko podle toho, jestli otevřená složka v knihovně už je."""
        r = library.in_cloud_library(self.acc["id"], self.path) if self.acc else None
        self.libb.setText(_("Odebrat z knihovny") if r and r["path"] == "/" + self.path.strip("/") else _("Je v knihovně") if r else _("Přidat do knihovny"))
        self.libb.setEnabled(bool(self.acc) and (not r or r["path"] == "/" + self.path.strip("/")))

    def to_library(self, p):
        if not self.acc:
            return
        lib, cid, p = self.app.pages["lib"], self.acc["id"], "/" + p.strip("/")
        r = library.in_cloud_library(cid, p)
        if r and r["path"] == p:
            lib.del_cloud(cid, p)
            self.app.toast(_("Složka {p} už v knihovně není. V cloudu zůstala.").format(p=p))
        else:
            lib.put_cloud(cid, p)
        self.go(self.path)

    def whole(self, play):
        if self.acc:
            self.folder(self.path, play)

    def folder(self, p, play):
        self.app.toast(_("Procházím složku na cloudu…"))
        acc = self.acc

        def done(ts):
            if not ts:
                self.app.toast(_("V této složce není žádná hudba."))
            elif play:
                self.pl.replace(ts)
            else:
                self.pl.add(ts)
                self.app.toast(_("Přidáno skladeb: {n}").format(n=len(ts)))
        workers.run(lambda: webdav.walk(acc, p), done, lambda e: self.app.toast(_("Nejde se připojit: {e}").format(e=e)))


class SoundCloudPage(Page):
    where = pyqtSignal(str)         # kam se ukládá, ukazuje to i Nastavení

    def __init__(self, app):
        super().__init__(app, "SoundCloud", _("hledání, odkazy na skladby, sety a profily"))
        self.gen = 0
        self.q = QLineEdit()
        self.q.setPlaceholderText(_("Název, interpret nebo odkaz soundcloud.com/…"))
        self.q.returnPressed.connect(self.search)
        h = QHBoxLayout()
        h.addWidget(self.q, 1)
        self.only = QComboBox()
        self.only.addItem(_("Vše"), False)
        self.only.addItem(_("Jde stáhnout"), True)
        self.only.setToolTip(_("Jde stáhnout ukáže jen skladby, u kterých to autor povolil."))
        self.only.activated.connect(self.filter)
        self.found, self.wide = [], True        # výsledky bez filtru; hledalo se už i do hloubky?
        h.addWidget(self.only)
        h.addWidget(button(_("Hledat"), "search", self.search, "Primary"))
        h.addWidget(button(_("Přehrát vše"), "play", lambda: self.all(True)))
        h.addWidget(button(_("Přidat vše"), "plus", lambda: self.all(False)))
        self.v.addLayout(h)
        self.ls = RowList(lambda d: self.pl.current is not None and d["obj"].path == self.pl.current.path)
        self.ls.empty = _("Zadejte název nebo vložte odkaz na skladbu, set nebo profil.")
        self.ls.activated_.connect(lambda d: self.pl.add([copy(d["obj"])], True))
        self.ls.menu.connect(self.menu)
        self.pl.changed.connect(self.ls.viewport().update)
        self.v.addWidget(self.ls, 1)
        self.foot = label("", "Muted")
        self.up = button(_("Aktualizovat modul"), "update", self.update_mod)
        self.dest = label("", "Muted")
        self.where_b = button(_("Kam ukládat"), "folder", lambda: self.choose(self.where_b))
        self.v.addLayout(Flow(self.dest, None, button(_("Uložit vybrané"), "save", lambda: self.save([r["obj"] for r in self.ls.selected()]),
                                                      tip=_("Uloží vybrané skladby do složky a přidá je do knihovny")),
                              self.where_b, stretch=False))
        self.v.addLayout(Flow(self.foot, None, self.up, stretch=False))

    def show_dest(self):
        def say(s):
            self.dest.setText(s)
            self.where.emit(s)
        workers.run(sc_save.place, lambda r: say(_("Ukládá se do {p}").format(p=sc_save.text(*r))), lambda e: say(str(e)))

    def choose(self, b):
        """Kam ukládat: složka v cloudu, nebo v počítači. b: tlačítko, pod kterým se nabídka otevře."""
        m = [("folder", _("Složka v počítači…"), self.pick_local)]
        if store.get("clouds"):
            m.insert(0, ("cloud", _("Složka v cloudu…"), self.pick_cloud))
            m += [None, ("restore", _("Výchozí: SoundCloud ve složce s hudbou"), lambda: self.set_dest({}))]
        styled_menu(self, m).exec(b.mapToGlobal(b.rect().bottomLeft()))

    def set_dest(self, d):
        store.put("sc_dir", d)
        self.show_dest()

    def pick_local(self):
        p = QFileDialog.getExistingDirectory(self, _("Kam ukládat hudbu ze SoundCloudu"))
        if p:
            self.set_dest({"acc": "", "path": p})

    def pick_cloud(self):
        d = CloudPick(self, store.get("clouds"))
        if d.exec():
            to = {"acc": d.acc["id"], "path": d.path}
            self.grant(d.acc, lambda: self.set_dest(to))

    def grant(self, acc, then):
        """OneDrive má program povolený jen ke čtení; zápis se jednou potvrdí v prohlížeči."""
        if webdav.writable(acc):
            return then()
        from . import onedrive
        if not ask(self, _("Aby šlo ukládat na OneDrive, povolte AudioForge v prohlížeči zápis. Přihlaste se ke stejnému účtu ({n}). Pokračovat?").format(n=acc.get("user") or acc["name"])):
            return None
        self.dest.setText(_("Dokončete přihlášení v prohlížeči…"))
        self.where.emit(self.dest.text())

        def done(_a):
            self.app.toast(_("Zápis na OneDrive je povolený."))
            then()

        def fail(e):
            self.show_dest()
            self.app.toast(_("Přihlášení vypršelo, zkuste to znovu.") if str(e) == "cancel" else _("Přihlášení se nepovedlo: {e}").format(e=e))
        workers.run(lambda: onedrive.connect(lambda u: self.app.call.emit(lambda: webbrowser.open(u)), old=acc, music=True), done, fail, pool="login")
        return None

    def save(self, ts):
        """Uloží skladby jednu po druhé; co autor stáhnout nepovolil, přeskočí a řekne to."""
        ts = [t for t in ts if t.kind == "sc"]
        if not ts:
            return self.app.toast(_("Nejdřív v seznamu vyberte skladbu."))
        if not store.get("sc_dir") and not any(webdav.writable(a) for a in store.get("clouds")):
            if store.get("clouds"):         # jen OneDrive bez zápisu: jednou ho povolit a pak ukládat
                return self.grant(store.get("clouds")[0], lambda: self.save(ts))
            self.pick_local()
            if not store.get("sc_dir"):
                return None
        self.app.toast(_("Ukládám {t}…").format(t=ts[0].label()) if len(ts) == 1 else _("Ukládám skladeb: {n}…").format(n=len(ts)))
        pages = [(t.path, t.label()) for t in ts]

        def job():
            new, old, no, err = [], [], [], ""
            for p, n in pages:
                try:
                    r = sc_save.put(p)
                    (new if r[1] else old).append(r[0])
                except soundcloud.NotAllowed:
                    no.append(n)
                except Exception as e:  # noqa: BLE001 – ostatní skladby se zkusí taky
                    err = _("Heslo už neplatí, připojte účet znovu.") if str(e) == "auth" else str(e)[-200:]
            return new, old, no, err

        def done(r):
            new, old, no, err = r
            out = []
            if new:
                out.append(_("Uloženo a v knihovně: {t}").format(t=new[0] if len(new) == 1 else len(new)))
            if old:
                out.append(_("Už tam bylo: {t}").format(t=old[0] if len(old) == 1 else len(old)))
            if no:
                out.append(_("Autor stažení nepovolil, jde jen přehrávat: {t}").format(t=no[0] if len(no) == 1 else len(no)))
            if err:
                out.append(_("Nepovedlo se: {e}").format(e=err))
            self.app.toast("\n".join(out))
            self.show_dest()
            if new or old:
                if self.app.pages["lib"].loaded:
                    self.app.pages["lib"].reload()
                self.app.pages["home"].dirty()
        workers.run(job, done, lambda e: self.app.toast(str(e)), pool="sc-save")
        return None

    def shown(self):
        self.show_dest()
        if not self.foot.text():
            workers.run(soundcloud.version, lambda v: self.foot.setText(
                _("Modul yt-dlp {v}. Když SoundCloud přestane hrát, pomůže aktualizace.").format(v=v) if v
                else _("Chybí modul yt-dlp. Klikněte na Aktualizovat modul a stáhne se.")))

    def search(self):
        s = self.q.text().strip()
        if not s:
            return
        self.gen += 1
        gen, link = self.gen, soundcloud.is_link(s)
        # povolených skladeb je málo, s filtrem se proto hledá mezi více výsledky
        n = 200 if self.only.currentData() else 40
        self.found, self.wide = [], link or n > 40
        self.ls.m.set([])
        self.ls.empty = _("Hledám…")
        self.ls.viewport().update()

        def done(ts):
            if gen == self.gen:
                self.found = ts
                self.show_found()

        def fail(e):
            if gen == self.gen:
                self.ls.empty = (_("Chybí modul yt-dlp. Klikněte na Aktualizovat modul a stáhne se.")
                                 if isinstance(e, soundcloud.Missing) else
                                 _("SoundCloud neodpověděl. Zkuste Aktualizovat modul.") + f"\n\n{str(e)[-200:]}")
                self.ls.viewport().update()
        workers.run((lambda: soundcloud.link(s)) if soundcloud.is_link(s) else (lambda: soundcloud.search(s, n)), done, fail)

    def filter(self):
        if self.only.currentData() and not self.wide:
            self.search()
        elif self.found:
            self.show_found()

    def show_found(self):
        """Výsledky podle filtru. U setů a profilů SoundCloud povolení neposílá, zjistí se až při uložení."""
        only, may = self.only.currentData(), soundcloud.may
        note = {True: _("jde stáhnout"), None: _("ověří se při uložení") if only else ""}
        self.ls.empty = _("Žádnou z nalezených skladeb autor stáhnout nepovolil. Přepněte na Vše.") if only and self.found else _("Nic se nenašlo.")
        self.ls.m.set([{"title": t.title, "sub": " · ".join(x for x in (t.artist, t.genre, note.get(may.get(t.path), "")) if x), "image": t.cover,
                        "right": fmt(t.duration) if t.duration else "", "obj": t} for t in self.found if not only or may.get(t.path) is not False])
        self.ls.viewport().update()

    def all(self, play):
        ts = [copy(r["obj"]) for r in self.ls.m.rows]
        if ts:
            self.pl.replace(ts) if play else self.pl.add(ts)

    def menu(self, rows, pos):
        ts = [copy(r["obj"]) for r in rows]
        styled_menu(self, [("play", _("Přehrát"), lambda: self.pl.add(ts, True)),
                           ("plus", _("Přidat do fronty"), lambda: self.pl.add(ts)), None,
                           ("save", _("Uložit do složky a do knihovny"), lambda: self.save(ts)),
                           ("external", _("Otevřít na SoundCloudu"), lambda: webbrowser.open(ts[0].path))]).exec(pos)

    def update_mod(self):
        self.up.setEnabled(False)
        self.foot.setText(_("Stahuji a ověřuji yt-dlp…"))

        def done(now):
            self.up.setEnabled(True)
            self.foot.setText(_("Hotovo, SoundCloud je připravený.") if now else _("Hotovo, nová verze naběhne po restartu AudioForge."))
        workers.run(soundcloud.update, done, lambda e: (self.up.setEnabled(True), self.foot.setText(
            _("Aktualizace se nepovedla: {e}").format(e=e))))


def copy(t):
    return Track.from_dict(t.to_dict())


class DjPage(Page):
    STYLES = [("auto", "Podle skladeb"), ("bass", "Prohodit basy"), ("smooth", "Plynule prolnout"), ("filter", "Odlet přes filtr"),
              ("echo", "Ozvěna"), ("cut", "Střih na dobu")]

    def __init__(self, app):
        super().__init__(app, "Auto DJ", _("srovná rytmus a skladby smíchá jako na diskotéce"))
        c = store.get("dj")
        sc = QScrollArea()
        sc.setWidgetResizable(True)
        sc.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        body = QWidget()
        sc.setWidget(body)
        self.v.addWidget(sc, 1)
        self.v = QVBoxLayout(body)
        self.v.setContentsMargins(0, 0, 4, 0)
        self.v.setSpacing(10)
        self.on = button(_("Zapnout Auto DJ"), "disc", self.toggle, "Primary")
        self.now = button(_("Mixnout teď"), "next", self.pl.mix_now, tip=_("Přejde na další skladbu na nejbližším taktu"))
        self.v.addLayout(Flow(self.on, self.now, button(_("Srovnat podle tempa a tóniny"), "list", app.dj_sort), None,
                              button(_("DJ pult"), "turn", lambda: app.go("mix"), tip=_("Mixovat ručně na gramofonech")), stretch=False))
        g = QGridLayout()
        g.setContentsMargins(14, 9, 14, 9)
        g.setHorizontalSpacing(12)
        g.setVerticalSpacing(3)

        def combo(col, name, key, rows, tip=""):
            w = QComboBox()
            for n, v in rows:
                w.addItem(n, v)
            w.setCurrentIndex(max(0, w.findData(c[key])))
            w.activated.connect(lambda _i: self.opt(key, w.currentData()))
            w.setToolTip(tip)
            g.addWidget(label(name, "Muted"), 0, col)
            g.addWidget(w, 1, col)
            g.setColumnStretch(col, 1)
        combo(0, _("Přechod"), "style", [(_(n), k) for k, n in self.STYLES], _("Podle skladeb: ladí-li, prohodí basy, jinak přejde přes filtr."))
        combo(1, _("Délka přechodu"), "beats", [(_("{n} dob").format(n=n), n) for n in (8, 16, 32, 64)])
        combo(2, _("Hrát ze skladby"), "play", [(_("celou"), 0)] + [(_("{n} s").format(n=n), n) for n in (45, 60, 90, 120, 180)])
        combo(3, _("Změna tempa nejvýš"), "limit", [(f"{n} %", n) for n in (4, 6, 8, 12, 16)])
        sm = QCheckBox(_("Vybírat další\npodle ladění"))
        sm.setToolTip(_("Z playlistu vybere skladbu, která tempem a tóninou sedí nejlíp."))
        sm.setChecked(c["smart"])
        sm.toggled.connect(lambda v: self.opt("smart", v))
        g.addWidget(sm, 0, 4, 2, 1)
        self.v.addWidget(card(g))
        self.a, self.b, self.plats = DeckView("A", 0), DeckView("B", 1), []
        for i, d in enumerate((self.a, self.b)):
            p = Platter(None, i, small=True)
            p.setFixedSize(112, 112)
            self.plats.append(p)
            h = QHBoxLayout()
            h.setSpacing(10)
            h.addWidget(p)
            h.addWidget(d, 1)
            d.setMinimumHeight(112)
            self.v.addLayout(h)
            if i == 0:
                self.bar = MixBar()
                self.v.addWidget(self.bar)
        self.info = label("", "H3", True)
        self.v.addWidget(self.info)
        self.table = TrackTable(["title", "artist", "bpm", "key", "duration"])
        self.table.m.info = self.pl.dj_info
        self.table.setMinimumHeight(150)
        self.table.play.connect(self.pl.play)
        self.table.menu.connect(lambda ts, p: app.track_menu(ts, p, "playlist"))
        self.table.empty = _("Naplňte playlist hudbou.")
        self.v.addWidget(self.table, 1)
        self.covers = [None, None]
        self.pl.listChanged.connect(self.refresh)
        self.pl.changed.connect(self.refresh)
        self.pl.analysis.connect(lambda _t: self.refresh())
        self.pl.mixing.connect(lambda _b: self.refresh())

    def shown(self):
        self.refresh()

    def opt(self, k, v):
        store.get("dj")[k] = v
        store.save()
        self.pl.reprepare()
        QTimer.singleShot(400, self.refresh)

    def toggle(self):
        self.pl.set_dj(not self.pl.dj)
        self.refresh()

    def _cover(self, i, t):
        if self.covers[i] is t:
            return
        self.covers[i] = t
        self.plats[i].set_cover(None)
        if t is not None and t.kind == "file":
            from .tags import cover
            workers.run(lambda: cover(t.path), lambda b: self.covers[i] is t and self.plats[i].set_cover(b), pool="images")

    def refresh(self):
        self.on.setText(" " + (_("Vypnout Auto DJ") if self.pl.dj else _("Zapnout Auto DJ")))
        if not self.isVisible():
            return
        i = self.pl.index()
        self.table.set(self.pl.items[i + 1:i + 60] if i >= 0 else self.pl.items[:60])
        a, b = self.pl.current, self.pl.next_track
        self._cover(0, a)
        self._cover(1, b)
        da, db = (self.pl.dj_info.get(t.path) if t else None for t in (a, b))
        s = ""
        if self.pl.engine.tr:
            s = _("Mixuju…")
        elif da and db and self.pl.dj:
            c = store.get("dj")
            if c["style"] != "echo" and autodj.matchable(da, db, c["limit"] / 100):
                pc = (autodj.ratio(da["bpm"], db["bpm"]) - 1) * 100
                k = [_("tóniny ladí"), _("tóniny se snesou"), _("tóniny se tlučou")][autodj.key_distance(da["key"], db["key"])]
                s = _("Plynulý mix: deck B pojede o {p:+.1f} %, {k}.").format(p=pc, k=k)
            elif c["style"] == "echo":
                s = _("Skladba skončí ozvěnou a nová nastoupí na první dobu.")
            else:
                s = _("Tempa jsou moc daleko od sebe, přechod bude s ozvěnou.")
        elif not self.pl.dj:
            s = _("Zapněte Auto DJ a skladby z playlistu na sebe budou navazovat v rytmu.")
        self.info.setText(s)
        self.step()

    def step(self):
        pl = self.pl
        a, b, inf, tr = pl.current, pl.next_track, pl.dj_info, pl.engine.tr
        p = getattr(pl, "dj_plan", None)
        mark = (p.out_at, p.out_at + p.length) if p and p.out_at and pl.dj and b else None
        pos = pl.position() if a and pl.state != "stopped" else 0
        play = pl.state == "playing"
        if tr:      # během mixu se točí oba gramofony
            x = tr.progress
            pa, pb = tr.out.pos / tr.rate, tr.inc.pos / tr.rate
            ta, tb = tr.out.track, tr.inc.track
            self.a.set(ta, inf.get(ta.path), pa)
            self.b.set(tb, inf.get(tb.path), pb)
            self.plats[0].state(pa, ta.duration, True)
            self.plats[1].state(pb, tb.duration, True)
            self.bar.set(x, True)
            return
        self.a.set(a, inf.get(a.path) if a else None, pos, mark)
        self.b.set(b, inf.get(b.path) if b else None)
        self.plats[0].state(pos, a.duration if a else 0, play)
        self.plats[1].state(0, 0, False)
        self.bar.set(0.0, False)


class EqPage(Page):
    def __init__(self, app):
        super().__init__(app, _("Ekvalizér"))
        c = store.cfg()
        self.on = QCheckBox(_("Zapnutý"))
        self.on.setChecked(c["eq_on"])
        self.on.toggled.connect(self.toggled)
        self.pre = QComboBox()
        self.pre.setMinimumWidth(190)
        self.pre.activated.connect(self.preset)
        self.v.addLayout(Flow(self.on, 12, label(_("Předvolba"), "Muted"), self.pre, tool("save", _("Uložit vlastní"), self.save), tool("trash", _("Smazat vlastní"), self.delete), None,
                              button(_("Vynulovat"), "restore", self.reset), stretch=False))
        h = QHBoxLayout()
        h.setContentsMargins(20, 18, 20, 14)
        h.setSpacing(4)
        self.sl = [EqSlider("PRE", c["eq_preamp"])]
        h.addWidget(self.sl[0], 1)
        h.addSpacing(26)
        for i, f in enumerate(dsp.BANDS):
            s = EqSlider(f"{f // 1000}k" if f >= 1000 else str(f), c["eq_bands"][i])
            self.sl.append(s)
            h.addWidget(s, 1)
        self.t = QTimer(self)
        self.t.setSingleShot(True)
        self.t.timeout.connect(store.save)
        for s in self.sl:
            s.changed.connect(self.moved)
        self.v.addWidget(card(h), 3)

        b = QVBoxLayout()
        b.setContentsMargins(20, 14, 20, 14)
        b.setSpacing(8)
        b.addWidget(label(_("Přechody a hlasitost"), "H2"))
        self.xf = QComboBox()
        for n in (0, 1, 2, 3, 5, 8, 12):
            self.xf.addItem(_("Bez mezery (gapless)") if n == 0 else _("Prolnout {n} s").format(n=n), n)
        self.xf.setCurrentIndex(max(0, self.xf.findData(c["crossfade"])))
        self.xf.activated.connect(lambda _i: (store.put("crossfade", self.xf.currentData()), self.pl.reprepare()))
        rg = QCheckBox(_("Srovnat hlasitost skladeb podle značek ReplayGain"))
        rg.setChecked(c["replaygain"])
        rg.toggled.connect(lambda v: store.put("replaygain", v))
        b.addLayout(Flow(label(_("Mezi skladbami"), "Muted"), self.xf, 20, rg))
        self.v.addWidget(card(b))
        self.v.addStretch(1)
        self.fill()

    def shown(self):
        c = store.cfg()
        self.on.setChecked(c["eq_on"])
        for s, v in zip(self.sl, [c["eq_preamp"]] + c["eq_bands"]):
            s.set(v)
        self.match()

    def fill(self):
        self.pre.clear()
        self.pre.addItem(_("Vlastní"), None)
        for n, v in dsp.PRESETS.items():
            self.pre.addItem(_(n), v)
        for n, v in store.get("eq_presets").items():
            self.pre.addItem("★ " + n, v)
        self.match()

    def match(self):
        b = store.get("eq_bands")
        i = next((i for i in range(1, self.pre.count()) if self.pre.itemData(i) == b), 0)
        self.pre.setCurrentIndex(i)

    def toggled(self, v):
        store.put("eq_on", v)
        self.pl.apply_eq()

    def moved(self, _v=0):
        store.put("eq_preamp", self.sl[0].v, False)
        store.put("eq_bands", [s.v for s in self.sl[1:]], False)
        self.on.setChecked(True)
        self.pl.apply_eq()
        self.match()
        self.t.start(600)

    def preset(self, i):
        v = self.pre.itemData(i)
        if v:
            for s, x in zip(self.sl[1:], v):
                s.set(float(x))
            self.sl[0].set(-max(0.0, max(v)) / 2)       # rezerva proti přebuzení
            self.moved()

    def reset(self):
        for s in self.sl:
            s.set(0.0)
        self.moved()

    def save(self):
        n, ok = QInputDialog.getText(self, _("Uložit předvolbu"), _("Název předvolby:"))
        if ok and n.strip():
            store.get("eq_presets")[n.strip()[:40]] = list(store.get("eq_bands"))
            store.save()
            self.fill()

    def delete(self):
        n = self.pre.currentText()
        if n.startswith("★ ") and store.get("eq_presets").pop(n[2:], None):
            store.save()
            self.fill()
        else:
            self.app.toast(_("Vyberte vlastní předvolbu označenou hvězdičkou."))


class VisPage(Page):
    NAMES = [("bars", "Sloupce se špičkami"), ("mirror", "Zrcadlo"), ("wave", "Osciloskop"), ("circle", "Kruh"),
             ("fall", "Vodopád"), ("tunnel", "Tunel")]

    def __init__(self, app):
        super().__init__(app, _("Vizualizace"))
        self.chips = {}
        row = Flow(stretch=False)
        row.setSpacing(5)
        for k, n in self.NAMES:
            b = button(_(n), None, lambda k=k: self.pick(k), "Chip")
            b.setCheckable(True)
            self.chips[k] = b
            row.addWidget(b)
        row.addStretch()
        row.addWidget(button("", "full", self.full, "Primary", tip=_("Na celou obrazovku") + " (F11)"))
        self.v.addLayout(row)
        self.vis = BigVis(self.pl)
        self.vis.leave.connect(self.full)
        self.box = QVBoxLayout()
        self.box.addWidget(self.vis)
        self.v.addLayout(self.box, 1)
        self.pick(store.get("vis_big"))

    def pick(self, k):
        k = k if k in self.chips else "bars"
        store.put("vis_big", k)
        for n, b in self.chips.items():
            b.setChecked(n == k)

    def full(self):
        w = self.vis
        if w.isFullScreen():
            w.setWindowFlags(Qt.WindowType.Widget)
            w.unsetCursor()
            self.box.addWidget(w)
            w.show()
            self.pick(store.get("vis_big"))
        else:
            w.setParent(None)
            w.setWindowTitle("AudioForge")
            w.setCursor(Qt.CursorShape.BlankCursor)
            w.showFullScreen()
            w.setFocus()


class LastfmPage(Page):
    PERIODS = [("7day", "Týden"), ("1month", "Měsíc"), ("12month", "Rok"), ("overall", "Celkem")]

    def __init__(self, app):
        super().__init__(app, "Last.fm")
        self.token, self.poll = None, QTimer(self)
        self.poll.setInterval(3000)
        self.poll.timeout.connect(self.check)
        self.tries = 0
        # klíč aplikace
        k = QVBoxLayout()
        k.setContentsMargins(20, 16, 20, 16)
        k.setSpacing(9)
        k.addWidget(label(_("Klíč aplikace"), "H2"))
        k.addWidget(label(_("Last.fm vydává nové klíče jen předplatitelům Last.fm Pro. Máte-li klíč, zkopírujte sem API key "
                            "a Shared secret. Bez něj funguje vše kromě zápisu poslechu a srdíček."), "Muted", True))
        self.key, self.sec = QLineEdit(), QLineEdit()
        self.key.setPlaceholderText("API key")
        self.sec.setPlaceholderText("Shared secret")
        self.sec.setEchoMode(QLineEdit.EchoMode.Password)
        k.addWidget(self.key)
        k.addWidget(self.sec)
        k.addLayout(Flow(button(_("Zaregistrovat na Last.fm"), "external",
                                lambda: webbrowser.open("https://www.last.fm/api/account/create")),
                         button(_("Uložit klíč"), "save", self.save_key, "Primary")))
        self.kcard = card(k)
        self.v.addWidget(self.kcard)
        o = QVBoxLayout()
        o.setContentsMargins(20, 16, 20, 16)
        o.setSpacing(9)
        self.ohead = label(_("Bez vlastního klíče"), "H2")
        o.addWidget(self.ohead)
        self.otext = label("", "Muted", True)
        o.addWidget(self.otext)
        self.ob = {"install": button(_("Nainstalovat mpris-scrobbler"), "plus", self.ms_install, "Primary"),
                   "login": button(_("Přihlásit k Last.fm"), "user", self.ms_login, "Primary"),
                   "finish": button(_("Přístup jsem potvrdil"), "check", self.ms_finish, "Primary"),
                   "off": button(_("Vypnout zápis"), "power", self.ms_off),
                   "pano": button("Pano Scrobbler", "external",
                                  lambda: webbrowser.open("https://kawaiidango.github.io/pano-scrobbler/"))}
        for b in self.ob.values():
            b.hide()            # ukáže se jen to, co má zrovna smysl
        o.addLayout(Flow(*self.ob.values()))
        self.ms_wait = False
        self.ocard = card(o)
        self.v.addWidget(self.ocard)
        # účet
        a = QVBoxLayout()
        a.setContentsMargins(20, 16, 20, 16)
        a.setSpacing(10)
        self.who = label("", "H2")
        self.note = label("", "Muted", True)
        self.login = button(_("Přihlásit se"), "user", self.do_login, "Primary")
        self.out = button(_("Odhlásit"), "power", self.do_logout)
        self.chk = button(_("Změnit klíč"), "edit", lambda: self.kcard.setVisible(True))
        a.addLayout(Flow(self.who, None, self.chk, self.login, self.out, stretch=False))
        a.addWidget(self.note)
        c = store.get("lastfm")
        self.sc = QCheckBox(_("Zapisovat poslech (scrobbling)"))
        self.sr = QCheckBox(_("Zapisovat i skladby z internetových rádií"))
        self.sc.setChecked(c["scrobble"])
        self.sr.setChecked(c["radio"])
        self.sc.toggled.connect(lambda v: self.opt("scrobble", v))
        self.sr.toggled.connect(lambda v: self.opt("radio", v))
        a.addWidget(self.sc)
        a.addWidget(self.sr)
        self.acard = card(a)
        self.v.addWidget(self.acard)
        self.stats = QWidget()
        g = QHBoxLayout(self.stats)
        g.setContentsMargins(0, 0, 0, 0)
        g.setSpacing(14)
        lv, rv = QVBoxLayout(), QVBoxLayout()
        lv.addWidget(label(_("Naposledy hrálo"), "H3"))
        self.recent = RowList()
        self.recent.empty = _("Zatím nic.")
        lv.addWidget(self.recent)
        self.per = QComboBox()
        for p, n in self.PERIODS:
            self.per.addItem(_(n), p)
        self.per.setCurrentIndex(1)
        self.per.activated.connect(lambda _i: self.load())
        rv.addLayout(Flow(label(_("Nejhranější interpreti"), "H3"), None, self.per, stretch=False))
        self.top = RowList()
        self.top.empty = _("Zatím nic.")
        rv.addWidget(self.top)
        g.addLayout(lv, 3)
        g.addLayout(rv, 2)
        self.v.addWidget(self.stats, 1)
        self.fill = QWidget()
        self.v.addWidget(self.fill, 1)
        self.pl.lastfmChanged.connect(self.state)
        self.state()

    def opt(self, k, v):
        store.get("lastfm")[k] = v
        store.save()

    # --- zápis přes samostatný program ---
    def ms_state(self):
        on, inst = mscrob.active(), mscrob.installed()
        show = "off" if on else "finish" if self.ms_wait else "login" if inst else "install" if mscrob.installable() else None
        for k, b in self.ob.items():
            b.setVisible(k == show or k == "pano" and not on)
            b.setEnabled(True)
        self.ohead.setText(_("Poslech zapisuje mpris-scrobbler") if on else _("Bez vlastního klíče"))
        self.otext.setText(
            _("AudioForge hlásí skladby systému a mpris-scrobbler je posílá do vašeho profilu Last.fm. Zapisuje i jiné "
              "přehrávače, které skladbu hlásí, třeba prohlížeč.") if on else
            _("Potvrďte přístup v prohlížeči a pak klikněte sem.") if self.ms_wait else
            _("Poslech může zapisovat samostatný program mpris-scrobbler, předplatné ani klíč k tomu nepotřebujete. Zapisuje "
              "i jiné přehrávače, které hlásí skladbu systému.") if show else
            _("AudioForge hlásí právě hranou skladbu systému. Nainstalujte Pano Scrobbler, přihlaste se v něm k Last.fm nebo "
              "ListenBrainz a mezi aplikacemi povolte AudioForge. Poslech pak zapisuje on."))

    def _ms(self, fn, wait=False, busy=""):
        for b in self.ob.values():
            b.setEnabled(False)
        if busy:
            self.otext.setText(busy)

        def ok(_r):
            self.ms_wait = wait
            self.ms_state()

        def bad(e):
            self.ms_wait = False
            self.ms_state()
            self.app.toast(_("Přístup ještě není potvrzený, zkuste to znovu.") if str(e) == "session" else
                           _("Nepovedlo se: {e}").format(e=e))
        workers.run(fn, ok, bad)

    def ms_install(self):
        self._ms(mscrob.install, busy=_("Instaluji, systém si řekne o heslo správce…"))

    def ms_login(self):
        self._ms(mscrob.login, wait=True)

    def ms_finish(self):
        self._ms(mscrob.finish)

    def ms_off(self):
        self._ms(mscrob.logout)

    def save_key(self):
        a, b = self.key.text().strip(), self.sec.text().strip()
        if len(a) != 32 or len(b) != 32:
            self.app.toast(_("Klíč i secret mají mít 32 znaků."))
            return
        c = store.get("lastfm")
        c.update(key=a, secret=b, session="", user="")
        store.save()
        self.state()

    def state(self):
        r, lg, c = lastfm.ready(), lastfm.logged(), store.get("lastfm")
        self.kcard.setVisible(not r)
        self.ocard.setVisible(not lg)
        self.ms_state()
        self.acard.setVisible(r)
        self.login.setVisible(not lg)
        self.out.setVisible(lg)
        self.chk.setVisible(not lg and bool(c["key"]))
        self.stats.setVisible(lg)
        self.fill.setVisible(not lg)
        self.who.setText(_("Přihlášen: {u}").format(u=c["user"]) if lg else _("Nepřihlášeno"))
        n = len(lastfm.pending())
        self.note.setText(_("Čeká na odeslání: {n}").format(n=n) if n else _("Poslech se zapisuje do vašeho profilu.") if lg
                          else _("Otevře se prohlížeč, tam jen potvrdíte přístup. Heslo AudioForge nikdy neuvidí."))
        if lg and self.isVisible():
            self.load()

    def shown(self):
        self.state()

    def do_login(self):
        self.login.setEnabled(False)

        def ok(t):
            self.token, self.tries = t, 0
            webbrowser.open(lastfm.auth_url(t))
            self.note.setText(_("Potvrďte přístup v prohlížeči, tady se to samo dokončí."))
            self.poll.start()

        def bad(e):
            self.login.setEnabled(True)
            self.note.setText(_("Last.fm odmítl klíč aplikace, zkontrolujte ho.") if getattr(e, "code", 0) in (10, 13, 26)
                              else f"Last.fm: {e}")
            if getattr(e, "code", 0) in (10, 13, 26):
                self.kcard.setVisible(True)
        workers.run(lastfm.get_token, ok, bad)

    def check(self):
        self.tries += 1
        if self.tries > 100:
            self.poll.stop()
            self.login.setEnabled(True)
            return self.note.setText(_("Přihlášení vypršelo, zkuste to znovu."))
        tok = self.token

        def ok(u):
            if u and self.poll.isActive():
                self.poll.stop()
                self.login.setEnabled(True)
                self.app.toast(_("Přihlášeno k Last.fm jako {u}.").format(u=u))
                self.state()
                self.pl.flush_scrobbles()
        workers.run(lambda: lastfm.get_session(tok), ok, pool="serial")
        return None

    def do_logout(self):
        lastfm.logout()
        self.state()

    def load(self):
        def rec(r):
            now = time.time()

            def ago(t):
                d = int(now - t) // 60
                return _("teď") if not t or d < 1 else f"{d} min" if d < 60 else f"{d // 60} h" if d < 1440 else \
                    _("{n} dní").format(n=d // 1440)
            self.recent.m.set([{"title": x["title"], "sub": x["artist"], "tile": "music", "right": ago(x["time"])} for x in r])
        workers.run(lastfm.recent, rec, lambda e: self.note.setText(f"Last.fm: {e}"))
        p = self.per.currentData()
        workers.run(lambda: lastfm.top_artists(p), lambda r: self.top.m.set(
            [{"title": n, "sub": _("{n} přehrání").format(n=c)} for n, c in r]))


def skin_thumb(c, w=196, h=112):
    """Zmenšený náhled okna v barvách skinu."""
    pm = QPixmap(w * 2, h * 2)
    pm.setDevicePixelRatio(2)
    pm.fill(QColor(c["bg"]))
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(Qt.PenStyle.NoPen)

    def box(x, y, bw, bh, col, r=4):
        p.setBrush(QColor(col))
        p.drawRoundedRect(x, y, bw, bh, r, r)
    box(0, 0, 40, h, c["side"], 0)
    for i in range(5):
        box(7, 12 + i * 13, 26, 6, c["accent"] if i == 0 else c["hover"], 3)
    box(48, 8, w - 56, 48, c["surface"], 6)
    box(54, 14, w - 68, 28, c["lcd"], 4)
    box(60, 20, 34, 5, c["lcd_fg"], 2)
    box(60, 30, 22, 5, c["lcd_dim"], 2)
    for i, v in enumerate((9, 15, 20, 13, 17, 8, 12, 18, 10, 14, 7, 5)):
        for k in range(v // 4):
            q = c["viz"][min(2, k * 3 // 5)]
            box(104 + i * 6, 38 - k * 4, 4, 3, q, 1)
    box(54, 47, w - 68, 3, c["border"], 1)
    box(54, 47, 60, 3, c["accent"], 1)
    for i in range(4):
        box(48, 63 + i * 12, w - 56, 9, c["surface2"] if i % 2 else c["surface"], 3)
        box(53, 66 + i * 12, 40 + i * 13 % 30, 3, c["accent"] if i == 1 else c["text"], 1)
    p.end()
    return pm


class SkinsPage(Page):
    def __init__(self, app):
        super().__init__(app, _("Skiny"), _("umí i klasické skiny Winampu (.wsz)"))
        self.v.addLayout(Flow(button(_("Přidat skin"), "plus", self.add, "Primary"), button(_("Vytvořit vlastní"), "palette", self.create),
                              button(_("Stáhnout skiny Winampu"), "external", lambda: webbrowser.open("https://skins.webamp.org/"),
                                     tip="skins.webamp.org"),
                              None, button(_("Klasické okno"), "window", app.to_classic), stretch=False))
        sc = QScrollArea()
        sc.setWidgetResizable(True)
        self.body = QWidget()
        self.g = QGridLayout(self.body)
        self.g.setContentsMargins(0, 0, 6, 0)
        self.g.setSpacing(14)
        self.g.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        sc.setWidget(self.body)
        self.v.addWidget(sc, 1)
        self.cols = 0

    def shown(self):
        self.refresh()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if self.isVisible() and max(1, (self.width() - 50) // 234) != self.cols:
            self.refresh()

    def refresh(self):
        while self.g.count():
            w = self.g.takeAt(0).widget()
            if w:
                w.hide()
                w.deleteLater()
        self.cols = max(1, (self.width() - 50) // 234)
        for i, (sid, name, kind) in enumerate(skins.names()):
            c = skins.colors(sid)
            v = QVBoxLayout()
            v.setContentsMargins(11, 11, 11, 9)
            v.setSpacing(7)
            im = label("")
            im.setPixmap(skin_thumb(c))
            v.addWidget(im)
            on = sid == store.get("theme")
            n = label(_(name) if kind == "builtin" else name, "H3")
            n.setMaximumWidth(130)
            row = Flow(n, None, stretch=False)
            row.setSpacing(2)
            if kind != "builtin":
                row.addWidget(tool("trash", _("Odebrat skin"), lambda s=sid: self.remove(s), 16))
            if kind == "custom":
                row.addWidget(tool("edit", _("Upravit barvy"), lambda s=sid, n=name: self.create(s, n), 16))
            if on:
                b = label("")
                b.setPixmap(theme.pixmap("check", theme.TINT["check"], 20, 2.4))
                row.addWidget(b)
            v.addLayout(row)
            f = card(v)
            f.setFixedWidth(220)
            f.setCursor(Qt.CursorShape.PointingHandCursor)
            if on:
                f.setStyleSheet(f"#Card {{ border: 2px solid {theme.T['accent']}; }}")
            f.mousePressEvent = lambda _e, s=sid: QTimer.singleShot(0, lambda: self.app.set_skin(s))
            self.g.addWidget(f, i // self.cols, i % self.cols)

    def add(self):
        ps, _f = QFileDialog.getOpenFileNames(self, _("Přidat skin"), "", _("Skiny") + " (*.wsz *.zip *.afskin)")
        self.install(ps)

    def install(self, ps):
        last = None
        for p in ps:
            try:
                last = skins.install(p)
            except Exception as e:  # noqa: BLE001 – cizí soubor může být poškozený jakkoli
                self.app.toast(f"{os.path.basename(p)}: {e}")
        if last:
            self.app.set_skin(last)

    def remove(self, sid):
        if ask(self, _("Odebrat tento skin?")):
            skins.remove(sid)
            self.app.set_skin("dark" if store.get("theme") == sid else store.get("theme"))

    def create(self, sid=None, name=""):
        old = store.get("theme")
        d = SkinDialog(self, name or _("Můj skin"), skins.colors(sid or old), self.app.paint_colors)
        if d.exec():
            new = skins.save_custom(d.name.text().strip() or _("Můj skin"), d.c)
            if sid and new != sid:
                skins.remove(sid)
            self.app.set_skin(new)
        else:
            self.app.set_skin(old)
