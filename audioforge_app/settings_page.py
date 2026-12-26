"""Nastavení a informace o aplikaci."""
import datetime
import os
import webbrowser

from PyQt6.QtMultimedia import QMediaDevices
from PyQt6.QtWidgets import (QCheckBox, QComboBox, QFormLayout, QHBoxLayout, QMessageBox, QScrollArea, QVBoxLayout,
                             QWidget)

from . import history, home, shared_settings, store, theme, webdav, workers
from .dialogs import KeyDialog
from .config import CHANNEL, REPO, VERSION
from .i18n import tr as _
from .pages import Page
from .recorder import out_dir
from .widgets import Flow, button, card, label

KEYS = [("Z  X  C  V  B", "Předchozí, přehrát, pauza, stop, další (jako ve Winampu)"), ("Mezerník", "Přehrát nebo pozastavit"),
        ("← →", "Přetočit o 5 sekund"), ("+ −", "Hlasitost"), ("J", "Skočit na skladbu"), ("L", "Otevřít soubory"),
        ("S / R", "Náhodně / opakovat"), ("M", "Mixnout teď"), ("Q W E / I O P", "DJ pult: cue, přehrát, sync decku A / B"), ("T", "Text skladby"), ("F11", "Vizualizace na celou obrazovku"), ("Ctrl+W", "Klasické okno")]


class SettingsPage(Page):
    def __init__(self, app):
        super().__init__(app, _("Nastavení"))
        sc = QScrollArea()
        sc.setWidgetResizable(True)
        body = QWidget()
        sc.setWidget(body)
        self.v.addWidget(sc, 1)
        v = QVBoxLayout(body)
        v.setContentsMargins(0, 0, 8, 0)
        v.setSpacing(12)

        def box(title):
            b = QVBoxLayout()
            b.setContentsMargins(20, 15, 20, 15)
            b.setSpacing(10)
            b.addWidget(label(title, "H2"))
            v.addWidget(card(b))
            return b

        def check(b, text, key, fn=None):
            c = QCheckBox(text)
            c.setChecked(store.get(key))
            c.toggled.connect(lambda x: (store.put(key, x), fn and fn()))
            b.addWidget(c)
            self.checks.append((c, key))
            return c
        self.checks = []
        b = box(_("Zvuk"))
        self.dev = QComboBox()
        self.dev.setMinimumWidth(320)
        self.dev.activated.connect(lambda _i: (store.put("device", self.dev.currentData()),
                                               self.pl.engine.set_device(self.dev.currentData())))
        self.md = QMediaDevices(self)
        self.md.audioOutputsChanged.connect(self.devices)
        f = QFormLayout()
        f.addRow(_("Výstup"), self.dev)
        b.addLayout(f)
        self.devices()
        b = box(_("Vzhled a chování"))
        self.lang = QComboBox()
        for k, n in (("auto", _("Podle systému")), ("cs", "Čeština"), ("en", "English")):
            self.lang.addItem(n, k)
        self.lang.setCurrentIndex(max(0, self.lang.findData(store.get("lang"))))
        self.lang.activated.connect(lambda _i: (store.put("lang", self.lang.currentData()),
                                                app.toast(_("Jazyk se změní po novém spuštění."))))
        self.scale = QComboBox()
        for n in (1, 2, 3, 4):
            self.scale.addItem(f"{n}×", n)
        self.scale.setCurrentIndex(max(0, self.scale.findData(store.get("classic_scale"))))
        self.scale.activated.connect(lambda _i: (store.put("classic_scale", self.scale.currentData()), app.classic.relayout()))
        f = QFormLayout()
        f.setVerticalSpacing(8)
        f.addRow(_("Jazyk"), self.lang)
        f.addRow(_("Velikost klasického okna"), self.scale)
        b.addLayout(f)
        check(b, _("Vyhlazovat pixelové skiny Winampu"), "classic_smooth", lambda: app.classic.update())
        check(b, _("Ikona v oznamovací oblasti"), "tray", app.apply_tray)
        check(b, _("Zavřením okna jen schovat do oznamovací oblasti"), "close_to_tray")
        check(b, _("Oznámit novou skladbu, když je okno schované"), "notify")
        check(b, _("Po spuštění pokračovat tam, kde jsem skončil"), "resume")
        check(b, _("Po konci playlistu hrát dál: další Daily Mix, nebo podobnou hudbu"), "go_on", self.pl._fill)
        check(b, _("Stahovat loga rádií"), "radio_logos")
        b = box(_("Texty skladeb"))
        check(b, _("Hledat texty na internetu (LRCLIB)"), "lyrics_net")
        b.addWidget(label(_("Nejdřív se použije soubor .lrc vedle skladby a text ve značkách. Do databáze se posílá jen interpret, "
                            "název, album a délka."), "Muted", True))
        b = box(_("Domů"))
        self.home_from = QComboBox()
        for k, n in home.FROM:
            self.home_from.addItem(_(n), k)
        self.home_from.setCurrentIndex(max(0, self.home_from.findData(store.get("home_from"))))
        self.home_from.activated.connect(lambda _i: self.pick_from(self.home_from.currentData()))
        f = QFormLayout()
        f.addRow(_("Domů vybírá hudbu"), self.home_from)
        b.addLayout(f)
        b.addWidget(label(_("Složky z cloudu přidáte do knihovny na kartě Cloud. Skladba, která je v počítači i v cloudu, se ukáže jen jednou, a to z místa, které má přednost."), "Muted", True))
        b = box("SoundCloud")
        self.sc_where, self.sc_linked = label("", "Muted", True), False
        b.addWidget(label(_("Kam se ukládá hudba stažená ze SoundCloudu:")))
        b.addWidget(self.sc_where)
        self.sc_btn = button(_("Změnit složku"), "folder", lambda: self.app.pages["sc"].choose(self.sc_btn))
        b.addLayout(Flow(self.sc_btn, None, stretch=False))
        b = box(_("Synchronizace mezi počítačem a mobilem"))
        b.addWidget(label(_("Ve složce Databáze/audioforge ve vašem cloudu (na OneDrivu Aplikace/AudioForge) jsou společné playlisty, oblíbené, Daily Mixy, historie poslechu pro Best of a místo, kde jste skončili. "
                            "Společné je i nastavení: řady a velikost obrázků na kartě Domů, filtr ID3 tagů, hraní po konci playlistu, hledání textů a oblíbená rádia. "
                            "Ostatní nastavení se tam zálohuje zvlášť pro počítač a zvlášť pro mobil. Hesla ani přihlášení se nikam neukládají."), "Muted", True))
        self.hist = QComboBox()
        self.hist.setMinimumWidth(320)
        self.hist.activated.connect(lambda _i: self.pick_history())
        f = QFormLayout()
        f.addRow(_("Ukládat do"), self.hist)
        b.addLayout(f)
        self.hist_status = label("", "Muted", True)
        self.hist_btn = button(_("Sladit teď"), "update", self.sync_history)
        self.back_btn = button(_("Obnovit nastavení ze zálohy"), "restore", self.restore)
        b.addLayout(Flow(self.hist_btn, self.back_btn, stretch=False))
        b.addWidget(self.hist_status)
        self.others = label("", "Muted", True)
        b.addWidget(self.others)
        self.fill_history()
        b = box(_("Rozpoznávání hudby"))
        au = QCheckBox(_("Po načtení knihovny samo doplnit značky skladbám, které je nemají"))
        au.setChecked(store.get("acoustid")["auto"])
        au.toggled.connect(lambda x: (store.get("acoustid").update(auto=x), store.save()))
        b.addWidget(au)
        b.addWidget(label(_("Zapíší se jen jisté shody (nad 90 %) a jen tam, kde interpret nebo název chybí."), "Muted", True))
        b.addLayout(Flow(button(_("Klíče AcoustID"), "settings", lambda: KeyDialog(self).exec())))
        b = box(_("Nahrávání rádia"))
        self.dir = label(out_dir(), "Muted", True)
        b.addWidget(self.dir)
        b.addLayout(Flow(button(_("Změnit složku"), "folder", self.pick_dir)))
        b.addWidget(label(_("Nahrávky si dělejte jen pro vlastní potřebu."), "Muted", True))
        b = box(_("Klávesové zkratky"))
        f = QFormLayout()
        f.setVerticalSpacing(6)
        f.setHorizontalSpacing(24)
        for k, t in KEYS:
            f.addRow(label(_(k), "H3"), label(_(t), "Muted"))
        b.addLayout(f)
        a = QHBoxLayout()
        a.setContentsMargins(20, 16, 20, 16)
        a.setSpacing(16)
        lg = label("")
        lg.setPixmap(theme.app_pixmap(64))
        a.addWidget(lg)
        t = QVBoxLayout()
        t.addWidget(label(f"AudioForge {VERSION} {CHANNEL}".strip(), "H2"))
        t.addWidget(label(_("Přehrávač hudby a rádií pro Linux a Windows. Marek Chromý, GPL-3.0."), "Muted", True))
        t.addWidget(label(_("Stanice: radio-browser.info · Texty: LRCLIB · Značky: MusicBrainz, AcoustID · Zvuk: ffmpeg · SoundCloud: yt-dlp"), "Muted", True))
        a.addLayout(t, 1)
        a.addWidget(button("GitHub", "external", lambda: webbrowser.open(f"https://github.com/{REPO}")))
        v.addWidget(card(a))
        v.addStretch()

    def refresh(self):
        """Hodnoty, které se mohly změnit odjinud."""
        for c, k in self.checks:
            c.blockSignals(True)
            c.setChecked(store.get(k))
            c.blockSignals(False)
        for b, k in ((self.lang, "lang"), (self.scale, "classic_scale"), (self.home_from, "home_from")):
            b.setCurrentIndex(max(0, b.findData(store.get(k))))
        self.dir.setText(out_dir())
        self.show_devices()

    def show_devices(self):
        """Ostatní zařízení a kdy na nich naposledy něco přibylo."""
        l = shared_settings.devices() if history.target() else []
        self.back_btn.setVisible(bool(l) and shared_settings.backup() is not None)
        self.others.setVisible(bool(l))
        self.others.setText("\n".join(f"{n} · {'Android' if t == 'android' else _('počítač')}" + (" · " + datetime.datetime.fromtimestamp(ts / 1000).strftime("%d.%m.%Y %H:%M") if ts else "")
                                      for n, t, ts in l[:8]))

    def restore(self):
        o = shared_settings.backup()
        if o is None or QMessageBox.question(self, _("Obnovit nastavení"), _("Převzít vzhled, ekvalizér, složky knihovny a další nastavení, které uložil počítač „{n}“? Současné nastavení se přepíše.").format(
                n=o.get("device") or "PC")) != QMessageBox.StandardButton.Yes:
            return
        workers.run(shared_settings.restore, lambda _r: self.pl.took_settings(), self.history_failed, pool="history")

    def shown(self):
        self.refresh()
        self.fill_history()
        sc = self.app.pages["sc"]
        if not self.sc_linked:
            self.sc_linked = True
            sc.where.connect(self.sc_where.setText)
        sc.show_dest()

    def fill_history(self):
        self.hist.clear()
        for c in store.get("clouds"):
            self.hist.addItem(f"{c['name']} ({c['user']})" if c["user"] else c["name"], c["id"])
        self.hist.addItem(_("Jen v tomto počítači"), history.OFF)
        at = history.target()
        self.hist.setCurrentIndex(self.hist.findData(at["id"] if at else history.OFF))
        self.hist_btn.setEnabled(at is not None)

    def pick_history(self):
        cid = self.hist.currentData()
        acc = webdav.account(cid)
        if acc is not None and acc.get("type") == "onedrive" and not acc.get("write"):
            from . import onedrive          # jednou povolit vlastní složku aplikace
            self.hist_status.setText(_("Dokončete přihlášení v prohlížeči…"))
            workers.run(lambda: onedrive.connect(lambda u: self.app.call.emit(lambda: webbrowser.open(u)), old=acc),
                        lambda _a: self.use_history(cid), self.history_failed, pool="login")
        else:
            self.use_history(cid)

    def use_history(self, cid):
        store.put("hist_acc", cid)
        self.fill_history()
        self.sync_history()

    def pick_from(self, k):
        store.put("home_from", k)
        try:
            os.remove(os.path.join(store.data_dir(), "daily.json"))     # mixy se složí z nového výběru
        except OSError:
            pass
        self.app.pages["home"].dirty()
        if self.app.pages["lib"].loaded:
            self.app.pages["lib"].reload()

    def history_failed(self, e):
        self.fill_history()
        m = str(e)
        self.hist_status.setText(_("Přihlášení ke cloudu selhalo, připojte účet znovu.") if m == "auth" else "" if m == "cancel" else _("Synchronizace se nepovedla: {e}").format(e=m))

    def sync_history(self):
        self.hist_status.setText(_("Synchronizuji…"))
        self.pl.sync_history(True, self.synced, self.history_failed)

    def synced(self, r):
        self.hist_status.setText(_("Synchronizováno, zařízení: {n}").format(n=1 + len(shared_settings.devices())) if history.target() else "")
        self.show_devices()

    def devices(self):
        self.dev.clear()
        self.dev.addItem(_("Výchozí zařízení systému"), "")
        for d in QMediaDevices.audioOutputs():
            self.dev.addItem(d.description(), bytes(d.id()).decode("utf-8", "replace"))
        self.dev.setCurrentIndex(max(0, self.dev.findData(store.get("device"))))
        if store.get("device") and self.dev.currentIndex() == 0:
            self.pl.engine.set_device(store.get("device"))      # vybrané zařízení zmizelo, engine přejde na výchozí

    def pick_dir(self):
        from PyQt6.QtWidgets import QFileDialog as F
        d = F.getExistingDirectory(self, _("Složka s nahrávkami"), out_dir())
        if d:
            store.put("record_dir", d)
            self.dir.setText(d)
