"""Tabulka skladeb (playlist, knihovna, výsledky) s řazením, přetahováním a nabídkou."""
import os

from PyQt6.QtCore import QAbstractTableModel, QMimeData, QModelIndex, QPoint, Qt, QUrl, pyqtSignal
from PyQt6.QtGui import QColor, QFont
from PyQt6.QtWidgets import QAbstractItemView, QHeaderView, QMenu, QTableView

from . import store
from .i18n import tr as _
from .library import fold
from .theme import T, tinted
from .widgets import empty_text, fmt

COLS = {"n": "#", "title": "Název", "artist": "Interpret", "album": "Album", "year": "Rok", "genre": "Žánr",
        "duration": "Délka", "bpm": "BPM", "key": "Tónina"}
MIME = "application/x-audioforge-rows"


class TrackModel(QAbstractTableModel):
    moved = pyqtSignal(list, int)
    dropped = pyqtSignal(list, int)

    def __init__(self, cols, drag=False):
        super().__init__()
        self.cols, self.drag = cols, drag
        self.rows, self.now, self.info = [], None, {}

    def set(self, rows):
        self.beginResetModel()
        self.rows = rows
        self.endResetModel()

    def set_now(self, t):
        self.now = t
        if self.rows:
            self.dataChanged.emit(self.index(0, 0), self.index(len(self.rows) - 1, len(self.cols) - 1))

    def rowCount(self, p=QModelIndex()):
        return 0 if p.isValid() else len(self.rows)

    def columnCount(self, p=QModelIndex()):
        return 0 if p.isValid() else len(self.cols)

    def headerData(self, s, o, role=Qt.ItemDataRole.DisplayRole):
        if o == Qt.Orientation.Horizontal and role == Qt.ItemDataRole.DisplayRole:
            return _(COLS[self.cols[s]])
        return None

    def is_now(self, t):
        return t is self.now or (self.now is not None and not self.drag and t.path == self.now.path)

    def data(self, i, role=Qt.ItemDataRole.DisplayRole):
        t, c = self.rows[i.row()], self.cols[i.column()]
        if role == Qt.ItemDataRole.DisplayRole:
            if c == "n":
                return "" if self.is_now(t) else str(i.row() + 1 if self.drag else t.trackno or "")
            if c in ("bpm", "key"):
                v = self.info.get(t.path, {}).get(c)
                return (f"{v:.1f}" if c == "bpm" else v) if v else ""
            if c == "duration":
                return _("živě") if t.live else fmt(t.duration) if t.duration else ""
            if c == "title":
                return t.title or os.path.splitext(os.path.basename(t.path))[0]
            if c == "genre" and t.live:
                return ""
            return getattr(t, c)
        if role == Qt.ItemDataRole.DecorationRole and c == "n" and self.is_now(t):
            return tinted("play", 14, fill=True)
        if role == Qt.ItemDataRole.ForegroundRole:
            if self.is_now(t):
                return QColor(T["accent"])
            return None if c == "title" else QColor(T["muted"])
        if role == Qt.ItemDataRole.FontRole and (c == "title" or self.is_now(t)):
            f = QFont()
            f.setPixelSize(13)
            f.setBold(True)
            return f
        if role == Qt.ItemDataRole.TextAlignmentRole and c in ("n", "duration", "bpm"):
            return int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        if role == Qt.ItemDataRole.ToolTipRole and c == "title":
            return t.path
        return None

    def flags(self, i):
        f = Qt.ItemFlag.ItemIsEnabled
        if i.isValid():
            return f | Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsDragEnabled
        return f | Qt.ItemFlag.ItemIsDropEnabled if self.drag else f

    def supportedDropActions(self):
        return Qt.DropAction.MoveAction | Qt.DropAction.CopyAction

    def mimeTypes(self):
        return [MIME, "text/uri-list"]

    def mimeData(self, idx):
        m = QMimeData()
        rows = sorted({i.row() for i in idx})
        m.setData(MIME, ",".join(map(str, rows)).encode())
        m.setUrls([QUrl.fromLocalFile(self.rows[r].path) for r in rows if self.rows[r].kind == "file"])
        return m

    def dropMimeData(self, m, _a, row, _c, parent):
        at = row if row >= 0 else parent.row() if parent.isValid() else len(self.rows)
        if m.hasFormat(MIME):
            self.moved.emit([int(x) for x in bytes(m.data(MIME)).decode().split(",") if x], at)
            return False            # řádky přesune přehrávač, tabulka je nesmí smazat
        if m.hasUrls():
            self.dropped.emit([u.toLocalFile() or u.toString() for u in m.urls()], at)
            return False
        return False


class TrackTable(QTableView):
    play = pyqtSignal(object)
    menu = pyqtSignal(list, QPoint)
    delete = pyqtSignal(list)

    def __init__(self, cols, drag=False, widths=None):
        super().__init__()
        self.m = TrackModel(cols, drag)
        self.empty = ""
        self.setModel(self.m)
        self.setShowGrid(False)
        self.setAlternatingRowColors(True)
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setWordWrap(False)
        self.verticalHeader().hide()
        self.verticalHeader().setDefaultSectionSize(34)
        self.verticalHeader().setMinimumSectionSize(20)
        h = self.horizontalHeader()
        h.setHighlightSections(False)
        h.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        h.setMinimumSectionSize(36)
        w = {"n": 46, "duration": 70, "year": 58, "genre": 100, "bpm": 62, "key": 62} | (widths or {})
        for i, c in enumerate(cols):
            if c in ("title", "artist", "album"):
                h.setSectionResizeMode(i, QHeaderView.ResizeMode.Stretch)
            else:
                h.setSectionResizeMode(i, QHeaderView.ResizeMode.Interactive)
                self.setColumnWidth(i, w[c])
        self.setDragEnabled(True)
        if drag:
            self.setAcceptDrops(True)
            self.setDropIndicatorShown(True)
            self.setDragDropMode(QAbstractItemView.DragDropMode.DragDrop)
            self.setDragDropOverwriteMode(False)
            self.setDefaultDropAction(Qt.DropAction.MoveAction)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(
            lambda p: self.indexAt(p).isValid() and self.menu.emit(self.selected(), self.viewport().mapToGlobal(p)))
        self.doubleClicked.connect(lambda i: self.play.emit(self.m.rows[i.row()]))

    def selected(self):
        return [self.m.rows[i.row()] for i in sorted(self.selectionModel().selectedRows(), key=lambda i: i.row())]

    def set(self, rows):
        keep, sc = {t.uid for t in self.selected()}, self.verticalScrollBar().value()
        self.m.set(rows)
        if keep and len(rows) < 3000:
            from PyQt6.QtCore import QItemSelection, QItemSelectionModel
            s = QItemSelection()
            for i, t in enumerate(rows):
                if t.uid in keep:
                    s.select(self.m.index(i, 0), self.m.index(i, 0))
            self.selectionModel().select(s, QItemSelectionModel.SelectionFlag.Select | QItemSelectionModel.SelectionFlag.Rows)
        self.verticalScrollBar().setValue(sc)

    def show_track(self, t):
        for i, x in enumerate(self.m.rows):
            if x is t:
                self.scrollTo(self.m.index(i, 0))

    def startDrag(self, _actions):
        from PyQt6.QtGui import QDrag
        idx = self.selectionModel().selectedRows()
        if idx:
            d = QDrag(self)
            d.setMimeData(self.m.mimeData(idx))
            d.exec(Qt.DropAction.MoveAction | Qt.DropAction.CopyAction, Qt.DropAction.MoveAction)

    def dropEvent(self, e):
        if e.source() not in (None, self) or not self.m.drag:
            return e.ignore()
        i = self.indexAt(e.position().toPoint())
        at = len(self.m.rows)
        if i.isValid():
            r = self.visualRect(i)
            at = i.row() + (e.position().y() > r.center().y())
        self.m.dropMimeData(e.mimeData(), None, at, 0, QModelIndex())
        e.setDropAction(Qt.DropAction.CopyAction)
        e.accept()

    def dragEnterEvent(self, e):
        super().dragEnterEvent(e)
        if self.m.drag and e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dragMoveEvent(self, e):
        super().dragMoveEvent(e)
        if self.m.drag and (e.mimeData().hasUrls() or e.mimeData().hasFormat(MIME)):
            e.accept()

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and self.currentIndex().isValid():
            self.play.emit(self.m.rows[self.currentIndex().row()])
        elif e.key() == Qt.Key.Key_Delete and self.selected():
            self.delete.emit(self.selected())
        else:
            super().keyPressEvent(e)

    def paintEvent(self, e):
        super().paintEvent(e)
        if not self.m.rows and self.empty:
            empty_text(self, self.empty)


def sort_key(col):
    return {"title": lambda t: fold(t.title), "artist": lambda t: (fold(t.artist), fold(t.album), t.discno, t.trackno),
            "album": lambda t: (fold(t.album), t.discno, t.trackno), "duration": lambda t: t.duration,
            "path": lambda t: t.path.lower(), "year": lambda t: t.year, "genre": lambda t: fold(t.genre)}[col]


def styled_menu(parent, items):
    """items: (ikona, text, funkce) | None = čára | (ikona, text, [podnabídka])"""
    m = QMenu(parent)
    for it in items:
        if it is None:
            m.addSeparator()
        elif isinstance(it[2], list):
            s = styled_menu(m, it[2])
            s.setTitle(it[1])
            if it[0]:
                s.setIcon(tinted(it[0]))
            m.addMenu(s)
        else:
            a = m.addAction(tinted(it[0]), it[1]) if it[0] else m.addAction(it[1])
            a.triggered.connect(lambda _c=False, f=it[2]: f())
    return m


def playlist_dir():
    return store.data_dir("playlists")
