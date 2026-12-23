"""Vektorová podoba klasického okna pro vlastní skiny: stejné rozvržení jako Winamp, ale ostré v každé velikosti."""
import time

import numpy as np
from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import QColor, QFont, QFontMetricsF, QLinearGradient, QPainterPath, QPen, QPolygonF

from . import store, theme
from .theme import T, mix, qc
from .widgets import draw_seg, fmt

W = 275


class ModernPainter:
    def __init__(self, win):
        self.w, self.off, self.t = win, 0.0, 0.0

    def font(self, px, bold=True, mono=False):
        f = QFont(self.w.font())
        f.setPixelSize(max(1, round(px * self.k)))
        f.setBold(bold)
        return f

    def text(self, p, r, s, col, px=7, align=Qt.AlignmentFlag.AlignCenter, bold=True):
        """Písmo se kreslí v cílové velikosti, aby zůstalo ostré."""
        p.save()
        p.scale(1 / self.k, 1 / self.k)
        p.setFont(self.font(px, bold))
        p.setPen(QColor(col))
        p.drawText(QRectF(r.x() * self.k, r.y() * self.k, r.width() * self.k, r.height() * self.k),
                   align | Qt.AlignmentFlag.AlignVCenter | Qt.TextFlag.TextSingleLine, s)
        p.restore()

    def width(self, s, px, bold=True):
        return QFontMetricsF(self.font(px, bold)).horizontalAdvance(s) / self.k

    # --- díly ---
    def panel(self, p, y, h, title, close, act, first=False, W=W):
        r = QRectF(0, y, W, h)
        g = QLinearGradient(0, y, 0, y + h)
        g.setColorAt(0, QColor(mix(T["surface2"], "#ffffff", .04)))
        g.setColorAt(1, QColor(mix(T["surface"], T["bg"], .5)))
        p.fillRect(r, g)
        g = QLinearGradient(0, 0, W, 0)
        a, b = T["accent"], T["accent2"]
        base = T["surface2"]
        g.setColorAt(0, QColor(mix(base, a, .9 if act else .18)))
        g.setColorAt(1, QColor(mix(base, b, .9 if act else .18)))
        p.fillRect(QRectF(0, y, W, 14), g)
        p.fillRect(QRectF(0, y, W, 7), QColor(255, 255, 255, 22))
        ink = theme.on_accent() if act else T["muted"]
        self.text(p, QRectF(0, y, W, 14), title, ink, 7.5)
        p.setPen(QPen(QColor(T["border"]), .6))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRect(r.adjusted(.3, .3, -.3, -.3))
        for n in (("menu", "min", "big", "close") if first else (close,)):
            z = self.z[n]
            c = QRectF(z).adjusted(.6, .6, -.6, -.6)
            hot = self.w.press == n
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(255, 255, 255, 90 if hot else 38) if ink == "#ffffff" else QColor(0, 0, 0, 80 if hot else 32))
            p.drawRoundedRect(c, 2.2, 2.2)
            pen = QPen(QColor(ink), 1)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            p.setPen(pen)
            m = c.adjusted(2.2, 2.2, -2.2, -2.2)
            if n == "min":
                p.drawLine(m.bottomLeft(), m.bottomRight())
            elif n == "big":
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawRect(m)
            elif n == "menu":
                for i in range(3):
                    yy = m.top() + i * m.height() / 2
                    p.drawLine(QPointF(m.left(), yy), QPointF(m.right(), yy))
            else:
                p.drawLine(m.topLeft(), m.bottomRight())
                p.drawLine(m.topRight(), m.bottomLeft())

    def lcd(self, p, r):
        g = QLinearGradient(0, r.top(), 0, r.bottom())
        g.setColorAt(0, QColor(mix(T["lcd"], "#000000", .15)))
        g.setColorAt(1, QColor(mix(T["lcd"], T["lcd_dim"], .55)))
        p.setPen(QPen(QColor(mix(T["border"], "#000000", .2)), .6))
        p.setBrush(g)
        p.drawRoundedRect(r, 3, 3)

    def btn(self, p, name, on=False, col=None):
        """Podklad tlačítka; vrací obdélník pro obsah."""
        down = self.w.press == name
        r = QRectF(self.z[name]).adjusted(.8, .8, -.8, -.8)
        g = QLinearGradient(0, r.top(), 0, r.bottom())
        top, bot = mix(T["surface2"], "#ffffff", .12), mix(T["surface2"], "#000000", .14)
        if on:
            top, bot = mix(col or T["accent"], "#ffffff", .12), mix(col or T["accent"], "#000000", .1)
        g.setColorAt(0, QColor(bot if down else top))
        g.setColorAt(1, QColor(top if down else bot))
        p.setPen(QPen(QColor(T["border"]), .6))
        p.setBrush(g)
        p.drawRoundedRect(r, 3.2, 3.2)
        return r.translated(0, .5) if down else r

    def glyph(self, p, k, c, s, col):
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(col))

        def tri(x, d):
            path = QPainterPath()
            path.addPolygon(QPolygonF([QPointF(x, c.y() - s), QPointF(x + d * s * 1.45, c.y()), QPointF(x, c.y() + s)]))
            path.closeSubpath()
            p.drawPath(path)
        bar = s * .5
        if k == "play":
            tri(c.x() - s * .6, 1)
        elif k == "pause":
            for x in (-s * .8, s * .25):
                p.drawRoundedRect(QRectF(c.x() + x, c.y() - s, bar * 1.15, 2 * s), .6, .6)
        elif k == "stop":
            p.drawRoundedRect(QRectF(c.x() - s * .85, c.y() - s * .85, s * 1.7, s * 1.7), .9, .9)
        elif k == "next":
            tri(c.x() - s * .95, 1)
            p.drawRoundedRect(QRectF(c.x() + s * .55, c.y() - s, bar, 2 * s), .5, .5)
        elif k == "prev":
            tri(c.x() + s * .95, -1)
            p.drawRoundedRect(QRectF(c.x() - s * .55 - bar, c.y() - s, bar, 2 * s), .5, .5)
        else:
            path = QPainterPath()
            path.addPolygon(QPolygonF([QPointF(c.x() - s, c.y() + s * .15), QPointF(c.x(), c.y() - s), QPointF(c.x() + s, c.y() + s * .15)]))
            p.drawPath(path)
            p.drawRoundedRect(QRectF(c.x() - s, c.y() + s * .5, 2 * s, bar), .4, .4)

    def track(self, p, r, q, mid=False):
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(mix(T["lcd"], T["border"], .6)))
        p.drawRoundedRect(r, r.height() / 2, r.height() / 2)
        g = QLinearGradient(r.left(), 0, r.right(), 0)
        g.setColorAt(0, QColor(T["accent"]))
        g.setColorAt(1, QColor(T["accent2"]))
        p.setBrush(g)
        x = r.left() + q * r.width()
        a = r.center().x() if mid else r.left()
        if abs(x - a) > .5:
            p.drawRoundedRect(QRectF(min(a, x), r.top(), abs(x - a), r.height()), r.height() / 2, r.height() / 2)
        return x

    def thumb(self, p, r):
        g = QLinearGradient(0, r.top(), 0, r.bottom())
        g.setColorAt(0, QColor(mix(T["text"], "#ffffff", .5)))
        g.setColorAt(1, QColor(mix(T["text"], T["muted"], .55)))
        p.setPen(QPen(QColor(0, 0, 0, 90), .5))
        p.setBrush(g)
        p.drawRoundedRect(r, min(3, r.width() / 2), min(3, r.height() / 2))

    # --- celé okno ---
    def paint(self, p, k):
        w = self.w
        self.k, self.z = k, w.zones()
        p.scale(k, k)
        p.setRenderHint(p.RenderHint.Antialiasing)
        p.setRenderHint(p.RenderHint.SmoothPixmapTransform)
        act = w.isActiveWindow()
        self.main(p, act)
        if w.eq_y:
            self.eq(p, w.eq_y, act)
        if w.pl_y:
            self.list(p, w.pl_y, act)

    def main(self, p, act):
        w, pl = self.w, self.w.pl
        t = pl.current
        self.panel(p, 0, 116, "AUDIOFORGE", None, act, True)
        self.lcd(p, QRectF(9, 20, 95, 46))
        self.lcd(p, QRectF(108, 20, 159, 19))
        fg, dim = QColor(T["lcd_fg"]), QColor(T["lcd_dim"])
        # stav a čas
        st = {"playing": "play", "buffering": "play", "paused": "pause"}.get(pl.state, "stop")
        self.glyph(p, st, QPointF(20, 32), 3.4, T["ok"] if st == "play" else T["lcd_fg"])
        pos = pl.position() if pl.state != "stopped" else 0
        neg = store.get("time_left") and t and t.duration
        s = int(max(0, t.duration - pos if neg else pos))
        blank = pl.state == "stopped" or pl.state == "paused" and int(time.monotonic() * 2) % 2
        m, s = min(s // 60, 99), s % 60
        if neg:
            draw_seg(p, 30, 24.5, 8, 16, "-", fg, QColor(0, 0, 0, 0))
        for x, d in ((40, m // 10), (53, m % 10), (72, s // 10), (85, s % 10)):
            draw_seg(p, x, 24.5, 10.5, 16.5, " " if blank else str(d), fg, dim)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(fg if not blank else dim)
        for y in (29.5, 36.5):
            p.drawEllipse(QPointF(68, y), 1.1, 1.1)
        self.vis(p, QRectF(15, 45, 83, 18))
        # název
        title, artist, _al = pl.shown()
        line = f"{artist} – {title}" if artist else title or "AudioForge"
        i = pl.index()
        if i >= 0:
            line = f"{i + 1}. {line}"
        if time.monotonic() < w.msg_t:
            line = w.msg
        r = QRectF(113, 20, 149, 19)
        tw = self.width(line, 9)
        p.save()
        p.setClipRect(r)
        if tw > r.width():
            o = w.scroll * .8 % (tw + 30)
            for x in (0, tw + 30):
                self.text(p, QRectF(r.x() - o + x, r.y(), tw + 4, r.height()), line, T["lcd_fg"], 9, Qt.AlignmentFlag.AlignLeft)
        else:
            self.text(p, r, line, T["lcd_fg"], 9, Qt.AlignmentFlag.AlignLeft)
        p.restore()
        br = pl.info.get("bitrate")
        kind = {"radio": "RADIO", "sc": "SOUNDCLOUD", "dav": "CLOUD"}.get(t.kind if t else "", t.path.rsplit(".", 1)[-1].upper()[:5] if t else "")
        info = "   ".join(x for x in (kind, f"{br} kb/s" if br else "", f"{pl.engine.rate / 1000:g} kHz" if t else "") if x)
        self.text(p, QRectF(110, 42, 110, 11), info, T["muted"], 6.6, Qt.AlignmentFlag.AlignLeft)
        self.text(p, QRectF(200, 42, 66, 11), "STEREO", T["accent"] if t and pl.state != "stopped" else T["muted"], 6.6,
                  Qt.AlignmentFlag.AlignRight)
        # posuvníky
        v = store.get("volume")
        x = self.track(p, QRectF(114, 62, 51, 3.4), v / 100)
        self.thumb(p, QRectF(x - 3.2, 58.6, 6.4, 10.2))
        b = store.get("balance")
        x = self.track(p, QRectF(184, 62, 24, 3.4), .5 + b / 200, True)
        self.thumb(p, QRectF(x - 3.2, 58.6, 6.4, 10.2))
        live = bool(t and t.duration and pl.state != "stopped")
        q = w.dragv if w.drag == "seek" else min(1, pl.position() / t.duration) if live else 0
        x = self.track(p, QRectF(18, 75.2, 244, 4), q)
        if live:
            self.thumb(p, QRectF(max(16, min(250, x - 7)), 72.6, 14, 9.2))
        # tlačítka
        ink = T["text"]
        for n in ("prev", "play", "pause", "stop", "next", "eject"):
            on = n == "play" and pl.state in ("playing", "buffering")
            r = self.btn(p, n, on)
            self.glyph(p, n, r.center(), 4, theme.on_accent() if on else ink)
        sh, rp = store.get("shuffle"), store.get("repeat")
        for n, s, on in (("shuffle", "SHUFFLE", sh), ("repeat", "REP 1" if rp == "one" else "REP", rp != "off"),
                         ("eq", "EQ", bool(w.eq_y)), ("pl", "PL", bool(w.pl_y))):
            r = self.btn(p, n, on)
            self.text(p, r, s, theme.on_accent() if on else T["muted"], 6.4)
        p.drawPixmap(QRectF(249, 89, 17, 17), theme.app_pixmap(68), QRectF(0, 0, 136, 136))

    def vis(self, p, r):
        w, mode = self.w, store.get("vis")
        if mode == "bars":
            g = QLinearGradient(0, r.bottom(), 0, r.top())
            for i, c in enumerate(T["viz"]):
                g.setColorAt(i / 2, QColor(c))
            bw = r.width() / 19
            p.setPen(Qt.PenStyle.NoPen)
            for i in range(19):
                x, h = r.left() + i * bw, max(.5, w.v[i] * r.height())
                p.setBrush(g)
                p.drawRoundedRect(QRectF(x, r.bottom() - h, bw - 1.1, h), .5, .5)
                if w.peak[i] > .02:
                    p.setBrush(QColor(T["peak"]))
                    p.drawRect(QRectF(x, r.bottom() - w.peak[i] * r.height() - .9, bw - 1.1, .9))
        elif mode == "wave":
            pcm = w.pl.engine.visual(1024)
            y = np.zeros(120) if pcm is None else np.clip(pcm.mean(1)[:960:8] * 1.6, -1, 1)
            path = QPainterPath()
            for i, v in enumerate(y):
                q = QPointF(r.left() + i / 119 * r.width(), r.center().y() - v * r.height() / 2)
                path.lineTo(q) if i else path.moveTo(q)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(QColor(T["lcd_fg"]), .9))
            p.drawPath(path)

    def eq(self, p, y, act):
        c, w = store.cfg(), self.w
        self.panel(p, y, 116, "EQUALIZER", "eqclose", act)
        for n, s, on in (("eqon", "ON", c["eq_on"]), ("dj", "DJ", w.pl.dj), ("presets", "PRESETS", False)):
            r = self.btn(p, n, on)
            self.text(p, r, s, theme.on_accent() if on else T["text"], 6.4)
        g = QRectF(86, y + 17, 122, 17)
        self.lcd(p, g)
        ys = np.convolve(np.pad(np.interp(np.linspace(0, 9, 90), range(10), c["eq_bands"]), 6, "edge"), np.ones(13) / 13, "valid")
        path = QPainterPath()
        for i, v in enumerate(ys):
            q = QPointF(g.left() + 3 + i / 89 * (g.width() - 6), g.center().y() - v / 12 * (g.height() / 2 - 2))
            path.lineTo(q) if i else path.moveTo(q)
        p.setPen(QPen(qc("lcd_fg", 60), .5))
        p.drawLine(QPointF(g.left() + 3, g.center().y()), QPointF(g.right() - 3, g.center().y()))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor(T["lcd_fg"] if c["eq_on"] else T["muted"]), 1.1))
        p.drawPath(path)
        for s, yy in (("+12", 38), ("0", 62), ("−12", 87)):
            self.text(p, QRectF(44, y + yy, 26, 10), s, T["muted"], 6)
        names = ("PRE", "60", "170", "310", "600", "1K", "3K", "6K", "12K", "14K", "16K")
        for i, v in enumerate([c["eq_preamp"]] + c["eq_bands"]):
            z = QRectF(self.z[f"eq{i}"])
            cx, a, b = z.center().x() + .5, z.top() + 5, z.top() + 57
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(mix(T["lcd"], T["border"], .6)))
            p.drawRoundedRect(QRectF(cx - 1.6, a, 3.2, b - a), 1.6, 1.6)
            yy, m = a + (12 - v) / 24 * (b - a), (a + b) / 2
            gr = QLinearGradient(0, b, 0, a)
            for j, col in enumerate(T["viz"]):
                gr.setColorAt(j / 2, QColor(col))
            p.setBrush(gr)
            p.drawRect(QRectF(cx - 1.6, min(yy, m), 3.2, abs(yy - m)))
            self.thumb(p, QRectF(cx - 5.2, yy - 3.2, 10.4, 6.4))
            self.text(p, QRectF(cx - 12, y + 102, 24, 10), names[i], T["muted"], 6)

    def list(self, p, y, act):
        w, pl = self.w, self.w.pl
        W, PLH = w.plw, w.plh
        self.panel(p, y, PLH, "PLAYLIST", "plclose", act, W=W)
        body = QRectF(10, y + 18, W - 28, PLH - 54)
        self.lcd(p, body)
        rows = w._rows()
        w.top = max(0, min(w.top, len(pl.items) - rows))
        for i, t in enumerate(pl.items[w.top:w.top + rows]):
            r = QRectF(12, y + 22 + i * 11, W - 32, 11)
            now = t is pl.current
            if t is w.sel or now:
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(qc("accent", 60) if now else QColor(T["hover"]))
                p.drawRoundedRect(r, 2, 2)
            d = fmt(t.duration) if t.duration else ""
            col = T["text"] if now and theme.contrast(T["text"], T["lcd"]) > 3 else T["lcd_fg"]
            dw = self.width(d, 7.6, False) + 3
            fm = QFontMetricsF(self.font(7.6, now))
            s = fm.elidedText(f"{w.top + i + 1}. {t.label()}", Qt.TextElideMode.ElideRight, (r.width() - dw - 8) * self.k)
            self.text(p, r.adjusted(3, 0, -dw, 0), s, col, 7.6, Qt.AlignmentFlag.AlignLeft, now)
            self.text(p, r.adjusted(0, 0, -3, 0), d, col, 7.6, Qt.AlignmentFlag.AlignRight, False)
        n = len(pl.items) - rows
        z = QRectF(self.z["plscroll"])
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(mix(T["lcd"], T["border"], .6)))
        p.drawRoundedRect(QRectF(z.center().x() - 2, z.top(), 4, z.height()), 2, 2)
        h = max(18, z.height() * min(1, rows / max(1, len(pl.items))))
        q = w.top / n if n > 0 else 0
        p.setBrush(QColor(T["accent"] if n > 0 else T["border"]))
        p.drawRoundedRect(QRectF(z.center().x() - 2, z.top() + q * (z.height() - h), 4, h), 2, 2)
        for nme, s in (("pladd", "+"), ("plrem", "−"), ("pllist", "≡"), ("plmenu", "•••")):
            self.text(p, self.btn(p, nme), s, T["text"], 6 if nme == "plmenu" else 10)
        self.lcd(p, QRectF(W - 145, y + PLH - 30, 127, 17))
        k = len(pl.items)
        self.text(p, QRectF(W - 139, y + PLH - 30, 115, 17), f"{k}  ·  {fmt(pl.total())}", T["lcd_fg"], 7.6, Qt.AlignmentFlag.AlignLeft)
        p.setPen(QPen(QColor(T["accent"] if w.drag == "plsize" else T["muted"]), .9))
        for i in (3, 6, 9):
            p.drawLine(QPointF(W - 3, y + PLH - 3 - i), QPointF(W - 3 - i, y + PLH - 3))
