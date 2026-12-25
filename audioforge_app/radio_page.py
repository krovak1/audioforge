"""Stránka rádií: celý svět, filtry, řazení, oblíbené a nahrávání do MP3."""
import os
import time
import webbrowser

from PyQt6.QtCore import QTimer, QUrl
from PyQt6.QtGui import QDesktopServices
from PyQt6.QtWidgets import QCheckBox, QComboBox, QDialog, QFormLayout, QHBoxLayout, QLineEdit, QVBoxLayout

from . import radio, store, workers
from .i18n import language, tr as _
from .library import fold
from .pages import Page, search_box
from .recorder import Recorder, out_dir
from .tags import Track
from .tracktable import styled_menu
from .widgets import Flow, RowList, button, card, label

ORDER = [("clickcount", "Nejposlouchanější"), ("votes", "Nejlépe hodnocené"), ("clicktrend", "Na vzestupu"),
         ("name", "Podle názvu"), ("bitrate", "Podle kvality"), ("country", "Podle země")]
GENRES = [("pop", "Pop"), ("rock", "Rock"), ("dance", "Dance"), ("electronic", "Elektronika"), ("80s", "80. léta"),
          ("90s", "90. léta"), ("oldies", "Oldies"), ("classical", "Klasika"), ("jazz", "Jazz"), ("country", "Country"),
          ("folk", "Folk"), ("metal", "Metal"), ("hip hop", "Hip hop"), ("house", "House"), ("techno", "Techno"),
          ("chillout", "Chillout"), ("news", "Zprávy"), ("talk", "Mluvené slovo"), ("kids", "Pro děti")]
LANGS = [("czech", "čeština"), ("slovak", "slovenština"), ("english", "angličtina"), ("german", "němčina"),
         ("polish", "polština"), ("french", "francouzština"), ("spanish", "španělština"), ("italian", "italština")]
KEEP = ("id", "name", "url", "tags", "logo", "country", "cc", "codec", "bitrate", "home")


def track(s):
    return Track(path=s["url"], title=s["name"], kind="radio", cover=s.get("logo") or "",
                 genre="rb:" + s["id"] if s.get("id") else "", tagged=True)


class RadioPage(Page):
    def __init__(self, app):
        super().__init__(app, _("Rádia"), _("stanice z celého světa"))
        self.gen, self.off, self.more, self.data = 0, 0, False, []
        self.recs = {}
        f = store.get("radio_filter")
        self.view = {}
        for k, n in (("all", "Stanice"), ("fav", "Oblíbené"), ("rec", "Nahrávání")):
            b = button(_(n), None, lambda k=k: self.tab(k), "Chip")
            b.setCheckable(True)
            self.view[k] = b
            self.head.addWidget(b)
        self.head.addWidget(button(_("Vlastní stanice"), "plus", self.custom))
        self.q = search_box(_("Hledat stanici"), self.reload, 450)
        self.cc, self.tag, self.lang, self.codec, self.br, self.order = (QComboBox() for _i in range(6))
        self.cc.addItem(_("Celý svět"), "")
        for c in ("CZ", "SK"):
            self.cc.addItem(self.cname(c), c)
        self.tag.setEditable(True)
        self.tag.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.tag.addItem(_("Všechny žánry"), "")
        for t, n in GENRES:
            self.tag.addItem(_(n), t)
        self.lang.addItem(_("Všechny jazyky"), "")
        for t, n in LANGS:
            self.lang.addItem(_(n), t)
        for t in ("", "MP3", "AAC", "AAC+", "OGG", "FLAC"):
            self.codec.addItem(t or _("Všechny formáty"), t)
        for n in (0, 96, 128, 192, 256, 320):
            self.br.addItem(_("Od {n} kb/s").format(n=n) if n else _("Každá kvalita"), n)
        for t, n in ORDER:
            self.order.addItem(_(n), t)
        self.boxes = {"cc": self.cc, "tag": self.tag, "language": self.lang, "codec": self.codec, "min_bitrate": self.br,
                      "order": self.order}
        first = {"cc": "CZ" if language() == "cs" else ""} if not f else f
        for k, b in self.boxes.items():
            b.setMinimumWidth(96)
            i = b.findData(first.get(k, b.itemData(0)))
            if i < 0 and k in ("cc", "tag") and first.get(k):
                b.addItem(self.cname(first[k]) if k == "cc" else first[k], first[k])
                i = b.count() - 1
            b.setCurrentIndex(max(0, i))
            b.activated.connect(lambda _i: self.reload())
        self.tag.lineEdit().setCursorPosition(0)
        self.tag.lineEdit().returnPressed.connect(self.reload)
        self.fbar = card(self._filters())
        self.v.addWidget(self.fbar)
        self.ls = RowList(lambda d: self.pl.current is not None and self.pl.current.path == d.get("key"))
        self.ls.activated_.connect(self.activate)
        self.ls.starred.connect(self.star)
        self.ls.menu.connect(self.menu)
        self.ls.more.connect(self.load_more)
        self.v.addWidget(self.ls, 1)
        self.rbar = label("", "Muted")
        self.stopall = button(_("Zastavit nahrávání"), "stop", self.stop_all, "Danger")
        self.v.addLayout(Flow(self.rbar, None, self.stopall, button(_("Složka s nahrávkami"), "folder", self.open_dir), stretch=False))
        self.pl.changed.connect(self.ls.viewport().update)
        self.t = QTimer(self)
        self.t.timeout.connect(self.tick)
        self.t.start(1000)
        self.first = True
        self.mode = "all"
        self.tab("all", load=False)
        self.tick()

    def _filters(self):
        v = QVBoxLayout()
        v.setContentsMargins(12, 10, 12, 10)
        v.setSpacing(8)
        a, b = QHBoxLayout(), QHBoxLayout()
        a.addWidget(self.q, 1)
        a.addWidget(label(_("Řadit"), "Muted"))
        a.addWidget(self.order)
        self.order.setMinimumWidth(190)
        a.addWidget(button(_("Zrušit filtry"), "x", self.clear))
        for w in (self.cc, self.tag, self.lang, self.codec, self.br):
            b.addWidget(w, 1)
        v.addLayout(a)
        v.addLayout(b)
        return v

    def clear(self):
        self.q.blockSignals(True)
        self.q.clear()
        self.q.blockSignals(False)
        for w in self.boxes.values():
            w.setCurrentIndex(0)
        self.reload()

    def cname(self, cc, native=None):
        return radio.COUNTRY_CS.get(cc, native or cc) if language() == "cs" else native or {"CZ": "Czechia", "SK": "Slovakia"}.get(cc, cc)


    def _tag(self):
        s = self.tag.currentText().strip()
        i = self.tag.findText(s)
        return self.tag.itemData(i) if i >= 0 else s.lower()

    def shown(self):
        if self.first:
            self.first = False
            self.reload()
            workers.run(radio.countries, self.fill_countries)

    def fill_countries(self, r):
        cur = self.cc.currentData()
        self.cc.clear()
        self.cc.addItem(_("Celý svět"), "")
        for c in ("CZ", "SK"):
            self.cc.addItem(self.cname(c), c)
        self.cc.insertSeparator(3)
        rest = sorted(((self.cname(c, n), c, k) for c, n, k in r if c not in ("CZ", "SK")), key=lambda x: fold(x[0]))
        for n, c, k in rest:
            self.cc.addItem(f"{n} ({k})", c)
        self.cc.setCurrentIndex(max(0, self.cc.findData(cur)))

    def tab(self, k, load=True):
        self.mode = k
        for n, b in self.view.items():
            b.setChecked(n == k)
        self.fbar.setVisible(k == "all")
        if load:
            self.reload()

    # --- seznam ---
    def row(self, s):
        q = " ".join(x for x in (s["codec"], f"{s['bitrate']} kb/s" if s["bitrate"] else "") if x)
        tg = ", ".join(t.strip() for t in (s["tags"] or "").split(",")[:4] if t.strip())
        c = self.cname(s["cc"], s["country"]) if s["cc"] else ""
        return {"title": s["name"], "sub": " · ".join(x for x in (c, tg) if x), "right": ("● REC   " if s["url"] in self.recs else "") + q,
                "image": s["logo"] if store.get("radio_logos") else "", "logo": True, "star": self.is_fav(s), "s": s, "key": s["url"]}

    def is_fav(self, s):
        return any(f["url"] == s["url"] for f in store.get("radio_fav"))

    def filters(self):
        d = {k: b.currentData() for k, b in self.boxes.items()}
        d["tag"] = self._tag()
        return d

    def reload(self):
        self.gen += 1
        self.off, self.more = 0, False
        if self.mode == "fav":
            self.ls.empty = _("Hvězdičkou u stanice si ji uložíte sem.")
            self.data = list(store.get("radio_fav"))
            return self.ls.m.set([self.row(s) for s in self.data])
        if self.mode == "rec":
            return self.show_recs()
        self.ls.m.set([])
        self.ls.empty = _("Načítám stanice…")
        store.put("radio_filter", self.filters())
        self.fetch()
        return None

    def fetch(self):
        gen, off, f, q = self.gen, self.off, self.filters(), self.q.text().strip()

        def done(r):
            if gen != self.gen:
                return
            st, self.more = r
            self.off = off + 100
            self.ls.empty = _("Těmto filtrům nic neodpovídá.")
            if off:
                have = {s["url"] for s in self.data}
                st = [s for s in st if s["url"] not in have]
                self.data += st
                self.ls.m.append([self.row(s) for s in st])
            else:
                self.data = st
                self.ls.m.set([self.row(s) for s in st])
            self.sub.setText(_("stanice z celého světa"))

        def fail(_e):
            if gen != self.gen or off:
                return
            st = [s for s in radio.builtin() if fold(q) in fold(s["name"] + s["tags"])]
            self.ls.empty = _("Databáze stanic teď není dostupná.")
            self.sub.setText(_("databáze není dostupná, ukazuju vestavěný český seznam"))
            self.data = st if f["cc"] in ("", "CZ") else []
            self.ls.m.set([self.row(s) for s in self.data])
        workers.run(lambda: radio.search(name=q, limit=100, offset=off, **f), done, fail)

    def load_more(self):
        if self.mode == "all" and self.more:
            self.more = False
            self.fetch()

    def favs_changed(self):
        """Oblíbená rádia přišla z mobilu."""
        if self.mode == "fav":
            self.reload()
        elif self.mode == "all":
            self.ls.m.set([self.row(s) for s in self.data])

    def activate(self, d):
        if d.get("file"):
            self.app.add_paths([d["file"]], play=True)
        elif d.get("s"):
            self.pl.play(track(d["s"]))

    def star(self, d):
        s, fav = d["s"], store.get("radio_fav")
        if self.is_fav(s):
            fav = [f for f in fav if f["url"] != s["url"]]
        else:
            fav = fav + [{k: s.get(k, "") for k in KEEP}]
        store.put("radio_fav", fav)
        d["star"] = self.is_fav(s)
        if self.mode == "fav":
            self.reload()

    def menu(self, rows, pos):
        rows = [r for r in rows if r.get("s")]
        if not rows:
            return
        s = rows[0]["s"]
        rec = s["url"] in self.recs
        styled_menu(self, [
            ("play", _("Poslouchat"), lambda: self.activate(rows[0])),
            ("plus", _("Přidat do fronty"), lambda: self.pl.add([track(r["s"]) for r in rows])),
            ("star", _("Odebrat z oblíbených") if self.is_fav(s) else _("Přidat k oblíbeným"), lambda: self.star(rows[0])), None,
            ("stop", _("Zastavit nahrávání"), lambda: self.stop_rec(s["url"])) if rec else
            ("rec", _("Nahrávat do MP3"), [
                (None, _("Skladby zvlášť, dokud nezastavím"), lambda: self.record(s)),
                (None, _("Skladby zvlášť, 1 hodinu"), lambda: self.record(s, minutes=60)),
                (None, _("Skladby zvlášť, 3 hodiny"), lambda: self.record(s, minutes=180)),
                (None, _("Jeden soubor, dokud nezastavím"), lambda: self.record(s, split=False)),
                (None, _("Jeden soubor, 1 hodinu"), lambda: self.record(s, split=False, minutes=60))]), None,
            ("globe", _("Web stanice"), lambda: s.get("home", "").startswith("http") and webbrowser.open(s["home"]))]).exec(pos)

    def find(self, url):
        for s in self.data + store.get("radio_fav") + radio.builtin():
            if s["url"] == url:
                return s
        return None

    # --- nahrávání ---
    def record(self, s, split=True, minutes=0):
        if s["url"] in self.recs:
            return
        url = s["url"]

        def note(what, arg):        # volá se z vlákna nahrávání
            self.app.call.emit(lambda: self.on_note(url, s, what, arg))

        def job():
            logo = None
            if s.get("logo"):
                from .net import fetch
                from .widgets import safe_image
                try:
                    logo = fetch(s["logo"], timeout=6, limit=2_000_000)
                    if logo[:4] not in (b"\x89PNG",) and logo[:2] != b"\xff\xd8" or safe_image(logo, 400) is None:
                        logo = None
                except (OSError, ValueError):
                    pass
            return Recorder(s, split, minutes, notify=note, logo=logo)

        def ok(r):
            self.recs[url] = r
            self.app.toast(_("Nahrávám {n}. Klidně přitom poslouchejte něco jiného.").format(n=s["name"]))
            self.refresh_marks()
        workers.run(job, ok, lambda e: self.app.toast(_("Nahrávání se nepovedlo: {e}").format(e=e)))

    def on_note(self, url, s, what, arg):
        if what == "stopped":
            self.recs.pop(url, None)
            self.app.toast(_("Nahrávání {n} skončilo, uloženo souborů: {k}").format(n=s["name"], k=arg))
            self.refresh_marks()
        elif what == "error":
            self.app.toast(f"{s['name']}: {arg}")
        elif self.mode == "rec":
            self.show_recs()

    def refresh_marks(self):
        self.tick()
        self.app.update_rec()
        if self.mode == "rec":
            self.show_recs()
        else:
            for d in self.ls.m.rows:
                if d.get("s"):
                    d["right"] = self.row(d["s"])["right"]
            self.ls.viewport().update()

    def stop_rec(self, url):
        r = self.recs.get(url)
        if r:
            workers.run(r.stop)

    def stop_all(self):
        for u in list(self.recs):
            self.stop_rec(u)

    def show_recs(self):
        rows = []
        for u, r in self.recs.items():
            d = int(time.time() - r.t0)
            rows.append({"title": r.station["name"], "sub": r.title or _("čekám na název skladby…"), "tile": "rec", "key": u,
                         "s": r.station, "right": f"{d // 3600}:{d // 60 % 60:02d}:{d % 60:02d} · {r.bytes / 1e6:.1f} MB · "
                         + _("uloženo {n}").format(n=r.saved)})
        base = out_dir()
        files = []
        if os.path.isdir(base):
            for dp, dn, fn in os.walk(base):
                dn[:] = [x for x in dn if not x.startswith(".")]
                files += [os.path.join(dp, x) for x in fn if x.endswith(".mp3")]
        for p in sorted(files, key=os.path.getmtime, reverse=True)[:200]:
            rows.append({"title": os.path.basename(p)[:-4], "sub": os.path.basename(os.path.dirname(p)), "tile": "music",
                         "right": f"{os.path.getsize(p) / 1e6:.1f} MB", "file": p, "key": p})
        self.ls.empty = _("Pravým tlačítkem na stanici spustíte nahrávání do MP3. Skladby se rozdělí a dostanou značky ID3.")
        sc = self.ls.verticalScrollBar().value()
        self.ls.m.set(rows)
        self.ls.verticalScrollBar().setValue(sc)

    def tick(self):
        n = len(self.recs)
        self.stopall.setVisible(n > 0)
        self.rbar.setText(_("Nahrává se: {n}").format(n=", ".join(r.station["name"] for r in self.recs.values())) if n else "")
        if self.mode == "rec" and n and self.isVisible():
            for d in self.ls.m.rows[:n]:
                r = self.recs.get(d["key"])
                if r:
                    s = int(time.time() - r.t0)
                    d["right"] = (f"{s // 3600}:{s // 60 % 60:02d}:{s % 60:02d} · {r.bytes / 1e6:.1f} MB · "
                                  + _("uloženo {n}").format(n=r.saved))
            self.ls.viewport().update()

    def open_dir(self):
        d = out_dir()
        os.makedirs(d, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(d))

    def custom(self):
        d = QDialog(self)
        d.setWindowTitle(_("Vlastní stanice"))
        d.setMinimumWidth(460)
        v, f = QVBoxLayout(d), QFormLayout()
        n, u = QLineEdit(), QLineEdit()
        u.setPlaceholderText("https://…")
        f.addRow(_("Název"), n)
        f.addRow(_("Adresa proudu"), u)
        fav = QCheckBox(_("Uložit k oblíbeným"))
        fav.setChecked(True)
        v.addLayout(f)
        v.addWidget(fav)
        v.addLayout(Flow(None, button(_("Zrušit"), None, d.reject), button(_("Přidat"), "plus", d.accept, "Primary"), stretch=False))
        if d.exec() and u.text().strip().startswith(("http://", "https://")):
            s = dict.fromkeys(KEEP, "") | {"name": n.text().strip() or u.text().strip(), "url": u.text().strip(), "bitrate": 0}
            if fav.isChecked() and not self.is_fav(s):
                store.put("radio_fav", store.get("radio_fav") + [s])
            self.pl.play(track(s))
            self.tab("fav")
