"""Výběr složky v cloudu."""
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QComboBox, QDialog, QHBoxLayout, QInputDialog, QListWidget, QListWidgetItem, QVBoxLayout

from . import webdav, workers
from .i18n import tr as _
from .recorder import safe_name
from .theme import tinted
from .widgets import button, label, tool


class CloudPick(QDialog):
    def __init__(self, parent, accounts, start=None):
        """start: (účet, složka). Po přijetí je výsledek v self.acc a self.path."""
        super().__init__(parent)
        self.setWindowTitle(_("Složka v cloudu"))
        self.resize(460, 460)
        self.gen, self.path = 0, "/"
        v = QVBoxLayout(self)
        h = QHBoxLayout()
        self.cb = QComboBox()
        for a in accounts:
            self.cb.addItem(a["name"], a["id"])
        self.where = label("/", "Muted")
        h.addWidget(self.cb)
        h.addWidget(tool("up", _("O složku výš"), lambda: self.go(self.path.rstrip("/").rpartition("/")[0] or "/"), 18))
        h.addWidget(self.where, 1)
        v.addLayout(h)
        self.ls = QListWidget()
        self.ls.itemDoubleClicked.connect(lambda i: i.data(Qt.ItemDataRole.UserRole) and self.go(i.data(Qt.ItemDataRole.UserRole)))
        v.addWidget(self.ls, 1)
        v.addWidget(label(_("Dvojklikem složku otevřete, tlačítkem ji vyberete."), "Muted", True))
        h = QHBoxLayout()
        h.addWidget(button(_("Nová složka"), "plus", self.new))
        h.addStretch()
        h.addWidget(button(_("Vybrat tuto složku"), "check", self.accept, "Primary"))
        v.addLayout(h)
        self.cb.activated.connect(lambda _i: self.go("/"))
        if start and start[0]:
            self.cb.setCurrentIndex(max(0, self.cb.findData(start[0]["id"])))
        self.go("/")

    @property
    def acc(self):
        return webdav.account(self.cb.currentData())

    def go(self, p):
        self.path = p
        self.gen += 1
        gen, acc = self.gen, self.acc
        self.where.setText(p)
        self.ls.clear()

        def ok(rows):
            if gen == self.gen:
                for n, q, isdir, *_x in rows:
                    if isdir:
                        i = QListWidgetItem(tinted("folder", 16), n)
                        i.setData(Qt.ItemDataRole.UserRole, q.rstrip("/") or "/")
                        self.ls.addItem(i)

        def bad(e):
            # nová složka vznikne až při prvním uložení, takže vypsat ještě nejde
            if gen == self.gen:
                self.ls.addItem(_("Složka je zatím prázdná.") if getattr(self, "fresh", None) == p else str(e))
        workers.run(lambda: webdav.listdir(acc, p), ok, bad)

    def new(self):
        n, ok = QInputDialog.getText(self, _("Nová složka"), _("Název složky:"))
        if ok and n.strip():
            self.fresh = self.path.rstrip("/") + "/" + safe_name(n)
            self.go(self.fresh)
