"""Klasické okno: vykresluje skiny Winampu 2.x (.wsz) – hlavní panel, ekvalizér a playlist."""
import time
import unicodedata

import numpy as np
from PyQt6.QtCore import QEvent, QPoint, QRect, QRectF, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QFontMetrics, QImage, QPainter, QRegion, QTransform
from PyQt6.QtWidgets import QToolTip, QWidget

from . import dsp, store
from .i18n import tr as _
from .classic_modern import ModernPainter
from .upscale import Upscaler
from .widgets import SPEC, fmt

FONT = {c: (0, i) for i, c in enumerate("abcdefghijklmnopqrstuvwxyz\"@")}
FONT[" "] = (0, 30)
FONT.update({c: (1, i) for i, c in enumerate("0123456789….:()-'!_+\\/[]^&%,=$#")})
FONT.update({"å": (2, 0), "ö": (2, 1), "ä": (2, 2), "?": (2, 3), "*": (2, 4)})
ALT = {"–": "-", "—": "-", "’": "'", "`": "'", "„": '"', "“": '"', "”": '"', "{": "(", "}": ")", "<": "(", ">": ")",
       ";": ":", "|": "/", "~": "-", "ł": "l", "ø": "o", "đ": "d", "ß": "s"}
W = 275             # šířka hlavního panelu a ekvalizéru; playlist jde roztáhnout
PLH_MIN = 117       # pět řádků; výška je vždy 62 + 11 × počet řádků


def plain(s):
    """Písmo skinů nemá háčky a čárky."""
    out = []
    for c in s.lower():
        c = ALT.get(c, c)
        if c not in FONT:
            c = unicodedata.normalize("NFD", c)[0]
        out.append(c if c in FONT else " ")
    return "".join(out)


class ClassicWindow(QWidget):
    leave = pyqtSignal()
    openFiles = pyqtSignal()
    menuAt = pyqtSignal(QPoint)
    closed = pyqtSignal()
    dropped = pyqtSignal(list)

    def __init__(self, player):
        super().__init__(None, Qt.WindowType.Window | Qt.WindowType.FramelessWindowHint)
        self.pl, self.s = player, None
        self.setWindowTitle("AudioForge")
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)     # vedle širšího playlistu je vidět plocha
        self.setAcceptDrops(True)
        self.plw, self.plh, self.grab_at = W, 174, QPoint()
        self.setMouseTracking(True)
        self.press, self.drag, self.dragv = None, None, 0.0
        self.scroll, self.sel, self.top = 0.0, None, 0
        self.v, self.peak, self.vel = np.zeros(19), np.zeros(19), np.zeros(19)
        self.msg, self.msg_t, self.sharp_list = "", 0, False
        self.up, self.modern = Upscaler(), ModernPainter(self)

    def set_skin(self, skinset):
        self.s = skinset
        self.relayout()

    # --- rozvržení ---
    def scale(self):
        return max(1, min(4, int(store.get("classic_scale"))))

    def relayout(self):
        self.eq_y = 116 if store.get("classic_eq") else None
        self.pl_y = 116 + (116 if store.get("classic_eq") else 0) if store.get("classic_pl") else None
        k = self.scale()
        a = self.screen().availableGeometry()
        top = 116 + (116 if self.eq_y else 0)
        self.plw = max(W, min(int(store.get("classic_plw")), a.width() // k))
        self.plh = max(PLH_MIN, min(int(store.get("classic_plh")), a.height() // k - top))
        self.h1 = top + (self.plh if self.pl_y else 0)
        self.w1 = self.plw if self.pl_y else W
        self.setFixedSize(self.w1 * k, self.h1 * k)
        if self.s and (self.s.region or self.w1 > W):
            r = self.s.region or QRegion(0, 0, W, 116)
            if self.eq_y:
                r = r.united(QRegion(0, self.eq_y, W, 116))
            if self.pl_y:
                r = r.united(QRegion(0, self.pl_y, self.plw, self.plh))
            self.setMask(QTransform.fromScale(k, k).map(r))
        else:
            self.clearMask()
        self.update()

    def zones(self):
        """Klikatelná místa: jméno → obdélník."""
        z = {"prev": (16, 88, 23, 18), "play": (39, 88, 23, 18), "pause": (62, 88, 23, 18), "stop": (85, 88, 23, 18),
             "next": (108, 88, 22, 18), "eject": (136, 89, 22, 16), "shuffle": (164, 89, 47, 15), "repeat": (211, 89, 28, 15),
             "eq": (219, 58, 23, 12), "pl": (242, 58, 23, 12), "menu": (6, 3, 9, 9), "min": (244, 3, 9, 9),
             "big": (254, 3, 9, 9), "close": (264, 3, 9, 9), "seek": (16, 72, 248, 10), "vol": (107, 57, 68, 13),
             "bal": (177, 57, 38, 13), "vis": (24, 43, 76, 16), "time": (36, 26, 63, 13), "logo": (250, 89, 20, 20)}
        if self.eq_y:
            y = self.eq_y
            z |= {"eqclose": (264, y + 3, 9, 9), "eqon": (14, y + 18, 26, 12), "dj": (40, y + 18, 32, 12),
                  "presets": (217, y + 18, 44, 12), "eq0": (21, y + 38, 14, 63)}
            z |= {f"eq{i + 1}": (78 + 18 * i, y + 38, 14, 63) for i in range(10)}
        if self.pl_y:
            y, W_, PLH = self.pl_y, self.plw, self.plh
            z |= {"plsize": (W_ - 16, y + PLH - 16, 16, 16), "plbottom": (0, y + PLH - 6, W_ - 16, 6),
                  "plright": (W_ - 5, y + 20, 5, PLH - 36), "plclose": (W_ - 11, y + 3, 9, 9),
                  "pladd": (11, y + PLH - 30, 25, 18), "plrem": (40, y + PLH - 30, 25, 18),
                  "pllist": (69, y + PLH - 30, 25, 18), "plmenu": (98, y + PLH - 30, 25, 18),
                  "plscroll": (W_ - 15, y + 20, 8, PLH - 58), "list": (12, y + 20, W_ - 31, PLH - 58)}
        return {k: QRect(*v) for k, v in z.items()}

    def hit(self, p):
        return next((k for k, r in self.zones().items() if r.contains(p)), None)

    TIPS = {"prev": "Předchozí", "play": "Přehrát", "pause": "Pozastavit", "stop": "Zastavit", "next": "Další",
            "eject": "Otevřít soubory", "shuffle": "Náhodně", "repeat": "Opakovat", "eq": "Ekvalizér", "pl": "Playlist",
            "menu": "Nabídka", "min": "Minimalizovat", "big": "Velikost okna", "close": "Zpět do moderního okna",
            "vis": "Přepnout vizualizaci", "dj": "Auto DJ", "presets": "Předvolby", "logo": "Zpět do moderního okna",
            "pladd": "Přidat soubory", "plrem": "Odebrat", "pllist": "Nabídka", "plmenu": "Nabídka", "plsize": "Velikost playlistu", "plbottom": "Velikost playlistu",
            "plright": "Velikost playlistu"}

    # --- myš ---
    def _pt(self, e):
        k = self.scale()
        return QPoint(int(e.position().x() / k), int(e.position().y() / k))

    def event(self, e):
        if e.type() == QEvent.Type.ToolTip:
            k = self.scale()
            t = self.TIPS.get(self.hit(e.pos() / k) or "")
            QToolTip.showText(e.globalPos(), _(t) if t else "", self)
            return True
        return super().event(e)

    def mousePressEvent(self, e):
        p = self._pt(e)
        if e.button() == Qt.MouseButton.RightButton:
            self.menuAt.emit(e.globalPosition().toPoint())
            return
        self.press = h = self.hit(p)
        if h in self.SIZERS:
            self.drag = h
            self.grab_at = QPoint(self.plw - p.x(), self.h1 - p.y())
            return
        if h in ("seek", "vol", "bal", "plscroll") or h and h[:2] == "eq" and h[2:].isdigit():
            self.drag = h
            self._drag(p)
        elif h == "list":
            i = self.top + (p.y() - self.pl_y - 22) // 11
            self.sel = self.pl.items[i] if 0 <= i < len(self.pl.items) else None
        elif h is None and self.windowHandle():
            self.windowHandle().startSystemMove()
        self.update()

    SIZERS = {"plsize": Qt.CursorShape.SizeFDiagCursor, "plbottom": Qt.CursorShape.SizeVerCursor,
              "plright": Qt.CursorShape.SizeHorCursor}

    def mouseMoveEvent(self, e):
        if self.drag:
            self._drag(self._pt(e))
        else:
            self.setCursor(self.SIZERS.get(self.hit(self._pt(e)), Qt.CursorShape.ArrowCursor))

    def resize_list(self, w, h):
        """Výška po celých řádcích seznamu."""
        h = max(PLH_MIN, 62 + round((h - 62) / 11) * 11)
        if (w, h) != (self.plw, self.plh):
            store.put("classic_plw", w, False)
            store.put("classic_plh", h, False)
            self.relayout()

    def mouseReleaseEvent(self, e):
        h, self.press = self.press, None
        if self.drag:
            if self.drag == "seek" and self.pl.current:
                self.pl.seek(self.dragv * self.pl.current.duration)
            if self.drag.startswith("eq"):
                store.save()
            if self.drag in self.SIZERS:        # uloží se velikost, která se vešla na obrazovku
                store.put("classic_plw", self.plw, False)
                store.put("classic_plh", self.plh)
            self.drag = None
        elif h and h == self.hit(self._pt(e)):
            self.act(h)
        self.update()

    def mouseDoubleClickEvent(self, e):
        if self.hit(self._pt(e)) == "list" and self.sel:
            self.pl.play(self.sel)
        elif self.hit(self._pt(e)) not in (None, "list"):
            self.mousePressEvent(e)

    def wheelEvent(self, e):
        d = 1 if e.angleDelta().y() > 0 else -1
        p = e.position() / self.scale()
        if self.pl_y and p.y() > self.pl_y:
            self.top = max(0, min(self.top - 3 * d, len(self.pl.items) - self._rows()))
        else:
            v = max(0, min(100, store.get("volume") + 4 * d))
            self.pl.set_volume(v)
            self.say(_("Hlasitost") + f": {v}%")
        self.update()

    def _drag(self, p):
        h = self.drag
        if h in self.SIZERS:
            q = p + self.grab_at
            self.resize_list(self.plw if h == "plbottom" else q.x(), self.plh if h == "plright" else q.y() - self.pl_y)
            return
        if h == "seek":
            self.dragv = max(0.0, min(1.0, (p.x() - 16 - 14) / 219))
            t = self.pl.current
            if t and t.duration:
                self.say(f"{fmt(self.dragv * t.duration)}/{fmt(t.duration)}")
        elif h == "vol":
            v = max(0, min(100, round((p.x() - 107 - 7) / 51 * 100)))
            self.pl.set_volume(v)
            self.say(_("Hlasitost") + f": {v}%")
        elif h == "bal":
            v = max(-100, min(100, round((p.x() - 177 - 19) / 12 * 100)))
            v = 0 if abs(v) < 15 else v
            self.pl.set_balance(v)
            self.say(_("Vyvážení") + f": {v}")
        elif h == "plscroll":
            n = max(0, len(self.pl.items) - self._rows())
            self.top = round(max(0.0, min(1.0, (p.y() - self.pl_y - 29) / (self.plh - 76))) * n)
        elif h.startswith("eq"):
            v = max(-12.0, min(12.0, 12 - (p.y() - self.eq_y - 38 - 5) / 51 * 24))
            v = 0.0 if abs(v) < .8 else round(v, 1)
            i = int(h[2:])
            if i == 0:
                store.put("eq_preamp", v, False)
            else:
                store.get("eq_bands")[i - 1] = v
            self.pl.apply_eq()
            self.say(("PREAMP" if i == 0 else f"{dsp.BANDS[i - 1]} HZ") + f": {v:+.1f} DB")
        self.update()

    def act(self, h):
        pl = self.pl
        if h == "play":
            pl.play(None if pl.state == "paused" else pl.current)
        elif h in ("prev", "next", "stop"):
            getattr(pl, h)()
        elif h == "pause":
            pl.toggle()
        elif h in ("eject", "pladd"):
            self.openFiles.emit()
        elif h == "shuffle":
            store.put("shuffle", not store.get("shuffle"))
            pl.reprepare()
        elif h == "repeat":
            o = ("off", "all", "one")
            store.put("repeat", o[(o.index(store.get("repeat")) + 1) % 3])
            pl.reprepare()
            self.say({"off": _("Neopakovat"), "all": _("Opakovat vše"), "one": _("Opakovat skladbu")}[store.get("repeat")])
        elif h in ("eq", "eqclose"):
            store.put("classic_eq", not store.get("classic_eq"))
            self.relayout()
        elif h in ("pl", "plclose"):
            store.put("classic_pl", not store.get("classic_pl"))
            self.relayout()
        elif h == "min":
            self.showMinimized()
        elif h == "big":
            store.put("classic_scale", self.scale() % 3 + 1)
            self.relayout()
        elif h in ("close", "logo"):
            self.leave.emit()
        elif h in ("menu", "presets", "pllist", "plmenu"):
            r = self.zones()[h]
            self.menuAt.emit(self.mapToGlobal(QPoint(r.left(), r.bottom()) * self.scale()))
        elif h == "vis":
            m = ("bars", "wave", "off")
            store.put("vis", m[(m.index(store.get("vis")) + 1) % 3])
        elif h == "time":
            store.put("time_left", not store.get("time_left"))
        elif h == "eqon":
            store.put("eq_on", not store.get("eq_on"))
            pl.apply_eq()
        elif h == "dj":
            pl.set_dj(not pl.dj)
            self.say("AUTO DJ: " + (_("zapnuto") if pl.dj else _("vypnuto")))
        elif h == "plrem" and self.sel:
            pl.remove([self.sel])

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        self.dropped.emit([u.toLocalFile() or u.toString() for u in e.mimeData().urls()])

    def closeEvent(self, e):
        self.closed.emit()
        e.accept()

    def say(self, s):
        self.msg, self.msg_t = s, time.monotonic() + 1.6

    # --- kreslení ---
    def _rows(self):
        return (self.plh - 62) // 11

    def step(self, dt):
        e = self.pl.engine
        if store.get("vis") == "bars":
            pcm = e.visual(2048)
            new = SPEC.bars(pcm.mean(1), e.rate, 19) if pcm is not None else np.zeros(19)
            self.v = np.maximum(new, self.v - dt * 2.4)
            self.vel += dt * 1.5
            self.peak = np.maximum(0, self.peak - self.vel * dt)
            up = self.v >= self.peak
            self.peak[up], self.vel[up] = self.v[up], -.35
        self.scroll += dt * 30
        self.update()

    def _text(self, p, x, y, s, w, scroll=False):
        s = plain(s)
        n = w // 5
        px = self.s.px["text"]
        p.save()
        p.setClipRect(x, y, w, 6)
        off = 0
        if scroll and len(s) > n:
            s += "  ***  "
            off = int(self.scroll) % (len(s) * 5)
            s = s * 2
        for i, c in enumerate(s):
            cx = x + i * 5 - off
            if cx > x + w:
                break
            if cx > x - 5:
                r, col = FONT[c]
                p.drawPixmap(cx, y, px, col * 5, r * 6, 5, 6)
        p.restore()

    def _btn(self, p, name, sheet, x, y, w, h, up, down):
        d = down if self.press == name else up
        p.drawPixmap(x, y, self.s.px[sheet], d[0], d[1], w, h)

    def paintEvent(self, _e):
        if not self.s:
            return
        k = self.scale()
        if self.s.vector:
            p = QPainter(self)
            self.modern.paint(p, k)
            p.end()
            return
        if not store.get("classic_smooth") or k == 1:
            p = QPainter(self)
            p.scale(k, k)
            self._paint(p)
            p.end()
            return
        # skin se složí v původní velikosti a pak se vyhladí; seznam skladeb se píše až nakonec, ostře
        im = QImage(self.w1, self.h1, QImage.Format.Format_RGB32)
        p = QPainter(im)
        self.sharp_list = True
        self._paint(p)
        self.sharp_list = False
        p.end()
        r = k * self.devicePixelRatioF()
        p = QPainter(self)
        for y, w, h in ((0, W, 116), (self.eq_y, W, 116), (self.pl_y, self.plw, self.plh)):
            if y is not None:
                p.drawImage(QRectF(0, y * k, w * k, h * k), self.up.band(y, im.copy(0, y, w, h), round(w * r), round(h * r)))
        if self.pl_y:
            p.scale(k, k)
            self._rows_text(p, self.pl_y)
        p.end()

    def _paint(self, p):
        X, pl, t = self.s.px, self.pl, self.pl.current
        act = self.isActiveWindow()
        p.drawPixmap(0, 0, X["main"], 0, 0, W, 116)
        p.drawPixmap(0, 0, X["titlebar"], 27, 0 if act else 15, W, 14)
        self._btn(p, "menu", "titlebar", 6, 3, 9, 9, (0, 0), (0, 9))
        self._btn(p, "min", "titlebar", 244, 3, 9, 9, (9, 0), (9, 9))
        self._btn(p, "big", "titlebar", 254, 3, 9, 9, (0, 18), (9, 18))
        self._btn(p, "close", "titlebar", 264, 3, 9, 9, (18, 0), (18, 9))
        for i, (n, w) in enumerate((("prev", 23), ("play", 23), ("pause", 23), ("stop", 23), ("next", 22))):
            self._btn(p, n, "cbuttons", 16 + 23 * i, 88, w, 18, (23 * i, 0), (23 * i, 18))
        self._btn(p, "eject", "cbuttons", 136, 89, 22, 16, (114, 0), (114, 16))
        sh, rp = store.get("shuffle"), store.get("repeat") != "off"
        self._btn(p, "shuffle", "shufrep", 164, 89, 47, 15, (28, 30 if sh else 0), (28, 45 if sh else 15))
        self._btn(p, "repeat", "shufrep", 211, 89, 28, 15, (0, 30 if rp else 0), (0, 45 if rp else 15))
        a, b = 73 if self.eq_y else 61, 73 if self.pl_y else 61
        self._btn(p, "eq", "shufrep", 219, 58, 23, 12, (0, a), (46, a))
        self._btn(p, "pl", "shufrep", 242, 58, 23, 12, (23, b), (69, b))
        # stav a čas
        st = {"playing": 0, "buffering": 0, "paused": 9}.get(pl.state, 18)
        p.drawPixmap(26, 28, X["playpaus"], st, 0, 9, 9)
        if pl.state == "playing":
            p.drawPixmap(24, 28, X["playpaus"], 36, 0, 3, 9)
        if pl.state != "stopped" and not (pl.state == "paused" and int(time.monotonic() * 2) % 2):
            pos = pl.position()
            neg = store.get("time_left") and t and t.duration
            s = int(max(0, t.duration - pos if neg else pos))
            m, s = min(s // 60, 99), s % 60
            if neg:
                if self.s.ex_minus:
                    p.drawPixmap(36, 26, X["numbers"], 99, 0, 9, 13)
                else:
                    p.drawPixmap(38, 32, X["numbers"], 20, 6, 5, 1)
            for x, d in ((48, m // 10), (60, m % 10), (78, s // 10), (90, s % 10)):
                p.drawPixmap(x, 26, X["numbers"], d * 9, 0, 9, 13)
        # název
        title, artist, _al = pl.shown()
        line = f"{artist} - {title}" if artist else title or "AudioForge"
        if t and t.duration:
            line += f" ({fmt(t.duration)})"
        i = pl.index()
        if i >= 0:
            line = f"{i + 1}. {line}"
        self._text(p, 111, 27, self.msg if time.monotonic() < self.msg_t else line, 154, time.monotonic() >= self.msg_t)
        br = pl.info.get("bitrate") or 0
        if br:
            self._text(p, 111, 43, f"{br:>3}"[:3], 15)
        if t:
            self._text(p, 156, 43, str(pl.engine.rate // 1000), 10)
        on = t is not None and pl.state != "stopped"
        p.drawPixmap(212, 41, X["monoster"], 29, 12, 27, 12)
        p.drawPixmap(239, 41, X["monoster"], 0, 0 if on else 12, 29, 12)
        # posuvníky
        p.drawPixmap(16, 72, X["posbar"], 0, 0, 248, 10)
        if t and t.duration and pl.state != "stopped":
            f = self.dragv if self.drag == "seek" else min(1, pl.position() / t.duration)
            p.drawPixmap(16 + int(f * 219), 72, X["posbar"], 278 if self.drag == "seek" else 248, 0, 29, 10)
        v = store.get("volume")
        p.drawPixmap(107, 57, X["volume"], 0, round(v / 100 * 27) * 15, 68, 13)
        if X["volume"].height() > 425:
            p.drawPixmap(107 + int(v / 100 * 51), 58, X["volume"], 0 if self.drag == "vol" else 15, 422, 14, 11)
        bl = store.get("balance")
        p.drawPixmap(177, 57, X["balance"], 9, round(abs(bl) / 100 * 27) * 15, 38, 13)
        if X["balance"].height() > 425:
            p.drawPixmap(177 + 12 + int(bl / 100 * 12), 58, X["balance"], 0 if self.drag == "bal" else 15, 422, 14, 11)
        self._vis(p)
        if self.eq_y:
            self._eq(p, self.eq_y, act)
        if self.pl_y:
            self._list(p, self.pl_y, act)

    def _vis(self, p):
        mode, C = store.get("vis"), self.s.vis
        if mode == "bars":
            for i in range(19):
                h = int(round(self.v[i] * 15))
                for y in range(h):
                    p.fillRect(24 + i * 4, 58 - y, 3, 1, QColor(C[2 + 15 - y]))
                k = int(round(self.peak[i] * 15))
                if k:
                    p.fillRect(24 + i * 4, 58 - k, 3, 1, QColor(C[23]))
        elif mode == "wave":
            pcm = self.pl.engine.visual(1024)
            ys = np.full(76, 7) if pcm is None else np.clip(7.5 - pcm.mean(1)[:988:13] * 12, 0, 15).astype(int)
            last = int(ys[0])
            for x, y in enumerate(ys):
                a, b = sorted((last, int(y)))
                p.fillRect(24 + x, 43 + a, 1, b - a + 1, QColor(C[18 + min(4, abs(int(y) - 7) * 5 // 8)]))
                last = int(y)

    def _eq(self, p, y, act):
        X, c = self.s.px["eqmain"], store.cfg()
        p.drawPixmap(0, y, X, 0, 0, W, 116)
        p.drawPixmap(0, y, X, 0, 134 if act else 149, W, 14)
        self._btn(p, "eqclose", "eqmain", 264, y + 3, 9, 9, (0, 116), (0, 125))
        on, dj = c["eq_on"], self.pl.dj
        self._btn(p, "eqon", "eqmain", 14, y + 18, 26, 12, (69 if on else 10, 119), (187 if on else 128, 119))
        self._btn(p, "dj", "eqmain", 40, y + 18, 32, 12, (95 if dj else 36, 119), (213 if dj else 154, 119))
        self._btn(p, "presets", "eqmain", 217, y + 18, 44, 12, (224, 164), (224, 176))
        vals = [c["eq_preamp"]] + c["eq_bands"]
        for i, v in enumerate(vals):
            x = 21 if i == 0 else 78 + 18 * (i - 1)
            n = round((v + 12) / 24 * 27)
            p.drawPixmap(x, y + 38, X, 13 + 15 * (n % 14), 164 if n < 14 else 229, 14, 63)
            p.drawPixmap(x + 1, y + 38 + int((12 - v) / 24 * 51), X, 0, 176 if self.drag == f"eq{i}" else 164, 11, 11)
        if X.height() >= 313:
            p.drawPixmap(86, y + 17, X, 0, 294, 113, 19)
            xs = np.linspace(0, 9, 109)
            ys = np.interp(xs, range(10), c["eq_bands"])
            ys = np.convolve(np.pad(ys, 6, "edge"), np.ones(13) / 13, "valid")
            last = None
            for i, v in enumerate(ys):
                q = int(round(9 - v / 12 * 9))
                a, b = (q, q) if last is None else sorted((last, q))
                for yy in range(a, b + 1):
                    p.drawPixmap(88 + i, y + 17 + yy, X, 115, 294 + yy, 1, 1)
                last = q

    def _list(self, p, y, act):
        X, C, w, h1 = self.s.px["pledit"], self.s.pl, self.plw, self.plh
        o = 0 if act else 21
        p.drawPixmap(0, y, X, 0, o, 25, 20)
        for x in range(25, w - 25, 25):
            p.drawPixmap(x, y, X, 127, o, min(25, w - 25 - x), 20)
        p.drawPixmap((w - 100) // 2, y, X, 26, o, 100, 20)
        p.drawPixmap(w - 25, y, X, 153, o, 25, 20)
        if self.press == "plclose":
            p.drawPixmap(w - 11, y + 3, X, 52, 42, 9, 9)
        body = h1 - 58
        for yy in range(0, body, 29):
            h = min(29, body - yy)
            p.drawPixmap(0, y + 20 + yy, X, 0, 42, 12, h)
            p.drawPixmap(w - 20, y + 20 + yy, X, 31, 42, 20, h)
        p.drawPixmap(0, y + h1 - 38, X, 0, 72, 125, 38)
        for x in range(125, w - 150, 25):
            p.drawPixmap(x, y + h1 - 38, X, 179, 0, min(25, w - 150 - x), 38)
        p.drawPixmap(w - 150, y + h1 - 38, X, 126, 72, 150, 38)
        r = QRect(12, y + 20, w - 32, body)
        p.fillRect(r, QColor(C["normalbg"]))
        if not self.sharp_list:
            self._rows_text(p, y)
        rows = self._rows()
        n = max(1, len(self.pl.items) - rows)
        p.drawPixmap(w - 15, y + 20 + int(min(1, self.top / n) * (body - 18)), X, 61 if self.drag == "plscroll" else 52, 53, 8, 18)
        self._text(p, w - 143, y + h1 - 28, f"{len(self.pl.items)} / {fmt(self.pl.total())}", 90)

    def _rows_text(self, p, y):
        C, w = self.s.pl, self.plw
        f = QFont(C.get("font") or "Arial")
        f.setPixelSize(9)
        p.setFont(f)
        fm = QFontMetrics(f)
        rows = self._rows()
        self.top = max(0, min(self.top, len(self.pl.items) - rows))
        for i, t in enumerate(self.pl.items[self.top:self.top + rows]):
            yy = y + 22 + i * 11
            if t is self.sel:
                p.fillRect(12, yy, w - 32, 11, QColor(C["selectedbg"]))
            p.setPen(QColor(C["current"] if t is self.pl.current else C["normal"]))
            d = fmt(t.duration) if t.duration else ""
            dw = fm.horizontalAdvance(d)
            p.drawText(QRect(14, yy, w - 42 - dw, 11), Qt.AlignmentFlag.AlignVCenter,
                       fm.elidedText(f"{self.top + i + 1}. {t.label()}", Qt.TextElideMode.ElideRight, w - 44 - dw))
            p.drawText(QRect(w - 24 - dw, yy, dw + 2, 11), Qt.AlignmentFlag.AlignVCenter, d)
