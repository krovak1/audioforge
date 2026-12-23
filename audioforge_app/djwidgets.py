"""Ovládací prvky DJ pultu: gramofon, vlny, otočné knoflíky, fadery."""
import math

import numpy as np
from PyQt6.QtCore import QPointF, QRectF, Qt, pyqtSignal
from PyQt6.QtGui import (QColor, QConicalGradient, QFont, QImage, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap,
                         QRadialGradient)
from PyQt6.QtWidgets import QSizePolicy, QWidget


from .djmix import WAVE_FPS
from .theme import T, mix
from .widgets import safe_image

COL = ("#22b8f0", "#ff8a1f")
CUES = ("#ef4444", "#f59e0b", "#eab308", "#22c55e", "#14b8a6", "#3b82f6", "#a855f7", "#ec4899")
REV = 1.8       # vteřin na otáčku při 33⅓ ot./min


def font(w, px, bold=True):
    f = QFont(w.font())
    f.setPixelSize(int(px))
    f.setBold(bold)
    return f


class Platter(QWidget):
    """Gramofon: táhnutím se scratchuje, kolečkem se popostrkuje."""
    grabbed = pyqtSignal()

    def __init__(self, deck, idx, small=False):
        super().__init__()
        self.d, self.idx, self.small = deck, idx, small
        self.cover, self.disc, self.key = None, None, None
        self.last = None
        self.angle, self.arm, self.spin = 0.0, 0.0, False
        self.setMinimumSize(84, 84) if small else self.setMinimumSize(150, 128)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        if not small:
            self.setCursor(Qt.CursorShape.OpenHandCursor)

    def set_cover(self, data):
        im = safe_image(data, 500) if data else None
        self.cover, self.disc = im, None
        self.update()

    def state(self, pos, length, spin):
        """pos v sekundách"""
        self.angle, self.arm, self.spin = pos / REV * 360 % 360, min(1.0, pos / length) if length else -1.0, spin
        self.update()

    def _geo(self):
        s = min(self.width() - (0 if self.small else 26), self.height())
        return QPointF((self.width() - (0 if self.small else 22)) / 2, self.height() / 2), s / 2 - 2

    def _ang(self, e):
        c, _r = self._geo()
        p = e.position() - c
        return math.atan2(p.y(), p.x())

    def mousePressEvent(self, e):
        if self.small or self.d.pcm is None or e.button() != Qt.MouseButton.LeftButton:
            return
        self.grabbed.emit()
        self.last = self._ang(e)
        self.d.scratch = self.d.pos
        self.setCursor(Qt.CursorShape.ClosedHandCursor)

    def mouseMoveEvent(self, e):
        if self.last is None or self.d.scratch is None:
            return
        a = self._ang(e)
        self.d.scratch += math.remainder(a - self.last, 2 * math.pi) / (2 * math.pi) * REV * self.d.rate
        self.last = a

    def mouseReleaseEvent(self, _e):
        if self.last is not None:
            self.last = None
            self.d.scratch = None
            self.setCursor(Qt.CursorShape.OpenHandCursor)

    def wheelEvent(self, e):
        if not self.small and self.d.pcm is not None:
            self.d.seek(self.d.pos + (1 if e.angleDelta().y() > 0 else -1) * self.d.rate * .012)
            e.accept()

    def _render(self, s, dpr):
        """Deska se kreslí jednou, pak se jen otáčí."""
        n = int(s * dpr)
        pm = QPixmap(n, n)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        c, r = QPointF(n / 2, n / 2), n / 2
        g = QRadialGradient(c, r)
        for t, k in ((0, "#1b1d21"), (.6, "#101114"), (1, "#17191d")):
            g.setColorAt(t, QColor(k))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(g)
        p.drawEllipse(c, r, r)
        p.setBrush(Qt.BrushStyle.NoBrush)
        k = r * .4
        i = 0
        while k < r * .965:         # drážky a mezery mezi skladbami
            p.setPen(QPen(QColor(255, 255, 255, 34 if i % 9 == 0 else 13), max(1, n / 420)))
            p.drawEllipse(c, k, k)
            k += max(2.2, n / 150)
            i += 1
        lr = r * .37
        path = QPainterPath()
        path.addEllipse(c, lr, lr)
        if self.cover:
            p.save()
            p.setClipPath(path)
            im = self.cover.scaled(int(lr * 2), int(lr * 2), Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                                   Qt.TransformationMode.SmoothTransformation)
            p.drawImage(QPointF(c.x() - im.width() / 2, c.y() - im.height() / 2), im)
            p.restore()
        else:
            g = QLinearGradient(c.x() - lr, c.y() - lr, c.x() + lr, c.y() + lr)
            g.setColorAt(0, QColor(COL[self.idx]))
            g.setColorAt(1, QColor(mix(COL[self.idx], "#000000", .45)))
            p.fillPath(path, g)
            p.setPen(QColor(255, 255, 255, 225))
            p.setFont(font(self, lr * .5))
            p.drawText(QRectF(c.x() - lr, c.y() - lr * .92, lr * 2, lr * .8), Qt.AlignmentFlag.AlignCenter, "AB"[self.idx])
        p.setPen(QPen(QColor(0, 0, 0, 130), max(1, n / 200)))
        p.drawEllipse(c, lr, lr)
        # ryska, podle které je vidět otáčení
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(COL[self.idx]))
        p.drawRoundedRect(QRectF(c.x() - n * .008, c.y() - r * .97, n * .016, r * .3), n * .008, n * .008)
        p.end()
        return pm

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        c, R = self._geo()
        dpr = self.devicePixelRatioF()
        # talíř se stroboskopickými body
        g = QRadialGradient(c, R)
        g.setColorAt(.9, QColor("#2a2e35"))
        g.setColorAt(.97, QColor("#5b626d"))
        g.setColorAt(1, QColor("#23262c"))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(g)
        p.drawEllipse(c, R, R)
        if not self.small:
            p.save()
            p.translate(c)
            p.rotate(self.angle)
            p.setBrush(QColor(230, 235, 240, 190))
            for i in range(60):
                p.drawEllipse(QPointF(0, -R * .962), R * .0095, R * .0095)
                p.rotate(6)
            p.restore()
        r = R * (.93 if not self.small else .97)
        s = int(r * 2)
        k = (s, dpr, self.idx, id(self.cover))
        if self.disc is None or self.key != k:
            self.disc, self.key = self._render(s, dpr), k
        p.save()
        p.translate(c)
        p.rotate(self.angle)
        p.drawPixmap(QRectF(-r, -r, 2 * r, 2 * r), self.disc, QRectF(self.disc.rect()))
        p.restore()
        # odlesk světla stojí na místě
        g = QConicalGradient(c, 35)
        for t, a in ((0, 0), (.06, 38), (.13, 0), (.5, 0), (.56, 30), (.63, 0), (1, 0)):
            g.setColorAt(t, QColor(255, 255, 255, a))
        path = QPainterPath()
        path.addEllipse(c, r, r)
        hole = QPainterPath()
        hole.addEllipse(c, r * .37, r * .37)
        p.fillPath(path.subtracted(hole), g)
        p.setBrush(QColor("#d6dbe2"))
        p.setPen(QPen(QColor(0, 0, 0, 120), 1))
        p.drawEllipse(c, max(2.5, R * .026), max(2.5, R * .026))
        if self.d is not None and getattr(self.d, "scratch", None) is not None:
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(QColor(COL[self.idx]), 3))
            p.drawEllipse(c, R - 1, R - 1)
        if not self.small:
            self._tonearm(p, c, R)
        p.end()

    def _tonearm(self, p, c, R):
        base = QPointF(c.x() + R + 12, c.y() - R * .78)
        k = R * (.93 - .5 * self.arm) if self.arm >= 0 else R * 1.16      # raménko postupuje ke středu
        a = math.radians(38)
        tip = QPointF(c.x() + math.cos(a) * k, c.y() + math.sin(a) * k)
        elbow = QPointF(base.x() - R * .02, base.y() + (tip.y() - base.y()) * .72)
        path = QPainterPath(base)
        path.quadTo(QPointF(base.x() + 4, elbow.y() - R * .1), elbow)
        path.lineTo(tip)
        for w, col in ((6.5, QColor(0, 0, 0, 90)), (4.2, QColor("#8e97a3")), (1.4, QColor("#e9edf2"))):
            pen = QPen(col, w)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            p.setPen(pen)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawPath(path)
        p.save()
        p.translate(tip)
        p.rotate(math.degrees(math.atan2(tip.y() - elbow.y(), tip.x() - elbow.x())))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(COL[self.idx]))
        p.drawRoundedRect(QRectF(-5, -4.5, 17, 9), 3, 3)
        p.restore()
        g = QRadialGradient(base, 12)
        g.setColorAt(0, QColor("#dfe4ea"))
        g.setColorAt(1, QColor("#59616c"))
        p.setPen(QPen(QColor(0, 0, 0, 110), 1))
        p.setBrush(g)
        p.drawEllipse(base, 10, 10)


class Wave(QWidget):
    """Vlna kolem místa přehrávání, nebo přehled celé skladby (basy, středy a výšky barevně)."""
    grabbed = pyqtSignal()
    SPAN = 4.2

    def __init__(self, deck, idx, overview=False):
        super().__init__()
        self.d, self.idx, self.ov = deck, idx, overview
        self.tiles, self.src, self.key = [], None, None
        self.last = None
        self.setFixedHeight(22 if overview else 54)
        self.setCursor(Qt.CursorShape.PointingHandCursor if overview else Qt.CursorShape.SizeHorCursor)

    def _build(self, w):
        """Obrázek vlny po kusech, šířka 1 bod = 1/150 s."""
        h = 56
        y = np.abs(np.arange(h) - (h - 1) / 2)[:, None] / (h / 2)
        lo, mi, hi = (np.sqrt(w[:, k])[None] for k in range(3))
        base = QColor(COL[self.idx])
        cols = [base, QColor(mix(COL[self.idx], "#ffffff", .45)), QColor("#ffffff")]
        im = np.zeros((h, w.shape[0], 4), np.uint8)
        for v, c in zip((np.maximum(lo, .75 * mi), .72 * mi, .55 * hi), cols):
            im[y < v] = (c.blue(), c.green(), c.red(), 255)
        self.tiles = []
        for i in range(0, w.shape[0], 4096):
            t = np.ascontiguousarray(im[:, i:i + 4096])
            q = QImage(t.data, t.shape[1], h, t.shape[1] * 4, QImage.Format.Format_ARGB32)
            self.tiles.append((i, QPixmap.fromImage(q.copy())))

    def _build_ov(self, w, n):
        k = max(1, w.shape[0] // n)
        m = w[:w.shape[0] // k * k].reshape(-1, k, 3).max(1)
        self._build(m)

    def mousePressEvent(self, e):
        if self.d.pcm is None:
            return
        self.grabbed.emit()
        if self.ov:
            self.d.seek(e.position().x() / self.width() * len(self.d.pcm))
        else:
            self.last = e.position().x()
            self.d.scratch = self.d.pos

    def mouseMoveEvent(self, e):
        if self.d.pcm is None:
            return
        if self.ov:
            self.d.seek(e.position().x() / self.width() * len(self.d.pcm))
        elif self.last is not None and self.d.scratch is not None:
            self.d.scratch -= (e.position().x() - self.last) / self.width() * self.SPAN * 2 * self.d.pitch * self.d.rate
            self.last = e.position().x()

    def mouseReleaseEvent(self, _e):
        if self.last is not None:
            self.last, self.d.scratch = None, None

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        W, H, d = self.width(), self.height(), self.d
        path = QPainterPath()
        path.addRoundedRect(QRectF(self.rect()), 7, 7)
        p.setClipPath(path)
        dark = QColor(T["lcd"]).lightnessF() < .5
        p.fillRect(self.rect(), QColor(T["lcd"] if dark else "#10151b"))
        if d.wave is None or d.pcm is None:
            p.end()
            return
        k = (id(d.wave), W if self.ov else 0)
        if self.key != k:
            self.key = k
            self._build_ov(d.wave, W) if self.ov else self._build(d.wave)
        n, rate = len(d.pcm), d.rate
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        if self.ov:
            total = self.tiles[-1][0] + self.tiles[-1][1].width()
            for i, t in self.tiles:
                p.drawPixmap(QRectF(i / total * W, 1, t.width() / total * W, H - 2), t, QRectF(t.rect()))
            x = d.pos / n * W
            p.fillRect(QRectF(0, 0, x, H), QColor(0, 0, 0, 120))

            def at(s):
                return s / n * W
        else:
            span = self.SPAN * d.pitch          # po srovnání tempa jsou doby obou decků pod sebou
            t0 = d.secs() - span
            pps = W / (2 * span)
            for i, t in self.tiles:
                a = i / WAVE_FPS
                b = a + t.width() / WAVE_FPS
                if b > t0 and a < t0 + 2 * span:
                    p.drawPixmap(QRectF((a - t0) * pps, 2, (b - a) * pps, H - 4), t, QRectF(t.rect()))

            def at(s):
                return (s / rate - t0) * pps
        if d.loop:
            a, b = (at(x) for x in d.loop)
            c = QColor("#22c55e")
            c.setAlpha(95 if d.loop_on else 35)
            p.fillRect(QRectF(a, 0, max(1, b - a), H), c)
        g = d.grid()
        if not self.ov and g is not None and d.bpm:
            bl = 60 / d.bpm
            i = math.ceil((t0 - g) / bl)
            while (t := g + i * bl) < t0 + 2 * span:
                bar = i % 4 == 0
                p.fillRect(QRectF((t - t0) * pps - .5, 0, 1.6 if bar else 1, H if bar else 7), QColor(255, 255, 255, 170 if bar else 120))
                if not bar:
                    p.fillRect(QRectF((t - t0) * pps - .5, H - 7, 1, 7), QColor(255, 255, 255, 120))
                i += 1
        for i, s in enumerate(d.hot):
            if s is not None:
                x = at(s * rate)
                p.fillRect(QRectF(x - 1, 0, 2, H), QColor(CUES[i]))
                if not self.ov:
                    p.fillRect(QRectF(x - 1, 0, 13, 13), QColor(CUES[i]))
                    p.setPen(QColor("#ffffff"))
                    p.setFont(font(self, 10))
                    p.drawText(QRectF(x - 1, 0, 13, 13), Qt.AlignmentFlag.AlignCenter, str(i + 1))
        x = at(d.cue)
        tri = QPainterPath(QPointF(x - 5, H))
        tri.lineTo(x + 5, H)
        tri.lineTo(x, H - 7)
        p.fillPath(tri, QColor("#ffb020"))
        x = d.pos / n * W if self.ov else W / 2
        p.fillRect(QRectF(x - 1, 0, 2, H), QColor("#ffffff" if self.ov else "#ff3b4e"))
        p.end()


class Knob(QWidget):
    """Otočný knoflík: táhnout nahoru a dolů, dvojklik vrátí střed."""
    changed = pyqtSignal(float)

    def __init__(self, name, lo, hi, val=0.0, col=None, tip=""):
        super().__init__()
        self.name, self.lo, self.hi, self.v, self.home, self.col = name, lo, hi, val, val, col
        self.y = None
        self.setMinimumSize(38, 38)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setMaximumHeight(62)
        self.setToolTip(tip or name)
        self.setAccessibleName(tip or name)
        self.setCursor(Qt.CursorShape.SizeVerCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

    def _pos(self, v):
        """0–1; střed knoflíku je vždy výchozí hodnota (kill −40 dB vlevo, +6 dB vpravo)."""
        if self.lo < self.home < self.hi:
            return .5 * (v - self.lo) / (self.home - self.lo) if v < self.home else .5 + .5 * (v - self.home) / (self.hi - self.home)
        return (v - self.lo) / (self.hi - self.lo)

    def _val(self, q):
        if self.lo < self.home < self.hi:
            return self.lo + q * 2 * (self.home - self.lo) if q < .5 else self.home + (q - .5) * 2 * (self.hi - self.home)
        return self.lo + q * (self.hi - self.lo)

    def set(self, v, emit=True):
        self.v = max(self.lo, min(self.hi, v))
        self.update()
        if emit:
            self.changed.emit(self.v)

    def turn(self, dq):
        q = max(0.0, min(1.0, self.q + dq))
        self.q = q
        s = .5 if self.lo < self.home < self.hi and abs(q - .5) < .025 else q       # zarážka uprostřed
        self.set(self._val(s))

    def mousePressEvent(self, e):
        self.y, self.q = e.position().y(), self._pos(self.v)

    def mouseMoveEvent(self, e):
        if self.y is not None:
            self.turn((self.y - e.position().y()) / 130)
            self.y = e.position().y()

    def mouseReleaseEvent(self, _e):
        self.y = None

    def mouseDoubleClickEvent(self, _e):
        self.set(self.home)

    def wheelEvent(self, e):
        self.q = self._pos(self.v)
        self.turn(.04 if e.angleDelta().y() > 0 else -.04)
        e.accept()

    def keyPressEvent(self, e):
        d = {Qt.Key.Key_Up: .04, Qt.Key.Key_Down: -.04}.get(e.key())
        if d:
            self.q = self._pos(self.v)
            self.turn(d)
        else:
            super().keyPressEvent(e)

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = min(self.width(), self.height() - 13) / 2 - 3
        c = QPointF(self.width() / 2, r + 3)
        a = QRectF(c.x() - r, c.y() - r, 2 * r, 2 * r)
        pen = QPen(QColor(T["border"]), 3)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(pen)
        p.drawArc(a, 225 * 16, -270 * 16)
        q, h = self._pos(self.v), self._pos(self.home)
        pen.setColor(QColor(self.col or T["accent"]))
        p.setPen(pen)
        if abs(q - h) > .004:
            p.drawArc(a, int((225 - 270 * h) * 16), int(-270 * (q - h) * 16))
        k = r - 4.5
        g = QLinearGradient(0, c.y() - k, 0, c.y() + k)
        g.setColorAt(0, QColor(mix(T["surface2"], "#ffffff", .16)))
        g.setColorAt(1, QColor(mix(T["surface2"], "#000000", .25)))
        p.setPen(QPen(QColor(T["accent"] if self.hasFocus() else T["border"]), 1))
        p.setBrush(g)
        p.drawEllipse(c, k, k)
        t = math.radians(-225 + 270 * q)
        d = QPointF(math.cos(t), math.sin(t))
        pen = QPen(QColor(self.col or T["accent"]) if abs(q - h) > .004 else QColor(T["text"]), 2.4)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(pen)
        p.drawLine(c + d * k * .35, c + d * k * .86)
        p.setPen(QColor(T["muted"]))
        p.setFont(font(self, 9.5))
        p.drawText(QRectF(-4, self.height() - 13, self.width() + 8, 13), Qt.AlignmentFlag.AlignCenter, self.name)
        p.end()


class Fader(QWidget):
    """Posuvník se svislou nebo vodorovnou dráhou. vu = funkce vracející špičku 0–1."""
    changed = pyqtSignal(float)

    def __init__(self, lo, hi, val, tip="", horizontal=False, center=False, col=None, vu=None):
        super().__init__()
        self.lo, self.hi, self.v, self.home = lo, hi, val, val
        self.h, self.center, self.col, self.vu = horizontal, center, col, vu
        self.setToolTip(tip)
        self.setAccessibleName(tip)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        if horizontal:
            self.setMinimumSize(110, 30)
            self.setFixedHeight(32)
        else:
            self.setMinimumSize(30, 62)
            self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Expanding)

    def set(self, v, emit=True):
        a, b = sorted((self.lo, self.hi))       # tempo má krajní hodnoty obráceně: dolů = rychleji
        self.v = max(a, min(b, v))
        self.update()
        if emit:
            self.changed.emit(self.v)

    def _mouse(self, e):
        q = (e.position().x() - 16) / (self.width() - 32) if self.h else 1 - (e.position().y() - 11) / (self.height() - 22)
        q = max(0.0, min(1.0, q))
        if self.center and abs(q - .5) < .02:
            q = .5
        self.set(self.lo + q * (self.hi - self.lo))

    def mousePressEvent(self, e):
        self._mouse(e)

    def mouseMoveEvent(self, e):
        self._mouse(e)

    def mouseDoubleClickEvent(self, _e):
        self.set(self.home)

    def wheelEvent(self, e):
        self.set(self.v + (self.hi - self.lo) * (.01 if self.center and not self.h else .04) * (1 if e.angleDelta().y() > 0 else -1))
        e.accept()

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        W, H = self.width(), self.height()
        q = (self.v - self.lo) / (self.hi - self.lo)
        p.setPen(Qt.PenStyle.NoPen)
        col = QColor(self.col or T["accent"])
        cx = W / 2 - (5 if self.vu else 0)
        p.setBrush(QColor(T["border"]))
        if self.h:
            p.drawRoundedRect(QRectF(14, H / 2 - 2.5, W - 28, 5), 2.5, 2.5)
            for i in range(9):
                p.drawRect(QRectF(16 + i * (W - 32) / 8 - .5, 3 if i == 4 else 6, 1, 5 if i == 4 else 3))
            x = 16 + q * (W - 32)
            r = QRectF(x - 13, 3, 26, H - 6)
        else:
            p.drawRoundedRect(QRectF(cx - 2.5, 9, 5, H - 18), 2.5, 2.5)
            for i in range(11):
                y = 11 + i * (H - 22) / 10
                k = i % 5 == 0
                p.drawRect(QRectF(cx - (13 if k else 11), y - .5, 6 if k else 4, 1))
            y = 11 + (1 - q) * (H - 22)
            if not self.center:
                p.setBrush(col)
                p.drawRoundedRect(QRectF(cx - 2.5, y, 5, H - 9 - y), 2.5, 2.5)
            r = QRectF(cx - 12, y - 8, 24, 16)
        g = QLinearGradient(r.topLeft(), r.topRight() if self.h else r.bottomLeft())
        g.setColorAt(0, QColor(mix(T["surface2"], "#ffffff", .3)))
        g.setColorAt(.5, QColor(mix(T["surface2"], "#000000", .15)))
        g.setColorAt(1, QColor(mix(T["surface2"], "#ffffff", .2)))
        p.setPen(QPen(QColor(mix(T["border"], "#000000", .25)), 1))
        p.setBrush(g)
        p.drawRoundedRect(r, 3.5, 3.5)
        p.setPen(QPen(col, 2))
        if self.h:
            p.drawLine(QPointF(r.center().x(), r.top() + 4), QPointF(r.center().x(), r.bottom() - 4))
        else:
            p.drawLine(QPointF(r.left() + 4, r.center().y()), QPointF(r.right() - 4, r.center().y()))
        if self.vu:
            v = max(0.0, min(1.0, 1 + 20 * math.log10(max(self.vu(), 1e-4)) / 36))
            n = int((H - 18) / 5)
            p.setPen(Qt.PenStyle.NoPen)
            for i in range(n):
                f = i / n
                c = QColor("#ef4444" if f > .9 else "#f59e0b" if f > .74 else "#22c55e")
                if f >= v:
                    c.setAlpha(38)
                p.setBrush(c)
                p.drawRect(QRectF(W - 7, H - 9 - (i + 1) * 5, 5, 3.6))
        p.end()


class MixBar(QWidget):
    """Auto DJ: poloha crossfaderu během přechodu."""
    def __init__(self):
        super().__init__()
        self.v, self.on = 0.0, False
        self.setFixedHeight(20)

    def set(self, v, on):
        if (v, on) != (self.v, self.on):
            self.v, self.on = v, on
            self.update()

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        W, H = self.width(), self.height()
        p.setPen(Qt.PenStyle.NoPen)
        g = QLinearGradient(0, 0, W, 0)
        g.setColorAt(0, QColor(COL[0]))
        g.setColorAt(1, QColor(COL[1]))
        p.setOpacity(1 if self.on else .35)
        p.setBrush(g)
        p.drawRoundedRect(QRectF(8, H / 2 - 2, W - 16, 4), 2, 2)
        p.setOpacity(1)
        p.setBrush(QColor(T["text"] if self.on else T["muted"]))
        p.drawRoundedRect(QRectF(8 + self.v * (W - 16) - 6, 2, 12, H - 4), 4, 4)
        p.end()


