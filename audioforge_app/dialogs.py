"""Dialogy: editor značek, skok na skladbu, přidání cloudu, editor barev."""
import os
import urllib.parse

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import (QCheckBox, QColorDialog, QComboBox, QDialog, QFileDialog, QFormLayout, QGridLayout,
                             QHBoxLayout, QLineEdit, QListWidget, QListWidgetItem, QMessageBox, QVBoxLayout)

from . import library, tags, webdav, workers
from .i18n import tr as _
from .library import fold
from .theme import T
from .widgets import Cover, Flow, button, label

LABELS = {"title": "Název", "artist": "Interpret", "album": "Album", "albumartist": "Interpret alba", "year": "Rok",
          "genre": "Žánr", "trackno": "Číslo skladby", "discno": "Číslo disku"}


class TagDialog(QDialog):
    """Úprava ID3 a dalších značek jedné skladby nebo celé skupiny najednou."""
    def __init__(self, parent, tracks):
        super().__init__(parent)
        self.setWindowTitle(_("Upravit značky"))
        self.setMinimumWidth(640)
        self.tracks = tracks
        self.new_cover, self.done_paths = None, []
        v = QVBoxLayout(self)
        v.setContentsMargins(22, 20, 22, 18)
        v.setSpacing(14)
        many = len(tracks) > 1
        v.addWidget(label(_("Upravit značky") if not many else _("Upravit značky ({n} skladeb)").format(n=len(tracks)), "H2"))
        v.addWidget(label(os.path.basename(tracks[0].path) if not many else
                          _("Prázdné pole s poznámkou „různé“ zůstane beze změny."), "Muted", True))
        h = QHBoxLayout()
        h.setSpacing(20)
        c = QVBoxLayout()
        self.cov = Cover(170)
        self.cov.set(tags.cover(tracks[0].path))
        c.addWidget(self.cov)
        c.addWidget(button(_("Vybrat obal"), "image", self.pick))
        c.addWidget(button(_("Odebrat obal"), "trash", self.drop))
        c.addStretch()
        h.addLayout(c)
        f = QFormLayout()
        f.setVerticalSpacing(9)
        self.ed, self.orig = {}, {}
        for k, n in LABELS.items():
            vals = {str(getattr(t, k) or "") for t in tracks}
            e = QLineEdit()
            if len(vals) == 1:
                self.orig[k] = vals.pop()
                e.setText(self.orig[k])
            else:
                self.orig[k] = None
                e.setPlaceholderText(_("různé"))
            if many and k in ("title", "trackno"):
                e.setEnabled(False)
            self.ed[k] = e
            f.addRow(_(n), e)
        h.addLayout(f, 1)
        v.addLayout(h)
        self.number = QCheckBox(_("Očíslovat skladby podle pořadí"))
        self.names = QCheckBox(_("Doplnit interpreta a název z názvu souboru (Interpret - Název)"))
        v.addWidget(self.number)
        v.addWidget(self.names)
        self.number.setVisible(many)
        self.ok = button(_("Uložit"), "save", self.save, "Primary")
        v.addLayout(Flow(None, button(_("Zrušit"), None, self.reject), self.ok, stretch=False))

    def pick(self):
        p, _f = QFileDialog.getOpenFileName(self, _("Vybrat obal"), os.path.dirname(self.tracks[0].path),
                                            _("Obrázky") + " (*.jpg *.jpeg *.png)")
        if p and os.path.getsize(p) < 10_000_000:
            with open(p, "rb") as f:
                self.new_cover = f.read()
            self.cov.set(self.new_cover)

    def drop(self):
        self.new_cover = b""
        self.cov.set(None)

    def save(self):
        ch = {k: e.text().strip() for k, e in self.ed.items()
              if e.isEnabled() and e.text().strip() != (self.orig[k] or "")}
        num, names, cov, ts = self.number.isChecked(), self.names.isChecked(), self.new_cover, self.tracks
        self.ok.setEnabled(False)

        def job():
            errs, ok = [], []
            for i, t in enumerate(ts, 1):
                vals = dict(ch)
                if num:
                    vals["trackno"] = i
                if names:
                    a, n, no = tags.guess(t.path)
                    vals.update({k: x for k, x in (("artist", a), ("title", n), ("trackno", no)) if x})
                try:
                    if vals or cov is not None:
                        tags.write(t.path, vals, cov)
                        ok.append(t.path)
                except Exception as e:  # noqa: BLE001
                    errs.append(f"{os.path.basename(t.path)}: {e}")
            library.refresh(ok)
            return ok, errs

        def done(r):
            self.done_paths, errs = r
            if errs:
                QMessageBox.warning(self, "AudioForge", _("Některé soubory se nepodařilo uložit:") + "\n" + "\n".join(errs[:10]))
            self.accept()
        workers.run(job, done, lambda e: (self.ok.setEnabled(True), QMessageBox.warning(self, "AudioForge", str(e))))


class JumpDialog(QDialog):
    """Rychlé hledání ve frontě (klávesa J jako ve Winampu)."""
    def __init__(self, parent, player):
        super().__init__(parent)
        self.setWindowTitle(_("Skočit na skladbu"))
        self.resize(560, 460)
        self.pl = player
        v = QVBoxLayout(self)
        self.q = QLineEdit()
        self.q.setPlaceholderText(_("Začněte psát…"))
        self.q.textChanged.connect(self.fill)
        self.q.returnPressed.connect(self.go)
        self.ls = QListWidget()
        self.ls.itemActivated.connect(lambda _i: self.go())
        v.addWidget(self.q)
        v.addWidget(self.ls)
        self.fill("")

    def fill(self, s):
        self.ls.clear()
        w = fold(s).split()
        for i, t in enumerate(self.pl.items):
            n = fold(f"{t.label()} {t.album}")
            if all(x in n for x in w):
                it = QListWidgetItem(f"{i + 1}. {t.label()}")
                it.setData(Qt.ItemDataRole.UserRole, t)
                self.ls.addItem(it)
                if self.ls.count() >= 500:
                    break
        self.ls.setCurrentRow(0)

    def keyPressEvent(self, e):
        d = {Qt.Key.Key_Down: 1, Qt.Key.Key_Up: -1}.get(e.key())
        if d:
            self.ls.setCurrentRow(max(0, min(self.ls.count() - 1, self.ls.currentRow() + d)))
        else:
            super().keyPressEvent(e)

    def go(self):
        if self.ls.currentItem():
            self.pl.play(self.ls.currentItem().data(Qt.ItemDataRole.UserRole))
            self.accept()


class CloudDialog(QDialog):
    def __init__(self, parent, kind=0):
        super().__init__(parent)
        self.setWindowTitle(_("Připojit cloud"))
        self.setMinimumWidth(520)
        self.acc = None
        v = QVBoxLayout(self)
        v.setContentsMargins(22, 20, 22, 18)
        v.setSpacing(12)
        v.addWidget(label(_("Připojit cloud"), "H2"))
        f = QFormLayout()
        f.setVerticalSpacing(9)
        self.kind = QComboBox()
        for n, u in webdav.PRESETS:
            self.kind.addItem(_(n), u)
        self.url, self.user, self.pw = QLineEdit(), QLineEdit(), QLineEdit()
        self.user.setPlaceholderText("jmeno@example.cz")
        self.pw.setEchoMode(QLineEdit.EchoMode.Password)
        self.pw.returnPressed.connect(self.save)
        f.addRow(_("Služba"), self.kind)
        f.addRow(_("Adresa"), self.url)
        f.addRow(_("Uživatel"), self.user)
        f.addRow(_("Heslo"), self.pw)
        v.addLayout(f)
        self.hint = label("", "Muted", True)
        v.addWidget(self.hint)
        self.ok = button(_("Připojit"), "link", self.save, "Primary")
        v.addLayout(Flow(None, button(_("Zrušit"), None, self.reject), self.ok, stretch=False))
        self.kind.currentIndexChanged.connect(self.preset)
        self.kind.setCurrentIndex(kind)
        self.preset()

    def preset(self):
        i = self.kind.currentIndex()
        self.url.setText(self.kind.currentData())
        self.url.setEnabled(i > 1)
        self.hint.setText(_("Stejný e-mail a heslo jako do pCloudu. S dvoufázovým ověřením pCloud přes WebDAV nepustí.")
                          if i < 2 else _("U Nextcloudu si v nastavení zabezpečení vytvořte heslo aplikace."))

    def save(self):
        url, user, pw = self.url.text().strip(), self.user.text().strip(), self.pw.text()
        host = urllib.parse.urlsplit(url).hostname
        if not host or not url.startswith(("http://", "https://")) or not user:
            self.hint.setText(_("Vyplňte adresu, uživatele a heslo."))
            return
        if url.startswith("http://") and QMessageBox.question(
                self, "AudioForge", _("Spojení přes http:// není šifrované a heslo půjde po síti čitelně. Pokračovat?")) \
                != QMessageBox.StandardButton.Yes:
            return
        name = self.kind.currentText() if self.kind.currentIndex() < 2 else host
        self.ok.setEnabled(False)
        self.hint.setText(_("Připojuji…"))

        def done(a):
            self.acc = a
            self.accept()

        def fail(e):
            self.ok.setEnabled(True)
            self.hint.setText(_("Přihlášení se nepovedlo. Zkontrolujte jméno, heslo a u pCloudu region.") if str(e) == "auth"
                              else _("Nejde se připojit: {e}").format(e=e))
        workers.run(lambda: webdav.add_account(name, url, user, pw), done, fail)


COLOR_NAMES = {"bg": "Pozadí", "side": "Boční panel", "surface": "Karty", "surface2": "Tlačítka", "hover": "Zvýraznění",
               "border": "Okraje", "text": "Text", "muted": "Tlumený text", "accent": "Hlavní barva", "accent2": "Druhá barva",
               "lcd": "Displej", "lcd_fg": "Písmo displeje", "lcd_dim": "Zhasnuté segmenty", "peak": "Padající špičky"}


class SkinDialog(QDialog):
    """Vlastní skin: barvy se hned promítají do celé aplikace."""
    def __init__(self, parent, name, colors, preview):
        super().__init__(parent)
        self.setWindowTitle(_("Vlastní skin"))
        self.c, self.preview = {k: (list(v) if isinstance(v, list) else v) for k, v in colors.items()}, preview
        v = QVBoxLayout(self)
        v.setContentsMargins(22, 20, 22, 18)
        v.setSpacing(12)
        self.name = QLineEdit(name)
        self.name.setPlaceholderText(_("Název skinu"))
        v.addWidget(self.name)
        g = QGridLayout()
        g.setSpacing(8)
        self.btn = {}
        keys = list(COLOR_NAMES) + ["viz0", "viz1", "viz2"]
        for i, k in enumerate(keys):
            b = button("", None, lambda k=k: self.pick(k))
            b.setFixedSize(46, 28)
            self.btn[k] = b
            r, c = i // 3, (i % 3) * 2
            g.addWidget(b, r, c)
            g.addWidget(label(_(COLOR_NAMES[k]) if k in COLOR_NAMES else _("Spektrum {n}").format(n=int(k[3]) + 1)), r, c + 1)
        v.addLayout(g)
        v.addLayout(Flow(None, button(_("Zrušit"), None, self.reject), button(_("Uložit skin"), "save", self.accept, "Primary"),
                         stretch=False))
        self.paint()

    def get(self, k):
        return self.c["viz"][int(k[3])] if k.startswith("viz") else self.c[k]

    def paint(self):
        for k, b in self.btn.items():
            b.setStyleSheet(f"background:{self.get(k)};border:1px solid {T['muted']};border-radius:7px;")

    def pick(self, k):
        q = QColorDialog.getColor(QColor(self.get(k)), self)
        if q.isValid():
            if k.startswith("viz"):
                self.c["viz"][int(k[3])] = q.name()
            else:
                self.c[k] = q.name()
            self.preview(self.c)
            self.paint()
