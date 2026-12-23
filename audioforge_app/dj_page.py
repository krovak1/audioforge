"""DJ pult: dva gramofony, mixpult a výběr skladeb."""
import os
import time

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QKeySequence, QShortcut
from PyQt6.QtMultimedia import QMediaDevices
from PyQt6.QtWidgets import (QComboBox, QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton, QSizePolicy,
                             QVBoxLayout, QWidget)

from . import library, soundcloud, store, tags, theme, webdav, workers
from .djmix import Loaded, Mixer
from .djwidgets import COL, CUES, Fader, Knob, Platter, Wave
from .i18n import tr as _
from .recorder import out_dir, unique
from .tracktable import TrackTable
from .widgets import ClickSlider, button, fmt, label


class Elide(QLabel):
    """Text, který se do místa vejde zkrácený."""
    def __init__(self, obj=None):
        super().__init__()
        self.full = ""
        if obj:
            self.setObjectName(obj)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)

    def set(self, s):
        self.full = s
        self._fit()

    def _fit(self):
        self.setText(self.fontMetrics().elidedText(self.full, Qt.TextElideMode.ElideRight, self.width()))

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._fit()


class DeckPanel(QFrame):
    def __init__(self, page, deck, idx):
        super().__init__()
        self.page, self.d, self.i, self.busy = page, deck, idx, False
        self.setObjectName("Card")
        self.setAcceptDrops(True)
        v = QVBoxLayout(self)
        v.setContentsMargins(10, 8, 10, 9)
        v.setSpacing(6)
        h = QHBoxLayout()
        h.setSpacing(8)
        self.letter = label("AB"[idx], "H1")
        self.letter.setStyleSheet(f"color: {COL[idx]};")
        h.addWidget(self.letter)
        t = QVBoxLayout()
        t.setSpacing(0)
        self.title, self.artist = Elide("H3"), Elide("Muted")
        t.addWidget(self.title)
        t.addWidget(self.artist)
        h.addLayout(t, 1)
        b = QVBoxLayout()
        b.setSpacing(0)
        self.bpm, self.time = label("–", "H2"), label("", "Muted")
        for w in (self.bpm, self.time):
            w.setAlignment(Qt.AlignmentFlag.AlignRight)
            b.addWidget(w)
        h.addLayout(b)
        v.addLayout(h)

        m = QHBoxLayout()
        m.setSpacing(6)
        self.plat = Platter(deck, idx)
        self.plat.grabbed.connect(page.ensure)
        p = QVBoxLayout()
        p.setSpacing(3)
        self.plab = label("0,0 %", "Muted")
        self.plab.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.plab.setFixedWidth(52)
        self.pitch = Fader(8, -8, 0, _("Tempo (dvojklik = původní)"), center=True, col=COL[idx])
        self.pitch.changed.connect(self.set_pitch)
        self.rng = QPushButton("±8")
        self.rng.setObjectName("Pad")
        self.rng.setToolTip(_("Rozsah tempa"))
        self.rng.clicked.connect(self.next_range)
        p.addWidget(self.plab)
        p.addWidget(self.pitch, 1, Qt.AlignmentFlag.AlignHCenter)
        n = QHBoxLayout()
        n.setSpacing(3)
        for s, k in (("−", -.04), ("+", .04)):
            w = self.pad(s, _("Přibrzdit, dokud držíte") if k < 0 else _("Popohnat, dokud držíte"))
            w.pressed.connect(lambda k=k: setattr(deck, "bend", k))
            w.released.connect(lambda: setattr(deck, "bend", 0.0))
            n.addWidget(w)
        p.addLayout(n)
        p.addWidget(self.rng)
        sides = [self.plat, p]
        for x in sides if idx == 0 else sides[::-1]:
            m.addWidget(x, 1) if isinstance(x, QWidget) else m.addLayout(x)
        v.addLayout(m, 1)

        r = QHBoxLayout()
        r.setSpacing(5)
        self.cue = self.pad("CUE", _("Cue: za hraní zpět na značku, v klidu značku nastaví. Držením posloucháte."), 34)
        self.cue.pressed.connect(lambda: (page.ensure(), deck.cue_press()))
        self.cue.released.connect(deck.cue_release)
        self.play = self.pad("▶", _("Přehrát / zastavit"), 34)
        self.play.clicked.connect(self.toggle)
        self.sync = self.pad("SYNC", _("Srovnat tempo a rytmus podle druhého decku"), 34)
        self.sync.clicked.connect(self.do_sync)
        self.key = self.pad("♪", _("Zámek tóniny: tempo se mění beze změny výšky"), 34)
        self.key.clicked.connect(lambda: setattr(deck, "key", not deck.key))
        for w, s in ((self.cue, 3), (self.play, 4), (self.sync, 3), (self.key, 1)):
            r.addWidget(w, s)
        v.addLayout(r)

        g = QGridLayout()
        g.setSpacing(4)
        self.hot = []
        for i in range(8):
            w = self.pad(str(i + 1), _("Cue bod: klik nastaví nebo skočí, pravý klik smaže"))
            w.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            w.customContextMenuRequested.connect(lambda _p, i=i: deck.hot_cue(i, clear=True))
            w.pressed.connect(lambda i=i: (page.ensure(), deck.hot_cue(i)))
            g.addWidget(w, 0, i)
            self.hot.append(w)
        v.addLayout(g)

        lp = QHBoxLayout()
        lp.setSpacing(4)
        self.beats = 4
        self.half, self.lb, self.dbl = self.pad("½", _("Smyčka na polovinu")), self.pad("", _("Zapnout smyčku")), self.pad("×2", _("Smyčka na dvojnásobek"))
        self.half.clicked.connect(lambda: self.loop_size(.5))
        self.dbl.clicked.connect(lambda: self.loop_size(2))
        self.lb.clicked.connect(self.do_loop)
        self.quant = self.pad("Q", _("Kvantizace: cue a smyčky skáčou přesně na dobu"))
        self.quant.clicked.connect(lambda: setattr(deck, "quant", not deck.quant))
        for w, s in ((self.half, 1), (self.lb, 3), (self.dbl, 1), (self.quant, 1)):
            lp.addWidget(w, s)
        v.addLayout(lp)

        fx = QHBoxLayout()
        fx.setSpacing(4)
        self.fx = {}
        for k, s in (("echo", "ECHO"), ("flanger", "FLANGER"), ("gate", "GATE")):
            w = self.pad(s, {"echo": _("Ozvěna do rytmu"), "flanger": _("Flanger"), "gate": _("Rytmické sekání")}[k])
            w.clicked.connect(lambda _c=False, k=k: self.do_fx(k))
            fx.addWidget(w, 2)
            self.fx[k] = w
        amt = ClickSlider(0, 100, 50, _("Síla efektu"))
        amt.setMinimumWidth(40)
        amt.valueChanged.connect(lambda x: setattr(deck, "fx_amt", x / 100))
        fx.addWidget(amt, 2)
        v.addLayout(fx)

    def pad(self, text, tip, h=26):
        b = QPushButton(text)
        b.setObjectName("Pad")
        b.setToolTip(tip)
        b.setAccessibleName(tip)
        b.setMinimumWidth(20)
        b.setFixedHeight(h)
        b.setCursor(Qt.CursorShape.PointingHandCursor)
        b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        b.on = None
        return b

    def light(self, b, col):
        """Rozsvítí tlačítko barvou, None = zhasnuté."""
        if b.on != (col, theme.T["surface2"]):
            b.on = (col, theme.T["surface2"])
            b.setStyleSheet(f"background: {col}; color: {'#ffffff' if theme.contrast('#ffffff', col) > 2.2 else '#0b0f14'}; "
                            f"border-color: {col};" if col else "")

    # --- akce ---
    def toggle(self):
        if self.d.pcm is None:
            return self.page.load_selected(self.i)
        self.page.ensure()
        self.d.toggle()
        if self.d.playing and self.d.synced:
            self.page.mix.align(self.d)
        return None

    def do_sync(self):
        m, d = self.page.mix, self.d
        if not d.synced and not m.can_sync(d):
            self.page.app.toast(_("Sync potřebuje v obou decích skladbu se zjištěným tempem."))
            return
        m.sync(d, not d.synced)

    def set_pitch(self, v):
        self.d.synced = False
        self.d.pitch = 1 + v / 100

    def next_range(self):
        r = {8: 16, 16: 50, 50: 8}[int(abs(self.pitch.lo))]
        self.pitch.lo, self.pitch.hi = r, -r
        self.rng.setText(f"±{r}")
        self.pitch.set((self.d.pitch - 1) * 100, emit=False)

    def do_loop(self):
        d = self.d
        if d.loop_on:
            d.loop_on = False
        elif d.pcm is not None:
            self.page.ensure()
            d.set_loop(self.beats)

    def loop_size(self, k):
        n = self.beats * k
        if 1 / 16 <= n <= 64:
            self.beats = n
            if self.d.loop_on:
                self.d.resize_loop(k)

    def do_fx(self, k):
        d = self.d
        d.fx, d.fx_on = k, not (d.fx_on and d.fx == k)

    def dragEnterEvent(self, e):
        if isinstance(e.source(), TrackTable) or e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        if isinstance(e.source(), TrackTable):
            ts = e.source().selected()
        else:
            ts = [tags.read(u.toLocalFile()) for u in e.mimeData().urls() if tags.is_audio(u.toLocalFile())][:1]
        e.setDropAction(Qt.DropAction.CopyAction)
        e.accept()
        if ts:
            self.page.load(self.i, ts[0])

    # --- zobrazení ---
    def step(self):
        d = self.d
        t = d.track
        self.title.set(_("Načítám…") if self.busy else (t.title or t.label()) if t else _("Přetáhněte sem skladbu"))
        self.artist.set(t.artist if t else "")
        self.bpm.setText(f"{d.bpm_now():.1f}" if d.bpm else "–")
        L = d.length()
        k = d.ana.get("key") or ""
        self.time.setText(f"{k}  −{fmt((L - d.secs()) / max(.1, d.pitch))}" if L else "")
        v = (d.pitch - 1) * 100
        self.plab.setText(f"{v:+.1f} %")
        if abs(self.pitch.v - v) > .005 and not self.pitch.underMouse() or d.synced:
            self.pitch.set(v, emit=False)
        self.plat.state(d.secs(), L, d.playing)
        blink = int(time.monotonic() * 3) % 2
        self.light(self.play, "#22c55e" if d.playing else None)
        self.play.setText("❚❚" if d.playing else "▶")
        self.light(self.cue, "#ffb020" if d.pcm is not None and not d.playing and (abs(d.pos - d.cue) < d.rate * .02 or blink) else None)
        self.light(self.sync, COL[self.i] if d.synced else None)
        self.light(self.key, "#a855f7" if d.key else None)
        self.light(self.quant, "#64748b" if d.quant else None)
        self.light(self.lb, "#22c55e" if d.loop_on else None)
        n = self.beats
        self.lb.setText(_("SMYČKA") + " " + (str(int(n)) if n >= 1 else f"1/{int(1 / n)}"))
        for i, b in enumerate(self.hot):
            self.light(b, CUES[i] if d.hot[i] is not None else None)
        for k, b in self.fx.items():
            self.light(b, "#0ea5e9" if d.fx_on and d.fx == k else None)


class DjConsole(QWidget):
    def __init__(self, app):
        super().__init__()
        self.app, self.pl = app, app.pl
        self.mix = Mixer(self.pl.engine.rate)
        c = store.get("dj")
        self.mix.sharp = c["sharp"]
        self.active = False
        v = QVBoxLayout(self)
        v.setContentsMargins(16, 12, 16, 12)
        v.setSpacing(7)
        h = QHBoxLayout()
        h.setSpacing(8)
        h.addWidget(label(_("DJ pult"), "H2"))
        self.rec = button(_("Nahrát set"), "rec", self.toggle_rec, tip=_("Uloží, co mixujete, do MP3"))
        h.addWidget(self.rec)
        self.rect = label("", "Muted")
        h.addWidget(self.rect)
        h.addStretch()
        h.addWidget(label(_("Sluchátka"), "Muted"))
        self.ph = QComboBox()
        self.ph.setMinimumWidth(90)
        self.ph.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.ph.setMaximumWidth(230)
        self.ph.setToolTip(_("Druhý zvukový výstup pro poslech předem (tlačítka se sluchátky v mixpultu)"))
        self.ph.activated.connect(lambda _i: self.set_phones())
        h.addWidget(self.ph)
        self.curve = QComboBox()
        self.curve.addItem(_("Ostrý crossfader"), True)
        self.curve.addItem(_("Plynulý crossfader"), False)
        self.curve.setCurrentIndex(0 if c["sharp"] else 1)
        self.curve.activated.connect(lambda _i: self.set_curve())
        h.addWidget(self.curve)
        v.addLayout(h)
        self.waves = []
        for i, d in enumerate(self.mix.decks):
            w = [Wave(d, i), Wave(d, i, True)]
            for x in w if i == 0 else w[::-1]:
                x.grabbed.connect(self.ensure)
                v.addWidget(x)
            self.waves += w
        self.panels = [DeckPanel(self, d, i) for i, d in enumerate(self.mix.decks)]
        m = QHBoxLayout()
        m.setSpacing(8)
        m.addWidget(self.panels[0], 5)
        m.addWidget(self._mixer(), 3)
        m.addWidget(self.panels[1], 5)
        v.addLayout(m, 3)
        b = QHBoxLayout()
        b.setSpacing(7)
        self.srcbox = QComboBox()
        self.srcbox.addItem(_("Playlist"), "list")
        self.srcbox.addItem(_("Knihovna"), "lib")
        self.srcbox.activated.connect(lambda _i: self.refresh())
        self.q = QLineEdit()
        self.q.setPlaceholderText(_("Hledat skladbu"))
        self.q.setClearButtonEnabled(True)
        self.q.textChanged.connect(lambda _s: self.refresh())
        b.addWidget(button("A", "plus", lambda: self.load_selected(0), tip=_("Vybranou skladbu do decku A")))
        b.addWidget(button("B", "plus", lambda: self.load_selected(1), tip=_("Vybranou skladbu do decku B")))
        b.addWidget(self.srcbox)
        b.addWidget(self.q, 1)
        self.anab = button(_("Zjistit tempo"), "disc", self.analyze_all)
        b.addWidget(self.anab)
        v.addLayout(b)
        self.table = TrackTable(["title", "artist", "bpm", "key", "duration"])
        self.table.m.info = self.pl.dj_info
        self.table.setMinimumHeight(74)
        self.table.verticalHeader().setDefaultSectionSize(28)
        self.table.empty = _("Přidejte hudbu do playlistu nebo přepněte na knihovnu.")
        self.table.play.connect(self.load_free)
        v.addWidget(self.table, 2)
        self.pl.listChanged.connect(self.refresh)
        self.pl.analysis.connect(lambda _t: self.table.viewport().update())
        self.pl.engine.djChanged.connect(self.on_mode)
        self.md = QMediaDevices(self)
        self.md.audioOutputsChanged.connect(self.devices)
        self.devices()
        self._keys()

    def _mixer(self):
        f = QFrame()
        f.setObjectName("Card")
        v = QVBoxLayout(f)
        v.setContentsMargins(8, 8, 8, 6)
        v.setSpacing(3)
        g = QGridLayout()
        g.setHorizontalSpacing(4)
        g.setVerticalSpacing(1)
        self.knobs = []
        for i, d in enumerate(self.mix.decks):
            rows = [("GAIN", "trim", -12, 12, _("Zesílení decku")), (_("VÝŠKY"), "high", -40, 6, _("Výšky")),
                    (_("STŘEDY"), "mid", -40, 6, _("Středy")), (_("BASY"), "low", -40, 6, _("Basy")),
                    ("FILTR", "sweep", -1, 1, _("Filtr: vlevo tlumí výšky, vpravo basy"))]
            for r, (n, a, lo, hi, tip) in enumerate(rows):
                k = Knob(n, lo, hi, 0.0, COL[i], tip)
                k.changed.connect(lambda x, d=d, a=a: setattr(d, a, x))
                g.addWidget(k, r, i * 2)
                self.knobs.append(k)
        self.pfl = []
        for i, d in enumerate(self.mix.decks):
            w = QVBoxLayout()
            fd = Fader(0, 1, 1, _("Hlasitost decku {n}").format(n="AB"[i]), col=COL[i], vu=lambda d=d: d.peak * d.fader)
            fd.changed.connect(lambda x, d=d: setattr(d, "fader", x))
            w.addWidget(fd, 1)
            b = QPushButton("🎧")
            b.setObjectName("Pad")
            b.setFixedHeight(24)
            b.setToolTip(_("Poslech decku ve sluchátkách"))
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            b.clicked.connect(lambda _c=False, d=d: setattr(d, "pfl", not d.pfl))
            b.on = None
            w.addWidget(b)
            self.pfl.append(b)
            g.addLayout(w, 0, 1 + i * 2, 5, 1)
            setattr(self, "fader" + "ab"[i], fd)
        for c in range(4):
            g.setColumnStretch(c, 1)
        v.addLayout(g, 1)
        x = QHBoxLayout()
        x.setSpacing(2)
        self.cross = Fader(0, 1, .5, _("Crossfader"), horizontal=True, center=True)
        self.cross.changed.connect(lambda q: setattr(self.mix, "cross", q))
        x.addWidget(self.cross, 1)
        v.addLayout(x)
        f.setMinimumWidth(196)
        f.setMaximumWidth(300)
        return f

    def _keys(self):
        a, b = self.panels

        def key(k, fn):
            s = QShortcut(QKeySequence(k), self)
            s.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            s.setAutoRepeat(False)
            s.activated.connect(lambda: None if self.q.hasFocus() else fn())
        for k, fn in (("Q", lambda: self.tap(a)), ("W", a.toggle), ("E", a.do_sync), ("I", lambda: self.tap(b)), ("O", b.toggle),
                      ("P", b.do_sync), (",", lambda: self.cross.set(self.cross.v - .1)), (".", lambda: self.cross.set(self.cross.v + .1))):
            key(k, fn)
        for i in range(4):
            key(str(i + 1), lambda i=i: (self.ensure(), a.d.hot_cue(i)))
            key(str((7 + i) % 10), lambda i=i: (self.ensure(), b.d.hot_cue(i)))

    def tap(self, p):
        self.ensure()
        p.d.cue_press()
        p.d.cue_release()

    # --- zvukový režim ---
    def ensure(self):
        """První dotek pultu převezme zvuk od běžného přehrávače."""
        if not self.active:
            self.active = True
            self.pl.console = self.mix
            self.pl.token += 1
            self.pl.engine.set_dj(self.mix)
            self.set_phones()

    def on_mode(self, on):
        if not on and self.active:
            self.active, self.pl.console = False, None
            for d in self.mix.decks:
                d.playing, d.vel, d.scratch = False, 0.0, None
            if self.mix.rec:
                self.toggle_rec()

    def devices(self):
        cur = store.get("dj")["phones"]
        self.ph.clear()
        self.ph.addItem(_("Vypnuto"), "")
        for d in QMediaDevices.audioOutputs():
            self.ph.addItem(d.description(), bytes(d.id()).decode("utf-8", "replace"))
        self.ph.setCurrentIndex(max(0, self.ph.findData(cur)))

    def set_phones(self):
        store.get("dj")["phones"] = self.ph.currentData()
        store.save()
        self.pl.engine.set_phones(self.ph.currentData())

    def set_curve(self):
        self.mix.sharp = store.get("dj")["sharp"] = self.curve.currentData()
        store.save()

    # --- skladby ---
    def shown(self):
        self.refresh()

    def refresh(self):
        if not self.isVisible():
            return
        q = self.q.text()
        if self.srcbox.currentData() == "lib":
            workers.run(lambda: library.tracks(q)[:3000], lambda r: self.srcbox.currentData() == "lib" and self.q.text() == q and self.table.set(r))
        else:
            w = library.fold(q).split()
            self.table.set([t for t in self.pl.items if not t.live and all(x in library.fold(t.label()) for x in w)])

    def analyze_all(self):
        ts = [t for t in self.table.m.rows if t.kind == "file" and t.path not in self.pl.dj_info][:300]
        left = [len(ts)]
        self.app.toast(_("Zjišťuju tempo a tóninu skladeb…") if ts else _("Tempo všech skladeb už je zjištěné."))

        def one(_d=None):
            left[0] -= 1
            if left[0] == 0:
                self.app.toast(_("Tempo je zjištěné: {n}").format(n=len(ts)))
        for t in ts:
            self.pl.analyze(t, one, one)

    def load_free(self, t):
        """Dvojklik: do decku, který zrovna nehraje."""
        a, b = self.mix.decks
        self.load(0 if a.pcm is None else 1 if b.pcm is None or a.playing else 0, t)

    def load_selected(self, i):
        s = self.table.selected() or self.table.m.rows[:1]
        if s:
            self.load(i, s[0])

    def load(self, i, t):
        d, p = self.mix.decks[i], self.panels[i]
        if t.live:
            return self.app.toast(_("Živé rádio do gramofonu nejde."))
        if d.playing:
            return self.app.toast(_("Deck {n} zrovna hraje, nejdřív ho zastavte.").format(n="AB"[i]))
        if p.busy:
            return None
        p.busy = True

        def job():
            src = t.path
            if t.kind == "dav":
                src = webdav.local_url(t.path)
            elif t.kind == "sc":
                src = soundcloud.resolve(t.path)[0]
            try:
                cov = tags.cover(t.path) if t.kind == "file" else webdav.read_tags(t.path)[1] if t.kind == "dav" else None
            except Exception:  # noqa: BLE001
                cov = None
            return Loaded(t, src, self.mix.rate), cov

        def ok(r):
            p.busy = False
            ld, cov = r
            d.load(ld)
            if ld.ana.get("dur"):
                self.pl.dj_info[t.path] = ld.ana
            d.synced, d.pitch = False, 1.0
            p.plat.set_cover(cov)
            o = self.mix.other(d)
            if o.playing and self.mix.can_sync(d):      # nová skladba se rovnou srovná s tou, co hraje
                self.mix.sync(d)
            self.table.viewport().update()

        def bad(e):
            p.busy = False
            self.app.toast(_("Nejde přehrát: {t}").format(t=t.label()) + f"\n{str(e)[-160:]}")
        workers.run(job, ok, bad, pool="deck")
        return None

    # --- záznam ---
    def toggle_rec(self):
        if self.mix.rec:
            p = self.mix.stop_record()
            self.app.toast(_("Set je uložený: {p}").format(p=p) if p else _("Záznam se nepovedlo uložit."))
        else:
            d = out_dir()
            os.makedirs(d, exist_ok=True)
            self.ensure()
            self.mix.record(unique(os.path.join(d, time.strftime("DJ set %Y-%m-%d %H.%M.mp3"))))
        self.rec.setText(" " + (_("Uložit set") if self.mix.rec else _("Nahrát set")))

    def step(self):
        for p in self.panels:
            p.step()
        for w in self.waves:
            w.update()
        for f in (self.fadera, self.faderb):
            f.update()
        for b, d in zip(self.pfl, self.mix.decks):
            self.panels[0].light(b, "#0ea5e9" if d.pfl else None)
        r = self.mix.rec
        self.rect.setText("● " + fmt(r.frames / r.rate) if r else "")
