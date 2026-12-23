"""Skiny: vestavěné, vlastní barvy (.afskin = JSON) a klasické skiny Winampu 2.x (.wsz)."""
import configparser
import os
import re
import zipfile

from PyQt6.QtCore import Qt, QPoint, QRect
from PyQt6.QtGui import QColor, QFont, QImage, QLinearGradient, QPainter, QPixmap, QPolygon, QRegion

from . import store, theme
from .recorder import safe_name, unique
from .theme import THEMES, THEME_NAMES, contrast, mix

SHEETS = {"main": (275, 116), "cbuttons": (136, 36), "titlebar": (344, 87), "text": (155, 18), "numbers": (99, 13),
          "nums_ex": (108, 13), "playpaus": (42, 9), "monoster": (56, 24), "posbar": (307, 10), "volume": (68, 433),
          "balance": (68, 433), "shufrep": (92, 85), "eqmain": (275, 315), "pledit": (280, 186)}
HEX = re.compile(r"#[0-9a-fA-F]{6}$")


def folder():
    return store.data_dir("skins")


def names():
    """[(id, název, druh)] – druh: builtin | custom | wsz"""
    out = [(k, n, "builtin") for k, n in THEME_NAMES.items()]
    for f in sorted(os.listdir(folder()), key=str.lower):
        stem, ext = os.path.splitext(f)
        if ext.lower() == ".afskin":
            out.append((f, stem, "custom"))
        elif ext.lower() in (".wsz", ".zip"):
            out.append((f, stem, "wsz"))
    return out


def colors(sid):
    if sid in THEMES:
        return dict(THEMES[sid])
    p = os.path.join(folder(), os.path.basename(sid))
    if sid.lower().endswith(".afskin"):
        return read_custom(p)
    try:
        return WszSkin(p).palette()
    except (OSError, ValueError, zipfile.BadZipFile):
        return dict(THEMES["dark"])


def read_custom(p):
    d = store.read_json(p, {})
    c = dict(THEMES["dark"])
    for k, v in (d.get("colors", {}) if isinstance(d, dict) else {}).items():
        if k == "viz" and isinstance(v, list) and len(v) == 3 and all(isinstance(x, str) and HEX.match(x) for x in v):
            c[k] = v
        elif k in c and k != "viz" and isinstance(v, str) and HEX.match(v):
            c[k] = v
    return c


def save_custom(name, cols):
    p = os.path.join(folder(), safe_name(name, 60) + ".afskin")
    store.write_json(p, {"name": name, "colors": cols})
    return os.path.basename(p)


def install(path):
    """Ověří a zkopíruje skin do složky aplikace. Vrací jeho id."""
    ext = os.path.splitext(path)[1].lower()
    if ext == ".afskin":
        if not isinstance((store.read_json(path) or {}).get("colors"), dict):
            raise ValueError("Neplatný skin")
    else:
        WszSkin(path)
    with open(path, "rb") as f:
        data = f.read(40_000_000)
    dst = unique(os.path.join(folder(), safe_name(os.path.splitext(os.path.basename(path))[0], 60)
                              + (".wsz" if ext == ".zip" else ext)))
    with open(dst, "wb") as f:
        f.write(data)
    return os.path.basename(dst)


def remove(sid):
    p = os.path.join(folder(), os.path.basename(sid))
    if sid not in THEMES and os.path.exists(p):
        os.remove(p)


class WszSkin:
    """Obrázky a barvy z .wsz (zip). Co ve skinu chybí, doplní vlastní základní skin."""
    LIMIT = 16_000_000

    def __init__(self, path):
        self.img, self.vis, self.pl, self.region = {}, None, {}, None
        with zipfile.ZipFile(path) as z:
            files = {}
            for i in z.infolist():
                if i.file_size <= self.LIMIT and not i.is_dir():
                    files.setdefault(os.path.basename(i.filename).lower(), i)
            for n in SHEETS:
                for e in ("bmp", "png"):
                    i = files.get(f"{n}.{e}")
                    if i:
                        im = QImage.fromData(z.read(i))
                        if not im.isNull():
                            self.img[n] = im.convertToFormat(QImage.Format.Format_RGB32)
                            break
            if "main" not in self.img:
                raise ValueError("V souboru není skin Winampu (chybí MAIN.BMP)")

            def text(n):
                return z.read(files[n]).decode("latin-1") if n in files else ""
            self.vis = self._viscolor(text("viscolor.txt"))
            self.pl = self._pledit(text("pledit.txt"))
            self.region = self._region(text("region.txt"))
        if "nums_ex" in self.img:
            self.img["numbers"] = self.img["nums_ex"]

    @staticmethod
    def _viscolor(t):
        out = []
        for ln in t.splitlines():
            m = re.match(r"\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)", ln)
            if m:
                out.append("#%02x%02x%02x" % tuple(min(255, int(x)) for x in m.groups()))
        return out if len(out) >= 24 else None

    @staticmethod
    def _pledit(t):
        out = {}
        for k, v in re.findall(r"^\s*(\w+)\s*=\s*(.+?)\s*$", t, re.M):
            m = re.match(r"#?([0-9a-fA-F]{6})", v)
            if m:
                out[k.lower()] = "#" + m.group(1).lower()
            elif k.lower() == "font":
                out["font"] = v
        return out

    @staticmethod
    def _region(t):
        c = configparser.ConfigParser(strict=False, comment_prefixes=(";",), inline_comment_prefixes=(";",))
        try:
            c.read_string(t)
            s = {k.lower(): c[k] for k in c.sections()}.get("normal")
            if not s:
                return None
            nums = [int(x) for x in re.findall(r"\d+", s.get("numpoints", ""))]
            pts = [int(x) for x in re.findall(r"-?\d+", s.get("pointlist", ""))]
        except configparser.Error:
            return None
        r, i = QRegion(), 0
        for n in nums:
            p = pts[i:i + 2 * n]
            i += 2 * n
            if len(p) == 2 * n and n > 2:
                r = r.united(QRegion(QPolygon([QPoint(p[j], p[j + 1]) for j in range(0, 2 * n, 2)])))
        return None if r.isEmpty() else r

    def _avg(self, im, x, y, w, h):
        return QColor(im.copy(x, y, w, h).scaled(1, 1, Qt.AspectRatioMode.IgnoreAspectRatio,
                                                 Qt.TransformationMode.SmoothTransformation).pixel(0, 0)).name()

    def palette(self):
        """Barvy moderního okna odvozené ze skinu."""
        m = self.img["main"]
        body = self._avg(m, 100, 100, 160, 12)
        lcd = self._avg(m, 112, 25, 150, 8)
        bg = self.pl.get("normalbg") or lcd
        text = self.pl.get("normal") or "#e0e0e0"
        cur = self.pl.get("current") or text
        white, black = "#f2f4f7", "#101318"
        dark = contrast(white, body) >= contrast(black, body)
        # tělo skinu ztlumíme, aby na něm šlo číst
        base = mix(body, "#000000" if dark else "#ffffff", .45 if dark else .55)
        ink = white if dark else black
        vis = self.vis
        viz = [vis[17], vis[10], vis[3]] if vis else ["#1f9a10", "#c8c81e", "#ef3110"]
        cand = [cur, text] + viz[::-1]
        surf = mix(base, ink, .05)
        acc = max(cand, key=lambda c: min(contrast(c, surf), 4) + QColor(c).hsvSaturationF() * 2)
        if contrast(acc, surf) < 2.5:
            acc = mix(acc, ink, .5)
        if contrast(text, bg) < 2.5:
            text = "#f0f0f0" if contrast("#f0f0f0", bg) > contrast("#101010", bg) else "#101010"
        return {"bg": mix(base, "#000000" if dark else "#ffffff", .25), "side": base, "surface": surf,
                "surface2": mix(base, ink, .1), "hover": mix(base, ink, .17), "border": mix(base, ink, .22),
                "text": ink, "muted": mix(ink, surf, .38), "accent": acc, "accent2": mix(acc, viz[1], .45),
                "ok": "#22c55e", "warn": "#f59e0b", "danger": "#ef4444", "lcd": bg, "lcd_fg": text,
                "lcd_dim": mix(bg, text, .14), "viz": viz, "peak": vis[23] if vis else "#c0c0c0"}


# --- vlastní základní skin kreslený z barev aktuálního vzhledu ---


def _bevel(p, r, up, t):
    p.fillRect(r, QColor(t["surface2"] if up else t["bg"]))
    a, b = mix(t["surface2"], "#ffffff", .3), mix(t["bg"], "#000000", .4)
    if not up:
        a, b = b, a
    p.setPen(QColor(a))
    p.drawLine(r.topLeft(), r.topRight())
    p.drawLine(r.topLeft(), r.bottomLeft())
    p.setPen(QColor(b))
    p.drawLine(r.bottomLeft(), r.bottomRight())
    p.drawLine(r.topRight(), r.bottomRight())


def _shape(p, kind, cx, cy, col):
    p.setBrush(QColor(col))
    p.setPen(Qt.PenStyle.NoPen)

    def tri(x, d):
        for i in range(5):
            p.drawRect(QRect(x + (i if d > 0 else 4 - i), cy - 4 + i, 1, 9 - 2 * i))
    if kind == "prev":
        p.drawRect(cx - 5, cy - 4, 2, 9)
        tri(cx - 2, -1)
    elif kind == "next":
        tri(cx - 3, 1)
        p.drawRect(cx + 3, cy - 4, 2, 9)
    elif kind == "play":
        tri(cx - 2, 1)
    elif kind == "pause":
        p.drawRect(cx - 4, cy - 4, 3, 9)
        p.drawRect(cx + 1, cy - 4, 3, 9)
    elif kind == "stop":
        p.drawRect(cx - 4, cy - 4, 9, 9)
    elif kind == "eject":
        for i in range(5):
            p.drawRect(cx - i, cy - 5 + i, 2 * i + 1, 1)
        p.drawRect(cx - 4, cy + 2, 9, 2)


def _tiny(p, x, y, w, h, s, col, px=7):
    f = QFont("DejaVu Sans Mono")
    f.setStyleHint(QFont.StyleHint.Monospace)
    f.setPixelSize(px)
    f.setBold(True)
    p.setFont(f)
    p.setPen(QColor(col))
    p.drawText(QRect(x, y, w, h), Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextDontClip, s)


def _seg7(p, x, y, d, col):
    on = {"0": "abcdef", "1": "bc", "2": "abged", "3": "abgcd", "4": "fgbc", "5": "afgcd", "6": "afgedc", "7": "abc",
          "8": "abcdefg", "9": "abcdfg", " ": "", "-": "g"}[d]
    R = {"a": (2, 0, 5, 1), "b": (7, 1, 1, 5), "c": (7, 7, 1, 5), "d": (2, 12, 5, 1), "e": (1, 7, 1, 5),
         "f": (1, 1, 1, 5), "g": (2, 6, 5, 1)}
    for s in on:
        a, b, w, h = R[s]
        p.fillRect(x + a, y + b, w, h, QColor(col))


def base_sheets(t=None):
    """Originální skin AudioForge v rozložení, které očekává klasické okno."""
    t = t or theme.T
    out = {n: QImage(w, h, QImage.Format.Format_RGB32) for n, (w, h) in SHEETS.items()}

    def paint(n):
        out[n].fill(QColor(t["surface"]))
        return QPainter(out[n])

    def panel(p, *r):
        r = QRect(*r)
        p.fillRect(r, QColor(t["lcd"]))
        p.setPen(QColor(mix(t["surface"], "#000000", .4)))
        p.drawRect(r.adjusted(0, 0, -1, -1))
    line = QColor(t["border"])

    p = paint("main")
    g = QLinearGradient(0, 0, 0, 116)
    g.setColorAt(0, QColor(t["surface2"]))
    g.setColorAt(1, QColor(t["surface"]))
    p.fillRect(0, 0, 275, 116, g)
    p.setPen(line)
    p.drawRect(0, 0, 274, 115)
    panel(p, 9, 21, 95, 44)
    panel(p, 109, 23, 158, 13)
    panel(p, 109, 41, 18, 10)
    panel(p, 154, 41, 14, 10)
    _tiny(p, 129, 41, 22, 10, "kbps", t["muted"], 7)
    _tiny(p, 169, 41, 16, 10, "kHz", t["muted"], 7)
    p.fillRect(74, 29, 2, 2, QColor(t["lcd_fg"]))
    p.fillRect(74, 34, 2, 2, QColor(t["lcd_fg"]))
    p.drawPixmap(QRect(252, 91, 15, 15), theme.app_pixmap(32))
    p.end()

    p = paint("cbuttons")
    for i, (k, w) in enumerate((("prev", 23), ("play", 23), ("pause", 23), ("stop", 23), ("next", 22))):
        for y in (0, 18):
            r = QRect(23 * i, y, w, 18)
            _bevel(p, r, y == 0, t)
            _shape(p, k, r.center().x(), r.center().y() + (y > 0), t["accent"] if k == "play" else t["text"])
    for y in (0, 16):
        r = QRect(114, y, 22, 16)
        _bevel(p, r, y == 0, t)
        _shape(p, "eject", r.center().x(), r.center().y() + (y > 0), t["text"])
    p.end()

    def bar(p, x, y, title, active):
        g = QLinearGradient(x, 0, x + 275, 0)
        a, b = (t["accent"], t["accent2"]) if active else (t["surface2"], t["surface2"])
        g.setColorAt(0, QColor(a))
        g.setColorAt(1, QColor(b))
        p.fillRect(x, y, 275, 14, g)
        _tiny(p, x, y, 275, 14, title, theme.on_accent() if active else t["muted"], 9)
    ink = theme.on_accent()

    def cross(p, x, y, kind, down):
        p.fillRect(x, y, 9, 9, QColor(mix(t["accent2"], "#000000", .35 if down else .12)))
        c = QColor("#ffffff" if ink == "#ffffff" else "#0b0f14")
        if kind == "x":
            for i in range(5):
                p.fillRect(x + 2 + i, y + 2 + i, 1, 1, c)
                p.fillRect(x + 6 - i, y + 2 + i, 1, 1, c)
        elif kind == "-":
            p.fillRect(x + 2, y + 6, 5, 1, c)
        elif kind == "s":
            p.fillRect(x + 2, y + 2, 5, 2, c)
        else:
            p.fillRect(x + 2, y + 2, 5, 1, c)
            p.fillRect(x + 2, y + 4, 5, 1, c)
            p.fillRect(x + 2, y + 6, 5, 1, c)
    p = paint("titlebar")
    bar(p, 27, 0, "AUDIOFORGE", True)
    bar(p, 27, 15, "AUDIOFORGE", False)
    for x, y, k in ((0, 0, "m"), (9, 0, "-"), (0, 18, "s"), (18, 0, "x")):
        cross(p, x, y, k, False)
        cross(p, x + (9 if k == "s" else 0), y + (0 if k == "s" else 9), k, True)
    p.fillRect(304, 0, 8, 43, QColor(t["lcd"]))
    p.end()

    p = QPainter(out["text"])
    out["text"].fill(QColor(t["lcd"]))
    from .classic import FONT
    f = QFont("DejaVu Sans Mono")
    f.setStyleHint(QFont.StyleHint.Monospace)
    f.setPixelSize(7)
    f.setBold(True)
    p.setFont(f)
    p.setPen(QColor(t["lcd_fg"]))
    for ch, (r, c) in FONT.items():
        p.setClipRect(c * 5, r * 6, 5, 6)
        p.drawText(QRect(c * 5, r * 6 - 1, 5, 8), Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextDontClip, ch.upper())
    p.end()

    for n in ("numbers", "nums_ex"):
        p = QPainter(out[n])
        out[n].fill(QColor(t["lcd"]))
        for i, d in enumerate("0123456789 -"[:out[n].width() // 9]):
            _seg7(p, i * 9, 0, d, t["lcd_fg"])
        p.end()

    p = QPainter(out["playpaus"])
    out["playpaus"].fill(QColor(t["lcd"]))
    for i, k in enumerate(("play", "pause", "stop")):
        _shape(p, k, i * 9 + 4, 4, t["lcd_fg"])
    p.fillRect(36, 0, 3, 9, QColor(t["ok"]))
    p.end()

    p = paint("monoster")
    for y, c in ((0, t["accent"]), (12, t["border"])):
        _tiny(p, 0, y, 29, 12, "stereo", c, 7)
        _tiny(p, 29, y, 27, 12, "mono", c, 7)
    p.end()

    p = paint("posbar")
    p.fillRect(0, 2, 248, 6, QColor(t["lcd"]))
    p.setPen(line)
    p.drawRect(0, 2, 247, 5)
    for x in (248, 278):
        _bevel(p, QRect(x, 0, 29, 10), x == 248, t)
        p.fillRect(x + 13, 2, 3, 6, QColor(t["accent"]))
    p.end()

    for n in ("volume", "balance"):
        p = paint(n)
        for i in range(28):
            y = i * 15
            q = i / 27
            col = mix(t["viz"][0], t["viz"][1], q * 2) if q < .5 else mix(t["viz"][1], t["viz"][2], q * 2 - 1)
            if n == "volume":
                p.fillRect(2, y + 5, 64, 4, QColor(t["lcd"]))
                p.fillRect(2, y + 5, int(64 * q), 4, QColor(col))
            else:
                p.fillRect(9, y + 5, 38, 4, QColor(t["lcd"]))
                w = int(19 * q)
                p.fillRect(28 - w, y + 5, 2 * w + 1, 4, QColor(col))
        for x in (0, 15):
            _bevel(p, QRect(x, 422, 14, 11), x == 15, t)
            p.fillRect(x + 6, 424, 2, 7, QColor(t["accent"]))
        p.end()

    p = paint("shufrep")

    def toggle(x, y, w, h, s, up, on):
        r = QRect(x, y, w, h)
        _bevel(p, r, up, t)
        p.fillRect(x + 3, y + 3, 3, 3, QColor(t["accent"] if on else t["border"]))
        _tiny(p, x + 6, y, w - 7, h, s, t["text"] if on else t["muted"], 7)
    for i, (on, up) in enumerate(((0, 1), (0, 0), (1, 1), (1, 0))):
        toggle(0, 15 * i, 28, 15, "REP", up, on)
        toggle(28, 15 * i, 47, 15, "SHUFFLE", up, on)
    for y, on in ((61, 0), (73, 1)):
        for x, up in ((0, 1), (46, 0)):
            toggle(x, y, 23, 12, "EQ", up, on)
            toggle(x + 23, y, 23, 12, "PL", up, on)
    p.end()

    p = paint("eqmain")
    p.setPen(line)
    p.drawRect(0, 0, 274, 115)
    bar(p, 0, 134, "EQUALIZER", True)
    bar(p, 0, 149, "EQUALIZER", False)
    cross(p, 0, 116, "x", False)
    cross(p, 0, 125, "x", True)
    for i, s in enumerate(("60", "170", "310", "600", "1K", "3K", "6K", "12K", "14K", "16K")):
        _tiny(p, 74 + 18 * i, 102, 22, 10, s, t["muted"], 7)
    _tiny(p, 14, 102, 28, 10, "PRE", t["muted"], 7)
    for s, y in (("+12", 38), ("0", 65), ("-12", 91)):
        _tiny(p, 42, y, 26, 8, s, t["muted"], 7)
    for i in range(28):
        x, y = 13 + 15 * (i % 14), 164 if i < 14 else 229
        p.fillRect(x + 4, y, 6, 63, QColor(t["lcd"]))
        q = i / 27
        c = mix(t["viz"][0], t["viz"][1], q * 2) if q < .5 else mix(t["viz"][1], t["viz"][2], q * 2 - 1)
        h = int(63 * q)
        p.fillRect(x + 5, y + 63 - h, 4, h, QColor(c))
    for y in (164, 176):
        _bevel(p, QRect(0, y, 11, 11), y == 164, t)
        p.fillRect(2, y + 5, 7, 1, QColor(t["accent"]))
    for x, on, up in ((10, 0, 1), (69, 1, 1), (128, 0, 0), (187, 1, 0)):
        toggle(x, 119, 26, 12, "ON", up, on)
        toggle(x + 26, 119, 32, 12, "DJ", up, on)
    for y in (164, 176):
        _bevel(p, QRect(224, y, 44, 12), y == 164, t)
        _tiny(p, 224, y, 44, 12, "PRESETS", t["text"], 7)
    p.fillRect(0, 294, 113, 19, QColor(t["lcd"]))
    for i in range(19):
        q = i / 18
        c = mix(t["viz"][2], t["viz"][1], q * 2) if q < .5 else mix(t["viz"][1], t["viz"][0], q * 2 - 1)
        p.fillRect(115, 294 + i, 1, 1, QColor(c))
    p.fillRect(0, 314, 113, 1, QColor(t["muted"]))
    p.end()

    p = paint("pledit")
    for y, act in ((0, True), (21, False)):
        a, b = (t["accent"], t["accent2"]) if act else (t["surface2"], t["surface2"])
        for x, w in ((0, 25), (26, 100), (127, 25), (153, 25)):
            p.fillRect(x, y, w, 20, QColor(t["surface"]))
            p.fillRect(x, y, w, 14, QColor(a if x < 26 else b if x == 153 else mix(a, b, .5)))
        _tiny(p, 26, y, 100, 14, "PLAYLIST", theme.on_accent() if act else t["muted"], 9)
        cross(p, 167, y + 3, "x", False)
    cross(p, 52, 42, "x", True)
    p.fillRect(0, 42, 12, 29, QColor(t["surface"]))
    p.fillRect(31, 42, 20, 29, QColor(t["surface"]))
    p.fillRect(36, 42, 8, 29, QColor(t["lcd"]))
    for x in (52, 61):
        _bevel(p, QRect(x, 53, 8, 18), x == 52, t)
    for x, w in ((0, 125), (126, 150)):
        p.fillRect(x, 72, w, 38, QColor(t["surface"]))
    p.fillRect(179, 0, 25, 38, QColor(t["surface"]))
    for i, s in enumerate(("ADD", "REM", "LIST", "MENU")):
        _bevel(p, QRect(11 + 29 * i, 80, 25, 18), True, t)
        _tiny(p, 11 + 29 * i, 80, 25, 18, s, t["text"], 7)
    panel(p, 129, 78, 128, 14)
    p.end()
    return out


class SkinSet:
    """Sada obrázků pro klasické okno: skin + doplnění chybějících částí."""
    def __init__(self, sid):
        base = None
        self.vector = not sid.lower().endswith((".wsz", ".zip"))    # vlastní skiny se kreslí ostře, bez obrázků
        self.region, self.vis, self.pl = None, None, {}
        imgs = {}
        if sid.lower().endswith((".wsz", ".zip")):
            try:
                w = WszSkin(os.path.join(folder(), os.path.basename(sid)))
                imgs, self.region, self.vis, self.pl = w.img, w.region, w.vis, w.pl
                if "balance" not in imgs and "volume" in imgs:
                    imgs["balance"] = imgs["volume"]
            except (OSError, ValueError, zipfile.BadZipFile):
                pass
        self.px = {}
        for n in SHEETS:
            if n not in imgs:
                if n == "nums_ex":
                    continue
                base = base or base_sheets()
                imgs[n] = base[n]
            self.px[n] = QPixmap.fromImage(imgs[n])
        t = theme.T
        if not self.vis:
            ramp = [mix(t["viz"][2], t["viz"][1], i / 8) if i < 8 else mix(t["viz"][1], t["viz"][0], (i - 8) / 7)
                    for i in range(16)]
            self.vis = [t["lcd"], t["lcd_dim"]] + ramp + [t["lcd_fg"]] * 5 + [t["peak"]]
        self.pl = {"normal": t["lcd_fg"], "current": t["text"], "normalbg": t["lcd"], "selectedbg": t["hover"],
                   "font": "Arial", **self.pl}
        self.ex_minus = self.px["numbers"].width() >= 108
