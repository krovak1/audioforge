"""Dialogy: editor značek, skok na skladbu, přidání cloudu, editor barev."""
import os
import urllib.parse
import webbrowser

from PyQt6.QtCore import Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import (QAbstractItemView, QCheckBox, QColorDialog, QComboBox, QDialog, QFileDialog, QFormLayout, QGridLayout,
                             QHBoxLayout, QHeaderView, QLineEdit, QListWidget, QListWidgetItem, QMessageBox, QProgressBar,
                             QTableWidget, QTableWidgetItem, QVBoxLayout)

from . import config, identify, library, store, tags, webdav, workers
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


class KeyDialog(QDialog):
    """Klíče AcoustID pro rozpoznávání podle zvuku."""
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle("AcoustID")
        self.setMinimumWidth(560)
        c = store.get("acoustid")
        v = QVBoxLayout(self)
        v.setContentsMargins(22, 20, 22, 18)
        v.setSpacing(11)
        v.addWidget(label(_("Rozpoznávání podle zvuku"), "H2"))
        v.addWidget(label(_("AcoustID je otevřená databáze otisků hudby, zdarma pro nekomerční použití. Posílá se jen otisk "
                            "skladby a její délka, ne samotná hudba."), "Muted", True))
        self.app, self.user = QLineEdit(c["app"]), QLineEdit(c["user"])
        if not config.ACOUSTID_KEY:
            v.addWidget(label(_("Klíč aplikace"), "H3"))
            v.addWidget(self.app)
            v.addLayout(Flow(button(_("Zaregistrovat aplikaci"), "external",
                                    lambda: webbrowser.open("https://acoustid.org/new-application"))))
        v.addWidget(label(_("Váš osobní klíč"), "H3"))
        v.addWidget(label(_("Od 1. ledna 2027 ho AcoustID vyžaduje. Po přihlášení ho zkopírujete ze své stránky."), "Muted", True))
        v.addWidget(self.user)
        v.addLayout(Flow(button(_("Získat osobní klíč"), "external", lambda: webbrowser.open("https://acoustid.org/api-key"))))
        v.addLayout(Flow(None, button(_("Zrušit"), None, self.reject), button(_("Uložit"), "save", self.save, "Primary"), stretch=False))

    def save(self):
        store.get("acoustid").update(app=self.app.text().strip(), user=self.user.text().strip())
        store.save()
        self.accept()


class IdentifyDialog(QDialog):
    """Rozpozná skladby a nabídne značky k potvrzení. Do souborů zapíše až po kliknutí."""
    COLS = ("", "Soubor", "Interpret", "Název", "Album", "Rok", "Shoda")
    KEYS = (None, None, "artist", "title", "album", "year", None)
    STAGES = {"wait": "čeká", "print": "otisk…", "acoustid": "AcoustID…", "mb": "MusicBrainz…", "name": "podle názvu…"}
    stage = pyqtSignal(object, int, str)

    def __init__(self, parent, tracks):
        super().__init__(parent)
        self.setWindowTitle(_("Rozpoznat hudbu"))
        self.resize(940, 560)
        self.tracks, self.res, self.done_paths = tracks, [None] * len(tracks), []
        self.stop, self.n, self.err, self.filling, self.failed, self.todo = False, 0, "", False, set(), []
        self.have, self.mine, self.covers = [{} for _t in tracks], set(), []
        v = QVBoxLayout(self)
        v.setContentsMargins(20, 18, 20, 16)
        v.setSpacing(10)
        v.addWidget(label(_("Rozpoznat hudbu"), "H2"))
        h = QHBoxLayout()
        self.info = label("", "Muted", True)
        h.addWidget(self.info, 1)
        self.kb = button(_("Nastavit rozpoznávání podle zvuku"), "settings", self.keys)
        h.addWidget(self.kb)
        v.addLayout(h)
        self.bar = QProgressBar()
        self.bar.setRange(0, len(tracks))
        self.bar.setFixedHeight(8)
        v.addWidget(self.bar)
        t = self.t = QTableWidget(len(tracks), len(self.COLS))
        t.setHorizontalHeaderLabels([_(c) if c else "" for c in self.COLS])
        t.verticalHeader().hide()
        t.setShowGrid(False)
        t.setAlternatingRowColors(True)
        t.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        hh = t.horizontalHeader()
        for i in range(1, 5):
            hh.setSectionResizeMode(i, QHeaderView.ResizeMode.Stretch)
        for i, w in ((0, 34), (5, 60), (6, 124)):
            t.setColumnWidth(i, w)
        for r, x in enumerate(tracks):
            for c in range(len(self.COLS)):
                it = QTableWidgetItem(os.path.basename(x.path) if c == 1 else "")
                it.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)      # psát jde až po hledání
                t.setItem(r, c, it)
            t.item(r, 1).setToolTip(x.path)
        v.addWidget(t, 1)
        self.stage.connect(self.show_stage)
        t.itemChanged.connect(self.edited)
        self.cov = QCheckBox(_("Doplnit i obal alba"))
        self.cov.setChecked(store.get("acoustid")["cover"])
        self.keep = QCheckBox(_("Nechat značky, které už v souboru jsou"))
        self.keep.toggled.connect(self.refill)
        self.ok = button(_("Zapsat vybrané"), "save", self.write, "Primary")
        self.again = button(_("Zkusit znovu"), "update", lambda: self.start(sorted(self.failed)), tip=_("Zopakuje jen skladby s chybou"))
        v.addLayout(Flow(self.cov, self.keep, None, self.again, button(_("Zavřít"), None, self.reject), self.ok, stretch=False))
        self.start()

    def keys(self):
        if KeyDialog(self).exec():
            self.stop = True
            QTimer.singleShot(300, self.start)

    def start(self, todo=None):
        self.todo = list(range(len(self.tracks))) if not isinstance(todo, list) else todo
        self.stop, self.n, self.err, self.gen = False, 0, "", object()
        self.bar.setRange(0, len(self.todo))
        self.bar.setValue(0)
        self.bar.show()
        self.ok.setEnabled(False)
        self.again.hide()
        for i in self.todo:
            self.show_stage(self.gen, i, "wait")
        self._next(0, self.gen)
        self.state()

    def explain(self, e):
        if e.startswith("busy "):
            return _("{s} je teď přetížený. Zkuste to za chvíli znovu.").format(s=e[5:])
        return {"unsaved": _("soubor se po zápisu nezměnil, možná je jen pro čtení"),
                "key": _("AcoustID nepřijal klíč, hledám podle názvu souboru."),
                "user": _("AcoustID chce i váš osobní klíč, hledám podle názvu souboru."),
                "fingerprint": _("Otisk zvuku nejde vytvořit, chybí program fpcalc (balíček Chromaprint).")}.get(e, e)

    def state(self):
        run = self.n < len(self.todo)
        if self.err:
            s = self.explain(self.err)
        elif not run:
            s = _("Hotovo. Zaškrtněte, co sedí, a klikněte na Zapsat vybrané. Údaje jdou dvojklikem upravit.")
        elif identify.by_sound():
            s = _("Poznávám podle zvuku…")
        else:
            s = _("Hledám podle názvu souboru. Přesnější je rozpoznání podle zvuku, potřebuje klíč zdarma.")
        self.info.setText(s + (f"  {self.n}/{len(self.todo)}" if run else ""))

    def show_stage(self, gen, i, s):
        if gen is self.gen and not self.stop:
            c = self.t.item(i, 6)
            c.setText(_(self.STAGES[s]))
            c.setForeground(QColor(T["muted"]))

    EDIT = ((2, "artist"), (3, "title"), (4, "album"), (5, "year"))

    def fill_row(self, i):
        """V tabulce je přesně to, co se zapíše. Změny proti souboru jsou barevně."""
        r, have, was = self.res[i] or {}, self.have[i], self.filling
        self.filling = True
        for col, k in self.EDIT:
            it, old, new = self.t.item(i, col), str(have.get(k) or ""), str(r.get(k) or "")
            it.setFlags(it.flags() | Qt.ItemFlag.ItemIsEditable)
            if (i, col) not in self.mine:
                it.setText(old if old and (self.keep.isChecked() or not new) else new)
            diff = it.text() != old
            it.setForeground(QColor(T["accent"] if diff else T["text"]))
            it.setToolTip(_("V souboru: {s}").format(s=old or "–") if diff else "")
        self.filling = was

    def refill(self):
        for i in self.todo_done():
            self.fill_row(i)

    def todo_done(self):
        return [i for i in range(len(self.tracks)) if self.t.item(i, 0).flags() & Qt.ItemFlag.ItemIsUserCheckable]

    def edited(self, it):
        """Co si uživatel napíše sám, chce nejspíš i zapsat."""
        if self.filling or not self.KEYS[it.column()]:
            return
        self.mine.add((it.row(), it.column()))
        self.fill_row(it.row())
        if it.text().strip():
            self.t.item(it.row(), 0).setCheckState(Qt.CheckState.Checked)

    def _next(self, k, gen):
        """Po jedné: databáze povolují jeden dotaz za vteřinu."""
        if self.stop or gen is not self.gen:
            return
        if k >= len(self.todo):
            self.bar.hide()
            self.ok.setEnabled(True)
            self.again.setVisible(bool(self.failed))
            return self.state()
        i = self.todo[k]
        t = self.tracks[i]

        def done(r):
            if gen is self.gen and not self.stop:
                self.show_row(i, r)
                self._step(k, gen)

        def fail(e):
            if gen is self.gen and not self.stop:
                self.err = str(e)
                self.show_row(i, None, self.err)
                self._step(k, gen)

        def step(s):
            try:
                self.stage.emit(gen, i, s)
            except RuntimeError:        # okno se mezitím zavřelo
                pass

        def job():
            self.have[i] = tags.raw(t.path)
            return identify.identify(t.path, tags.read(t.path), step=step)
        workers.run(job, done, fail, pool="identify")
        return None

    def _step(self, k, gen):
        self.n = k + 1
        self.bar.setValue(self.n)
        self.state()
        self._next(k + 1, gen)

    def show_row(self, i, r, err=""):
        self.res[i] = r
        self.filling = True
        (self.failed.add if err else self.failed.discard)(i)
        c = self.t.item(i, 0)
        c.setFlags(c.flags() | Qt.ItemFlag.ItemIsUserCheckable)
        c.setCheckState(Qt.CheckState.Checked if r and r["score"] >= identify.AUTO else Qt.CheckState.Unchecked)
        self.mine -= {(i, col) for col, _k in self.EDIT}
        self.fill_row(i)
        s = self.t.item(i, 6)
        s.setText(f"{r['score'] * 100:.0f} %" if r else _("přetíženo") if err.startswith("busy ") else _("chyba") if err else _("nenalezeno"))
        s.setToolTip(self.explain(err))
        s.setForeground(QColor(T["muted"] if not r else T["ok"] if r["score"] >= identify.AUTO else T["warn"]))
        if r:
            s.setToolTip(_("Podle zvuku") if r["how"] == "sound" else _("Podle názvu souboru"))
        self.filling = False

    def write(self):
        jobs = []
        for i, r in enumerate(self.res):
            if self.t.item(i, 0).checkState() == Qt.CheckState.Checked:
                x = dict(r or {})
                x.update({k: self.t.item(i, c).text().strip() for c, k in self.EDIT})
                jobs.append((self.tracks[i].path, x))
        if not jobs:
            self.info.setText(_("Nic není zaškrtnuté. Zaškrtněte vlevo skladby, které se mají zapsat."))
            return
        cov = self.cov.isChecked()
        store.get("acoustid")["cover"] = cov
        self.ok.setEnabled(False)
        self.info.setText(_("Zapisuji…"))

        def job():
            ok, bad = [], []
            for p, r in jobs:
                try:
                    if identify.apply(p, r, True, False):
                        ok.append(p)
                except Exception as e:  # noqa: BLE001
                    bad.append((p, str(e)))
            library.refresh(ok)
            return ok, bad

        def done(r):
            self.done_paths, bad = r
            lost = {p for p, _e in bad}
            self.covers = [(p, x["rg"]) for p, x in jobs if cov and x.get("rg") and p not in lost]
            if bad:
                QMessageBox.warning(self, "AudioForge", _("Některé soubory se nepodařilo uložit:") + "\n" + "\n".join(
                    f"{os.path.basename(p)}: {self.explain(e)}" for p, e in bad[:10]))
            self.accept()
        workers.run(job, done, lambda e: (self.ok.setEnabled(True), self.info.setText(str(e))))

    def done(self, r):
        self.stop = True
        super().done(r)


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
