"""Vlastní ovládací prvky: displej, spektrum, posuvníky, seznam s obrázky, oznámení."""
import hashlib
import math
import os
import unicodedata

import numpy as np
from PyQt6.QtCore import (QEvent, QModelIndex, QPoint, QPointF, QRect, QRectF, QSize, Qt, QTimer, QAbstractListModel,
                          pyqtSignal)
from PyQt6.QtGui import QColor, QFont, QFontMetrics, QImage, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap
from PyQt6.QtWidgets import (QAbstractItemView, QFrame, QGraphicsOpacityEffect, QHBoxLayout, QLabel, QListView,
                             QPushButton, QSizePolicy, QSlider, QStyle, QStyledItemDelegate, QToolButton, QWidget)

from . import store, theme, workers
from .dsp import Spectrum
from .theme import T, icon, mix, qc, tinted

SPEC = Spectrum()


def label(text, obj=None, wrap=False):
    lb = QLabel(text)
    if obj:
        lb.setObjectName(obj)
    lb.setWordWrap(wrap)
    return lb


def card(layout=None, name="Card"):
    f = QFrame()
    f.setObjectName(name)
    if layout is not None:
        f.setLayout(layout)
    return f


def button(text, ic=None, fn=None, obj=None, tip=None):
    b = QPushButton((" " if ic and text else "") + text)
    if obj:
        b.setObjectName(obj)
    b.ic = ic
    if ic:
        b.setIcon(icon(ic, theme.on_accent()) if obj == "Primary" else icon(ic, "#ffffff") if obj == "Danger" else tinted(ic))
    if fn:
        b.clicked.connect(lambda _c=False: fn())
    if tip:
        b.setToolTip(tip)
        b.setAccessibleName(tip)
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    return b


def tool(ic, tip, fn=None, size=20, checkable=False, fill=False):
    b = QToolButton()
    b.ic, b.sz, b.fill = ic, size, fill
    b.setIconSize(QSize(size, size))
    b.setIcon(tinted(ic, size, fill=fill))
    b.setToolTip(tip)
    b.setAccessibleName(tip)
    b.setCheckable(checkable)
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    if fn:
        b.clicked.connect(lambda _c=False: fn())
    return b


def fmt(sec):
    s = max(0, int(sec))
    h, m = s // 3600, s // 60 % 60
    return f"{h}:{m:02d}:{s % 60:02d}" if h else f"{m}:{s % 60:02d}"


SEGS = {"0": "abcdef", "1": "bc", "2": "abged", "3": "abgcd", "4": "fgbc", "5": "afgcd", "6": "afgedc", "7": "abc",
        "8": "abcdefg", "9": "abcdfg", "-": "g", " ": ""}


def draw_seg(p, x, y, w, h, ch, on, off):
    """Sedmisegmentová číslice."""
    t = h * .13
    k = t / 2
    m = h / 2

    def bar(x1, y1, x2, y2):
        path = QPainterPath()
        if y1 == y2:
            pts = [(x1, y1), (x1 + k, y1 - k), (x2 - k, y1 - k), (x2, y1), (x2 - k, y1 + k), (x1 + k, y1 + k)]
        else:
            pts = [(x1, y1), (x1 + k, y1 + k), (x1 + k, y2 - k), (x1, y2), (x1 - k, y2 - k), (x1 - k, y1 + k)]
        path.moveTo(*pts[0])
        for q in pts[1:]:
            path.lineTo(*q)
        path.closeSubpath()
        return path
    g = t * .16
    L, R, U, D = x + k, x + w - k, y + k, y + h - k
    segs = {"a": (L + g, U, R - g, U), "g": (L + g, y + m, R - g, y + m), "d": (L + g, D, R - g, D),
            "f": (L, U + g, L, y + m - g), "b": (R, U + g, R, y + m - g), "e": (L, y + m + g, L, D - g),
            "c": (R, y + m + g, R, D - g)}
    p.setPen(Qt.PenStyle.NoPen)
    lit = SEGS.get(ch, "")
    for s, c in segs.items():
        p.setBrush(on if s in lit else off)
        p.drawPath(bar(*c))


class VisState:
    """Stav sloupců a padajících špiček společný pro všechny velikosti."""
    def __init__(self, n):
        self.n = n
        self.v, self.peak, self.vel = np.zeros(n), np.zeros(n), np.zeros(n)

    def feed(self, pcm, rate, dt):
        new = SPEC.bars(pcm.mean(1), rate, self.n) if pcm is not None else np.zeros(self.n)
        self.v = np.maximum(new, self.v - dt * 2.4)         # rychlý náběh, plynulý pokles
        self.vel += dt * 1.5                                # špička padá s gravitací
        self.peak -= self.vel * dt
        up = self.v >= self.peak
        self.peak[up], self.vel[up] = self.v[up], -.35
        self.peak = np.minimum(np.clip(self.peak, 0, 1), np.maximum(self.v, self.peak))
        return self.v.max() > .002 or self.peak.max() > .002


def viz_gradient(y0, y1):
    g = QLinearGradient(0, y0, 0, y1)
    for i, c in enumerate(T["viz"]):
        g.setColorAt(i / 2, QColor(c))
    return g


def draw_bars(p, r, st, gap=.28, seg=0):
    w = r.width() / st.n
    bw = max(1.5, w * (1 - gap))
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(viz_gradient(r.bottom(), r.top()))
    H = r.height()
    for i, v in enumerate(st.v):
        x, h = r.left() + i * w, v * H
        if seg:
            y = r.bottom()
            while y - seg > r.bottom() - h:
                p.drawRect(QRectF(x, y - seg + 1, bw, seg - 1.4))
                y -= seg
        elif h > .5:
            p.drawRoundedRect(QRectF(x, r.bottom() - h, bw, h), min(2.5, bw / 2), min(2.5, bw / 2))
    p.setBrush(QColor(T["peak"]))
    ph = max(1.6, H / 90)
    for i, v in enumerate(st.peak):
        if v > .01:
            p.drawRect(QRectF(r.left() + i * w, r.bottom() - v * H - ph, bw, ph))


def draw_wave(p, r, pcm, width=1.8, glow=False):
    mid = r.center().y()
    pen = QPen(QColor(T["lcd_fg"]), width)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    if pcm is None:
        p.setPen(pen)
        p.drawLine(QPointF(r.left(), mid), QPointF(r.right(), mid))
        return
    m = pcm.mean(1)
    # začátek na průchodu nulou, aby křivka neposkakovala
    n = len(m) // 2
    z = np.nonzero((m[:n - 1] <= 0) & (m[1:n] > 0))[0]
    s = m[z[0] if len(z) else 0:][:n]
    k = min(len(s), max(32, int(r.width())))
    s = np.interp(np.linspace(0, len(s) - 1, k), np.arange(len(s)), s)
    pk = np.abs(s).max()
    s = np.clip(s * min(3.0, .95 / max(pk, .1)), -1, 1)
    path = QPainterPath()
    xs = np.linspace(r.left(), r.right(), k)
    ys = mid - s * r.height() * .46
    path.moveTo(xs[0], ys[0])
    for x, y in zip(xs[1:], ys[1:]):
        path.lineTo(float(x), float(y))
    p.setBrush(Qt.BrushStyle.NoBrush)
    if glow:
        for w, a in ((width * 7, 26), (width * 3.5, 60)):
            p.setPen(QPen(qc(T["viz"][1], a), w))
            p.drawPath(path)
    p.setPen(pen)
    p.drawPath(path)


class Lcd(QWidget):
    """Displej jako na Winampu: čas, běžící název, spektrum s padajícími špičkami nebo osciloskop."""
    clicked = pyqtSignal()
    MODES = ("bars", "wave", "off")

    def __init__(self, player):
        super().__init__()
        self.pl = player
        self.st = VisState(40)
        self.off, self.hold = 0.0, 0.0
        self.text, self.sub, self.badges = "", "", []
        self.setMinimumSize(420, 132)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def set_text(self, title, sub, badges):
        if (title, sub) != (self.text, self.sub):
            self.off, self.hold = 0.0, 2.0
        self.text, self.sub, self.badges = title, sub, badges
        self.update()

    def step(self, dt):
        e = self.pl.engine
        if store.get("vis") == "bars":
            self.st.feed(e.visual(2048), e.rate, dt)
        fm = QFontMetrics(self._font())
        w, room = fm.horizontalAdvance(self.text), self.width() - 34
        if w > room:
            self.hold -= dt
            if self.hold <= 0:
                self.off += dt * 42
                if self.off > w + 60:
                    self.off, self.hold = 0.0, 2.0
        self.update()

    def _font(self):
        f = QFont(self.font())
        f.setPixelSize(17)
        f.setBold(True)
        return f

    def mousePressEvent(self, e):
        if e.position().x() < 190 and e.position().y() > 52:
            store.put("time_left", not store.get("time_left"))
        else:
            m = self.MODES
            store.put("vis", m[(m.index(store.get("vis")) + 1) % 3] if store.get("vis") in m else "bars")
        self.update()

    def mouseDoubleClickEvent(self, e):
        self.clicked.emit()

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(.5, .5, -.5, -.5)
        g = QLinearGradient(0, 0, 0, r.height())
        g.setColorAt(0, QColor(T["lcd"]))
        g.setColorAt(1, QColor(mix(T["lcd"], T["lcd_dim"], .55)))
        p.setPen(QPen(QColor(T["border"]), 1))
        p.setBrush(g)
        p.drawRoundedRect(r, 13, 13)
        fg = QColor(T["lcd_fg"])
        # název
        f = self._font()
        p.setFont(f)
        p.setPen(fg)
        fm = QFontMetrics(f)
        w, room = fm.horizontalAdvance(self.text), self.width() - 34
        p.save()
        p.setClipRect(QRectF(17, 0, room, 60))
        p.drawText(QPointF(17 - self.off, 28), self.text)
        if w > room:
            p.drawText(QPointF(17 - self.off + w + 60, 28), self.text)
        p.restore()
        f2 = QFont(self.font())
        f2.setPixelSize(12)
        p.setFont(f2)
        p.setPen(qc("lcd_fg", 175))
        p.drawText(QRectF(17, 34, room, 18), Qt.AlignmentFlag.AlignVCenter,
                   QFontMetrics(f2).elidedText(self.sub, Qt.TextElideMode.ElideRight, room))
        # čas
        t = self.pl.current
        pos = self.pl.position() if self.pl.state != "stopped" else 0
        neg = store.get("time_left") and t and t.duration
        s = max(0, int(t.duration - pos if neg else pos))
        txt = f"{s // 3600}:{s // 60 % 60:02d}:{s % 60:02d}" if s >= 3600 else f"{s // 60:02d}:{s % 60:02d}"
        dim, x, y, h = qc("lcd_dim"), 17.0, 62.0, 38.0
        cw = 21.0 if len(txt) < 6 else 16.0
        blink = self.pl.state == "paused" and int(self.pl._last[0] * 2) % 2
        if neg:
            draw_seg(p, x - 4, y + 9, 10, 20, "-", fg, QColor(0, 0, 0, 0))
            x += 10
        for c in txt:
            if c == ":":
                p.setBrush(fg)
                p.setPen(Qt.PenStyle.NoPen)
                for dy in (.3, .68):
                    p.drawEllipse(QPointF(x + 3.5, y + h * dy), 2.3, 2.3)
                x += 11
            else:
                draw_seg(p, x, y, cw, h, " " if blink else c, fg, dim)
                x += cw + 5
        # stav a údaje
        f3 = QFont(self.font())
        f3.setPixelSize(10)
        f3.setBold(True)
        p.setFont(f3)
        bx, fm3 = 17.0, QFontMetrics(f3)
        for b, on in self.badges:
            bw = fm3.horizontalAdvance(b) + 10
            if bx + bw > 212:
                break
            rr = QRectF(bx, 108, bw, 15)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(qc("lcd_fg", 38) if on else QColor(T["lcd_dim"]))
            p.drawRoundedRect(rr, 4, 4)
            p.setPen(fg if on else qc("lcd_fg", 90))
            p.drawText(rr, Qt.AlignmentFlag.AlignCenter, b)
            bx += bw + 5
        # vizualizace
        v = QRectF(222, 58, self.width() - 222 - 17, 64)
        m = store.get("vis")
        if m == "bars":
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(T["lcd_dim"]))
            w = v.width() / self.st.n
            for i in range(self.st.n):
                p.drawRect(QRectF(v.left() + i * w, v.bottom() - 1.2, w * .72, 1.2))
            draw_bars(p, v, self.st, seg=4)
        elif m == "wave":
            draw_wave(p, v, self.pl.engine.visual(1400))
        p.end()


class BigVis(QWidget):
    """Velká vizualizace: sloupce, vlna, kruh, vodopád a tunel."""
    MODES = ("bars", "mirror", "wave", "circle", "fall", "tunnel")
    leave = pyqtSignal()

    def __init__(self, player):
        super().__init__()
        self.pl = player
        self.st, self.t = VisState(72), 0.0
        self.fall = None
        self.fb = None
        self.setMinimumHeight(240)

    def step(self, dt):
        e = self.pl.engine
        self.t += dt
        self.st.feed(e.visual(2048), e.rate, dt)
        m = store.get("vis_big")
        if m == "fall":
            self._waterfall(e)
        self.update()

    def _waterfall(self, e):
        if self.fall is None:
            self.fall = np.zeros((220, 256), np.uint8)
        pcm = e.visual(2048)
        self.fall[1:] = self.fall[:-1].copy()
        self.fall[0] = (SPEC.bars(pcm.mean(1), e.rate, 256) * 255).astype(np.uint8) if pcm is not None else 0

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key.Key_Escape, Qt.Key.Key_F11):
            self.leave.emit()
        elif e.key() in (Qt.Key.Key_Right, Qt.Key.Key_Left):
            m = self.MODES
            i = m.index(store.get("vis_big")) if store.get("vis_big") in m else 0
            store.put("vis_big", m[(i + (1 if e.key() == Qt.Key.Key_Right else -1)) % len(m)])
        else:
            super().keyPressEvent(e)

    def mouseDoubleClickEvent(self, e):
        self.leave.emit()

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        full = self.isFullScreen()
        r = QRectF(self.rect())
        bg = QLinearGradient(0, 0, 0, r.height())
        dark = QColor(T["lcd"]).lightnessF() < .5
        a = T["lcd"] if dark else mix(T["viz"][0], "#000000", .82)
        bg.setColorAt(0, QColor(a))
        bg.setColorAt(1, QColor(mix(a, T["viz"][0], .14)))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(bg)
        p.drawRect(r) if full else p.drawRoundedRect(r, 14, 14)
        if not full:
            clip = QPainterPath()
            clip.addRoundedRect(r, 14, 14)
            p.setClipPath(clip)
        m = store.get("vis_big")
        pad = min(r.width(), r.height()) * .07
        q = r.adjusted(pad, pad, -pad, -pad)
        e = self.pl.engine
        if m == "mirror":
            self._mirror(p, q)
        elif m == "wave":
            draw_wave(p, q, e.visual(2400), 2.6, True)
        elif m == "circle":
            self._circle(p, r)
        elif m == "fall":
            self._fall(p, r)
        elif m == "tunnel":
            self._tunnel(p, r)
        else:
            draw_bars(p, q, self.st, seg=max(5, int(q.height() / 46)))
        title, artist, _al = self.pl.shown()
        if full and title:
            f = QFont(self.font())
            f.setPixelSize(max(16, int(r.height() / 34)))
            f.setBold(True)
            p.setFont(f)
            p.setPen(QColor(255, 255, 255, 190))
            p.drawText(q, Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft, f"{artist} – {title}" if artist else title)
        p.end()

    def _mirror(self, p, r):
        n = self.st.n
        w = r.width() / (2 * n)
        mid = r.center()
        p.setPen(Qt.PenStyle.NoPen)
        g = QLinearGradient(0, mid.y(), 0, r.top())
        for i, c in enumerate(T["viz"]):
            g.setColorAt(i / 2, QColor(c))
        g.setSpread(QLinearGradient.Spread.ReflectSpread)
        p.setBrush(g)
        for i, v in enumerate(self.st.v):
            h = max(1.0, v * r.height() / 2)
            for s in (1, -1):
                x = mid.x() + s * (i + .5) * w - w * .36
                p.drawRoundedRect(QRectF(x, mid.y() - h, w * .72, 2 * h), w * .3, w * .3)

    def _circle(self, p, r):
        c, R = r.center(), min(r.width(), r.height())
        bass = float(self.st.v[:8].mean())
        r0 = R * (.17 + bass * .05)
        n = self.st.n
        for i in range(2 * n):
            v = self.st.v[i if i < n else 2 * n - 1 - i]
            a = math.pi * (i + .5) / n + math.pi / 2 + self.t * .08
            col = QColor(mix(T["viz"][0], T["viz"][1], min(1, v * 2)) if v < .5 else mix(T["viz"][1], T["viz"][2], v * 2 - 1))
            pen = QPen(col, R * .0105)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            p.setPen(pen)
            d = QPointF(math.cos(a), math.sin(a))
            p.drawLine(c + d * r0, c + d * (r0 + 2 + v * R * .29))
        pcm = self.pl.engine.visual(1024)
        path = QPainterPath()
        s = pcm.mean(1)[::8] if pcm is not None else np.zeros(128)
        s = s * np.hanning(len(s))
        for i, v in enumerate(s):
            a = 2 * math.pi * i / len(s)
            k = r0 * (.8 + float(v) * .35)
            q = c + QPointF(math.cos(a) * k, math.sin(a) * k)
            path.lineTo(q) if i else path.moveTo(q)
        path.closeSubpath()
        p.setBrush(qc(T["viz"][1], 40))
        p.setPen(QPen(QColor(T["viz"][2]), 2))
        p.drawPath(path)

    def _fall(self, p, r):
        if self.fall is None:
            return
        lut = np.zeros((256, 3))
        stops = [mix(T["viz"][0], "#000000", .9)] + list(T["viz"]) + ["#ffffff"]
        cs = np.array([[QColor(c).red(), QColor(c).green(), QColor(c).blue()] for c in stops], float)
        for k in range(3):
            lut[:, k] = np.interp(np.arange(256), [0, 80, 150, 215, 255], cs[:, k])
        self.fb = lut.astype(np.uint8)[self.fall].copy()
        h, w = self.fall.shape
        im = QImage(self.fb.data, w, h, w * 3, QImage.Format.Format_RGB888)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        p.drawImage(r, im)

    def _tunnel(self, p, r):
        c = r.center()
        R = math.hypot(r.width(), r.height()) / 2
        p.setBrush(Qt.BrushStyle.NoBrush)
        bass = float(self.st.v[:8].mean())
        for i in range(22, -1, -1):
            z = ((i + self.t * (1.2 + bass * 1.5)) % 23) / 23
            k = z ** 2.2
            v = float(self.st.v[int((1 - z) * (self.st.n - 1))])
            col = QColor(mix(T["viz"][0], T["viz"][2], z))
            col.setAlphaF(min(1, .12 + z * .5 + v * .4))
            p.setPen(QPen(col, 1 + k * 9 * (.4 + v)))
            path = QPainterPath()
            for j in range(7):
                a = j * math.pi / 3 + self.t * .25 + (1 - z) * 1.6
                d = R * k * (1 + v * .22)
                q = c + QPointF(math.cos(a) * d, math.sin(a) * d)
                path.lineTo(q) if j else path.moveTo(q)
            p.drawPath(path)


class ClickSlider(QSlider):
    """Posuvník, který skočí na místo kliknutí."""
    def __init__(self, lo, hi, val, tip="", center=False):
        super().__init__(Qt.Orientation.Horizontal)
        self.setRange(lo, hi)
        self.setValue(val)
        self.center = center
        if center:
            self.setObjectName("Center")
        self.setToolTip(tip)
        self.setAccessibleName(tip)

    def _to(self, e):
        w = self.width() - 14
        v = QStyle.sliderValueFromPosition(self.minimum(), self.maximum(), int(e.position().x() - 7), w)
        if self.center and abs(v) < (self.maximum() - self.minimum()) * .04:
            v = 0
        self.setValue(v)

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self.setSliderDown(True)
            self._to(e)

    def mouseMoveEvent(self, e):
        if self.isSliderDown():
            self._to(e)

    def mouseReleaseEvent(self, e):
        if self.isSliderDown():
            self.setSliderDown(False)

    def mouseDoubleClickEvent(self, e):
        if self.center:
            self.setValue(0)


class EqSlider(QWidget):
    changed = pyqtSignal(float)

    def __init__(self, name, val=0.0):
        super().__init__()
        self.name, self.v = name, val
        self.setMinimumSize(46, 230)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAccessibleName(name)

    def set(self, v, emit=False):
        self.v = max(-12.0, min(12.0, v))
        self.update()
        if emit:
            self.changed.emit(self.v)

    def _rail(self):
        return QRectF(self.width() / 2 - 3, 26, 6, self.height() - 56)

    def _mouse(self, e):
        r = self._rail()
        v = 12 - (e.position().y() - r.top()) / r.height() * 24
        self.set(0.0 if abs(v) < .5 else round(v * 2) / 2, True)

    def mousePressEvent(self, e):
        self._mouse(e)

    def mouseMoveEvent(self, e):
        self._mouse(e)

    def mouseDoubleClickEvent(self, e):
        self.set(0.0, True)

    def wheelEvent(self, e):
        self.set(self.v + (.5 if e.angleDelta().y() > 0 else -.5), True)
        e.accept()

    def keyPressEvent(self, e):
        d = {Qt.Key.Key_Up: .5, Qt.Key.Key_Down: -.5}.get(e.key())
        self.set(self.v + d, True) if d else super().keyPressEvent(e)

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = self._rail()
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(T["border"]))
        p.drawRoundedRect(r, 3, 3)
        y0, y = r.center().y(), r.top() + (12 - self.v) / 24 * r.height()
        g = QLinearGradient(0, r.bottom(), 0, r.top())
        for i, c in enumerate(T["viz"]):
            g.setColorAt(i / 2, QColor(c))
        p.setBrush(g)
        p.drawRoundedRect(QRectF(r.left(), min(y, y0), 6, abs(y - y0) + .1), 3, 3)
        p.setBrush(QColor(T["surface2"]))
        p.setPen(QPen(QColor(T["accent"]), 2.4 if self.hasFocus() else 1.8))
        p.drawRoundedRect(QRectF(self.width() / 2 - 13, y - 7, 26, 14), 6, 6)
        p.drawLine(QPointF(self.width() / 2 - 6, y), QPointF(self.width() / 2 + 6, y))
        f = QFont(self.font())
        f.setPixelSize(11)
        p.setFont(f)
        p.setPen(QColor(T["text"] if self.v else T["muted"]))
        p.drawText(QRectF(0, 0, self.width(), 18), Qt.AlignmentFlag.AlignCenter, f"{self.v:+.1f}" if self.v else "0")
        p.setPen(QColor(T["muted"]))
        p.drawText(QRectF(0, self.height() - 20, self.width(), 18), Qt.AlignmentFlag.AlignCenter, self.name)
        p.end()


class Cover(QWidget):
    """Obal alba, nebo barevná nota, když obal chybí."""
    clicked = pyqtSignal()

    def __init__(self, size):
        super().__init__()
        self.setFixedSize(size, size)
        self.pm = None
        self.kind = "music"

    def set(self, data, kind="music"):
        self.kind, self.pm = kind, None
        if data:
            im = safe_image(data, 1200)
            if im is not None:
                d = self.devicePixelRatioF()
                s = int(self.width() * d)
                im = im.scaled(s, s, Qt.AspectRatioMode.KeepAspectRatioByExpanding, Qt.TransformationMode.SmoothTransformation)
                im = im.copy((im.width() - s) // 2, (im.height() - s) // 2, s, s)
                self.pm = QPixmap.fromImage(im)
                self.pm.setDevicePixelRatio(d)
        self.update()

    def mousePressEvent(self, _e):
        self.clicked.emit()

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        path = QPainterPath()
        path.addRoundedRect(QRectF(self.rect()), 13, 13)
        p.setClipPath(path)
        if self.pm:
            p.drawPixmap(0, 0, self.pm)
        else:
            p.fillRect(self.rect(), QColor(T["lcd"]))
            s = int(self.width() * .5)
            p.drawPixmap(QRect((self.width() - s) // 2, (self.width() - s) // 2, s, s), theme.tile(self.kind, s))
        p.end()


def safe_image(data, limit=2000):
    """Dekóduje obrázek s omezením rozměrů (cizí loga a obaly)."""
    from PyQt6.QtCore import QBuffer, QByteArray
    from PyQt6.QtGui import QImageReader
    if data.lstrip()[:5].lower() in (b"<svg ", b"<?xml"):
        return None
    b = QBuffer()
    b.setData(QByteArray(data))
    b.open(QBuffer.OpenModeFlag.ReadOnly)
    r = QImageReader(b)
    r.setAutoTransform(True)
    s = r.size()
    if s.isValid():
        if s.width() * s.height() > 60_000_000:
            return None
        if max(s.width(), s.height()) > limit:
            r.setScaledSize(s.scaled(limit, limit, Qt.AspectRatioMode.KeepAspectRatio))
    im = r.read()
    return None if im.isNull() else im


def initials(s):
    w = [x for x in s.replace("-", " ").split() if x[:1].isalnum()]
    return ("".join(x[0] for x in w[:2]) or "?").upper()


def hue(s):
    s = unicodedata.normalize("NFC", s)
    return int(hashlib.md5(s.encode()).hexdigest()[:4], 16) % 360


class Images:
    """Loga a obaly do seznamů: paměť, disk, síť."""
    def __init__(self):
        self.mem, self.wait = {}, {}

    def get(self, url, ready):
        if not url or url in self.mem:
            return self.mem.get(url)
        if url in self.wait:
            self.wait[url].append(ready)
            return None
        self.wait[url] = [ready]
        f = os.path.join(store.data_dir("images"), hashlib.sha1(url.encode()).hexdigest())

        def job():
            if os.path.exists(f):
                with open(f, "rb") as h:
                    b = h.read()
            else:
                from .net import fetch
                try:
                    b = fetch(url, timeout=8, limit=3_000_000)
                except (OSError, ValueError):
                    return None
                im = safe_image(b, 300)
                if im is None:
                    b = b""
                with open(f, "wb") as h:
                    h.write(b)
            im = safe_image(b, 300) if b else None
            return im.scaled(96, 96, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation) if im else None

        def done(im):
            self.mem[url] = QPixmap.fromImage(im) if im is not None else None
            for cb in self.wait.pop(url, []):
                try:
                    cb()
                except RuntimeError:
                    pass
        workers.run(job, done, lambda e: done(None), pool="images")
        return None


IMAGES = Images()


class RowModel(QAbstractListModel):
    """Řádky: slovník title, sub, right, image, star, tile, obj."""
    def __init__(self):
        super().__init__()
        self.rows = []

    def rowCount(self, _p=QModelIndex()):
        return len(self.rows)

    def data(self, i, role=Qt.ItemDataRole.DisplayRole):
        if role == Qt.ItemDataRole.UserRole:
            return self.rows[i.row()]
        if role in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.AccessibleTextRole):
            r = self.rows[i.row()]
            return f"{r['title']}, {r.get('sub', '')}"
        return None

    def set(self, rows):
        self.beginResetModel()
        self.rows = rows
        self.endResetModel()

    def append(self, rows):
        if rows:
            self.beginInsertRows(QModelIndex(), len(self.rows), len(self.rows) + len(rows) - 1)
            self.rows += rows
            self.endInsertRows()


class RowDelegate(QStyledItemDelegate):
    H = 58

    def sizeHint(self, _o, _i):
        return QSize(200, self.H)

    def paint(self, p, o, i):
        r, d = QRectF(o.rect).adjusted(4, 2, -4, -2), i.data(Qt.ItemDataRole.UserRole)
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        v = self.parent()
        sel, hov = bool(o.state & QStyle.StateFlag.State_Selected), bool(o.state & QStyle.StateFlag.State_MouseOver)
        now = v.is_now(d)
        if sel or hov:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(T["hover"]) if sel else qc("hover", 140))
            p.drawRoundedRect(r, 9, 9)
        if now:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(T["accent"]))
            p.drawRoundedRect(QRectF(r.left(), r.top() + 9, 3, r.height() - 18), 1.5, 1.5)
        c = QRectF(r.left() + 11, r.top() + 6, 42, 42)
        pm = IMAGES.get(d.get("image"), v.viewport().update) if d.get("image") else None
        path = QPainterPath()
        path.addRoundedRect(c, 9, 9)
        if pm:
            p.save()
            p.setClipPath(path)
            p.fillRect(c, QColor("#ffffff") if d.get("logo") else QColor(T["lcd"]))
            s = pm.size().scaled(42, 42, Qt.AspectRatioMode.KeepAspectRatio if d.get("logo")
                                 else Qt.AspectRatioMode.KeepAspectRatioByExpanding)
            p.drawPixmap(QRectF(c.center().x() - s.width() / 2, c.center().y() - s.height() / 2, s.width(), s.height()),
                         pm, QRectF(pm.rect()))
            p.restore()
        elif d.get("tile"):
            p.drawPixmap(c.toRect(), theme.tile(d["tile"], 42))
        else:
            h = hue(d["title"])
            g = QLinearGradient(c.topLeft(), c.bottomRight())
            g.setColorAt(0, QColor.fromHsl(h, 150, 120))
            g.setColorAt(1, QColor.fromHsl((h + 40) % 360, 160, 90))
            p.fillPath(path, g)
            f = QFont(o.font)
            f.setPixelSize(16)
            f.setBold(True)
            p.setFont(f)
            p.setPen(QColor("#ffffff"))
            p.drawText(c, Qt.AlignmentFlag.AlignCenter, initials(d["title"]))
        right = r.right() - 10
        if "star" in d:
            on = d["star"]
            p.drawPixmap(QPointF(right - 22, r.center().y() - 11),
                         theme.pixmap("star", theme.TINT["star"] if on else T["muted"], 22, fill=on))
            right -= 34
        f = QFont(o.font)
        f.setPixelSize(12)
        p.setFont(f)
        if d.get("right"):
            w = QFontMetrics(f).horizontalAdvance(d["right"])
            p.setPen(QColor(T["muted"]))
            p.drawText(QRectF(right - w - 2, r.top(), w + 2, r.height()), Qt.AlignmentFlag.AlignVCenter, d["right"])
            right -= w + 16
        x, w = c.right() + 13, right - c.right() - 13
        p.setPen(QColor(T["muted"]))
        p.drawText(QRectF(x, r.top() + 29, w, 18), Qt.AlignmentFlag.AlignVCenter,
                   QFontMetrics(f).elidedText(d.get("sub", ""), Qt.TextElideMode.ElideRight, int(w)))
        f.setPixelSize(14)
        f.setBold(True)
        p.setFont(f)
        p.setPen(QColor(T["accent"] if now else T["text"]))
        p.drawText(QRectF(x, r.top() + 8, w, 20), Qt.AlignmentFlag.AlignVCenter,
                   QFontMetrics(f).elidedText(d["title"], Qt.TextElideMode.ElideRight, int(w)))
        p.restore()


class RowList(QListView):
    activated_ = pyqtSignal(dict)
    starred = pyqtSignal(dict)
    menu = pyqtSignal(object, QPoint)
    more = pyqtSignal()

    def __init__(self, is_now=lambda d: False):
        super().__init__()
        self.is_now, self.empty = is_now, ""
        self.m = RowModel()
        self.setModel(self.m)
        self.setItemDelegate(RowDelegate(self))
        self.setMouseTracking(True)
        self.setUniformItemSizes(True)
        self.setObjectName("Rows")
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(self._menu)
        self.doubleClicked.connect(lambda i: self.activated_.emit(i.data(Qt.ItemDataRole.UserRole)))
        self.verticalScrollBar().valueChanged.connect(
            lambda v: v > self.verticalScrollBar().maximum() - 200 and self.more.emit())

    def selected(self):
        return [i.data(Qt.ItemDataRole.UserRole) for i in sorted(self.selectedIndexes(), key=lambda i: i.row())]

    def _menu(self, pos):
        if self.indexAt(pos).isValid():
            self.menu.emit(self.selected(), self.viewport().mapToGlobal(pos))

    def mousePressEvent(self, e):
        i = self.indexAt(e.position().toPoint())
        if i.isValid() and e.button() == Qt.MouseButton.LeftButton:
            d = i.data(Qt.ItemDataRole.UserRole)
            if "star" in d and e.position().x() > self.viewport().width() - 46:
                self.starred.emit(d)
                self.viewport().update()
                return
        super().mousePressEvent(e)

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and self.currentIndex().isValid():
            self.activated_.emit(self.currentIndex().data(Qt.ItemDataRole.UserRole))
        else:
            super().keyPressEvent(e)

    def paintEvent(self, e):
        super().paintEvent(e)
        if not self.m.rows and self.empty:
            empty_text(self, self.empty)


def empty_text(view, text):
    p = QPainter(view.viewport())
    f = QFont(view.font())
    f.setPixelSize(14)
    p.setFont(f)
    p.setPen(QColor(T["muted"]))
    p.drawText(view.viewport().rect().adjusted(40, 20, -40, -20),
               Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap, text)
    p.end()


class Toast(QLabel):
    def __init__(self, parent):
        super().__init__(parent)
        self.setObjectName("Toast")
        self.setWordWrap(True)
        self.fx = QGraphicsOpacityEffect(self)
        self.setGraphicsEffect(self.fx)
        self.t = QTimer(self)
        self.t.setSingleShot(True)
        self.t.timeout.connect(self.hide)
        parent.installEventFilter(self)
        self.hide()

    def show_text(self, s):
        self.setText(s)
        self.setMaximumWidth(min(560, self.parent().width() - 60))
        self.adjustSize()
        self.place()
        self.show()
        self.raise_()
        self.t.start(2200 + 45 * len(s))

    def place(self):
        w = self.parent()
        self.move((w.width() - self.width()) // 2, w.height() - self.height() - 26)

    def eventFilter(self, _o, e):
        if e.type() == QEvent.Type.Resize and self.isVisible():
            self.place()
        return False


class DeckView(QWidget):
    """Deck Auto DJ: obrys skladby, poloha, místo přechodu."""
    def __init__(self, name, col):
        super().__init__()
        self.name, self.col = name, col
        self.t = self.d = None
        self.pos = 0.0
        self.mark = None
        self.setMinimumHeight(126)

    def set(self, t, d, pos=0.0, mark=None):
        self.t, self.d, self.pos, self.mark = t, d, pos, mark
        self.update()

    def paintEvent(self, _e):
        from .i18n import tr as _
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(.5, .5, -.5, -.5)
        c = QColor(T["viz"][0] if self.col == 0 else T["viz"][1])
        p.setPen(QPen(QColor(T["border"]), 1))
        p.setBrush(QColor(T["lcd"]))
        p.drawRoundedRect(r, 13, 13)
        f = QFont(self.font())
        f.setPixelSize(20)
        f.setBold(True)
        p.setFont(f)
        p.setPen(c)
        p.drawText(QRectF(15, 9, 30, 28), Qt.AlignmentFlag.AlignVCenter, self.name)
        info = ""
        if self.d and self.d.get("bpm"):
            info = f"{self.d['bpm']:.1f} BPM   {self.d['key']}"
        f.setPixelSize(14)
        p.setFont(f)
        iw = QFontMetrics(f).horizontalAdvance(info)
        p.setPen(QColor(T["lcd_fg"]))
        p.drawText(QRectF(r.right() - iw - 14, 9, iw + 4, 28), Qt.AlignmentFlag.AlignVCenter, info)
        s = self.t.label() if self.t else _("Prázdný deck")
        p.drawText(QRectF(42, 9, r.width() - iw - 70, 28), Qt.AlignmentFlag.AlignVCenter,
                   QFontMetrics(f).elidedText(s, Qt.TextElideMode.ElideRight, int(r.width() - iw - 74)))
        w = QRectF(15, 44, r.width() - 30, r.height() - 56)
        if self.t and not self.d:
            f.setBold(False)
            f.setPixelSize(12)
            p.setFont(f)
            p.setPen(QColor(T["muted"]))
            p.drawText(w, Qt.AlignmentFlag.AlignCenter, _("Zjišťuju tempo a tóninu…"))
        if self.d and self.d.get("wave"):
            n, dur = len(self.d["wave"]), self.d["dur"] or 1
            bw, x0 = w.width() / n, self.pos / dur
            p.setPen(Qt.PenStyle.NoPen)
            dim = qc(c.name(), 85)
            if self.mark:
                a, b = self.mark
                p.setBrush(qc("accent", 45))
                p.drawRoundedRect(QRectF(w.left() + a / dur * w.width(), w.top() - 3, max(3, (b - a) / dur * w.width()), w.height() + 6), 3, 3)
            for i, v in enumerate(self.d["wave"]):
                h = max(1.5, v * w.height())
                p.setBrush(c if i / n < x0 else dim)
                p.drawRect(QRectF(w.left() + i * bw, w.center().y() - h / 2, max(1, bw * .72), h))
            p.setBrush(QColor(T["peak"]))
            p.drawRect(QRectF(w.left() + x0 * w.width() - 1, w.top() - 4, 2, w.height() + 8))
        p.end()


class Flow(QHBoxLayout):
    """Řádek ovladačů s jednotnými mezerami."""
    def __init__(self, *w, stretch=True):
        super().__init__()
        self.setSpacing(8)
        for x in w:
            if x is None:
                self.addStretch()
            elif isinstance(x, int):
                self.addSpacing(x)
            else:
                self.addWidget(x)
        if stretch:
            self.addStretch()
