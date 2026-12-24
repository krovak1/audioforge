"""Karta Domů: náhodné album, náhodný playlist, Proud, Daily Mix a řady s obaly (podle Kinosálu)."""
import hashlib
import math
import os
import random
from collections import OrderedDict

from PyQt6.QtCore import QAbstractListModel, QModelIndex, QPoint, QPointF, QRect, QRectF, QSize, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QFontMetrics, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap, QPolygonF
from PyQt6.QtWidgets import (QAbstractItemView, QComboBox, QDialog, QHBoxLayout, QListView, QListWidget, QListWidgetItem,
                             QScrollArea, QSizePolicy, QStackedWidget, QStyledItemDelegate, QVBoxLayout, QWidget)

from . import history, home, library, playlistio, store, tags, theme, webdav, workers
from .i18n import tr as _
from .pages import Page, plural
from .theme import T
from .tracktable import TrackTable, playlist_dir
from .widgets import Flow, button, card, fmt, hue, initials, label, safe_image, tool

THUMB = 300


class Covers:
    """Náhledy obalů: paměť a disk. Soubory bývají na síti, proto se každý čte jen jednou."""
    def __init__(self, limit=260):
        self.mem, self.wait, self.limit = OrderedDict(), {}, limit

    def get(self, key, ready):
        if key in self.mem:
            self.mem.move_to_end(key)
            return self.mem[key]
        if key in self.wait:
            self.wait[key].add(ready)
            return None
        self.wait[key] = {ready}
        path, mtime = key
        f = os.path.join(store.data_dir("covers"), hashlib.sha1(f"{path}|{mtime}".encode("utf-8", "replace")).hexdigest() + ".jpg")

        def job():
            if os.path.exists(f):
                with open(f, "rb") as h:
                    b = h.read()
                return safe_image(b, THUMB) if b else None
            cloud = library.is_cloud(path)
            b = webdav.cover(path) if cloud else tags.cover(path)
            im = safe_image(b, THUMB * 2) if b else None
            if im is not None:
                s = min(im.width(), im.height())
                im = im.copy((im.width() - s) // 2, (im.height() - s) // 2, s, s)
                if s > THUMB:
                    im = im.scaled(THUMB, THUMB, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
                im.save(f, "JPG", 88)
            elif cloud or os.path.exists(path):      # bez obalu; odpojený disk se příště zkusí znovu
                with open(f, "wb"):
                    pass
            return im

        def done(im):
            self.mem[key] = QPixmap.fromImage(im) if im is not None else None
            while len(self.mem) > self.limit:
                self.mem.popitem(last=False)
            for cb in self.wait.pop(key, ()):
                try:
                    cb()
                except RuntimeError:        # řada už neexistuje
                    pass
        workers.run(job, done, lambda _e: done(None), pool="covers")
        return None


COVERS = Covers()


def paint_flow(p, r):
    """Obrázek Proudu: vlny, které se slévají do jedné. Stejný jako v AudioForge pro Android."""
    g = QLinearGradient(QPointF(r.topLeft()), QPointF(r.bottomRight()))
    for x, c in ((0, "#4f46e5"), (.5, "#0ea5e9"), (1, "#14b8a6")):
        g.setColorAt(x, QColor(c))
    p.fillRect(r, g)
    w, h = r.width(), r.height()
    p.setBrush(Qt.BrushStyle.NoBrush)
    for k in range(-2, 3):
        path = QPainterPath()
        for s in range(49):
            x = s / 48
            o = (1 - x) ** 2                # vlevo rozevřené, vpravo jedna vlna
            y = .5 + k * .13 * o + .13 * math.sin(x * 1.6 * math.pi + k * .55 * o) * (.55 + .45 * x)
            pt = QPointF(r.x() + (x * 1.06 - .03) * w, r.y() + y * h)
            path.lineTo(pt) if s else path.moveTo(pt)
        p.setPen(QPen(QColor(255, 255, 255, (255, 170, 105)[abs(k)]), h * (.026 if k else .05), cap=Qt.PenCapStyle.RoundCap))
        p.drawPath(path)


def paint_heart(p, r):
    g = QLinearGradient(QPointF(r.topLeft()), QPointF(r.bottomRight()))
    g.setColorAt(0, QColor("#f472b6"))
    g.setColorAt(1, QColor("#be123c"))
    p.fillRect(r, g)
    s, x, y = r.width() * .5, r.x() + r.width() * .25, r.y() + r.height() * .27
    h = QPainterPath(QPointF(x + s / 2, y + s * .92))
    h.cubicTo(x - s * .3, y + s * .45, x + s * .08, y - s * .22, x + s / 2, y + s * .2)
    h.cubicTo(x + s * .92, y - s * .22, x + s * 1.3, y + s * .45, x + s / 2, y + s * .92)
    p.fillPath(h, QColor("#ffffff"))


def paint_cover(p, r, it, ready, radius=11, strip=True):
    """Jeden obal, čtyři obaly, nebo barevný čtverec s iniciálami."""
    p.save()
    p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
    path = QPainterPath()
    path.addRoundedRect(QRectF(r), radius, radius)
    p.setClipPath(path)
    if it["kind"] in ("flow", "fav"):
        (paint_flow if it["kind"] == "flow" else paint_heart)(p, r)
        p.restore()
        return
    pms = [COVERS.get(c, ready) for c in it["covers"]]
    h = hue(it["title"] + it["kind"])
    g = QLinearGradient(QPointF(r.topLeft()), QPointF(r.bottomRight()))
    g.setColorAt(0, QColor.fromHsv(h, 150, 190))
    g.setColorAt(1, QColor.fromHsv((h + 45) % 360, 190, 110))
    p.fillRect(r, g)
    if len(pms) == 4 and sum(x is not None for x in pms) >= 2:
        w, hh = (r.width() + 1) // 2, (r.height() + 1) // 2
        for i, pm in enumerate(pms):
            if pm is not None:
                p.drawPixmap(QRect(r.x() + i % 2 * w, r.y() + i // 2 * hh, w, hh), pm)
    else:
        pm = next((x for x in pms if x is not None), None)
        if pm is not None:
            p.drawPixmap(r, pm)
        else:
            f = QFont(p.font())
            f.setPixelSize(max(9, int(r.height() * .34)))
            f.setBold(True)
            p.setFont(f)
            p.setPen(QColor(255, 255, 255, 225))
            p.drawText(r, Qt.AlignmentFlag.AlignCenter, initials(it["title"]))
    if strip and it["kind"] in ("mix", "best"):   # pruh s názvem mixu přes obaly
        f = QFont(p.font())
        f.setPixelSize(max(10, r.height() // 11))
        f.setBold(True)
        p.setFont(f)
        b = QRectF(r.x(), r.bottom() - r.height() * .2, r.width(), r.height() * .2 + 1)
        p.fillRect(b, QColor.fromHsv(h, 200, 120, 215))
        p.setPen(QColor("#ffffff"))
        p.drawText(b.adjusted(10, 0, -8, 0), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                   QFontMetrics(f).elidedText(it["title"], Qt.TextElideMode.ElideRight, int(b.width() - 18)))
    p.restore()


def play_mark(p, c, rad, hot=True, pause=False):
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(T["accent"]) if hot else QColor(0, 0, 0, 150))
    p.drawEllipse(c, rad, rad)
    p.setBrush(QColor(theme.on_accent() if hot else "#ffffff"))
    s = rad * .46
    if pause:
        for x in (-.8, .2):
            p.drawRect(QRectF(c.x() + x * s, c.y() - s, s * .6, 2 * s))
    else:
        p.drawPolygon(QPolygonF([QPointF(c.x() - s * .7, c.y() - s), QPointF(c.x() - s * .7, c.y() + s), QPointF(c.x() + s, c.y())]))
    p.restore()


class TileModel(QAbstractListModel):
    def __init__(self):
        super().__init__()
        self.items = []

    def rowCount(self, _p=QModelIndex()):
        return len(self.items)

    def data(self, i, role=Qt.ItemDataRole.DisplayRole):
        it = self.items[i.row()]
        if role == Qt.ItemDataRole.UserRole:
            return it
        if role in (Qt.ItemDataRole.ToolTipRole, Qt.ItemDataRole.AccessibleTextRole):
            return f"{it['title']}\n{it['sub']}".strip()
        return None

    def set(self, items):
        self.beginResetModel()
        self.items = items
        self.endResetModel()


# režim, název, velikost obalu, ikona
VIEWS = [("big", "Velké dlaždice", 200, "view-big"), ("grid", "Střední dlaždice", 148, "view-grid"), ("small", "Malé dlaždice", 104, "view-small"),
         ("list", "Seznam", 48, "view-list"), ("compact", "Kompaktní seznam", 24, "view-compact")]
LIMIT = {"list": 6, "compact": 8}       # tolik řádků se v seznamu ukáže před „Zobrazit vše“


class TileDelegate(QStyledItemDelegate):
    PAD = 7

    def set_mode(self, mode):
        self.mode = mode
        self.size = next(v[2] for v in VIEWS if v[0] == mode)
        self.rows = mode in LIMIT
        self.big = 14 if mode == "big" else 12 if mode == "small" else 13      # písmo názvu
        self.mark = {"big": 21, "grid": 18, "small": 14, "list": 15, "compact": 11}[mode]

    def sizeHint(self, _o, _i):
        if self.rows:
            return QSize(max(200, self.parent().viewport().width() - 8), self.size + (12 if self.mode == "list" else 10))
        return QSize(self.size + 2 * self.PAD, self.size + (56 if self.mode == "big" else 50 if self.mode == "small" else 54))

    def cover_at(self, r):
        if self.rows:
            return QRect(r.x() + 8, r.y() + (r.height() - self.size) // 2, self.size, self.size)
        return QRect(r.x() + self.PAD, r.y() + self.PAD, self.size, self.size)

    def play_at(self, r):
        c = self.cover_at(r)
        if self.rows:
            return QPointF(c.x() + c.width() / 2, c.y() + c.height() / 2)
        return QPointF(c.x() + self.size - self.mark - 7, c.y() + self.size - self.mark - 7)

    def text(self, p, r, s, col, px, bold=False, right=False):
        f = QFont(self.parent().font())
        f.setPixelSize(px)
        f.setBold(bold)
        p.setFont(f)
        p.setPen(QColor(col))
        p.drawText(r, Qt.AlignmentFlag.AlignVCenter | (Qt.AlignmentFlag.AlignRight if right else Qt.AlignmentFlag.AlignLeft),
                   QFontMetrics(f).elidedText(s, Qt.TextElideMode.ElideRight, r.width()))

    def paint(self, p, o, i):
        it, v = i.data(Qt.ItemDataRole.UserRole), self.parent()
        c, hover = self.cover_at(o.rect), v.over == i.row()
        if hover or (v.hasFocus() and v.currentIndex() == i):
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(T["hover"]))
            p.drawRoundedRect(QRectF(o.rect), 10 if self.rows else 13, 10 if self.rows else 13)
        paint_cover(p, c, it, v.repaint_soon, 5 if self.mode == "compact" else 8 if self.size < 110 else 11, self.size >= 100)
        on = it["kind"] == "flow" and v.flowing()
        if hover or on:
            play_mark(p, self.play_at(o.rect), self.mark, pause=on)
        if self.rows:
            x, w = c.right() + 12, 92
            ts = it.get("tracks") or it["rows"]
            info = fmt(sum(t.duration or 0 for t in ts)) if ts else ""
            if self.mode == "list" and ts and it["kind"] != "song":
                info, w = f"{len(ts)} {plural(len(ts))} · {info}", 170
            room = o.rect.right() - 12 - w - x
            self.text(p, QRect(o.rect.right() - 12 - w, o.rect.y(), w, o.rect.height()), info, T["muted"], 12, right=True)
            if self.mode == "list":
                self.text(p, QRect(x, c.y() + 4, room, 20), it["title"], T["text"], 13, True)
                self.text(p, QRect(x, c.y() + 24, room, 18), it["sub"], T["muted"], 12)
            else:
                self.text(p, QRect(x, o.rect.y(), room // 2 - 10, o.rect.height()), it["title"], T["text"], 13, True)
                self.text(p, QRect(x + room // 2, o.rect.y(), room // 2 - 10, o.rect.height()), it["sub"], T["muted"], 12)
            return
        w = self.size - 2
        self.text(p, QRect(c.x() + 1, c.bottom() + 6, w, 18), it["title"], T["text"], self.big, True)
        self.text(p, QRect(c.x() + 1, c.bottom() + 23, w, 17), it["sub"], T["muted"], self.big - 1)


class Tiles(QListView):
    """Vodorovná řada obalů. Klepnutí otevře, kolečko s trojúhelníkem nebo dvojklik pustí."""
    opened, played = pyqtSignal(dict), pyqtSignal(dict)
    menu = pyqtSignal(dict, QPoint)

    def __init__(self):
        super().__init__()
        self.setObjectName("Shelf")
        self.over = -1
        self.flowing = lambda: False        # hraje právě Proud
        self.m, self.d = TileModel(), TileDelegate(self)
        self.setModel(self.m)
        self.setItemDelegate(self.d)
        self.setWrapping(False)
        self.setUniformItemSizes(True)
        self.setResizeMode(QListView.ResizeMode.Adjust)
        self.setSpacing(2)
        self.setMouseTracking(True)
        self.setHorizontalScrollMode(QListView.ScrollMode.ScrollPerPixel)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.all = []
        self.set_mode(store.get("home_view"))
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.t = QTimer(self)
        self.t.setSingleShot(True)
        self.t.setInterval(40)
        self.t.timeout.connect(self.viewport().update)

    def set_mode(self, mode, whole=False):
        """V seznamu jsou řádky pod sebou a jen prvních pár, dokud si posluchač neřekne o všechny."""
        self.d.set_mode(mode if mode in [v[0] for v in VIEWS] else "grid")
        rows = self.d.rows
        self.setFlow(QListView.Flow.TopToBottom if rows else QListView.Flow.LeftToRight)
        self.over = -1
        self.m.set(self.all[:LIMIT[self.d.mode]] if rows and not whole else self.all)
        h = self.d.sizeHint(None, None).height()
        self.setFixedHeight((h + 4) * len(self.m.items) + 4 if rows else h + 6)
        self.doItemsLayout()

    def repaint_soon(self):
        self.t.start()

    def mouseMoveEvent(self, e):
        i = self.indexAt(e.position().toPoint()).row()
        if i != self.over:
            self.over = i
            self.viewport().update()
        self.viewport().setCursor(Qt.CursorShape.PointingHandCursor if i >= 0 else Qt.CursorShape.ArrowCursor)

    def leaveEvent(self, e):
        self.over = -1
        self.viewport().update()
        super().leaveEvent(e)

    def mouseReleaseEvent(self, e):
        i = self.indexAt(e.position().toPoint())
        super().mouseReleaseEvent(e)
        if e.button() == Qt.MouseButton.LeftButton and i.isValid():
            d = e.position() - self.d.play_at(self.visualRect(i))
            it = self.m.items[i.row()]
            (self.played if d.x() ** 2 + d.y() ** 2 <= 22 ** 2 or it["kind"] in ("song", "flow") else self.opened).emit(it)

    def contextMenuEvent(self, e):
        i = self.indexAt(e.pos())
        if i.isValid():
            self.menu.emit(self.m.items[i.row()], e.globalPos())

    def keyPressEvent(self, e):
        i = self.currentIndex()
        if e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and i.isValid():
            self.opened.emit(self.m.items[i.row()])
        else:
            super().keyPressEvent(e)

    def wheelEvent(self, e):
        d = e.angleDelta()
        if abs(d.x()) > abs(d.y()) or e.modifiers() & Qt.KeyboardModifier.ShiftModifier:
            b = self.horizontalScrollBar()
            b.setValue(b.value() - (d.x() or d.y()))
            e.accept()
        else:
            e.ignore()              # svislé kolečko posouvá celou stránku


class Shelf(QWidget):
    def __init__(self, page, title, sid):
        super().__init__()
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(3)
        h = QHBoxLayout()
        h.addWidget(label(title, "H2"))
        h.addStretch()
        self.tiles = Tiles()
        b = self.tiles.horizontalScrollBar()
        if sid == "random":
            h.addWidget(tool("shuffle", _("Jiný výběr"), page.reroll, 18))
        self.l = tool("left", _("Posunout doleva"), lambda: b.setValue(b.value() - max(150, self.tiles.width() - 160)), 16)
        self.r = tool("right", _("Posunout doprava"), lambda: b.setValue(b.value() + max(150, self.tiles.width() - 160)), 16)
        h.addWidget(self.l)
        h.addWidget(self.r)
        b.rangeChanged.connect(lambda *_a: self.arrows())
        b.valueChanged.connect(lambda *_a: self.arrows())
        v.addLayout(h)
        v.addWidget(self.tiles)
        self.whole = False
        self.more = button("", None, self.toggle, "Ghost")
        v.addLayout(Flow(self.more))
        self.tiles.flowing = lambda: page.pl.flow and page.pl.state in ("playing", "buffering")
        self.tiles.opened.connect(page.open)
        self.tiles.played.connect(page.play)
        self.tiles.menu.connect(page.menu)
        self.arrows()

    def set(self, items):
        self.tiles.all = items
        self.set_mode(store.get("home_view"))

    def set_mode(self, mode):
        self.tiles.set_mode(mode, self.whole)
        n = len(self.tiles.all)
        self.more.setVisible(self.tiles.d.rows and n > LIMIT[self.tiles.d.mode])
        self.more.setText(_("Méně") if self.whole else _("Zobrazit vše ({n})").format(n=n))
        self.arrows()

    def toggle(self):
        self.whole = not self.whole
        self.set_mode(store.get("home_view"))

    def arrows(self):
        b = self.tiles.horizontalScrollBar()
        self.l.setVisible(b.maximum() > 0)
        self.r.setVisible(b.maximum() > 0)
        self.l.setEnabled(b.value() > 0)
        self.r.setEnabled(b.value() < b.maximum())


class HeroCover(QWidget):
    clicked = pyqtSignal()

    def __init__(self, size):
        super().__init__()
        self.setFixedSize(size, size)
        self.it = None

    def set(self, it):
        self.it = it
        self.setCursor(Qt.CursorShape.PointingHandCursor if it else Qt.CursorShape.ArrowCursor)
        self.update()

    def mouseReleaseEvent(self, e):
        if self.it and self.rect().contains(e.position().toPoint()):
            self.clicked.emit()

    def paintEvent(self, _e):
        if self.it:
            p = QPainter(self)
            paint_cover(p, self.rect(), self.it, self.update)
            p.end()


class Elided(QWidget):
    """Popisek na jeden řádek, který se zkrátí a nerozšiřuje okno."""
    def __init__(self, px, key, bold=False):
        super().__init__()
        self.s, self.key, self.px, self.bold = "", key, px, bold
        self.setFixedHeight(int(px * 1.5))
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)

    def set(self, s):
        self.s = s
        self.setToolTip(s)
        self.update()

    def paintEvent(self, _e):
        p = QPainter(self)
        f = QFont(self.font())
        f.setPixelSize(self.px)
        f.setBold(self.bold)
        p.setFont(f)
        p.setPen(QColor(T[self.key]))
        p.drawText(self.rect(), Qt.AlignmentFlag.AlignVCenter, QFontMetrics(f).elidedText(self.s, Qt.TextElideMode.ElideRight, self.width()))
        p.end()


class Hero(QWidget):
    """Velká karta nahoře: náhodné album nebo playlist s tlačítkem na jiný."""
    def __init__(self, page, title, again):
        super().__init__()
        self.it = None
        h = QHBoxLayout()
        h.setContentsMargins(14, 14, 16, 14)
        h.setSpacing(15)
        self.cover = HeroCover(124)
        self.cover.clicked.connect(lambda: page.open(self.it))
        h.addWidget(self.cover)
        v = QVBoxLayout()
        v.setSpacing(1)
        v.addWidget(Elided(12, "accent", True))
        v.itemAt(0).widget().set(title)
        self.title, self.sub, self.info = Elided(18, "text", True), Elided(13, "muted"), Elided(12, "muted")
        for w in (self.title, self.sub, self.info):
            v.addWidget(w)
        v.addStretch()
        self.b = [button(_("Přehrát"), "play", lambda: self.it and page.play(self.it), "Primary"),
                  button(_("Jiné"), "shuffle", again)]
        v.addLayout(Flow(*self.b))
        h.addLayout(v, 1)
        o = QHBoxLayout(self)
        o.setContentsMargins(0, 0, 0, 0)
        o.addWidget(card(h))

    def set(self, it):
        self.it = it
        self.setVisible(it is not None)
        if it:
            self.cover.set(it)
            self.title.set(it["title"])
            self.sub.set(it["sub"])
            ts = it.get("tracks") or it["rows"]
            self.info.set(f"{len(ts)} {plural(len(ts))} · {fmt(sum(t.duration or 0 for t in ts))}")


class HomePage(Page):
    def __init__(self, app):
        super().__init__(app, _("Domů"))
        self.data, self.seed, self.gen, self.stale, self.busy, self.day = None, random.random(), 0, True, False, None
        self.shelves = []
        self.edit = button(_("Upravit"), "edit", self.customize, tip=_("Které řady se ukážou a v jakém pořadí"))
        self.head.addWidget(button(_("Pokračovat z mobilu"), "play", self.pl.continue_remote, tip=_("Pustí hudbu tam, kde jste v mobilu skončili")))
        self.head.addSpacing(6)
        self.views = {}
        for k, n, _px, ic in VIEWS:
            b = tool(ic, _(n), lambda _c=False, k=k: self.set_view(k), 18, True)
            self.views[k] = (b, ic)
            self.head.addWidget(b)
        self.head.addSpacing(6)
        self.head.addWidget(self.edit)
        self.stack = QStackedWidget()
        self.v.addWidget(self.stack, 1)
        # přehled
        self.sc = QScrollArea()
        self.sc.setWidgetResizable(True)
        self.sc.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        body = QWidget()
        self.sc.setWidget(body)
        self.box = QVBoxLayout(body)
        self.box.setContentsMargins(0, 0, 8, 0)
        self.box.setSpacing(16)
        w = QVBoxLayout()
        w.setContentsMargins(26, 24, 26, 24)
        w.setSpacing(12)
        w.addWidget(label(_("Vítejte v AudioForge"), "H2"))
        w.addWidget(label(_("Přidejte složku s hudbou a tady se objeví náhodná alba, Daily Mix a další výběry z vaší knihovny."), "Muted", True))
        w.addLayout(Flow(button(_("Přidat složku"), "folder", lambda: app.pages["lib"].add_root(), "Primary")))
        self.welcome = card(w)
        self.welcome.hide()
        self.box.addWidget(self.welcome)
        self.heroes = QHBoxLayout()
        self.heroes.setSpacing(14)
        self.album = Hero(self, _("Náhodné album"), self.new_album)
        self.playlist = Hero(self, _("Náhodný playlist"), self.new_playlist)
        for x in (self.album, self.playlist):
            x.hide()
            self.heroes.addWidget(x, 1)
        self.box.addLayout(self.heroes)
        self.rows = QVBoxLayout()
        self.rows.setSpacing(16)
        self.box.addLayout(self.rows)
        self.box.addStretch()
        self.stack.addWidget(self.sc)
        # obsah alba nebo mixu
        d = QWidget()
        v = QVBoxLayout(d)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(12)
        h = QHBoxLayout()
        h.setSpacing(16)
        self.dcover = HeroCover(116)
        h.addWidget(self.dcover)
        c = QVBoxLayout()
        c.setSpacing(1)
        self.dtitle, self.dsub, self.dinfo = Elided(22, "text", True), Elided(13, "muted"), Elided(12, "muted")
        for x in (self.dtitle, self.dsub, self.dinfo):
            c.addWidget(x)
        c.addStretch()
        c.addLayout(Flow(button(_("Zpět"), "left", self.back), button(_("Přehrát"), "play", lambda: self.play(self.it), "Primary"),
                         button(_("Zamíchat"), "shuffle", self.mixed),
                         button(_("Přidat do playlistu"), "plus", lambda: self.pl.add(self.table.m.rows)),
                         button("", "save", self.save, tip=_("Uložit jako playlist"))))
        h.addLayout(c, 1)
        v.addLayout(h)
        self.recap = label("", "Muted", True)
        self.recap.setTextFormat(Qt.TextFormat.RichText)
        rc = QVBoxLayout()
        rc.setContentsMargins(16, 12, 16, 12)
        rc.addWidget(self.recap)
        self.recap_card = card(rc)
        v.addWidget(self.recap_card)
        self.table = TrackTable(["n", "title", "artist", "album", "duration"])
        self.table.play.connect(lambda t: self.pl.replace(self.table.m.rows, start=t))
        self.table.menu.connect(lambda ts, p: app.track_menu(ts, p, "library"))
        v.addWidget(self.table, 1)
        self.stack.addWidget(d)
        self.it = None
        self.pl.changed.connect(self.on_track)
        self.pl.stateChanged.connect(lambda _s: self.repaint_flow())
        self.pl.historyChanged.connect(lambda other: self.dirty() if other else setattr(self, "stale", True))
        self.clock = QTimer(self)
        self.clock.timeout.connect(self.midnight)
        self.clock.start(60_000)

    def repaint_flow(self):
        for s in self.shelves:
            if s.sid == "daily":
                s.tiles.viewport().update()

    def on_track(self):
        self.repaint_flow()
        self.table.m.set_now(self.pl.current)
        self.stale = True           # „Naposledy hrané“ se přečte při příštím otevření

    def set_view(self, k):
        if k != store.get("home_view"):
            store.put("home_view", k)
            for s in self.shelves:
                s.set_mode(k)
        self.paint_icons()

    def paint_icons(self):
        off = theme.mix(T["muted"], T["surface"], .25)
        for k, (b, ic) in self.views.items():
            on = k == store.get("home_view")
            b.setChecked(on)
            b.setIcon(theme.icon(ic, T["accent"] if on else off, 18))

    # --- načítání ---
    def shown(self):
        self.paint_icons()
        if not self.midnight() and self.stale:
            self.load()

    def midnight(self):
        """Nový den: nové Daily Mixy i náhodné výběry, i když program běží přes noc."""
        import datetime
        if self.day in (None, datetime.date.today()):
            return False
        self.seed, self.album.it, self.playlist.it = random.random(), None, None
        if self.isVisible():
            self.load()
        else:
            self.stale = True
        return True

    def dirty(self):
        """Knihovna nebo playlisty se změnily."""
        self.stale = True
        if self.isVisible():
            self.load()

    def reroll(self):
        self.seed = random.random()
        self.load()

    def load(self):
        import datetime
        self.stale, self.day = False, datetime.date.today()
        self.gen += 1
        gen, seed = self.gen, self.seed
        text = {"various": _("Různí interpreti"), "mix": _("{n} namátkou"), "best": self.best_text(), "styles": self.style_names(),
                "flow": _("Proud"), "fav": _("Oblíbené"), "flow_sub": _("Hudba podle vás, která nekončí")}

        def done(d):
            if gen == self.gen:
                self.data = d
                self.fill()
                self.announce()
        workers.run(lambda: home.build(seed, playlist_dir(), text), done, lambda e: self.app.toast(str(e)), pool="home")

    def fill(self):
        d = self.data
        empty = not d["rows"] and not d["lists"]
        self.welcome.setVisible(empty)
        if self.stack.currentIndex() == 0:
            for w in self.top()[1:]:
                w.setVisible(not empty)
        # náhodné karty se při každém obnovení nemění, jen když jejich hudba zmizela
        paths = {r.path for r in d["rows"]}
        for h, new in ((self.album, self.new_album), (self.playlist, self.new_playlist)):
            if h.it is None or not any(r.path in paths for r in h.it["rows"]):
                h.set(None)
                new()
        pos = self.sc.verticalScrollBar().value()
        side = {s.sid: s.tiles.horizontalScrollBar().value() for s in self.shelves}
        opened = {s.sid for s in self.shelves if s.whole}
        for s in self.shelves:
            self.rows.removeWidget(s)
            s.hide()
            s.deleteLater()
        self.shelves = []
        nm = {k: n for k, n, _on in home.SECTIONS}
        for sid, name, items in d["shelves"]:
            s = Shelf(self, name or _(nm[sid]), sid)
            s.sid = sid
            s.whole = sid in opened
            s.set(items)
            self.rows.addWidget(s)
            self.shelves.append(s)

        def restore():
            self.sc.verticalScrollBar().setValue(pos)
            for s in self.shelves:
                s.tiles.horizontalScrollBar().setValue(side.get(s.sid, 0))
        QTimer.singleShot(0, restore)

    @staticmethod
    def best_text():
        return {"best": "Best of {n}", "so_far": _("{n} zatím"), "months": [_(m) for m in history.MONTHS],
                "info": _("{t} · {p} přehrání · interpretů: {a}")}

    def announce(self):
        """Nový měsíc nebo rok: jednou oznámit, že přehled vznikl."""
        its = next((x for k, _n, x in self.data["shelves"] if k == "best"), [])
        new = next((x for x in its if x["key"] != history.month() and x["key"].ljust(7, "~") > store.get("best_seen")), None)
        if new:
            store.put("best_seen", new["key"].ljust(7, "~"))
            self.app.toast(_("Je tu {n}. Najdete ho na kartě Domů.").format(n=new["title"]))

    @staticmethod
    def style_names():
        return {k: _(n) for k, n in home.STYLE_NAMES.items()}

    @staticmethod
    def _key(hero):
        return hero.it["key"] if hero.it else None

    def new_album(self):
        if self.data:       # když není z čeho vybrat jiné, zůstane, co je
            self.album.set(home.random_album(self.data["albums"], random, self._key(self.album)) or self.album.it)

    def new_playlist(self):
        if self.data:
            self.playlist.set(home.random_playlist(self.data["rows"], self.data["lists"], random, _("Od všeho něco"),
                                                   self._key(self.playlist), self.style_names()) or self.playlist.it)

    # --- co jde s výběrem dělat ---
    def tracks(self, it):
        return [tags.Track.from_dict(t.to_dict()) for t in it["tracks"]] if it.get("tracks") else home.tracks(it["rows"])

    def play(self, it):
        if it["kind"] == "flow":
            return self.pl.play_flow()
        self.pl.replace(self.tracks(it))
        self.app.toast(_("Hraje: {n}").format(n=it["title"]))

    def mixed(self):
        ts = list(self.table.m.rows)
        random.shuffle(ts)
        self.pl.replace(ts)

    def menu(self, it, pos):
        if it["kind"] == "flow":
            return
        self.app.track_menu(self.tracks(it), pos, "library")

    def open(self, it):
        if it["kind"] == "flow":
            return self.play(it)
        self.it = it
        ts = self.tracks(it)
        self.dcover.set(it)
        self.dtitle.set(it["title"])
        self.dsub.set(it["sub"])
        self.dinfo.set(f"{len(ts)} {plural(len(ts))} · {fmt(sum(t.duration or 0 for t in ts))}")
        self.recap_card.setVisible(it["kind"] == "best")
        if it["kind"] == "best":
            from html import escape
            s = self.style_names().get(it["style"]) or it["style"]
            who = " &nbsp;·&nbsp; ".join(f"{i}. <b>{escape(a)}</b> {n}×" for i, (a, n) in enumerate(it["artists"], 1))
            self.recap.setText(f'<span style="color:{T["accent"]}"><b>{_("Přehled poslechu")}</b></span><br>{_("Nejhranější interpreti")}: {who}'
                               + (f'<br>{_("Nejčastější styl")}: {escape(s)}' if s else ""))
        self.table.m.now = self.pl.current
        self.table.set(ts)
        self.table.setColumnHidden(0, it["kind"] != "album")      # v mixu čísla stop nic neříkají
        self.stack.setCurrentIndex(1)
        for w in self.top():
            w.hide()

    def top(self):
        return [self.h1, self.edit] + [b for b, _ic in self.views.values()]

    def back(self):
        self.stack.setCurrentIndex(0)
        for w in self.top():
            w.show()

    def save(self):
        from .recorder import safe_name, unique
        n = self.it["title"] + (f" {self.day:%d.%m.}".rstrip(".") if self.it["kind"] == "mix" else "")
        p = unique(os.path.join(playlist_dir(), safe_name(n) + ".m3u8"))
        playlistio.save(p, self.table.m.rows, relative=False)
        self.app.pages["list"].load_saved()
        self.dirty()
        self.app.toast(_("Playlist „{n}“ je uložený.").format(n=os.path.basename(p)[:-5]))

    def customize(self):
        gs = home.genres(home.songs(self.data["rows"])) if self.data else {}
        if LayoutDialog(self, sorted(((k, n) for k, (n, rs) in gs.items() if len(rs) >= home.MIN_POOL), key=lambda x: x[0])).exec():
            self.load()


class LayoutDialog(QDialog):
    """Pořadí a viditelnost řad, stejně jako v Kinosálu."""
    def __init__(self, parent, genres):
        super().__init__(parent)
        self.setWindowTitle(_("Upravit kartu Domů"))
        self.resize(470, 540)
        self.names = {k: n for k, n in genres}
        v = QVBoxLayout(self)
        v.setContentsMargins(20, 18, 20, 16)
        v.setSpacing(10)
        v.addWidget(label(_("Upravit kartu Domů"), "H2"))
        v.addWidget(label(_("Zaškrtnuté řady se ukážou. Pořadí změníte přetažením nebo šipkami."), "Muted", True))
        self.ls = QListWidget()
        self.ls.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self.ls.setDefaultDropAction(Qt.DropAction.MoveAction)
        v.addWidget(self.ls, 1)
        self.rm = button(_("Odebrat žánr"), "trash", self.remove)
        v.addLayout(Flow(button(_("Nahoru"), "up", lambda: self.move_row(-1)), button(_("Dolů"), None, lambda: self.move_row(1)), None, self.rm,
                         stretch=False))
        self.genre = QComboBox()
        for k, n in genres:
            self.genre.addItem(n, k)
        add = button(_("Přidat žánr"), "plus", self.add)
        add.setEnabled(bool(genres))
        v.addLayout(Flow(self.genre, add))
        v.addLayout(Flow(button(_("Výchozí"), "restore", lambda: self.fill([{"id": k, "on": on} for k, _n, on in home.SECTIONS])), None,
                         button(_("Zrušit"), None, self.reject), button(_("Uložit"), "save", self.save, "Primary"), stretch=False))
        self.ls.currentRowChanged.connect(lambda _r: self.sel())
        self.fill(home.layout())

    def item(self, sid, on):
        nm = {k: n for k, n, _on in home.SECTIONS}
        i = QListWidgetItem(_(nm[sid]) if sid in nm else _("Žánr: {n}").format(n=self.names.get(sid[6:], sid[6:])))
        i.setData(Qt.ItemDataRole.UserRole, sid)
        i.setFlags((i.flags() | Qt.ItemFlag.ItemIsUserCheckable) & ~Qt.ItemFlag.ItemIsDropEnabled)
        i.setCheckState(Qt.CheckState.Checked if on else Qt.CheckState.Unchecked)
        return i

    def sid(self, r):
        return self.ls.item(r).data(Qt.ItemDataRole.UserRole) if 0 <= r < self.ls.count() else ""

    def fill(self, lay):
        self.ls.clear()
        for x in lay:
            self.ls.addItem(self.item(x["id"], x["on"]))
        self.ls.setCurrentRow(0)

    def sel(self):
        self.rm.setEnabled(self.sid(self.ls.currentRow()).startswith("genre:"))

    def move_row(self, d):
        r = self.ls.currentRow()
        if r >= 0 and 0 <= r + d < self.ls.count():
            self.ls.insertItem(r + d, self.ls.takeItem(r))
            self.ls.setCurrentRow(r + d)

    def remove(self):
        if self.sid(self.ls.currentRow()).startswith("genre:"):
            self.ls.takeItem(self.ls.currentRow())

    def add(self):
        s = "genre:" + self.genre.currentData()
        r = next((r for r in range(self.ls.count()) if self.sid(r) == s), None)
        if r is None:
            r = 0
            self.ls.insertItem(0, self.item(s, True))
        self.ls.setCurrentRow(r)

    def save(self):
        store.put("home", [{"id": self.sid(r), "on": self.ls.item(r).checkState() == Qt.CheckState.Checked} for r in range(self.ls.count())])
        self.accept()
