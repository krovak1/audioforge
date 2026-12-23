"""Stránka Texty: slova právě hrané skladby, která běží s hudbou."""
import os

from PyQt6.QtCore import QPoint, QRectF, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QFontMetricsF, QPainter
from PyQt6.QtWidgets import QMessageBox, QWidget

from . import lyrics, store, workers
from .i18n import tr as _
from .pages import Page
from .theme import T, mix
from .tracktable import styled_menu
from .widgets import Flow, button, fmt


class LyricsView(QWidget):
    seek = pyqtSignal(float)
    leave = pyqtSignal()

    def __init__(self):
        super().__init__()
        self.ly, self.msg, self.cur, self.y, self.hold, self.rows, self.w = None, "", -1, 0.0, 0.0, [], 0
        self.over, self.bias, self.total, self.goal = -1, 0.0, 0.0, 0.0
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self.setMinimumHeight(120)

    def set(self, ly, msg=""):
        self.ly, self.msg, self.cur, self.y, self.hold, self.w, self.over = ly, msg, -1, 0.0, 0.0, 0, -1
        self.bias = self.goal = 0.0
        self.update()

    def px(self):
        k = max(12, min(30, self.width() // 38)) * store.get("lyrics_size") / 100
        return int(k * (1.7 if self.isFullScreen() else 1))

    def layout_rows(self):
        """Svislé polohy řádků; počítá se jen při změně velikosti nebo textu."""
        key = (self.width(), self.px(), id(self.ly))
        if key == self.w:
            return
        self.w = key
        self.font_ = QFont(self.font())
        self.font_.setPixelSize(self.px())
        self.font_.setWeight(QFont.Weight.DemiBold)
        m = QFontMetricsF(self.font_)
        y, self.rows, wid = 0.0, [], max(80, self.width() - 60)
        for _t, s in self.ly.lines if self.ly else []:
            h = m.boundingRect(QRectF(0, 0, wid, 9999), self.FLAGS, s).height() if s else m.height() * .7
            self.rows.append((y, h))
            y += h + self.px() * .55
        self.total = y

    FLAGS = int(Qt.TextFlag.TextWordWrap | Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop)

    def top_limit(self):
        return max(0.0, self.total - self.height() + 40)

    def step(self, dt, pos, dur=0.0):
        if not self.ly or not self.ly.lines:
            return
        self.layout_rows()
        self.hold = max(0.0, self.hold - dt)
        if self.ly.synced:
            c = self.ly.at(pos)
            if c != self.cur:
                self.cur = c
                self.update()
            y, h = self.rows[max(0, c)]
            goal = y + h / 2 + 20 - self.height() * .42     # text stojí nahoře, dokud řádek nedojde pod střed
        elif dur > 0:               # bez časování: odhad podle toho, kolik skladby už zaznělo
            done = max(0.0, min(1.0, (pos / dur - .06) / .88))
            self.goal = done * self.total + 20 - self.height() * .42
            goal = self.goal + self.bias
        else:
            return
        if self.hold:               # posluchač si listuje sám
            return
        d = max(0.0, min(self.top_limit(), goal)) - self.y
        if abs(d) > .5:
            self.y += d * min(1.0, dt * 7)
            self.update()

    def origin(self):
        return 20 - self.y

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if self.isFullScreen():
            p.fillRect(self.rect(), QColor(T["bg"]))
        if not self.ly or not self.ly.lines:
            f = QFont(self.font())
            f.setPixelSize(17)
            p.setFont(f)
            p.setPen(QColor(T["muted"]))
            p.drawText(QRectF(self.rect()).adjusted(30, 20, -30, -20), int(Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap), self.msg)
            return
        self.layout_rows()
        p.setFont(self.font_)
        o, H = self.origin(), self.height()
        fade, below = H * .16, self.top_limit() - self.y
        for i, ((y, h), (_t, s)) in enumerate(zip(self.rows, self.ly.lines)):
            yy = y + o
            if yy + h < 0 or yy > H:
                continue
            if self.ly.synced:
                c = QColor(T["accent"] if i == self.cur else T["text"] if i == self.over else mix(T["muted"], T["bg"], .15))
            else:
                c = QColor(T["text"])
            # u okraje text mizí do ztracena, ale jen tam, kde ještě pokračuje
            edge = min(max(1 - self.y / fade, (yy + h) / fade), max(1 - below / fade, (H - yy) / fade))
            c.setAlphaF(1.0 if i == self.cur else max(.0, min(1.0, edge)))
            p.setPen(c)
            p.drawText(QRectF(30, yy, self.width() - 60, h + 4), self.FLAGS, s)

    def row_at(self, y):
        if self.ly and self.ly.synced and self.rows:
            o = self.origin()
            for i, (a, h) in enumerate(self.rows):
                if a + o - 4 <= y <= a + o + h + 4 and self.ly.lines[i][1]:
                    return i
        return -1

    def wheelEvent(self, e):
        if self.ly and self.ly.lines:
            self.layout_rows()
            self.y = max(0.0, min(self.top_limit(), self.y - e.angleDelta().y() * .6))
            self.hold = 4.0
            self.bias = self.y - max(0.0, min(self.top_limit(), self.goal))     # dál se jede od místa, kam si posluchač text posunul
            self.update()

    def mouseMoveEvent(self, e):
        i = self.row_at(e.position().y())
        if i != self.over:
            self.over = i
            self.setCursor(Qt.CursorShape.PointingHandCursor if i >= 0 else Qt.CursorShape.ArrowCursor)
            self.update()

    def mouseReleaseEvent(self, e):
        i = self.row_at(e.position().y())
        if e.button() == Qt.MouseButton.LeftButton and i >= 0:
            self.hold = 0.0
            self.seek.emit(max(0.0, self.ly.lines[i][0] - self.ly.shift))

    def keyPressEvent(self, e):
        if self.isFullScreen() and e.key() in (Qt.Key.Key_Escape, Qt.Key.Key_F11, Qt.Key.Key_T):
            self.leave.emit()
        else:
            super().keyPressEvent(e)

    def closeEvent(self, e):
        if self.isFullScreen():
            e.ignore()
            self.leave.emit()


class LyricsPage(Page):
    def __init__(self, app):
        super().__init__(app, _("Texty"))
        self.key, self.gen = None, 0
        self.earlier = button(_("−0,5 s"), None, lambda: self.move_time(-.5), tip=_("Text zobrazit později"))
        self.later = button(_("+0,5 s"), None, lambda: self.move_time(.5), tip=_("Text zobrazit dřív"))
        self.other = button(_("Jiný text"), "search", self.choose, tip=_("Vybrat jinou verzi z databáze LRCLIB"))
        self.lrc = button(_("Uložit .lrc"), "save", self.save, tip=_("Uloží text vedle skladby, najdou ho i jiné přehrávače"))
        row = Flow(self.earlier, self.later, button("A−", None, lambda: self.size(-15), tip=_("Menší písmo")),
                   button("A+", None, lambda: self.size(15), tip=_("Větší písmo")), None, self.other, self.lrc,
                   button("", "full", self.full, "Primary", tip=_("Na celou obrazovku")), stretch=False)
        self.v.addLayout(row)
        self.view = LyricsView()
        self.view.seek.connect(self.pl.seek)
        self.view.leave.connect(self.full)
        self.v.addWidget(self.view, 1)
        self.pl.changed.connect(self.refresh)
        self.buttons()

    def song(self):
        t = self.pl.current
        title, artist, album = self.pl.shown()
        if t is not None and t.live and not self.pl.live[1]:
            title = artist = ""             # rádio neposílá název skladby
        return t, title, artist, album

    def shown(self):
        self.refresh()

    def visible_now(self):
        return self.isVisible() or self.view.isVisible()

    def refresh(self):
        """Hledá se jen tehdy, když je stránka vidět."""
        if self.visible_now():
            self.load()

    def load(self, again=False):
        t, title, artist, album = self.song()
        key = (t.path, title, artist) if t is not None else None
        if key == self.key and not again:
            return
        self.key = key
        self.gen += 1
        gen, live = self.gen, t is not None and t.live
        self.sub.setText(f"{artist} – {title}" if artist and title else title)
        if not title:
            self.view.set(None, _("Pusťte skladbu a její text se ukáže tady.") if t is None else
                          _("Stanice neposílá název skladby, text proto nejde najít."))
            return self.buttons()
        self.view.set(None, _("Hledám text…"))
        self.buttons()
        net_ok, dur = store.get("lyrics_net"), 0 if live else t.duration
        path, local = t.path, t.kind == "file"
        al = "" if live else album

        def done(ly):
            if gen != self.gen:
                return
            if ly is not None and live and ly.synced:       # u rádia není známo, kde skladba je
                ly.lines = [(None, s) for _t, s in ly.lines]
            if ly is None:
                self.view.set(None, _("Text k téhle skladbě se nenašel.") if net_ok and artist else
                              _("Text se nenašel. Skladba nemá vyplněného interpreta.") if net_ok else
                              _("Text není v souboru a hledání na internetu je vypnuté v Nastavení."))
            else:
                self.view.set(ly, _("Skladba beze slov"))
            self.buttons()

        def fail(_e):
            if gen == self.gen:
                self.key = None             # při dalším otevření se zkusí znovu
                self.view.set(None, _("Databáze textů teď neodpovídá."))
                self.buttons()
        return workers.run(lambda: lyrics.find(path, artist, title, al, dur, local, net_ok, again), done, fail)

    def buttons(self):
        ly, t = self.view.ly, self.pl.current
        has = bool(ly and ly.lines)
        self.earlier.setEnabled(has and ly.synced)
        self.later.setEnabled(has and ly.synced)
        self.lrc.setEnabled(has and t is not None and t.kind == "file")
        self.other.setEnabled(bool(self.key and self.key[1]) and store.get("lyrics_net"))

    def move_time(self, d):
        ly = self.view.ly
        if ly and self.key:
            ly.shift = round(ly.shift + d, 2)
            lyrics.set_shift(self.key[2], self.key[1], ly.shift)
            self.app.toast(_("Posun textu: {n} s").format(n=f"{ly.shift:+.1f}"))

    def size(self, d):
        store.put("lyrics_size", max(55, min(220, store.get("lyrics_size") + d)))
        self.view.update()

    def choose(self):
        _p, title, artist = self.key
        gen = self.gen

        def use(d):
            if gen == self.gen:
                lyrics.pick(artist, title, d)
                self.load(again=True)

        def done(rs):
            if gen != self.gen or not self.isVisible():
                return
            if not rs:
                return self.app.toast(_("Databáze k téhle skladbě nic nemá."))
            styled_menu(self, [("clock" if d["synced"] else "file", f"{n[:80]}  {fmt(s)}".replace("&", "&&"), lambda d=d: use(d))
                               for n, s, d in rs[:15]]).popup(self.other.mapToGlobal(QPoint(0, self.other.height())))
        workers.run(lambda: lyrics.search(artist, lyrics.NOISE.sub("", title).strip() or title), done,
                    lambda _e: self.app.toast(_("Databáze textů teď neodpovídá.")))

    def save(self):
        ly, t = self.view.ly, self.pl.current
        if not ly or t is None or t.kind != "file":
            return
        p = lyrics.sidecar(t.path)
        if os.path.exists(p) and QMessageBox.question(self, "AudioForge", _("Soubor {f} už existuje. Přepsat ho?").format(
                f=os.path.basename(p))) != QMessageBox.StandardButton.Yes:
            return
        try:
            with open(p, "w", encoding="utf-8") as f:
                f.write(ly.lrc())
        except OSError as e:
            QMessageBox.warning(self, "AudioForge", str(e))
            return
        lyrics.saved(self.key[2], self.key[1])
        self.app.toast(_("Uloženo: {f}").format(f=os.path.basename(p)))
        self.load(again=True)

    def step(self, dt):
        if self.view.isVisible():
            t = self.pl.current
            self.view.step(dt, self.pl.position(), 0 if t is None or t.live else t.duration)

    def full(self):
        w = self.view
        if w.isFullScreen():
            w.setWindowFlags(Qt.WindowType.Widget)
            self.v.addWidget(w, 1)
            w.show()
        else:
            w.setParent(None)
            w.setWindowTitle("AudioForge")
            w.showFullScreen()
            w.setFocus()
