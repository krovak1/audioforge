"""Uložené playlisty v Knihovně: vytvořit, naplnit, přeskládat, přejmenovat, smazat."""
import os
import random

from PyQt6.QtCore import QSize, Qt
from PyQt6.QtWidgets import QHBoxLayout, QInputDialog, QListWidget, QListWidgetItem, QMessageBox, QVBoxLayout, QWidget

from . import library, player, playlistio, share, tags, workers
from .i18n import tr as _
from .recorder import safe_name, unique
from .tracktable import TrackTable, playlist_dir, styled_menu
from .widgets import button, fmt, label, tool

FAV = "fav:"         # Oblíbené mezi uloženými playlisty


def files():
    """[(název, cesta)] uložených playlistů podle abecedy."""
    return [(f[:-5], os.path.join(playlist_dir(), f)) for f in sorted(os.listdir(playlist_dir()), key=str.lower) if f.lower().endswith(".m3u8")]


def read(path):
    """Skladby playlistu; co je v knihovně, má i album a ostatní značky."""
    ts = playlistio.load(path)
    by = library.by_path([t.path for t in ts])
    # stejná skladba smí být v playlistu víckrát, každý řádek je vlastní objekt
    return [type(t).from_dict(by[t.path].to_dict()) if t.path in by else t for t in ts]


def ask_name(parent, title, text=""):
    n, ok = QInputDialog.getText(parent, title, _("Název playlistu:"), text=text)
    return safe_name(n) if ok and n.strip() else ""


class SavedLists(QWidget):
    """Obsah vybraného playlistu. Seznam playlistů (ls) si stránka umístí vlevo."""
    def __init__(self, page):
        super().__init__()
        self.page, self.app, self.pl = page, page.app, page.pl
        self.cur, self.gen, self.tracks, self.ready = "", 0, [], False
        # vlevo
        self.left = QWidget()
        v = QVBoxLayout(self.left)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(8)
        v.addWidget(button(_("Nový playlist"), "plus", self.new, "Primary"))
        self.ls = QListWidget()
        self.ls.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.ls.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.ls.currentItemChanged.connect(lambda i, _o: self.open(i.data(Qt.ItemDataRole.UserRole) if i else ""))
        self.ls.itemDoubleClicked.connect(lambda _i: self.play())
        self.ls.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.ls.customContextMenuRequested.connect(self.list_menu)
        v.addWidget(self.ls, 1)
        # vpravo
        v = QVBoxLayout(self)
        v.setContentsMargins(8, 0, 0, 0)
        v.setSpacing(8)
        h = QHBoxLayout()
        h.setSpacing(6)
        self.name, self.info = label("", "H2"), label("", "Muted")
        h.addWidget(self.name)
        h.addWidget(self.info)
        h.addStretch()
        self.acts = [button(_("Přehrát"), "play", self.play, "Primary"), tool("shuffle", _("Zamíchat"), self.mixed, 18)]
        self.edits = [tool("edit", _("Přejmenovat"), self.rename, 18), tool("trash", _("Smazat playlist"), self.delete, 18)]
        for b in self.acts + self.edits:
            h.addWidget(b)
        v.addLayout(h)
        self.table = TrackTable(["n", "title", "artist", "album", "duration"], drag=True)
        self.table.play.connect(self.start)
        self.table.delete.connect(self.remove)
        self.table.menu.connect(lambda ts, p: self.app.track_menu(ts, p, "library", None if self.cur == "" else lambda: self.remove(ts)))
        self.table.m.moved.connect(self.move_rows)
        self.table.m.dropped.connect(self.dropped)
        v.addWidget(self.table, 1)
        self.pl.changed.connect(lambda: self.table.m.set_now(self.pl.current))
        self.show_state()

    # --- seznam ---
    def reload(self, pick=None):
        """Znovu přečte playlisty z disku a nechá vybraný, který byl; pick = cesta, která se má vybrat."""
        pick = pick or self.cur
        self.ls.blockSignals(True)
        self.ls.clear()
        rows = ([("♥  " + _("Oblíbené"), FAV)] if share.favs().list() else []) + files()
        at = -1
        for i, (n, p) in enumerate(rows):
            it = QListWidgetItem(n)
            it.setData(Qt.ItemDataRole.UserRole, p)
            it.setSizeHint(QSize(0, 34))
            it.setToolTip(n)
            self.ls.addItem(it)
            at = i if p == pick else at
        self.ls.setCurrentRow(at if at >= 0 else 0 if rows else -1)
        self.ls.blockSignals(False)
        self.open(rows[at if at >= 0 else 0][1] if rows else "")

    def open(self, path):
        # než se nový playlist načte, nesmí se do něj uložit skladby toho předchozího
        self.ready = False
        if self.cur != (path or ""):
            self.tracks = []
        self.cur = path or ""
        self.gen += 1
        gen = self.gen
        if not self.cur:
            self.tracks = []
            self.show_state()
            return

        def ok(ts):
            if gen == self.gen:
                self.tracks, self.ready = ts, True
                self.show_state()
        workers.run(lambda: share.fav_tracks()[0] if path == FAV else read(path), ok, lambda e: self.app.toast(_("Nepovedlo se: {e}").format(e=e)))

    def title(self):
        return _("Oblíbené") if self.cur == FAV else os.path.basename(self.cur)[:-5]

    def show_state(self):
        n = len(self.tracks)
        self.name.setText(self.title() if self.cur else "")
        self.info.setText(f"{n} {self.page.plural(n)} · {fmt(sum(t.duration or 0 for t in self.tracks))}" if n else "")
        for b in self.acts:
            b.setVisible(bool(self.cur))
            b.setEnabled(n > 0)
        for b in self.edits:
            b.setVisible(bool(self.cur) and self.cur != FAV)
        self.table.empty = _("Playlist je prázdný. Přetáhněte sem hudbu, nebo v Knihovně klepněte pravým tlačítkem na skladbu, album, interpreta či složku "
                             "a zvolte Přidat do playlistu.") if self.cur else _("Zatím tu není žádný playlist. Vytvořte ho tlačítkem Nový playlist.")
        self.table.m.now = self.pl.current
        self.table.set(list(self.tracks))

    # --- přehrávání ---
    def copies(self):
        """Fronta dostane vlastní kopie, aby se úpravy playlistu a fronty nemíchaly."""
        return [type(t).from_dict(t.to_dict()) for t in self.tracks]

    def play(self):
        if self.tracks:
            self.pl.replace(self.copies())

    def start(self, t):
        ts = self.copies()
        self.pl.replace(ts, start=ts[next(i for i, x in enumerate(self.tracks) if x is t)])

    def mixed(self):
        ts = self.copies()
        random.shuffle(ts)
        self.pl.replace(ts)

    # --- úpravy ---
    def changed(self, pick=None):
        self.app.pages["list"].load_saved()         # rozešle i do cloudu a na Domů; seznam tady obnoví signál
        self.reload(pick)

    def store(self, tracks):
        self.tracks = tracks
        playlistio.save(self.cur, tracks, relative=False)
        self.show_state()
        self.app.pages["list"].load_saved()

    def new(self):
        n = ask_name(self, _("Nový playlist"))
        if n:
            p = unique(os.path.join(playlist_dir(), n + ".m3u8"))
            playlistio.save(p, [], relative=False)
            self.changed(p)

    def rename(self):
        if self.cur in ("", FAV):
            return
        n = ask_name(self, _("Přejmenovat playlist"), self.title())
        if not n or n == self.title():
            return
        p = os.path.join(playlist_dir(), n + ".m3u8")
        if os.path.exists(p) and library.fold(n) != library.fold(self.title()):
            self.app.toast(_("Playlist „{n}“ už existuje.").format(n=n))
            return
        playlistio.calm(os.replace, self.cur, p)
        self.changed(p)

    def delete(self):
        if self.cur in ("", FAV):
            return
        if QMessageBox.question(self, "AudioForge", _("Smazat uložený playlist „{n}“? Hudba zůstane.").format(n=self.title())) == QMessageBox.StandardButton.Yes:
            playlistio.calm(os.remove, self.cur)
            self.changed()

    def remove(self, ts):
        if self.cur == FAV:
            return self.pl.love(ts)
        if self.cur and self.ready:
            ids = {id(t) for t in ts}
            self.store([t for t in self.tracks if id(t) not in ids])

    def move_rows(self, rows, at):
        if self.cur in ("", FAV) or not self.ready:
            return
        pick, items = set(rows), self.tracks
        self.store([t for i, t in enumerate(items[:at]) if i not in pick] + [items[r] for r in rows if r < len(items)]
                   + [t for i, t in enumerate(items[at:], at) if i not in pick])

    def dropped(self, paths, at):
        cur = self.cur
        if cur in ("", FAV):
            return

        def job():
            ts = player.collect(paths)
            by = library.by_path([t.path for t in ts])
            return [by.get(t.path) or (tags.read(t.path) if t.kind == "file" else t) for t in ts]

        def ok(ts):
            if ts and cur == self.cur and self.ready:
                self.store(self.tracks[:at] + ts + self.tracks[at:])
        workers.run(job, ok, lambda e: self.app.toast(_("Nepovedlo se: {e}").format(e=e)))

    def list_menu(self, pos):
        i = self.ls.itemAt(pos)
        if i is None:
            return
        self.ls.setCurrentItem(i)
        m = [("play", _("Přehrát"), self.play), ("plus", _("Přidat do fronty"), lambda: self.pl.add(self.copies()))]
        if self.cur != FAV:
            m += [None, ("edit", _("Přejmenovat"), self.rename), ("trash", _("Smazat playlist"), self.delete)]
        styled_menu(self, m).exec(self.ls.viewport().mapToGlobal(pos))

