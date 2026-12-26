"""Přehrávač: fronta skladeb, náhodné pořadí, opakování, Auto DJ, Last.fm. Bez oken."""
import os
import random
import time

from PyQt6.QtCore import QObject, QTimer, pyqtSignal

from . import autodj, history, home, lastfm, library, playlistio, radio, share, shared_settings, soundcloud, store, tags, webdav, workers
from .engine import Engine, Plan, Source
from .i18n import tr as _
from .streams import ffmpeg, split_title
from .tags import Track


class Player(QObject):
    changed = pyqtSignal()              # jiná skladba nebo její údaje
    stateChanged = pyqtSignal(str)
    listChanged = pyqtSignal()
    analysis = pyqtSignal(object)       # hotový rozbor skladby pro Auto DJ
    loved = pyqtSignal(bool)
    savedChanged = pyqtSignal(str)      # přibyl, změnil se nebo zmizel uložený playlist
    favs = pyqtSignal()                 # změnil se seznam oblíbených
    toast = pyqtSignal(str)
    lastfmChanged = pyqtSignal()
    mixing = pyqtSignal(bool)
    settingsChanged = pyqtSignal(object)    # množina toho, co se v nastavení převzalo odjinud
    historyChanged = pyqtSignal(bool)   # True: přišlo něco z jiného zařízení
    listsChanged = pyqtSignal()         # synchronizace změnila uložené playlisty

    def __init__(self):
        super().__init__()
        c = store.cfg()
        self.items, self.current, self.state = [], None, "stopped"
        self.next_track, self.token, self.ptoken = None, 0, 0
        self.history, self.errors = [], 0
        self.resume_at, self.pushed, self.pulled = 0.0, 0.0, -99.0     # místo převzaté z jiného zařízení, poslední odeslání a stažení
        self.active = False                     # opravdu se tu hrálo, takže místo přehrávání patří do cloudu
        self.heard, self.noted = 0.0, None      # skutečná doba poslechu a co z ní už je v historii
        self.dry = None                         # fronta, ke které už není co přidat
        self.flow, self.filling = False, False  # Proud: fronta se sama prodlužuje
        self.cover, self.dj, self.dj_info = None, False, {}
        self.info, self.live = {}, ("", "")
        self.is_loved = False
        self.fav_t = QTimer(self)               # srdíčka se do cloudu pošlou chvíli po posledním klepnutí
        self.fav_t.setSingleShot(True)
        self.fav_t.timeout.connect(lambda: self.sync_history(True))
        self.listsChanged.connect(self.fav_changed)
        store.watch = self.shared_changed
        self.dj_from = self.dj_start = 0.0      # odkud v Auto DJ hraje aktuální a začne další skladba
        self.console = None                     # DJ pult, když zrovna ovládá zvuk
        self.engine = e = Engine(c["volume"] / 100, c["device"])
        e.balance = c["balance"] / 100
        e.state.connect(self._state)
        e.advanced.connect(self._advanced)
        e.ended.connect(self._ended)
        e.failed.connect(self._failed)
        e.wantNext.connect(self._want)
        e.title.connect(self._radio_title)
        e.info.connect(self._stream_info)
        e.mixing.connect(self.mixing)
        self.apply_eq()
        self.scrob = lastfm.Scrobbler()
        self._last = (time.monotonic(), 0.0)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._second)
        self.timer.start(1000)

    # --- fronta ---
    def index(self, t=None):
        t = t or self.current
        return next((i for i, x in enumerate(self.items) if x is t), -1)

    def add(self, tracks, play=False, at=None):
        tracks = list(tracks)
        if not tracks:
            return
        at = len(self.items) if at is None else at
        self.items[at:at] = tracks
        self.listChanged.emit()
        self.fill_tags(tracks)
        if play:
            self.play(tracks[0])
        else:
            self.reprepare()

    def set_flow(self, on):
        self.flow = on
        store.put("flow", on, False)

    def play_flow(self):
        """Pustí Proud. Když už hraje, jen přepne pauzu."""
        if self.flow and self.current is not None and self.index() >= 0:
            return self.toggle()

        def ok(ts):
            if ts:
                self.replace(ts, start=ts[0])
                self.set_flow(True)
                self.changed.emit()
            else:
                self.toast.emit(_("Proud potřebuje v knihovně hudbu s vyplněným interpretem a názvem."))
        workers.run(lambda: home.flow([], 25), ok, lambda e: self.toast.emit(str(e)), pool="home")

    def _fill(self):
        """Proudu dochází skladby: přidat další a dávno zahrané zahodit."""
        i = self.index()
        if not self.flow:
            return self._go_on()
        if self.filling or i < 0 or len(self.items) - i > 6:
            return
        self.filling, items = True, self.items
        last = list(items)

        def ok(ts):
            self.filling = False
            if not self.flow or self.items is not items or not ts:
                return
            self.add(ts)
            i = self.index()
            if i > 60:
                self.remove(self.items[:i - 40])

        def bad(_e):
            self.filling = False
        workers.run(lambda: home.flow(last, 15), ok, bad, pool="home")

    def _go_on(self):
        """Hraje poslední skladba fronty: připravit, co bude dál. Další Daily Mix, nebo hudbu v podobném stylu."""
        t, items = self.current, self.items
        if not store.get("go_on") or self.filling or self.dry is items or t is None or t.live or self.index() < 0 \
                or store.get("repeat") != "off" or self.console or self.pick_next() is not None:
            return
        self.filling, last = True, list(items)

        def ok(r):
            self.filling = False
            if self.items is not items or self.flow:
                return self._fill()
            if not r[1]:
                self.dry = items            # není z čeho vybírat
                return
            self.add(r[1])
            self.toast.emit(_("Dál bude hrát {n}.").format(n=r[0]) if r[0] else _("Playlist končí, dál bude hrát podobná hudba."))

        def bad(_e):
            self.filling, self.dry = False, items
        workers.run(lambda: home.follow(last), ok, bad, pool="home")

    def replace(self, tracks, play=True, start=None):
        tracks = list(tracks)
        self.set_flow(False)
        self.items = tracks
        self.history.clear()
        self.listChanged.emit()
        self.fill_tags(tracks)
        if play and tracks:
            self.play(start or (random.choice(tracks) if store.get("shuffle") else tracks[0]))
        else:
            self.reprepare()

    def remove(self, tracks):
        ids = {id(t) for t in tracks}
        self.items = [t for t in self.items if id(t) not in ids]
        if not self.items:
            self.set_flow(False)
        self.listChanged.emit()
        self.reprepare()

    def reorder(self, items):
        self.items = items
        self.listChanged.emit()
        self.reprepare()

    def fill_tags(self, tracks):
        todo = [t for t in tracks if t.kind in ("file", "dav") and not t.tagged]
        for i in range(0, len(todo), 8):
            part = todo[i:i + 8]

            def job(part=part):
                out = []
                for t in part:
                    try:
                        out.append((t, webdav.read_tags(t.path)[0] if t.kind == "dav" else tags.read(t.path)))
                    except Exception:  # noqa: BLE001 – bez značek se hraje dál
                        pass
                return out
            workers.run(job, self._tags_ready, pool="tags")

    def _tags_ready(self, pairs):
        for t, n in pairs:
            for k in tags.FIELDS + ("duration", "gain", "tagged"):
                if getattr(n, k) or k == "tagged":
                    setattr(t, k, getattr(n, k))
            if t is self.current:
                self.changed.emit()
                self._begin_scrobble()
        self.listChanged.emit()

    def total(self):
        return sum(t.duration for t in self.items)

    # --- ovládání ---
    def play(self, t=None, start=0.0):
        if t is None:
            if self.state == "paused":
                return self.toggle()
            t = self.current if self.current and (self.index() >= 0 or self.current.live) else self.items[0] if self.items else None
            if t is None:
                return
            if t is self.current:
                start = start or self.resume_at
        self.resume_at = 0.0
        if not ffmpeg():
            self.toast.emit(_("Chybí ffmpeg – bez něj AudioForge nic nepřehraje."))
            return
        if self.current is not None and t is not self.current:
            self.history.append(self.current)
            del self.history[:-200]
        self.token += 1
        self._set_current(t)
        self._resolve(t, start, self.token, self.engine.load)

    def _resolve(self, t, start, token, use):
        """Zjistí konečnou adresu (SoundCloud ji vydává jen na chvíli) a předá ji enginu."""
        g = (t.gain or 0.0) if store.get("replaygain") and t.gain is not None else 0.0
        prep = use != self.engine.load

        def go(r):
            url, headers = r
            if token == (self.ptoken if prep else self.token):
                use(Source(t, url, headers, start, g, precise=0 < start < 60 and prep))

        def bad(e):
            if token == self.token and not prep:
                self._failed(t, str(e))
        if t.kind == "sc":
            self._state("buffering") if not prep else None

            def job():
                url, h, preview, full = soundcloud.resolve(t.path)
                return url, h, preview, full

            def done(r):
                url, h, preview, full = r
                t.title, t.artist = full.title or t.title, full.artist or t.artist
                t.duration, t.cover = (30.0 if preview else full.duration or t.duration), full.cover or t.cover
                if t is self.current:
                    self.changed.emit()
                    self._load_cover(t)
                self.listChanged.emit()
                if preview:
                    self.toast.emit(_("SoundCloud pouští u této skladby jen 30s ukázku."))
                go((url, h))
            workers.run(job, done, bad)
        elif t.kind == "dav":
            try:
                go((webdav.local_url(t.path), None))
            except OSError as e:
                bad(e)
        else:
            go((t.path, None))

    def _mixing_live(self):
        """Hraje DJ pult: ovládání ze systému ani klávesy nesmí set přerušit."""
        return self.console is not None and self.console.busy()

    def toggle(self):
        if self._mixing_live():
            return
        if self.state == "stopped":
            self.play()
        elif self.current and self.current.live and self.state != "paused":
            self.stop()         # živé vysílání nejde zastavit v čase, po spuštění naskočí aktuální
        else:
            self.engine.pause(self.state != "paused")

    def pause(self):
        if self.state in ("playing", "buffering"):
            self.toggle()

    def stop(self):
        self.token += 1
        self.engine.stop()
        self._state("stopped")

    def seek(self, sec):
        t = self.current
        if t is None or t.live or self.state == "stopped":
            return
        paused = self.state == "paused"
        self.token += 1
        self.ptoken += 1
        self._resolve(t, max(0.0, min(sec, max(0, t.duration - 1) if t.duration else sec)), self.token, self.engine.load)
        if paused:
            self.engine.pause(True)
        self.next_track = None
        if self.dj:
            QTimer.singleShot(400, self.reprepare)

    def position(self):
        return self.engine.position()

    def pick_next(self, manual=False):
        if not self.items:
            return None
        rep, i = store.get("repeat"), self.index()
        if self.flow and rep == "all":      # Proud nekončí, není co opakovat
            rep = "off"
        if rep == "one" and not manual and i >= 0:
            return self.current
        if self.dj and store.get("dj")["smart"] and self.current is not None and not manual:
            n = self._smart_next()
            if n is not None:
                return n
        if store.get("shuffle") and len(self.items) > 1 and not self.flow:
            played = {id(t) for t in self.history} | {id(self.current)}
            left = [t for t in self.items if id(t) not in played]
            if left:
                return random.choice(left)
            if rep == "off" and not manual:
                return None
            self.history.clear()
            return random.choice([t for t in self.items if t is not self.current])
        if i + 1 < len(self.items):
            return self.items[i + 1]
        return self.items[0] if rep == "all" or manual else None

    def _smart_next(self):
        """Z neodehraných skladeb vybere tu, která tempem a tóninou sedí nejlíp."""
        cur = self.dj_info.get(self.current.path)
        done = {id(t) for t in self.history} | {id(self.current)}
        left = [t for t in self.items if id(t) not in done and self.dj_info.get(t.path, {}).get("bpm")]
        if not cur or not cur.get("bpm") or not left:
            return None

        def cost(t):
            d = self.dj_info[t.path]
            return abs(autodj.ratio(cur["bpm"], d["bpm"]) - 1) * 12 + autodj.key_distance(cur["key"], d["key"]) * .3
        return min(left, key=cost)

    def next(self):
        if self._mixing_live():
            return
        n = self.next_track if self.next_track in self.items else self.pick_next(True)
        c = self.current
        if self.flow and c is not None and c.duration and self.state != "stopped" and self.position() < c.duration * .4:
            home.skipped(c, 1)
        if n:
            self.play(n)

    def prev(self):
        if self._mixing_live():
            return None
        if self.current and not self.current.live and self.position() > 4:
            return self.seek(0)
        while self.history:
            t = self.history.pop()
            if self.index(t) >= 0:
                cur, self.current = self.current, None
                self.play(t)
                return cur
        i = self.index()
        if i > 0:
            self.play(self.items[i - 1])
        elif self.items:
            self.play(self.items[0])

    # --- události enginu ---
    def _state(self, s):
        if s != self.state:
            self.state = s
            self.stateChanged.emit(s)
            if s == "playing":
                self.errors = 0
            if s in ("playing", "paused"):
                self.push_queue()

    def _note(self):
        """Dopíše do historie zbytek poslechu už započítané skladby."""
        if self.noted and self.heard - self.noted[1] >= 1:
            t, s = self.noted[0], self.heard - self.noted[1]
            workers.run(lambda: history.add(t, 0, s), pool="serial")
        self.heard, self.noted = 0.0, None

    def shared_changed(self):
        """Změna nastavení, které je společné s mobilem: čas si poznamenat hned a za chvíli ji poslat."""
        workers.run(shared_settings.note, pool="share")
        self.fav_t.start(5000)

    def sync_history(self, now=False, done=None, fail=None, wait=300):
        """Společná historie v cloudu; samo nejvýš jednou za pět minut, po návratu do okna za minutu."""
        if not now and not history.due(wait):
            return

        def ok(r):
            if history.lists_changed:
                history.lists_changed = False
                self.listsChanged.emit()
            if r[0]:
                self.historyChanged.emit(True)
            self.took_settings()
            if done:
                done(r)
        workers.run(history.sync, ok, fail, pool="history")

    def took_settings(self):
        if shared_settings.changed:
            c = set(shared_settings.changed)
            shared_settings.changed.clear()
            self.settingsChanged.emit(c)

    # --- pokračování na jiném zařízení ---
    def push_queue(self, playing=None):
        """Uloží frontu a místo do cloudu, aby šlo pokračovat v mobilu."""
        i = self.index()
        if i < 0 or not self.active or self._mixing_live():
            return
        self.pushed, ts = time.monotonic(), share.now_ms()
        store.put("q_ts", ts, False)
        a = (list(self.items), i, 0.0 if self.current.live else self.position(), self.state == "playing" if playing is None else playing, self.flow, ts)

        def failed(_e, n=0):        # výpadek sítě: zkusit to ještě několikrát, pokud mezitím neodešlo nic novějšího
            if n < 4 and store.get("q_ts") == ts:
                QTimer.singleShot(15_000 * (n + 1), lambda: store.get("q_ts") == ts and workers.run(share.push_queue, None, lambda e: failed(e, n + 1), pool="share"))
        workers.run(lambda: (share.queue_file(*a), share.push_queue()), None, failed, pool="share")

    def pull_queue(self, then=None, wait=0):
        """Převezme novější frontu z jiného zařízení, pokud tu zrovna nic nehraje. then se zavolá vždy, nejpozději za wait ms."""
        left = [then]

        def end():
            f, left[0] = left[0], None
            if f:
                f()
        if self.state in ("playing", "buffering") or time.monotonic() - self.pulled < 20 or history.target() is None:
            return end()
        self.pulled = time.monotonic()
        if wait:
            QTimer.singleShot(wait, end)

        def ok(q):
            if q and self.state not in ("playing", "buffering") and not self._mixing_live():
                self.adopt(*q)
            end()
        workers.run(share.pull_queue, ok, lambda _e: end(), pool="share")

    def continue_remote(self):
        """Tlačítko Pokračovat z mobilu: vezme poslední místo z mobilu a hned hraje."""
        self.toast.emit(_("Hledám, kde jste skončili…"))

        def ok(q):
            if q:
                self.adopt(*q)
                self.play()
        workers.run(lambda: share.pull_queue(True), ok,
                    lambda e: self.toast.emit(str(e) if isinstance(e, LookupError) else _("Nepovedlo se: {e}").format(e=e)), pool="share")

    def adopt(self, tracks, index, pos, flow, device, ts):
        if self.state != "stopped":
            self.stop()
        self.items, self.current, self.active = tracks, None, False
        self.history.clear()
        self.listChanged.emit()
        self._set_current(tracks[index])
        self.set_flow(flow)
        self.resume_at = pos
        store.put("q_ts", ts)
        store.put("last_index", index, False)
        store.put("last_pos", pos, False)
        self.fill_tags(tracks)
        self.toast.emit(_("Pokračování z jiného zařízení ({d}): {t}").format(d=device, t=self.current.label()))

    def _set_current(self, t):
        self._note()
        self.dj_from, self.dj_start = self.dj_start if t is self.next_track else 0.0, 0.0
        self.current, self.next_track = t, None
        self.ptoken += 1
        self.live, self.info, self.cover, self.is_loved = ("", ""), {}, None, share.is_fav(t)
        self.changed.emit()
        self._load_cover(t)
        if t.kind in ("file", "dav"):
            workers.run(lambda: share.note_heard(t), pool="serial")
        self._begin_scrobble()
        if t.kind == "radio" and t.genre.startswith("rb:"):
            workers.run(lambda: radio.click(t.genre[3:]))
        if self.dj:
            QTimer.singleShot(300, self.reprepare)
        self._fill()
        if self.state in ("playing", "buffering"):
            QTimer.singleShot(3000, lambda: self.current is t and self.push_queue())

    def _advanced(self, t):
        if self.current is not None:
            if self.current.kind in ("file", "dav"):
                p = self.current.path
                workers.run(lambda: library.played(p), pool="serial")
            if self.flow:
                home.skipped(self.current, -.5)
            self.history.append(self.current)
        self.token += 1
        self._set_current(t)

    def _ended(self, t):
        if t.live:
            self.toast.emit(_("Spojení se stanicí se přerušilo."))
            return
        if t.kind in ("file", "dav"):
            workers.run(lambda: library.played(t.path), pool="serial")
        if self.flow:
            home.skipped(t, -.5)
        n = self.pick_next()
        if n and self.current is t:
            self.play(n)

    def _failed(self, t, msg):
        self._state("stopped")
        self.toast.emit(_("Nejde přehrát: {t}").format(t=t.label()) + (f"\n{msg[:160]}" if msg else ""))
        self.errors += 1
        n = self.pick_next()
        if n and n is not t and not t.live and self.errors < 5 and self.index(t) >= 0:
            QTimer.singleShot(900, lambda: self.current is t and self.state == "stopped" and self.play(n))

    # --- příprava další skladby ---
    def _want(self, t):
        if t is self.current and not self.next_track:
            self.reprepare(force=True)

    def _near_end(self):
        c = self.current
        return bool(c and c.duration and c.duration - self.position() < 24)

    def reprepare(self, force=False):
        """Znovu vybere další skladbu (po změně fronty, pořadí nebo režimu)."""
        self.ptoken += 1
        had, self.next_track = self.next_track, None
        if had:
            self.engine.prepare(None)
        c = self.current
        if c is None or c.live or self.state == "stopped" or not (force or self.dj or self._near_end()):
            return
        n = self.pick_next()
        if n is None or n.live:
            return
        self.next_track, tok = n, self.ptoken
        if self.dj:
            return self._dj_prepare(c, n, tok)
        xf = store.get("crossfade")
        same = c.album and c.album == n.album and n.trackno == c.trackno + 1     # živá alba nechat navazovat
        plan = Plan("fade", c.duration - xf, xf) if xf and c.duration > xf * 2 + 5 and not same else Plan()
        self._resolve(n, 0.0, tok, lambda s: self.engine.prepare(s, plan))

    def analyze(self, t, done, fail=None):
        k = t.path
        if k in self.dj_info:
            return done(self.dj_info[k])

        def job():
            src = None
            if t.kind == "dav":
                src = webdav.local_url(t.path)
            elif t.kind == "sc":
                src = soundcloud.resolve(t.path)[0]
            elif t.kind != "file":
                raise ValueError("live")
            return autodj.analyze(t, src)

        def ok(d):
            self.dj_info[k] = d
            if not t.duration:
                t.duration = d["dur"]
            self.analysis.emit(t)
            done(d)
        workers.run(job, ok, fail or (lambda e: None), pool="analysis")

    def _dj_prepare(self, a, b, tok, now=False):
        def both(da, db):
            if tok != self.ptoken or a is not self.current:
                return
            if not da["dur"] or not db["dur"]:
                return self._resolve(b, 0.0, tok, lambda s: self.engine.prepare(s, Plan("fade", a.duration - 4, 4)))
            pos = self.position()
            c = store.get("dj")
            opt = dict(beats=c["beats"], limit=c["limit"] / 100, style=c["style"])
            latest = self.dj_from + c["play"] if c["play"] else None
            pl, start = autodj.plan(da, db, now=pos + 2.5 if now else None, latest=latest, **opt)
            if pl.out_at < pos + 1 and not now:
                pl, start = autodj.plan(da, db, now=pos + 1.5, **opt)
            self.dj_start = start
            self.dj_plan = pl
            self._resolve(b, start, tok, lambda s: self.engine.prepare(s, pl))
            self.analysis.emit(b)

        def err(_e):
            if tok == self.ptoken:
                self._resolve(b, 0.0, tok, lambda s: self.engine.prepare(s, Plan("fade", max(0, a.duration - 6), 6)))
        self.analyze(a, lambda da: self.analyze(b, lambda db: both(da, db), err), err)

    def mix_now(self):
        """Přejde na další skladbu na nejbližším taktu."""
        if not self.current or self.current.live or self.state != "playing":
            return self.next()
        n = self.next_track or self.pick_next(True)
        if not n:
            return
        self.ptoken += 1
        self.next_track = n
        self._dj_prepare(self.current, n, self.ptoken, now=True)

    def set_dj(self, on):
        self.dj = on
        self.reprepare()
        if on:
            for t in self.items[:60]:
                if t.kind == "file":
                    self.analyze(t, lambda d: None)

    def dj_sort(self, done=None):
        """Seřadí frontu podle tempa a tóniny; počká na rozbor všech skladeb."""
        items = [t for t in self.items if not t.live]
        left = [len(items)]
        if not items:
            return

        def one(_d=None):
            left[0] -= 1
            if left[0] == 0:
                by = {t.uid: t for t in items}
                o = autodj.order([(t.uid, self.dj_info.get(t.path)) for t in items],
                                 self.current.uid if self.current else None)
                self.reorder([by[u] for u, _i in o] + [t for t in self.items if t.live])
                if done:
                    done()
        for t in items:
            self.analyze(t, one, one)

    # --- rádio a obaly ---
    def _stream_info(self, t, i):
        if t is self.current:
            self.info = i
            self.changed.emit()

    def _radio_title(self, t, s):
        # název přijde dřív než zvuk, o tolik, kolik je zrovna v zásobníku
        def show():
            if t is not self.current or self.state == "stopped":
                return
            self.live = split_title(s)
            self.changed.emit()
            self._begin_scrobble()
        QTimer.singleShot(int(min(10, self.engine.buffered()) * 1000), show)

    def shown(self):
        """(název, interpret, album) pro displej."""
        t = self.current
        if t is None:
            return "", "", ""
        if t.live and self.live[1]:
            return self.live[1], self.live[0], t.title
        return t.title or t.label(), t.artist, t.album

    def _load_cover(self, t):
        def job():
            from .net import fetch
            if t.kind == "file":
                return tags.cover(t.path)
            if t.kind == "dav":
                return webdav.cover(t.path)
            return fetch(t.cover) if t.cover else None

        def ok(b):
            if t is self.current and b:
                self.cover = b
                self.changed.emit()
        workers.run(job, ok, pool="images")

    # --- Last.fm ---
    def _begin_scrobble(self):
        t = self.current
        if t is None:
            return
        cf = store.get("lastfm")
        title, artist, album = self.shown()
        if t.live and not (cf["radio"] and all(self.live)):
            self.scrob.reset()
            if not all(self.live):
                return
        else:
            if self.scrob.cur and self.scrob.cur[:2] == (artist, title) and self.scrob.cur[4] == t.live \
                    and self.scrob.played < 3 + self.position() and self.scrob.cur[3] == t.duration:
                return
            self.scrob.begin(artist, title, "" if t.live else album, t.duration, int(time.time()), t.live)
        if not lastfm.logged() or not (artist and title):
            return
        send = cf["scrobble"] and (not t.live or cf["radio"])

        def job():
            if send:
                try:
                    lastfm.now_playing(artist, title, "" if t.live else album, t.duration)
                except (OSError, lastfm.LastfmError):
                    pass
            return lastfm.track_info(artist, title)

        def ok(r):
            if self.shown()[:2] != (title, artist):
                return
            img = r[0]
            if img and self.cover is None and not t.cover or img and t.live and all(self.live):
                from .net import fetch

                def got(b):
                    if self.shown()[:2] == (title, artist):
                        self.cover = b
                        self.changed.emit()
                workers.run(lambda: fetch(img), got, pool="images")
        workers.run(job, ok)

    def love(self, tracks=None):
        """Srdíčko: vlastní oblíbené skladby AudioForge, společné s mobilem. Na Last.fm nejdou."""
        ts = [t for t in (tracks or [self.current]) if t is not None and not t.live]
        if not ts:
            self.toast.emit(_("Srdíčko jde dát skladbě, ne rádiu."))
            return
        on = not all(share.is_fav(t) for t in ts)
        for t in ts:
            if share.is_fav(t) != on:
                share.toggle_fav(t)
        self.fav_changed()
        self.toast.emit(_("Přidáno k oblíbeným") if on else _("Odebráno z oblíbených"))
        self.favs.emit()
        self.fav_t.start(5000)
        workers.run(library.mark_favs, pool="serial")

    def fav_changed(self):
        self.is_loved = share.is_fav(self.current)
        self.loved.emit(self.is_loved)

    def _second(self):
        now, pos = time.monotonic(), self.position()
        dt, self._last = now - self._last[0], (now, pos)
        t = self.current
        if self.state == "playing" and (not self.active or now - self.pushed > 60):
            self.active = True
            self.push_queue()
        if self.state == "playing" and t is not None and not t.live:
            self.heard += min(dt, 2.0)
            if self.noted is None and t.duration > 30 and self.heard > 15 and pos > min(t.duration / 2, 240):
                h = self.heard
                self.noted = t, h
                workers.run(lambda: history.add(t, 1, h), lambda _r: (self.historyChanged.emit(False), self.sync_history()), pool="serial")
        if self.state == "playing" and store.get("lastfm")["scrobble"] and lastfm.logged():
            s = self.scrob.tick(min(dt, 2.0))
            if s:
                a, t, al, d, ts, chosen = s
                lastfm.queue(a, t, al, d, ts, chosen)
                self.flush_scrobbles()

    def flush_scrobbles(self):
        def err(e):
            if getattr(e, "code", 0) == 9:
                self.toast.emit(_("Přihlášení k Last.fm vypršelo, přihlaste se znovu."))
                self.lastfmChanged.emit()
        workers.run(lastfm.flush, lambda n: n and self.lastfmChanged.emit(), err, pool="serial")

    # --- nastavení zvuku ---
    def apply_eq(self):
        c = store.cfg()
        self.engine.set_eq(c["eq_on"], c["eq_preamp"], c["eq_bands"])

    def set_volume(self, v):
        store.put("volume", int(v), False)
        self.engine.set_volume(v / 100)

    def set_balance(self, v):
        store.put("balance", int(v), False)
        self.engine.balance = v / 100

    # --- uložení fronty ---
    def _qfile(self):
        return os.path.join(store.data_dir(), "queue.json")

    def save_queue(self):
        store.put("last_index", self.index(), False)
        store.put("last_pos", (self.resume_at or self.position()) if self.current and not self.current.live else 0.0, False)
        store.write_json(self._qfile(), [t.to_dict() for t in self.items])
        store.save()

    def load_queue(self):
        d = store.read_json(self._qfile(), [])
        self.items = [Track.from_dict(x) for x in d if isinstance(x, dict) and x.get("path")] if isinstance(d, list) else []
        i = store.get("last_index")
        if 0 <= i < len(self.items):
            self.current = self.items[i]
            self._load_cover(self.current)
            self.flow = store.get("flow")
        self.listChanged.emit()
        self.changed.emit()

    def quit(self):
        self._note()
        if self.state in ("playing", "paused"):
            self.push_queue(False)
        self.save_queue()
        self.engine.quit()
        workers.shutdown()


def collect(paths):
    """Soubory, složky, playlisty a adresy → seznam skladeb (volat z pracovního vlákna)."""
    out = []
    for p in paths:
        if playlistio.is_url(p):
            if soundcloud.is_link(p):
                out += soundcloud.link(p)
            else:
                out += playlistio.parse(p)
        elif os.path.isdir(p):
            out += [Track(path=f) for f in tags.walk(p)]
        elif os.path.splitext(p)[1].lower() in playlistio.PL_EXT:
            out += playlistio.load(p)
        elif os.path.isfile(p):
            out.append(Track(path=os.path.abspath(p)))
    return out
