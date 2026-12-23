"""Zvětšení pixelové grafiky: hrany se vyhladí podle okolí (EPX), text a tvary pak nejsou kostičkované."""
import numpy as np
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QImage


def _arr(im):
    im = im.convertToFormat(QImage.Format.Format_RGB32)
    p = im.constBits()
    p.setsize(im.sizeInBytes())
    return np.frombuffer(p, np.uint32).reshape(im.height(), im.bytesPerLine() // 4)[:, :im.width()].copy()


def _near(a, b, tol=30):
    """Podobné barvy (skiny mají jemné přechody, přesná shoda by nestačila)."""
    d = 0
    for s in (0, 8, 16):
        d = d + np.abs(((a >> s) & 255).astype(np.int16) - ((b >> s) & 255).astype(np.int16))
    return d < tol


def epx(a):
    """Dvojnásobek: roh bodu převezme barvu sousedů, když mezi nimi vede šikmá hrana."""
    p = np.pad(a, 1, "edge")
    B, D, F, H = p[:-2, 1:-1], p[1:-1, :-2], p[1:-1, 2:], p[2:, 1:-1]
    db, bf, hd, fh = _near(D, B), _near(B, F), _near(H, D), _near(F, H)
    out = np.empty((a.shape[0] * 2, a.shape[1] * 2), np.uint32)
    out[::2, ::2] = np.where(db & ~hd & ~bf, D, a)
    out[::2, 1::2] = np.where(bf & ~db & ~fh, F, a)
    out[1::2, ::2] = np.where(hd & ~fh & ~db, D, a)
    out[1::2, 1::2] = np.where(fh & ~bf & ~hd, F, a)
    return out


class Upscaler:
    """Obraz po pruzích; pruh, který se nezměnil, se znovu nepočítá."""
    def __init__(self):
        self.c = {}

    def band(self, key, im, w, h):
        a = _arr(im)
        c = self.c.get(key)
        if c and c[1:3] == (w, h) and np.array_equal(c[0], a):
            return c[3]
        b = epx(epx(a))
        q = QImage(b.data, b.shape[1], b.shape[0], b.shape[1] * 4, QImage.Format.Format_RGB32)
        q = q.scaled(w, h, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
        self.c[key] = (a, w, h, q)
        return q
