"""Barvy, skiny, ikony a styl aplikace (stejný základ jako Strážce a Čistič)."""
import os
import tempfile
import zlib
from functools import lru_cache

from PyQt6.QtCore import Qt, QByteArray
from PyQt6.QtGui import QIcon, QPixmap, QPainter, QColor
from PyQt6.QtSvg import QSvgRenderer

THEMES = {
    "dark": {
        "bg": "#0d1014", "side": "#11151a", "surface": "#161b21", "surface2": "#1c222a",
        "hover": "#232a33", "border": "#262d36", "text": "#e8ebf0", "muted": "#8a94a3",
        "accent": "#14b8a6", "accent2": "#0ea5e9", "ok": "#22c55e", "warn": "#f59e0b",
        "danger": "#ef4444",
    },
    "light": {
        "bg": "#f3f5f8", "side": "#ffffff", "surface": "#ffffff", "surface2": "#f0f3f6",
        "hover": "#e8edf2", "border": "#dde3ea", "text": "#141a22", "muted": "#5f6b7a",
        "accent": "#0d9488", "accent2": "#0284c7", "ok": "#16a34a", "warn": "#d97706",
        "danger": "#dc2626",
    },
    "mussel": {
        "bg": "#f4f2f8", "side": "#ece9f4", "surface": "#ffffff", "surface2": "#f4f1f9",
        "hover": "#e8e3f2", "border": "#ddd7e8", "text": "#1c1e35", "muted": "#6a6782",
        "accent": "#3d4a8f", "accent2": "#7b5aa6", "ok": "#17876a", "warn": "#c07812",
        "danger": "#c0334f",
    },
}
# barvy displeje a spektra (zdola nahoru, poslední je padající špička)
LCD = {
    "dark": {"lcd": "#0a1216", "lcd_fg": "#2dd4bf", "lcd_dim": "#12262b", "viz": ["#0ea5e9", "#14b8a6", "#5eead4"], "peak": "#e8ebf0"},
    "light": {"lcd": "#e3ecee", "lcd_fg": "#0f766e", "lcd_dim": "#d3dfe2", "viz": ["#0284c7", "#0d9488", "#2dd4bf"], "peak": "#141a22"},
    "mussel": {"lcd": "#e9e5f3", "lcd_fg": "#3d4a8f", "lcd_dim": "#dbd5ea", "viz": ["#3d4a8f", "#7b5aa6", "#c78fc0"], "peak": "#1c1e35"},
}
EXTRA = {
    "retro": {"bg": "#1d1d2b", "side": "#232334", "surface": "#29293d", "surface2": "#323249", "hover": "#3b3b56",
              "border": "#45455f", "text": "#e6e6ef", "muted": "#9c9cb6", "accent": "#2ee62e", "accent2": "#c9a63a",
              "ok": "#2ee62e", "warn": "#e6b422", "danger": "#ef4444", "lcd": "#000000", "lcd_fg": "#00e800",
              "lcd_dim": "#0b2410", "viz": ["#1f9a10", "#c8c81e", "#ef3110"], "peak": "#a9a9b8"},
    "amber": {"bg": "#12100c", "side": "#17140f", "surface": "#1f1b14", "surface2": "#28231a", "hover": "#332c20",
              "border": "#3a3224", "text": "#f3ead9", "muted": "#a89a80", "accent": "#f59e0b", "accent2": "#ea580c",
              "ok": "#84cc16", "warn": "#f59e0b", "danger": "#ef4444", "lcd": "#160d02", "lcd_fg": "#ffb000",
              "lcd_dim": "#2c1c05", "viz": ["#c2410c", "#f59e0b", "#fde68a"], "peak": "#fff7e0"},
    "neon": {"bg": "#0e0a18", "side": "#130d21", "surface": "#1a122c", "surface2": "#221839", "hover": "#2d2049",
             "border": "#33254f", "text": "#f1ebff", "muted": "#9d8fc0", "accent": "#ec4899", "accent2": "#8b5cf6",
             "ok": "#22d3ee", "warn": "#fbbf24", "danger": "#f43f5e", "lcd": "#0a0516", "lcd_fg": "#f472b6",
             "lcd_dim": "#1e1035", "viz": ["#8b5cf6", "#ec4899", "#22d3ee"], "peak": "#ffffff"},
}
for _k, _v in LCD.items():
    THEMES[_k].update(_v)
THEMES.update(EXTRA)
THEME_NAMES = {"dark": "Tmavý", "light": "Světlý", "mussel": "Mušle", "retro": "Retro 97", "amber": "Jantar", "neon": "Neon"}
T = dict(THEMES["dark"])


def set_colors(colors):
    T.clear()
    T.update(THEMES["dark"])
    T.update({k: v for k, v in colors.items() if k in THEMES["dark"]})
    _render.cache_clear()


ICONS = {
    'view-big': '<rect x="4" y="4" width="16" height="16" rx="1.4"/>',
    'view-grid': '<rect x="4" y="4" width="7" height="7" rx="1.4"/><rect x="4" y="13" width="7" height="7" rx="1.4"/><rect x="13" y="4" width="7" height="7" rx="1.4"/><rect x="13" y="13" width="7" height="7" rx="1.4"/>',
    'view-small': '<rect x="4" y="4" width="4" height="4" rx="1.4"/><rect x="4" y="10" width="4" height="4" rx="1.4"/><rect x="4" y="16" width="4" height="4" rx="1.4"/><rect x="10" y="4" width="4" height="4" rx="1.4"/><rect x="10" y="10" width="4" height="4" rx="1.4"/><rect x="10" y="16" width="4" height="4" rx="1.4"/><rect x="16" y="4" width="4" height="4" rx="1.4"/><rect x="16" y="10" width="4" height="4" rx="1.4"/><rect x="16" y="16" width="4" height="4" rx="1.4"/>',
    'view-list': '<rect x="4" y="4" width="4.5" height="4.5" rx="1.4"/><path d="M12 6.2h8.5"/><rect x="4" y="10" width="4.5" height="4.5" rx="1.4"/><path d="M12 12.2h8.5"/><rect x="4" y="16" width="4.5" height="4.5" rx="1.4"/><path d="M12 18.2h8.5"/>',
    'view-compact': '<path d="M4 6h16M4 10h16M4 14h16M4 18h16"/>',
    'left': '<path d="m14.5 5-7 7 7 7"/>', 'right': '<path d="m9.5 5 7 7-7 7"/>',
    'home': '<path d="M3.5 11 12 4l8.5 7"/><path d="M5.5 9.5V20h13V9.5"/><path d="M10 20v-5.5h4V20"/>',
    'lyrics': '<path d="M4 6h16M4 10.5h10M4 15h7M4 19.5h5"/><path d="M16.5 18.5v-7l4 1.6"/><circle cx="14.6" cy="18.5" r="1.9"/>',
    'search': '<circle cx="11" cy="11" r="6.5"/><path d="m16 16 4.5 4.5"/>',
    'list': '<path d="M9 6.5h11M9 12h11M9 17.5h11"/><circle cx="4.75" cy="6.5" r=".9"/><circle cx="4.75" cy="12" r=".9"/><circle cx="4.75" cy="17.5" r=".9"/>',
    'folder': '<path d="M3 6.5A1.5 1.5 0 0 1 4.5 5H9l2 2h8.5A1.5 1.5 0 0 1 21 8.5v9a1.5 1.5 0 0 1-1.5 1.5h-15A1.5 1.5 0 0 1 3 17.5z"/>',
    'trash': '<path d="M4 6.5h16M9.5 6.5V4h5v2.5M6 6.5l1 14h10l1-14"/>',
    'plus': '<path d="M12 5v14M5 12h14"/>',
    'minus': '<path d="M5 12h14"/>',
    'play': '<path d="M7 4.5v15l12-7.5z"/>',
    'stop': '<rect x="6" y="6" width="12" height="12" rx="1.5"/>',
    'link': '<path d="M10 14a4 4 0 0 0 5.7 0l3-3a4 4 0 0 0-5.7-5.7l-1 1"/><path d="M14 10a4 4 0 0 0-5.7 0l-3 3a4 4 0 0 0 5.7 5.7l1-1"/>',
    'check': '<path d="m5 12.5 4.5 4.5L19 7.5"/>',
    'export': '<path d="M12 3v12M7 8l5-5 5 5"/><path d="M5 14v5h14v-5"/>',
    'external': '<path d="M14 4h6v6M20 4l-9 9"/><path d="M19 14v5a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V6a1 1 0 0 1 1-1h5"/>',
    'info': '<circle cx="12" cy="12" r="9"/><path d="M12 11v5.5M12 7.7h.01"/>',
    'alert': '<path d="M12 3.5 2.5 20h19z"/><path d="M12 10v4.5M12 17.2h.01"/>',
    'clock': '<circle cx="12" cy="12" r="8.5"/><path d="M12 7.5V12l3 2"/>',
    'settings': '<circle cx="12" cy="12" r="3"/><path d="M12 2.5v3M12 18.5v3M2.5 12h3M18.5 12h3M5.3 5.3l2.1 2.1M16.6 16.6l2.1 2.1M5.3 18.7l2.1-2.1M16.6 7.4l2.1-2.1"/>',
    'image': '<rect x="3.5" y="4.5" width="17" height="15" rx="2"/><circle cx="9" cy="10" r="1.6"/><path d="m4 18 5-5 4 4 3-3 4 4"/>',
    'up': '<path d="M12 19V5M6 11l6-6 6 6"/>',
    'eye': '<path d="M2.5 12S6 5.5 12 5.5 21.5 12 21.5 12 18 18.5 12 18.5 2.5 12 2.5 12z"/><circle cx="12" cy="12" r="2.8"/>',
    'update': '<path d="M20 12a8 8 0 1 1-2.4-5.7L20 8.5"/><path d="M20 3.5v5h-5"/>',
    'x': '<path d="M6 6l12 12M18 6 6 18"/>',
    'pause': '<path d="M8 5v14M16 5v14"/>',
    'menu': '<path d="M4 7h16M4 12h16M4 17h16"/>',
    'power': '<path d="M12 3v8"/><path d="M6.5 6.5a7.5 7.5 0 1 0 11 0"/>',
    'wifi': '<path d="M2.5 9a14 14 0 0 1 19 0M5.5 12.5a9.5 9.5 0 0 1 13 0M8.5 16a5 5 0 0 1 7 0"/><circle cx="12" cy="19.2" r=".9"/>',
    'globe': '<circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3c2.5 2.6 3.8 5.6 3.8 9s-1.3 6.4-3.8 9c-2.5-2.6-3.8-5.6-3.8-9S9.5 5.6 12 3z"/>',
    'send': '<path d="M21 3 10 14M21 3l-7 18-4-7-7-4z"/>',
    'file': '<path d="M6 2.5h8.5L19 7v14.5H6z"/><path d="M14 2.5V7h5"/>',
    'restore': '<path d="M3.5 4.5v5h5"/><path d="M4 9.5A8.5 8.5 0 1 1 3.5 13"/>',
    'music': '<path d="M9 18V5.5l11-2V16"/><circle cx="6.5" cy="18" r="2.5"/><circle cx="17.5" cy="16" r="2.5"/>',
    'library': '<path d="M4 4v16M8.5 4v16M13 4.5l5.5 15"/><path d="M2.5 20h19"/>',
    'radio': '<rect x="3" y="8.5" width="18" height="11.5" rx="2"/><path d="M7 8.5 17.5 3.5"/><circle cx="8.5" cy="14.2" r="2.6"/><path d="M14.5 12.5h3.5M14.5 16h3.5"/>',
    'cloud': '<path d="M7 18.5a4.3 4.3 0 0 1-.6-8.5 6 6 0 0 1 11.6 1.2 3.7 3.7 0 0 1-.6 7.3z"/>',
    'waves': '<path d="M3 10.500v3M6.600 7v10M10.200 9.500v5M13.800 4v16M17.400 8v8M21 10.500v3"/>',
    'eq': '<path d="M6 3.5v6M6 14v6.5M12 3.5V12M12 16.5v4M18 3.5v3M18 11v9.5"/><path d="M3.8 11.8h4.4M9.8 14.2h4.4M15.8 8.8h4.4"/>',
    'turn': '<circle cx="10" cy="13" r="7.500"/><circle cx="10" cy="13" r="2"/><path d="M20.500 3.500v7L15.500 16"/><circle cx="20.500" cy="3.500" r="1.200"/>',
    'disc': '<circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="2.4"/><path d="M12 6.2A5.8 5.8 0 0 0 6.2 12"/>',
    'palette': '<path d="M12 3a9 9 0 1 0 0 18c1.6 0 2-1 1.5-2.1-.6-1.3.1-2.6 1.6-2.6H17a4 4 0 0 0 4-4C21 7 17 3 12 3z"/><circle cx="7.5" cy="11" r="1"/><circle cx="11" cy="7.3" r="1"/><circle cx="15.8" cy="8.6" r="1"/>',
    'prev': '<path d="M18.5 5v14L8.5 12z"/><path d="M5.5 5v14"/>',
    'next': '<path d="M5.5 5v14l10-7z"/><path d="M18.5 5v14"/>',
    'eject': '<path d="M12 5 5 14h14z"/><path d="M5 18.5h14"/>',
    'shuffle': '<path d="M3 7h3.5c5 0 6 10 11 10H21M3 17h3.5c1.8 0 3-1.3 4-3M13.5 10c1-1.7 2.2-3 4-3H21"/><path d="m18.5 4.5 2.5 2.5-2.5 2.5M18.5 14.5 21 17l-2.5 2.5"/>',
    'repeat': '<path d="M4 11V9.5A3.5 3.5 0 0 1 7.5 6H20M20 13v1.5a3.5 3.5 0 0 1-3.5 3.5H4"/><path d="m17 3 3 3-3 3M7 15l-3 3 3 3"/>',
    'repeat1': '<path d="M4 11V9.5A3.5 3.5 0 0 1 7.5 6H20M20 13v1.5a3.5 3.5 0 0 1-3.5 3.5H4"/><path d="m17 3 3 3-3 3M7 15l-3 3 3 3M11 10.8l1.4-.9v4.6"/>',
    'heart': '<path d="M12 20S3.5 15 3.5 9A4.5 4.5 0 0 1 12 6.8 4.5 4.5 0 0 1 20.5 9c0 6-8.5 11-8.5 11z"/>',
    'star': '<path d="m12 3.5 2.6 5.4 5.9.8-4.3 4.1 1 5.9L12 16.9l-5.2 2.8 1-5.9L3.500 9.700l5.900-.8z"/>',
    'rec': '<circle cx="12" cy="12" r="8.5"/><circle cx="12" cy="12" r="3.6" fill="currentColor"/>',
    'volume': '<path d="M4 9.5v5h3.5L12 18.500v-13L7.500 9.500z"/><path d="M15.500 9a4.200 4.200 0 0 1 0 6M18 6.500a7.800 7.800 0 0 1 0 11"/>',
    'mute': '<path d="M4 9.5v5h3.5L12 18.500v-13L7.500 9.500z"/><path d="m16 9.500 5 5M21 9.500l-5 5"/>',
    'window': '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M3 9h18"/>',
    'edit': '<path d="M4 20l1-4.500L16.500 4l3.500 3.500L8.500 19z"/><path d="m14 6.500 3.500 3.500"/>',
    'save': '<path d="M4 4h12.500L20 7.500V20H4z"/><path d="M8 4v5h7V4M7.500 20v-6.500h9V20"/>',
    'user': '<circle cx="12" cy="8" r="4"/><path d="M4.500 20c.8-4 3.800-6 7.500-6s6.700 2 7.500 6"/>',
    'full': '<path d="M4 9V4h5M15 4h5v5M20 15v5h-5M9 20H4v-5"/>',
    'filter': '<path d="M3.500 5h17l-6.500 8v6l-4-2v-4z"/>',
    'scrob': '<path d="M4 20v-6M9.3 20V8M14.700 20v-9M20 20V4"/>',
}


@lru_cache(maxsize=512)
def _render(name, color, size, stroke, fill):
    body = ICONS.get(name, ICONS["info"]).replace("currentColor", color)
    svg = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="%s" stroke="%s" '
           'stroke-width="%s" stroke-linecap="round" stroke-linejoin="round">%s</svg>'
           % (color if fill else "none", color, stroke, body))
    return render_svg(svg, size)


def render_svg(svg, size):
    r = QSvgRenderer(QByteArray(svg.encode()))
    pm = QPixmap(size * 2, size * 2)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    r.render(p)
    p.end()
    pm.setDevicePixelRatio(2)
    return pm


APP_ICON_SVG = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "audioforge.svg"), encoding="utf-8").read()


def app_pixmap(size=32):
    return render_svg(APP_ICON_SVG, size)


def app_icon():
    ic = QIcon()
    for s in (16, 24, 32, 48, 64, 128):
        ic.addPixmap(app_pixmap(s))
    return ic


def lighten(color, amt=0.14):
    c = QColor(color)
    r, g, b = c.red(), c.green(), c.blue()
    return "#%02x%02x%02x" % (int(r + (255 - r) * amt), int(g + (255 - g) * amt), int(b + (255 - b) * amt))


def mix(a, b, t):
    a, b = QColor(a), QColor(b)
    return "#%02x%02x%02x" % tuple(round(x + (y - x) * t) for x, y in
                                   ((a.red(), b.red()), (a.green(), b.green()), (a.blue(), b.blue())))


def contrast(a, b):
    def lum(c):
        c = QColor(c)
        v = [x / 12.92 if x <= .03928 else ((x + .055) / 1.055) ** 2.4 for x in (c.redF(), c.greenF(), c.blueF())]
        return .2126 * v[0] + .7152 * v[1] + .0722 * v[2]
    x, y = sorted((lum(a), lum(b)))
    return (y + .05) / (x + .05)


def on_accent():
    """Barva textu na zvýrazněném tlačítku – čitelná i na světle zelené."""
    m = mix(T["accent"], T["accent2"], .5)
    return "#ffffff" if contrast("#ffffff", m) >= 2.1 else "#0b0f14"


def pixmap(name, color=None, size=20, stroke=1.8, fill=False):
    return _render(name, color or T["text"], size, stroke, fill)


def icon(name, color=None, size=20, stroke=1.8, fill=False):
    return QIcon(pixmap(name, color, size, stroke, fill))


def qc(key, alpha=None):
    c = QColor(T.get(key, key))
    if alpha is not None:
        c.setAlpha(alpha)
    return c


CHECK = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16"><path d="M3.5 8.5l3 3 6-7" fill="none" stroke="#ffffff" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/></svg>'
ARROW_R = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16"><path d="M6 3.5l4.5 4.5L6 12.5" fill="none" stroke="COLOR" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/></svg>'
ARROW_D = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16"><path d="M3.5 6l4.5 4.5L12.5 6" fill="none" stroke="COLOR" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/></svg>'


def _asset(name, svg):
    """Uloží SVG do dočasné složky (pro url() ve stylu) a vrátí cestu."""
    d = os.path.join(tempfile.gettempdir(), "audioforge-assets-%s" % (os.getuid() if hasattr(os, "getuid") else "win"))
    os.makedirs(d, exist_ok=True)
    stem, ext = os.path.splitext(name)
    p = os.path.join(d, "%s-%08x%s" % (stem, zlib.crc32(svg.encode()), ext))
    if not os.path.exists(p):
        with open(p, "w") as f:
            f.write(svg)
    return p.replace("\\", "/")


FONTS = '"Segoe UI Variable Text", "Segoe UI", ' if os.name == "nt" else ""


def stylesheet():
    t = T
    return f"""
* {{ font-family: {FONTS}"Inter", "Noto Sans", "Cantarell", "DejaVu Sans", sans-serif; }}
QWidget {{ color: {t['text']}; font-size: 13px; }}
QMainWindow, #Root {{ background: {t['bg']}; }}
#Sidebar {{ background: {t['side']}; border-right: 1px solid {t['border']}; }}
#Brand {{ font-size: 18px; font-weight: 700; letter-spacing: .3px; }}
#BrandSub {{ color: {t['muted']}; font-size: 11px; }}
QLabel#H1 {{ font-size: 26px; font-weight: 700; }}
QLabel#H2 {{ font-size: 17px; font-weight: 600; }}
QLabel#H3 {{ font-size: 14px; font-weight: 600; }}
QLabel#Muted {{ color: {t['muted']}; }}
QLabel#Big {{ font-size: 36px; font-weight: 700; color: {t['accent']}; }}
QLabel#Caption {{ color: {t['muted']}; font-size: 11px; font-weight: 600; letter-spacing: 1px; }}
QLabel#Toast {{ background: {t['surface']}; color: {t['text']}; border: 1px solid {t['accent']}; border-radius: 12px; padding: 12px 20px; font-weight: 600; }}
QLabel#Version {{ color: {t['muted']}; font-size: 11px; }}
#Card {{ background: {t['surface']}; border: 1px solid {t['border']}; border-radius: 14px; }}
#Hero {{ border-radius: 18px; border: 1px solid {t['border']};
    background: qlineargradient(x1:0,y1:0,x2:1,y2:1, stop:0 {t['surface']}, stop:1 {t['surface2']}); }}
QPushButton {{ background: {t['surface2']}; border: 1px solid {t['border']}; border-radius: 9px;
    padding: 8px 16px; font-weight: 600; outline: 0; }}
QPushButton:hover {{ background: {t['hover']}; }}
QPushButton:pressed {{ background: {t['border']}; }}
QPushButton:disabled {{ color: {t['muted']}; }}
QPushButton#Primary {{ background: qlineargradient(x1:0,y1:0,x2:1,y2:1, stop:0 {t['accent']}, stop:1 {t['accent2']});
    color: {on_accent()}; border: none; }}
QPushButton#Primary:hover {{ background: qlineargradient(x1:0,y1:0,x2:1,y2:1, stop:0 {lighten(t['accent'])}, stop:1 {lighten(t['accent2'])}); }}
QPushButton#Primary:disabled {{ background: {t['border']}; color: {t['muted']}; }}
QPushButton#Danger {{ background: {t['danger']}; color: white; border: none; }}
QPushButton#Danger:hover {{ background: {lighten(t['danger'], 0.12)}; }}
QPushButton#Danger:disabled {{ background: {t['border']}; color: {t['muted']}; }}
QPushButton#Ghost {{ background: transparent; border: none; color: {t['accent']}; padding: 6px 8px; }}
QPushButton#Ghost:hover {{ background: {t['hover']}; }}
QTreeWidget QPushButton#Ghost {{ padding: 0 8px; }}
QListView#Shelf {{ background: transparent; border: none; padding: 0; }}
QPushButton#Nav {{ background: transparent; border: none; border-left: 3px solid transparent; text-align: left;
    padding: 6px 14px; border-radius: 10px; color: {t['muted']}; font-weight: 600; }}
QPushButton#Nav:hover {{ background: {t['hover']}; color: {t['text']}; }}
QPushButton#Nav:checked {{ background: {t['hover']}; color: {t['accent']}; border-left: 3px solid {t['accent']}; }}
QLineEdit, QComboBox, QSpinBox {{ background: {t['surface2']}; border: 1px solid {t['border']};
    border-radius: 8px; padding: 6px 9px; selection-background-color: {t['accent']}; }}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus {{ border: 1px solid {t['accent']}; }}
QComboBox::drop-down {{ border: none; width: 22px; }}
QComboBox::down-arrow {{ image: url({_asset('arrow-down.svg', ARROW_D.replace('COLOR', t['muted']))}); width: 12px; height: 12px; }}
QComboBox QAbstractItemView {{ background: {t['surface']}; border: 1px solid {t['border']};
    selection-background-color: {t['hover']}; selection-color: {t['text']}; outline: 0; }}
QTreeWidget, QListWidget, QListView#Rows {{ background: {t['surface']}; border: 1px solid {t['border']};
    border-radius: 10px; alternate-background-color: {t['surface2']};
    selection-background-color: {t['hover']}; selection-color: {t['text']}; outline: 0; }}
QTreeWidget::item {{ padding: 7px 2px; }}
QTreeWidget::item:hover {{ background: {t['hover']}; }}
QListWidget::item {{ padding: 6px; }}
QHeaderView::section {{ background: {t['surface']}; color: {t['muted']}; border: none;
    border-bottom: 1px solid {t['border']}; padding: 8px 6px; font-weight: 600; font-size: 12px; }}
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: {t['border']}; border-radius: 4px; min-height: 30px; }}
QScrollBar::handle:vertical:hover {{ background: {t['muted']}; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 2px; }}
QScrollBar::handle:horizontal {{ background: {t['border']}; border-radius: 4px; min-width: 30px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
QScrollArea {{ background: transparent; border: none; }}
QScrollArea > QWidget > QWidget {{ background: transparent; }}
QCheckBox {{ spacing: 9px; }}
QCheckBox::indicator, QTreeView::indicator, QTableView::indicator {{ width: 16px; height: 16px; border: 2px solid {t['muted']}; border-radius: 5px; background: {t['surface2']}; }}
QCheckBox::indicator:hover, QTreeView::indicator:hover, QTableView::indicator:hover {{ border-color: {t['accent']}; }}
QCheckBox::indicator:checked, QTreeView::indicator:checked, QTableView::indicator:checked {{ background: {t['accent']}; border-color: {t['accent']}; image: url({_asset('check.svg', CHECK)}); }}
QCheckBox::indicator:disabled, QTreeView::indicator:disabled, QTableView::indicator:disabled {{ border-color: {t['border']}; background: {t['bg']}; }}
QTreeView::branch {{ background: transparent; border-image: none; image: none; }}
QTreeView::branch:has-children:closed {{ image: url({_asset('arrow-right.svg', ARROW_R.replace('COLOR', t['muted']))}); }}
QTreeView::branch:has-children:open {{ image: url({_asset('arrow-down.svg', ARROW_D.replace('COLOR', t['muted']))}); }}
QToolTip {{ background: {t['surface2']}; color: {t['text']}; border: 1px solid {t['border']}; padding: 6px; border-radius: 6px; }}
QMenu {{ background: {t['surface']}; border: 1px solid {t['border']}; border-radius: 10px; padding: 6px; }}
QMenu::item {{ padding: 7px 22px 7px 12px; border-radius: 6px; }}
QMenu::item:selected {{ background: {t['hover']}; }}
QMenu::separator {{ height: 1px; background: {t['border']}; margin: 5px 8px; }}
QProgressBar {{ background: {t['border']}; border: none; border-radius: 4px; height: 8px; text-align: center; color: transparent; }}
QProgressBar::chunk {{ border-radius: 4px; background: qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 {t['accent']}, stop:1 {t['accent2']}); }}
QDialog, QMessageBox {{ background: {t['bg']}; }}
QTabWidget::pane {{ border: none; }}
QTabBar::tab {{ background: transparent; color: {t['muted']}; padding: 9px 16px; margin-right: 4px;
    border-bottom: 2px solid transparent; font-weight: 600; }}
QTabBar::tab:selected {{ color: {t['text']}; border-bottom: 2px solid {t['accent']}; }}
QTabBar::tab:hover {{ color: {t['text']}; }}
QPlainTextEdit {{ background: {t['surface2']}; border: 1px solid {t['border']}; border-radius: 8px; padding: 6px; }}
QSplitter::handle {{ background: transparent; width: 8px; }}
QLabel#Preview {{ background: {t['surface2']}; border: 1px solid {t['border']}; border-radius: 10px; }}
QTableView {{ background: {t['surface']}; border: 1px solid {t['border']}; border-radius: 10px;
    alternate-background-color: {t['surface2']}; selection-background-color: {t['hover']}; selection-color: {t['text']};
    outline: 0; gridline-color: transparent; }}
QTableView::item {{ padding: 0 6px; border: none; }}
QTableCornerButton::section {{ background: {t['surface']}; border: none; }}
QHeaderView {{ background: transparent; }}
#Deck {{ background: qlineargradient(x1:0,y1:0,x2:1,y2:1, stop:0 {t['surface']}, stop:1 {t['surface2']});
    border: 1px solid {t['border']}; border-radius: 18px; }}
QToolButton {{ background: transparent; border: none; border-radius: 9px; padding: 6px; }}
QToolButton:hover {{ background: {t['hover']}; }}
QToolButton:checked {{ background: {t['hover']}; }}
QToolButton::menu-indicator {{ image: none; }}
QToolButton#Play {{ border-radius: 23px; background: qlineargradient(x1:0,y1:0,x2:1,y2:1, stop:0 {t['accent']}, stop:1 {t['accent2']}); }}
QToolButton#Play:hover {{ background: qlineargradient(x1:0,y1:0,x2:1,y2:1, stop:0 {lighten(t['accent'])}, stop:1 {lighten(t['accent2'])}); }}
QSlider::groove:horizontal {{ height: 5px; border-radius: 2px; background: {t['border']}; }}
QSlider::sub-page:horizontal {{ border-radius: 2px; background: qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 {t['accent']}, stop:1 {t['accent2']}); }}
QSlider::handle:horizontal {{ width: 14px; height: 14px; margin: -5px 0; border-radius: 7px; background: {t['text']}; }}
QSlider::handle:horizontal:hover {{ background: {t['accent']}; }}
QSlider#Center::sub-page:horizontal {{ background: {t['border']}; }}
QPushButton#Pad {{ border-radius: 6px; padding: 0 2px; font-size: 11px; font-weight: 700; }}
QPushButton#Chip {{ border-radius: 14px; padding: 5px 13px; color: {t['muted']}; }}
QPushButton#Chip:checked {{ background: {t['accent']}; color: {on_accent()}; border-color: {t['accent']}; }}
"""

TILES = {
    "home": ("#f43f5e", "#8b5cf6"),
    "lyrics": ("#eab308", "#f97316"),
    "list": ("#14b8a6", "#0ea5e9"), "library": ("#f97316", "#f59e0b"), "radio": ("#ef4444", "#f97316"),
    "waves": ("#ff7a18", "#ff4d00"), "cloud": ("#38bdf8", "#2563eb"), "disc": ("#a855f7", "#ec4899"),
    "eq": ("#22c55e", "#14b8a6"), "turn": ("#22b8f0", "#ff8a1f"), "eye": ("#6366f1", "#a855f7"), "scrob": ("#f43f5e", "#be123c"),
    "palette": ("#ec4899", "#f59e0b"), "settings": ("#64748b", "#475569"), "music": ("#0ea5e9", "#6366f1"),
    "folder": ("#fbbf24", "#d97706"), "user": ("#8b5cf6", "#6366f1"), "rec": ("#ef4444", "#b91c1c"),
}
TINT = {
    "left": "#60a5fa", "right": "#60a5fa",
    "home": "#fb7185",
    "lyrics": "#facc15",
    "folder": "#fbbf24", "plus": "#22c55e", "minus": "#f87171", "trash": "#f87171", "play": "#22c55e", "stop": "#f87171",
    "next": "#38bdf8", "prev": "#38bdf8", "pause": "#fbbf24", "eject": "#fbbf24", "shuffle": "#a78bfa", "repeat": "#2dd4bf",
    "repeat1": "#2dd4bf", "heart": "#f472b6", "star": "#fbbf24", "rec": "#ef4444", "volume": "#38bdf8", "mute": "#f87171",
    "edit": "#a78bfa", "save": "#38bdf8", "search": "#38bdf8", "disc": "#c084fc", "eq": "#4ade80", "window": "#fb923c",
    "full": "#a78bfa", "update": "#2dd4bf", "link": "#38bdf8", "external": "#38bdf8", "export": "#4ade80",
    "list": "#2dd4bf", "library": "#fb923c", "music": "#60a5fa", "radio": "#fb7185", "cloud": "#38bdf8", "waves": "#fb923c",
    "check": "#22c55e", "x": "#f87171", "user": "#a78bfa", "filter": "#a78bfa", "image": "#4ade80", "info": "#60a5fa",
    "file": "#94a3b8", "menu": "#94a3b8", "settings": "#94a3b8", "clock": "#fbbf24", "eye": "#a78bfa", "palette": "#f472b6",
    "globe": "#38bdf8", "up": "#2dd4bf", "send": "#2dd4bf", "restore": "#2dd4bf", "power": "#f87171", "scrob": "#fb7185",
}


@lru_cache(maxsize=128)
def tile(name, size=26):
    """Barevná dlaždice s bílým znakem (postranní panel, nadpisy, řádky)."""
    a, b = TILES.get(name, TILES["music"])
    return render_svg(
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 40 40"><defs><linearGradient id="g" x1="0" y1="0" x2="1" '
        f'y2="1"><stop offset="0" stop-color="{a}"/><stop offset="1" stop-color="{b}"/></linearGradient></defs>'
        '<rect width="40" height="40" rx="11" fill="url(#g)"/><path d="M0 11A11 11 0 0 1 11 0H29A11 11 0 0 1 40 11V19H0Z" '
        'fill="#fff" fill-opacity=".14"/><g transform="translate(6.500 6.500) scale(1.125)" fill="none" stroke="#fff" '
        'stroke-width="2" stroke-linecap="round" stroke-linejoin="round">'
        + ICONS.get(name, ICONS["music"]).replace("currentColor", "#fff") + "</g></svg>", size)


def tinted(name, size=20, stroke=1.9, fill=False):
    """Barevná ikona tlačítka; na světlém podkladu se ztmaví, aby byla vidět."""
    c = TINT.get(name, T["text"])
    if contrast(c, T["surface"]) < 2.6:
        c = mix(c, "#000000" if QColor(T["surface"]).lightnessF() > .5 else "#ffffff", .3)
    return icon(name, c, size, stroke, fill)
