"""Okno od začátku do konce: přehrávání, fronta, Auto DJ, skiny, překlad, volání z příkazové řádky."""
from common import TMP, tone, run
import ast
import glob
import io
import os
import random
import sys
import time
import zipfile
from PyQt6.QtCore import QBuffer, QPoint, Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication

ERR = []
sys.excepthook = lambda t, e, tb: (ERR.append(e), sys.__excepthook__(t, e, tb))
app = QApplication([])
app.setQuitOnLastWindowClosed(False)
from audioforge_app import i18n, net, player, radio, skins, soundcloud, store, tags, theme, ui  # noqa: E402

SAME = {"Daily Mix", "Best of", "AcoustID…", "MusicBrainz…", "T", "#", "+ −", "Album", "Auto DJ", "Chillout", "Cloud", "Country", "Ctrl+W", "Dance", "F11", "Folk", "Hip hop",
        "House", "J", "Jazz", "L", "M", "Metal", "Neon", "Nextcloud / ownCloud", "Oldies", "Playlist", "Pop", "Retro 97",
        "Rock", "S / R", "Q W E / I O P", "BPM", "Techno", "Text", "Z  X  C  V  B", "← →", "pCloud (USA)", "Crossfader", "Flanger", "{n} s"}


def offline(*_a, **_k):
    raise OSError("offline")


net.fetch = radio.fetch = radio.fetch_json = offline
store.cfg().update(tray=False, resume=False)
i18n.set_language("cs")
files = [tone("g/01 A - Jedna.mp3", 6), tone("g/02 B - Dva.flac", 6), tone("g/03 C - Tři.ogg", 6)]
W = ui.MainWindow()
W.show()


def wait(cond, ms=8000):
    t = time.monotonic()
    while not cond():
        app.processEvents()
        time.sleep(.01)
        assert time.monotonic() - t < ms / 1000, "vypršel čas"


def test_translation():
    root = os.path.join(os.path.dirname(os.path.abspath(ui.__file__)), "*.py")
    from audioforge_app import classic, dialogs, dsp, pages, radio_page, settings_page, tracktable, webdav
    s = set()
    for f in glob.glob(root):
        with open(f, encoding="utf-8") as h:
            tree = ast.parse(h.read())
        for n in ast.walk(tree):
            if isinstance(n, ast.Call) and getattr(n.func, "id", "") == "_" and n.args:
                s |= {c.value for c in ast.walk(n.args[0]) if isinstance(c, ast.Constant) and isinstance(c.value, str)}
    s |= set(dsp.PRESETS) | set(theme.THEME_NAMES.values()) | {n for n, _u in webdav.PRESETS}
    s |= set(tracktable.COLS.values()) | set(dialogs.LABELS.values()) | set(dialogs.COLOR_NAMES.values())
    for lst in ([(k, n) for k, n in pages.DjPage.STYLES], pages.LibraryPage.ORDER, pages.VisPage.NAMES, pages.LastfmPage.PERIODS, radio_page.ORDER,
                radio_page.GENRES, radio_page.LANGS):
        s |= {n for _k, n in lst}
    from audioforge_app import home
    from audioforge_app import home_page
    from audioforge_app import history
    s |= set(history.MONTHS)
    s |= {n for _k, n, _on in home.SECTIONS} | {v[1] for v in home_page.VIEWS} | set(home.STYLE_NAMES.values())
    s |= set(dialogs.IdentifyDialog.STAGES.values()) | set(dialogs.IdentifyDialog.COLS) - {""}
    s |= {x for p in settings_page.KEYS for x in p} | set(classic.ClassicWindow.TIPS.values())
    assert not s - set(i18n.EN) - SAME, s - set(i18n.EN) - SAME
    import re
    for a, b in i18n.EN.items():
        assert sorted(re.findall(r"\{\w*[^}]*\}", a)) == sorted(re.findall(r"\{\w*[^}]*\}", b)), a


def test_play_queue():
    W.add_paths(files, play=True)
    wait(lambda: W.pl.state == "playing" and W.pl.position() > .3)
    assert [t.title for t in W.pl.items] == ["Jedna", "Dva", "Tři"] and W.pl.current is W.pl.items[0]
    W.pl.seek(4.5)
    wait(lambda: W.pl.current is W.pl.items[1])         # gapless navázání
    W.pl.next()
    assert W.pl.current.title == "Tři"
    W.pl.prev()
    assert W.pl.current.title == "Dva"
    W.pl.toggle()
    wait(lambda: W.pl.state == "paused")
    p = W.pl.position()
    QTest.qWait(300)
    assert abs(W.pl.position() - p) < .05
    W.pl.play()
    wait(lambda: W.pl.state == "playing")
    store.put("repeat", "one")
    assert W.pl.pick_next() is W.pl.current
    store.put("repeat", "off")
    W.pages["list"].move([0], 3)
    assert [t.title for t in W.pl.items] == ["Dva", "Tři", "Jedna"]
    W.pages["list"].sort("title")
    assert [t.title for t in W.pl.items] == ["Dva", "Jedna", "Tři"]


def test_many_skips():
    for i in range(12):         # po každém přeskočení musí zvuk zase běžet
        W.pl.play(W.pl.items[i % 3])
        wait(lambda: W.pl.state == "playing" and .1 < W.pl.position() < 3, 4000)


def test_bad_file():
    n = len(W.pl.items)
    W.pl.add([tags.Track(path=os.path.join(TMP, "neni.mp3"), title="X", tagged=True)], play=True)
    wait(lambda: W._toast.isVisible() and "X" in W._toast.text())
    assert W.pl.state == "stopped" and len(W.pl.items) == n + 1
    W.pl.remove([W.pl.items[-1]])


def test_pages():
    for k in W.pages:
        W.go(k)
        QTest.qWait(80)
        assert not W.grab().isNull()
    for m in W.pages["vis"].vis.MODES:
        W.go("vis")
        W.pages["vis"].pick(m)
        QTest.qWait(70)
    W.go("radio")
    wait(lambda: len(W.pages["radio"].ls.m.rows) > 15)      # bez sítě vestavěný seznam
    r = W.pages["radio"].ls.m.rows[0]
    W.pages["radio"].star(r)
    assert store.get("radio_fav")[0]["name"] == r["title"]
    for i in range(3):
        W.pages["radio"].tab(("fav", "rec", "all")[i])
        QTest.qWait(50)


def test_radio_params():
    seen = {}
    real, radio.api = radio.api, lambda path, **p: seen.update(p, path=path) or [
        {"name": " X ", "url_resolved": "http://a/b", "bitrate": "128", "countrycode": "JP"}, {"name": "bez adresy"}]
    st, more = radio.search(cc="JP", tag="jazz", min_bitrate=192, order="name")
    radio.api = real
    assert seen["countrycode"] == "JP" and seen["reverse"] == "false" and seen["bitrateMin"] == 192 and seen["tag"] == "jazz"
    assert len(st) == 1 and st[0]["name"] == "X" and not more


def test_soundcloud():
    e = {"title": "Kapela - Píseň", "uploader": "x", "url": "https://soundcloud.com/x/y", "duration": 12.0,
         "thumbnails": [{"id": "large", "url": "https://i/x.jpg"}]}
    t = soundcloud.track(e)
    assert (t.artist, t.title, t.kind, t.cover) == ("Kapela", "Píseň", "sc", "https://i/x.jpg")
    soundcloud.resolve = lambda page: (files[0], {}, False, t)
    W.pl.add([player.Track.from_dict(t.to_dict())], play=True)
    wait(lambda: W.pl.state == "playing" and W.pl.position() > .2)
    assert W.pl.current.kind == "sc" and W.pl.current.duration == 12
    W.pl.stop()


def test_soundcloud_save_ui():
    """Výběr místa a hlášení; dialog se složkami v cloudu."""
    from audioforge_app import cloud_pick, sc_save, webdav
    sc, said = W.pages["sc"], []
    e = {"title": "Kapela - Píseň", "url": "https://soundcloud.com/x/z", "duration": 12.0, "license": "cc-by"}
    t = soundcloud.track(e)
    keep = sc_save.put, webdav.listdir, W.toast
    W.toast = said.append
    store.put("sc_dir", {"acc": "", "path": TMP})

    def put(page):
        if page.endswith("n"):
            raise soundcloud.NotAllowed("n")
        return "Kapela - Píseň", True
    sc_save.put = put
    try:
        W.go("sc")
        wait(lambda: TMP in sc.dest.text())
        no = player.Track.from_dict(t.to_dict() | {"path": "https://soundcloud.com/x/n", "title": "Nejde"})
        sc.save([t, no])
        wait(lambda: any("Uloženo a v knihovně: Kapela - Píseň" in s and "nepovolil" in s and "Nejde" in s for s in said))
        # filtr: jen povolené, hledá víc do hloubky; u setu se neznámé ukážou s poznámkou
        mk = lambda n, **k: soundcloud.track({"title": f"K - S{n}", "url": f"https://soundcloud.com/x/s{n}", "duration": 9.0, **k})      # noqa: E731
        asked, old = [], (soundcloud.search, soundcloud.link)
        soundcloud.search = lambda q, n=40: asked.append(n) or [mk(1, license="cc-by"), mk(2, license="all-rights-reserved"), mk(3, af_downloadable=True)]
        soundcloud.link = lambda u, limit=300: [mk(1, license="cc-by"), mk(9)]
        names = lambda: [r["title"] for r in sc.ls.m.rows]          # noqa: E731
        sc.q.setText("něco")
        sc.search()
        wait(lambda: names() == ["S1", "S2", "S3"])
        assert ["jde stáhnout" in r["sub"] for r in sc.ls.m.rows] == [True, False, True]
        sc.only.setCurrentIndex(1)
        sc.only.activated.emit(1)
        wait(lambda: names() == ["S1", "S3"])
        assert asked == [40, 200]
        sc.only.setCurrentIndex(0)
        sc.only.activated.emit(0)
        assert names() == ["S1", "S2", "S3"] and asked == [40, 200]
        sc.only.setCurrentIndex(1)
        sc.q.setText("https://soundcloud.com/x/sets/y")
        sc.search()
        wait(lambda: names() == ["S1", "S9"])
        assert "ověří se" in sc.ls.m.rows[1]["sub"]
        sc.only.setCurrentIndex(0)
        soundcloud.search, soundcloud.link = old
        # totéž místo ukazuje a mění i Nastavení
        W.go("set")
        wait(lambda: TMP in W.pages["set"].sc_where.text())
        sc.set_dest({"acc": "", "path": os.path.join(TMP, "jinam")})
        wait(lambda: "jinam" in W.pages["set"].sc_where.text() and "jinam" in sc.dest.text())
        files_ = {"/": [("Hudba", "/Hudba", True, 0), ("a.mp3", "/a.mp3", False, 5)], "/Hudba": []}
        webdav.listdir = lambda acc, p="/", password=None: files_[p]
        a = {"id": "q1", "name": "pCloud", "user": "u", "url": "http://x/"}
        store.get("clouds").append(a)
        d = cloud_pick.CloudPick(W, [a])
        wait(lambda: d.ls.count() == 1)
        d.ls.itemDoubleClicked.emit(d.ls.item(0))
        assert d.path == "/Hudba" and d.acc is a
        store.get("clouds").remove(a)
    finally:
        sc_save.put, webdav.listdir, _t = keep
        del W.__dict__["toast"]
        store.put("sc_dir", {})


def test_mpris_scrobbler():
    if os.name == "nt":
        return
    from audioforge_app import mscrob
    home, old = os.path.join(TMP, "home"), dict(os.environ)
    d = os.path.join(home, "bin")
    os.makedirs(d)
    cred = os.path.join(home, ".local/share/mpris-scrobbler/credentials")
    with open(os.path.join(d, "mpris-scrobbler-signon"), "w") as f:     # chová se jako skutečný: chybu nehlásí kódem
        f.write(f"""#!/bin/sh
mkdir -p "$(dirname {cred})"; echo "$1 $2" >> {home}/log
[ "$1" = token ] && printf '[lastfm]\\nenabled = true\\ntoken = t\\n' > {cred}
[ "$1" = session ] && [ -e {home}/ok ] && printf '[lastfm]\\nenabled = true\\ntoken = t\\nsession = s\\n' > {cred}
[ "$1" = disable ] && printf '[lastfm]\\nenabled = false\\nsession = s\\n' > {cred}
exit 0
""")
    with open(os.path.join(d, "systemctl"), "w") as f:
        f.write(f"#!/bin/sh\necho $@ >> {home}/log\n")
    for n in os.listdir(d):
        os.chmod(os.path.join(d, n), 0o755)
    os.environ.update(HOME=home, PATH=d + ":" + old["PATH"])
    try:
        p = W.pages["lastfm"]
        W.go("lastfm")
        assert mscrob.installed() and p.ob["login"].isVisible() and not p.ob["install"].isVisible()
        p.ob["login"].click()
        wait(lambda: p.ob["finish"].isVisible() and p.ob["finish"].isEnabled())
        p.ob["finish"].click()                                  # ještě nepotvrzeno v prohlížeči
        wait(lambda: p.ob["login"].isVisible() and p.ob["login"].isEnabled())
        open(os.path.join(home, "ok"), "w").close()
        p.ob["login"].click()
        wait(lambda: p.ob["finish"].isVisible() and p.ob["finish"].isEnabled())
        p.ob["finish"].click()
        wait(lambda: p.ob["off"].isVisible())
        with open(os.path.join(home, "log")) as f:
            assert "--user restart mpris-scrobbler.service" in f.read()
        W.grab().save(os.path.join(TMP, "lastfm.png"))
        p.ob["off"].click()
        wait(lambda: p.ob["login"].isVisible())
    finally:
        os.environ.clear()
        os.environ.update(old)


def test_dj():
    a, b = (tone(f"dj/{n}.wav", 40, 440) for n in "ab")
    W.pl.replace([tags.read(a), tags.read(b)])
    wait(lambda: W.pl.state == "playing")
    W.pl.set_dj(True)
    wait(lambda: W.pl.engine.next is not None, 20000)       # tón nemá rytmus, musí to zvládnout i tak
    W.pl.mix_now()
    wait(lambda: W.pl.current.path == b, 12000)
    W.pl.set_dj(False)


def test_console():
    a, b = (tone(f"mx/{n}.wav", 30, 300) for n in "ab")
    c = W.pages["mix"]
    W.pl.replace([tags.read(a), tags.read(b)])
    wait(lambda: W.pl.state == "playing")
    W.go("mix")
    assert not W.deck.isVisible()
    c.load(0, W.pl.items[0])
    c.load(1, W.pl.items[1])
    wait(lambda: c.mix.a.pcm is not None and c.mix.b.pcm is not None, 20000)
    A, B = c.panels
    A.play.click()
    wait(lambda: c.mix.a.secs() > 1)
    assert W.pl.engine.dj is c.mix and W.pl.state == "stopped"      # pult převzal zvuk
    W._key(W.pl.toggle)
    W.pl.toggle()
    W.pl.next()
    QTest.qWait(150)
    assert W.pl.engine.dj is c.mix                                     # mezerník ani klávesy set nepřeruší
    p = A.plat
    r = p._geo()[1]
    m = p._geo()[0].toPoint()
    QTest.mousePress(p, Qt.MouseButton.LeftButton, pos=m + QPoint(int(r * .7), 0))
    QTest.qWait(200)
    assert c.mix.a.scratch is not None and abs(c.mix.a.vel) < .01     # ruka na desce ji zastaví
    QTest.mouseRelease(p, Qt.MouseButton.LeftButton, pos=m)
    A.pitch.set(4)
    assert abs(c.mix.a.pitch - 1.04) < 1e-6
    A.pitch.set(-99)
    assert abs(c.mix.a.pitch - .92) < 1e-6
    A.lb.click()
    A.hot[0].click()
    A.fx["echo"].click()
    c.toggle_rec()
    wait(lambda: c.mix.rec.frames > 20000)
    c.toggle_rec()
    c.step()
    assert not W.grab().isNull()
    c.load(0, W.pl.items[1])
    assert c.mix.a.track.path == a                                     # hrající deck se nepřepíše
    W.go("list")
    W.pl.play(W.pl.items[0])
    wait(lambda: W.pl.state == "playing" and W.pl.engine.dj is None)
    assert not c.mix.busy() and W.deck.isVisible()
    W.pl.stop()


def test_narrow_window():
    from PyQt6.QtWidgets import QFileDialog, QWidget
    old = W.size()
    for k in W.pages:
        W.go(k)
        app.processEvents()
        W.resize(10, 10)
        QTest.qWait(30)
        ws = [w for w in ([W.deck.mute, W.deck.vol, W.deck.bal] if k != "mix" else []) + W.pages[k].findChildren(QWidget) if w.isVisible()]
        for w in ws:        # nic nesmí být užší, než potřebuje, ani přesahovat přes okraj svého rodiče
            q = w.parentWidget()
            if type(w).__name__ in ("ClickSlider", "QToolButton", "QPushButton", "QComboBox", "Fader", "Knob"):
                assert w.width() >= w.minimumSizeHint().width() - 1 or w.minimumWidth() == w.width(), (k, w, w.size())
                assert w.geometry().right() <= q.width() + 1, (k, w, w.geometry(), q.size())
    assert not W.deck.vol.geometry().intersects(W.deck.bal.geometry())
    W.resize(old)
    W.go("list")
    d = QFileDialog()                       # systémový výběr souborů nesmí dostat styl aplikace
    d.ensurePolished()
    assert not app.styleSheet() and "#0d1014" not in d.palette().window().color().name()


def test_skins_and_classic():
    b = io.BytesIO()
    theme.set_colors(skins.colors("retro"))
    with zipfile.ZipFile(b, "w") as z:
        for n, im in skins.base_sheets().items():
            q = QBuffer()
            q.open(QBuffer.OpenModeFlag.WriteOnly)
            im.save(q, "BMP")
            z.writestr("Slozka/" + n.upper() + ".BMP", bytes(q.data()))
        z.writestr("Slozka/PLEDIT.TXT", "[Text]\r\nNormal=#00FF00\r\nCurrent=#FFFFFF\r\nNormalBG=#000000\r\nSelectedBG=#0000C6\r\n")
        z.writestr("Slozka/REGION.TXT", "[Normal]\nNumPoints=4\nPointList=0,0 275,0 275,116 0,116\n")
    p = os.path.join(TMP, "Můj skin.wsz")
    with open(p, "wb") as f:
        f.write(b.getvalue())
    sid = skins.install(p)
    for s in [x[0] for x in skins.names()]:
        W.set_skin(s)
    W.set_skin(sid)
    assert theme.T["lcd_fg"] == "#00ff00"
    bad = os.path.join(TMP, "bad.wsz")
    with open(bad, "wb") as f:
        f.write(b"nic")
    try:
        skins.install(bad)
        raise SystemExit("vadný skin měl být odmítnut")
    except zipfile.BadZipFile:
        pass
    store.put("classic_eq", True)
    W.to_classic()
    c, k = W.classic, W.classic.scale()
    QTest.qWait(100)
    assert c.isVisible() and not W.isVisible()

    def click(name):
        QTest.mouseClick(c, Qt.MouseButton.LeftButton, pos=c.zones()[name].center() * k)
    click("shuffle")
    assert store.get("shuffle") is True
    click("shuffle")
    click("eqon")
    assert store.get("eq_on") is True
    QTest.mouseClick(c, Qt.MouseButton.LeftButton, pos=c.zones()["eq1"].topLeft() * k + c.rect().topLeft())
    assert store.get("eq_bands")[0] == 12
    click("play")
    wait(lambda: W.pl.state == "playing")
    click("stop")
    assert W.pl.state == "stopped"
    c.step(.05)
    assert not c.grab().isNull()

    def pull(name, dx, dy):
        a = c.zones()[name].center() * k
        QTest.mousePress(c, Qt.MouseButton.LeftButton, pos=a)
        for f in (.5, 1):               # souřadnice jsou vůči levému hornímu rohu, ten se nehýbe
            QTest.mouseMove(c, a + QPoint(int(dx * f), int(dy * f)) * k)
            app.processEvents()
        QTest.mouseRelease(c, Qt.MouseButton.LeftButton, pos=a + QPoint(dx, dy) * k)
    store.put("classic_scale", 1)
    c.relayout()
    k = 1
    rows = c._rows()
    for sk in (sid, "dark"):            # pixelový i vektorový skin
        W.set_skin(sk)
        pull("plsize", 60, 44)
        assert (c.plw, c._rows()) == (335, rows + 4), (c.plw, c.plh, c._rows())
        assert c.width() == 335 * k and c.height() == c.h1 * k and not c.grab().isNull()
        assert c.mask().contains(QPoint(330, c.pl_y + 50) * k) and not c.mask().contains(QPoint(330, 50) * k)
        pull("plright", -200, 30)
        assert (c.plw, c._rows()) == (275, rows + 4)            # užší než hlavní panel být nemůže
        pull("plbottom", 40, -44)
        assert (c.plw, c._rows()) == (275, rows)
    pull("plbottom", 0, 5000)
    assert c.height() <= c.screen().availableGeometry().height()
    store.put("classic_plh", 174)
    store.put("classic_scale", 2)
    c.relayout()
    k = 2
    W.set_skin(sid)
    click("logo")
    assert W.isVisible() and not c.isVisible()
    skins.remove(sid)
    W.set_skin("dark")


def test_lyrics_page():
    from audioforge_app import lyrics
    pg, p = W.pages["text"], tone("ly/Kapela - Pokus.mp3", 12)
    with open(lyrics.sidecar(p), "w", encoding="utf-8") as f:
        f.write("[00:00.00]nultý\n[00:01.00]první řádek\n[00:02.00]\n[00:03.00]" + "dlouhý řádek, který se musí zalomit " * 9 + "\n[00:08.00]poslední\n")
    W.go("list")
    W.add_paths([p], play=True)
    wait(lambda: W.pl.current is not None and W.pl.current.path == p and W.pl.position() > .2)
    assert pg.key is None or pg.key[0] != p                 # dokud stránka není vidět, nic se nehledá
    QTest.keyClick(W, Qt.Key.Key_T)
    wait(lambda: pg.view.ly is not None and pg.view.ly.synced)
    wait(lambda: pg.view.cur == 1)
    v = pg.view
    assert v.rows[3][1] > v.rows[1][1] * 1.8                # dlouhý řádek je zalomený
    a = [y for y, _h in v.rows]
    assert all(a[i] + v.rows[i][1] <= a[i + 1] for i in range(len(a) - 1))
    y, h = v.rows[4]
    v.y = y
    from PyQt6.QtCore import QPoint
    QTest.mouseClick(v, Qt.MouseButton.LeftButton, pos=QPoint(v.width() // 2, int(y + h / 2 + v.origin())))
    wait(lambda: W.pl.position() >= 7.9 and v.cur == 4)
    pg.move_time(-.5)
    assert v.ly.shift == -.5 and lyrics.find(p, "Kapela", "Pokus", net_ok=False).shift == -.5
    QTest.keyClick(W, Qt.Key.Key_T)
    assert W.pages["list"].isVisible()                      # T přepíná mezi playlistem a textem
    W.deck.text.click()
    assert v.isVisible() and v.ly is not None and v.ly.synced
    # další skladba z playlistu: text se vymění sám
    q = tone("ly/Kapela - Druhá.mp3", 12)
    with open(lyrics.sidecar(q), "w", encoding="utf-8") as f:
        f.write("[00:00.00]text druhé skladby\n")
    W.pl.items.append(tags.read(q))
    W.pl.play(W.pl.items[-1])
    wait(lambda: v.ly is not None and v.ly.lines[0][1] == "text druhé skladby")
    pg.full()
    QTest.qWait(80)
    assert v.isFullScreen() and pg.visible_now()
    QTest.keyClick(v, Qt.Key.Key_Escape)
    QTest.qWait(80)
    assert not v.isFullScreen() and v.isVisible()
    W.pl.stop()
    W.pl.play(W.pl.items[0])
    wait(lambda: v.ly is None and "neodpovídá" in v.msg or "nenašel" in v.msg)     # bez sítě srozumitelná hláška
    W.pl.stop()


def test_lyrics_scroll():
    from audioforge_app.lyrics import Lyrics
    from audioforge_app.lyrics_page import LyricsView
    v = LyricsView()
    v.resize(700, 400)

    def run_to(pos, dur=100):
        for _i in range(90):
            v.step(.033, pos, dur)

    def on_screen(i):
        y, h = v.rows[i]
        return y + v.origin() >= 0 and y + h + v.origin() <= v.height()
    for synced in (True, False):
        v.set(Lyrics([(i * 2.0 if synced else None, f"řádek {i}") for i in range(50)]))
        run_to(0)
        assert v.y == 0 and on_screen(0) and v.rows[0][0] + v.origin() < 40         # začíná nahoře
        for pos in range(0, 100, 3):
            run_to(pos)
            i = pos // 2
            assert on_screen(i), (synced, pos, v.y)                                 # zpívaný řádek je pořád vidět
            assert not v.grab().isNull()
        run_to(100)
        assert on_screen(49) and abs(v.y - v.top_limit()) < 2                       # a dojede až na konec, ne dál
    v.set(Lyrics([(None, "krátký"), (None, "text")]))
    run_to(80)
    assert v.y == 0
    v.set(Lyrics([(None, f"řádek {i}") for i in range(50)]))
    run_to(50, 0)
    assert v.y == 0                                                                 # rádio: délka není známá


def best_checks(pg, rows):
    """Měsíční a roční přehledy: skládání, řada na kartě Domů, detail a nastavení."""
    from audioforge_app import history
    S = history.Song
    rs = [r for r in rows if r.artist][:30]
    d = {"2026-12": [S(r.artist, r.title, r.album, 20 - i, 100) for i, r in enumerate(rs[:10])] + [S(rs[3].artist, rs[3].title.upper(), "", 50, 100)],
         "2026-11": [S(r.artist, r.title, r.album, 2, 100) for r in rs[10:20]], "2027-01": [S(r.artist, r.title, r.album, 1, 100) for r in rs[20:26]],
         "2026-10": [S("Neznámý", f"X{i}", "", 5, 100) for i in range(9)], "2028-01": []}
    b = history.recaps(d, rows, "2027-01")
    assert [x["title"] for x in b] == ["Leden 2027 zatím", "Best of 2026", "Best of prosinec 2026", "Best of listopad 2026"], [x["title"] for x in b]
    assert b[2]["rows"][0].path == rs[3].path and b[2]["counts"][0] == 67 and len(b[2]["rows"]) == 10
    assert b[1]["plays"] == b[2]["plays"] + b[3]["plays"] + 45 and history.hours(43500) == "12 h 5 min"
    assert [r.path for r in b[1]["rows"]][:1] == [rs[3].path]
    # poslech se počítá jen u toho, co opravdu hrálo
    pl, t = W.pl, home_tracks(rs[:1])[0]
    pl._set_current(t)
    pl.state, pos, pl.position = "playing", pl.position, lambda: 150.0
    try:
        for _i in range(30):
            pl._last = (time.monotonic() - 1, 0)
            pl._second()
    finally:
        del pl.__dict__["position"]
        pl.state = "stopped"
    m = history.month()
    wait(lambda: history.data().get(m))
    pl._note()
    wait(lambda: history.data()[m][0].sec >= 28)
    assert history.data()[m][0][:2] == (t.artist, t.title) and history.data()[m][0].n == 1
    for r in rs[1:12]:
        history.add(home_tracks([r])[0], 1, 60)
    pg.dirty()
    wait(lambda: [s.sid for s in pg.shelves][:2] == ["daily", "best"])
    it = pg.shelves[1].tiles.m.items[0]
    assert it["title"].endswith("zatím") and len(it["rows"]) == 12
    pg.open(it)
    assert pg.recap_card.isVisible() and "Interpret 0" in pg.recap.text() and len(pg.table.m.rows) == 12 and not W.grab().isNull()
    pg.back()
    pg.open(pg.shelves[0].tiles.m.items[1])
    assert not pg.recap_card.isVisible()
    pg.back()
    st = W.pages["set"]
    st.shown()
    assert st.hist.currentData() == history.OFF and not st.hist_btn.isEnabled()
    for f in os.listdir(history.folder()):
        os.remove(os.path.join(history.folder(), f))
    history.reset()
    pg.dirty()
    wait(lambda: pg.shelves and "best" not in [s.sid for s in pg.shelves])
    pl.current = None
    pl.history.clear()


def test_shared_settings():
    """Nastavení převzaté z mobilu se ukáže bez nového spuštění a vlastní změna se hned poznamená."""
    from audioforge_app import history, home, share, shared_settings as ss
    st, pg, old = W.pages["set"], W.pages["home"], {k: store.get(k) for k in ("home", "home_view", "go_on", "lib_tag", "radio_fav", "theme", "set_synced")}
    phone = os.path.join(share.folder(), "nastaveni-telefon1.json")
    try:
        W.go("home")
        store.write_json(phone, {"v": 1, "device": "Můj telefon", "type": "android", "ts": 1766650000000, "shared": {
            "view": [5, "list"], "go_on": [5, False], "tags": [5, 1], "home": [5, [{"id": "saved", "on": False}, {"id": "offline", "on": True}, {"id": "daily", "on": True}]],
            "radio:http://t/": [5, {"name": "Z mobilu", "url": "http://t/"}]}})
        ss.exchange()
        W.pl.took_settings()
        assert store.get("home_view") == "list" and not store.get("go_on") and not ss.changed
        assert not next(c for c, k in st.checks if k == "go_on").isChecked() and W.pages["lib"].tag.currentIndex() == 1
        assert pg.views["list"][0].isChecked() and [x["id"] for x in home.layout()][:3] == ["saved", "daily", "best"]
        from audioforge_app.home_page import LayoutDialog
        d = LayoutDialog(pg, [])
        d.move_row(1)
        d.save()
        assert "offline" in [x["id"] for x in store.get("home")]             # řada jen z mobilu se úpravou tady neztratí
        store.put("home_view", "big")
        mine = lambda: store.read_json(os.path.join(share.folder(), f"nastaveni-{history.device()}.json"))["shared"]            # noqa: E731
        wait(lambda: mine()["view"][1] == "big" and mine()["home"][1] == store.get("home"))
        keep, history.target = history.target, lambda: {"id": "x"}
        try:
            W.go("set")
            st.synced((False, 1))
            assert "Můj telefon · Android" in st.others.text() and st.back_btn.isHidden()
        finally:
            history.target = keep
        W.pl.settingsChanged.emit({"backup", "radio", "roots"})
        assert not W.grab().isNull()
    finally:
        W.pl.fav_t.stop()
        os.remove(phone)
        for k, v in old.items():
            store.put(k, v)
        W.pl.fav_t.stop()
        W.pages["lib"].tag.setCurrentIndex(old["lib_tag"])
        W.pages["lib"].reload()
        st.refresh()
        pg.show_view()
        pg.dirty()


def test_cloud_library():
    """Tlačítko na kartě Cloud, přepínač v Knihovně a volba v Nastavení."""
    from audioforge_app import home, library, webdav
    files = {"/Hudba": [("a.mp3", "/Hudba/a.mp3", False, 10, 1.0), ("Album", "/Hudba/Album", True, 0, 0.0)], "/Hudba/Album": [("b.mp3", "/Hudba/Album/b.mp3", False, 20, 1.0)],
             "/": [("Hudba", "/Hudba", True, 0, 0.0)]}
    keep = webdav.listing, webdav.read_tags
    webdav.listing = lambda acc, p="/", password=None: files["/" + p.strip("/")]
    webdav.read_tags = lambda p: (tags.Track(path=p, title=p[-5:], artist="Z cloudu", album="Al", duration=100, tagged=True, kind="dav"), None)
    store.get("clouds").append({"id": "c1", "name": "pCloud", "user": "já", "url": "http://x/"})
    c, lib = W.pages["cloud"], W.pages["lib"]
    try:
        c.fill("c1")
        W.go("cloud")
        c.go("/Hudba")
        wait(lambda: len(c.ls.m.rows) == 2)
        assert c.libb.isEnabled() and "Přidat do knihovny" in c.libb.text()
        c.libb.click()
        wait(lambda: library.stats("cloud")[0] == 2 and not lib.cloud_busy)
        assert "Odebrat" in c.libb.text()
        c.go("/Hudba/Album")
        assert not c.libb.isEnabled()
        W.go("lib")
        assert lib.src.isVisible()
        lib.src.setCurrentIndex(lib.src.findData("cloud"))
        lib.src.activated.emit(0)
        wait(lambda: [t.kind for t in lib.table.m.rows] == ["dav", "dav"] and lib.table.m.rows[0].artist == "Z cloudu")
        db = library.connect()
        db.execute("UPDATE tracks SET bare=1 WHERE path LIKE '%b.mp3'")
        db.commit()
        db.close()
        for i, want in ((1, ["dav://c1/Hudba/a.mp3"]), (2, ["dav://c1/Hudba/Album/b.mp3"]), (0, 2)):
            lib.tag.setCurrentIndex(i)
            lib.tag.activated.emit(i)
            wait(lambda: len(lib.table.m.rows) == 2 if want == 2 else [t.path for t in lib.table.m.rows] == want)
        W.pages["set"].pick_from("cloud")
        assert [r.kind for r in home.chosen()] == ["dav", "dav"]
        c.go("/Hudba")
        c.libb.click()
        assert library.stats("cloud")[0] == 0 and not store.get("cloud_library")
    finally:
        webdav.listing, webdav.read_tags = keep
        W.pages["set"].pick_from("local_first")
        store.put("lib_src", "all")
        store.put("clouds", [x for x in store.get("clouds") if x["id"] != "c1"])
        c.fill()
        lib.reload()


def go_on_checks(pg, rows):
    """Konec fronty: po Daily Mixu další, jinak podobná hudba; opakování a vypnutí nic nepřidá."""
    from audioforge_app import home
    a, b, c = ([f"{k}{n}" for n in range(12)] for k in "abc")
    ms = [a, b, c]
    assert [home.next_mix(q, ms) for q in (a, a[::-1], a + b, b + c, a[:1], a + ["x", "y"], ["x", "y"])] == [1, 1, 2, 0, None, None, None]
    assert home.next_mix(a + b + c, ms) is None and home.next_mix([], ms) is None
    pl = W.pl
    dm = [x for x in pg.shelves[0].tiles.m.items if x["kind"] == "mix"]
    pl.replace(pg.tracks(dm[0]), play=False)
    n = len(pl.items)
    pl._set_current(pl.items[-2])
    QTest.qWait(150)
    assert len(pl.items) == n
    pl._set_current(pl.items[-1])
    wait(lambda: len(pl.items) > n)
    assert {t.path for t in pl.items[n:]} == {r.path for r in dm[1]["rows"]} - {t.path for t in pl.items[:n]} and pl.pick_next() is pl.items[n]
    # album: podobný styl, žádná skladba dvakrát, míchání nevadí
    st = home.styles(rows)
    al = [r for r in rows if r.album == "Album 24"]
    store.put("shuffle", True)
    pl.replace(home_tracks(al), play=False)
    pl.history[:] = pl.items[1:]
    pl._set_current(pl.items[0])
    wait(lambda: len(pl.items) == len(al) + 15)
    store.put("shuffle", False)
    assert len({t.path for t in pl.items}) == len(pl.items) and sum(st[t.path] == st[al[0].path] for t in pl.items[len(al):]) >= 13
    # i po celém albu jednoho stylu se styl drží, a to i když skladba z fronty ve výběru není
    for i in range(20):
        for tail in (al, [r._replace(path="/jinde" + r.path) for r in al]):
            q = home.stream(rows, tail, {}, 15, random.Random(i), 1e9, True)
            assert sum(st[r.path] == st[al[0].path] for r in q) >= 13, [st[r.path] for r in q]
    for k, v in (("repeat", "all"), ("go_on", False)):
        old = store.get(k)
        store.put(k, v)
        pl.replace(home_tracks(al), play=False)
        pl._set_current(pl.items[-1])
        QTest.qWait(150)
        assert len(pl.items) == len(al), k
        store.put(k, old)
    pl.replace([], play=False)
    pl.current = None
    pl.history.clear()


def heart_checks(rows):
    """Srdíčko u hrající skladby, Oblíbené na Domů i v playlistech, přidání hrající skladby do playlistu."""
    from audioforge_app import home, playlistio, share
    from audioforge_app.tracktable import playlist_dir
    pl, pg, ts = W.pl, W.pages["home"], home_tracks(rows[:3])
    pl.items = ts
    pl._set_current(ts[1])
    assert not pl.is_loved
    W.deck.love.click()
    assert pl.is_loved and share.is_fav(ts[1]) and not share.is_fav(ts[0])
    wait(lambda: [r.path for r in home.load() if r.fav] == [ts[1].path])
    pg.dirty()
    W.go("home")
    wait(lambda: pg.data["lists"] and pg.data["lists"][0]["kind"] == "fav")
    assert [t.path for t in pg.data["lists"][0]["tracks"]] == [ts[1].path]
    assert W.pages["list"].saved.itemText(1) == "♥ Oblíbené"
    f = os.path.join(playlist_dir(), "Zkouška.m3u8")
    playlistio.save(f, [], relative=False)
    next(x for x in W.save_menu([pl.current]) if x[1] == "Zkouška")[2]()
    got = [os.path.splitdrive(t.path)[1].replace("\\", "/") for t in playlistio.load(f)]
    assert got == [ts[1].path], got
    playlistio.calm(os.remove, f)
    pl.love()
    assert not pl.is_loved and share.favs().list() == []
    wait(lambda: not any(r.fav for r in home.load()))
    pl.fav_t.stop()
    pl.items, pl.current = [], None
    pl.history.clear()
    W.pages["list"].load_saved()


def test_library_lists():
    """Knihovna po složkách a vlastní playlisty: založit ze složky, přidat album, přeskládat, přejmenovat, smazat."""
    from PyQt6.QtWidgets import QInputDialog, QMessageBox
    from audioforge_app import library, playlistio, saved_lists, share
    lib, root = W.pages["lib"], os.path.join(TMP, "slozky")
    for a, b, n in (("Kabát", "Deska 2", 2), ("Kabát", "Deska 10", 1), ("Lucie", "Album", 2)):
        for i in range(n):
            tags.write(tone(f"slozky/{a}/{b}/{i + 1}.mp3", 2), {"title": f"{b} {i + 1}", "artist": a, "album": b})
    old = store.get("library")
    store.put("library", [root])
    library.scan([root])
    names = iter(["Moje směs", "Prázdný", "Nový název"])
    keep = QInputDialog.getText, QMessageBox.question
    QInputDialog.getText = lambda *a, **k: (next(names), True)
    QMessageBox.question = lambda *a, **k: QMessageBox.StandardButton.Yes
    sep = os.sep
    try:
        W.go("lib")
        lib.reload()
        lib.tabs.setCurrentIndex(1)
        wait(lambda: lib.tree.topLevelItemCount() == 1 and lib.tree.topLevelItem(0).childCount() == 2)
        top = lib.tree.topLevelItem(0)
        assert [top.child(i).text(0) for i in range(2)] == ["Kabát  (3)", "Lucie  (2)"]
        top.child(0).setExpanded(True)
        assert [top.child(0).child(i).text(0) for i in range(2)] == ["Deska 2  (2)", "Deska 10  (1)"]       # 2 je před 10
        lib.tree.setCurrentItem(top.child(0))
        wait(lambda: [t.title for t in lib.table.m.rows] == ["Deska 2 1", "Deska 2 2", "Deska 10 1"])
        lib.load_tree()                 # obnovení nechá otevřené i vybrané
        QTest.qWait(300)
        assert [x.text(0) for x in lib.tree.selectedItems()] == ["Kabát  (3)"] and lib.tree.selectedItems()[0].isExpanded()
        # celá složka do nového playlistu, k tomu další složka
        pre = root + sep
        find = lambda a: lambda: library.in_folders([pre + a + sep])       # noqa: E731
        W.save_menu(find("Kabát"), "Kabát")[0][2]()
        p = os.path.join(saved_lists.playlist_dir(), "Moje směs.m3u8")
        wait(lambda: os.path.exists(p) and len(playlistio.load(p)) == 3)
        next(x for x in W.save_menu(find("Lucie")) if x[1] == "Moje směs")[2]()
        wait(lambda: len(playlistio.load(p)) == 5)
        assert not W.grab().isNull()
        # karta Playlisty
        lib.tabs.setCurrentIndex(2)
        sl = lib.lists
        i = next(i for i in range(sl.ls.count()) if sl.ls.item(i).text() == "Moje směs")
        sl.ls.setCurrentRow(i)
        wait(lambda: sl.ready and len(sl.tracks) == 5)
        assert sl.tracks[0].album == "Deska 2" and not lib.q.isVisible() and sl.table.isVisible()
        sl.move_rows([4], 0)
        assert [t.title for t in playlistio.load(p)][:2] == ["Album 2", "Deska 2 1"]
        sl.remove([sl.tracks[1], sl.tracks[2]])
        assert [t.title for t in playlistio.load(p)] == ["Album 2", "Deska 10 1", "Album 1"]
        sl.dropped([os.path.join(root, "Kabát", "Deska 2")], 1)
        wait(lambda: len(sl.tracks) == 5)
        assert [t.title for t in sl.tracks][:3] == ["Album 2", "Deska 2 1", "Deska 2 2"]
        got, W.pl.replace, rep = [], (lambda ts, play=True, start=None: got.append((ts, start))), W.pl.replace
        sl.start(sl.tracks[2])
        W.pl.replace = rep
        del W.pl.__dict__["replace"]
        assert len(got[0][0]) == 5 and got[0][1] is got[0][0][2] and got[0][1] is not sl.tracks[2]
        # prázdný, přejmenovat, smazat
        sl.new()
        wait(lambda: sl.title() == "Prázdný" and sl.ready)
        assert sl.tracks == [] and not W.grab().isNull()
        sl.rename()
        assert sl.title() == "Nový název" and os.path.exists(sl.cur) and not os.path.exists(os.path.join(saved_lists.playlist_dir(), "Prázdný.m3u8"))
        sl.delete()
        assert "Nový název" not in [n for n, _p in saved_lists.files()]
        # srdíčka jsou první v seznamu a dají se odebrat
        share.toggle_fav(library.tracks("Deska 10")[0])
        sl.reload(saved_lists.FAV)
        wait(lambda: [t.title for t in sl.tracks] == ["Deska 10 1"])
        assert sl.ls.item(0).text().startswith("♥") and not sl.edits[0].isVisible()
        sl.remove(sl.tracks)
        assert not share.favs().list()
        W.pl.fav_t.stop()
        playlistio.calm(os.remove, p)
        sl.changed()
        if os.name != "nt":
            assert library.folders()[0]["n"] == 5 and library.in_folders([pre + "Kab"]) and not library.in_folders([pre + "Kabát%"])
    finally:
        QInputDialog.getText, QMessageBox.question = keep
        lib.tabs.setCurrentIndex(0)
        library.remove_root(root)
        store.put("library", old)
        lib.reload()


def resume_checks(rows):
    """Fronta z telefonu se převezme a přehrávání začne na stejném místě; při hraní se nic nepřepíše."""
    from audioforge_app import share
    pl, ts = W.pl, home_tracks(rows[:4])
    keep, pushed = share.queue_file, []
    pl.adopt(ts, 2, 61.0, False, "Telefon", 5)
    assert pl.current is ts[2] and pl.items == ts and pl.resume_at == 61.0 and store.get("q_ts") == 5
    res, load = [], pl._resolve
    pl._resolve = lambda t, start, tok, use: res.append((t, start))
    share.queue_file = lambda *a: pushed.append(a)
    try:
        pl.play()
        assert res == [(ts[2], 61.0)] and pl.resume_at == 0
        pl.push_queue()
        assert not pushed and store.get("q_ts") == 5            # tady se ještě nehrálo
        pl.state = "playing"
        pl._second()
        wait(lambda: pushed)
        assert pushed[0][1] == 2 and pushed[0][3] is True and store.get("q_ts") > 5
        done = []
        pl.pull_queue(lambda: done.append(1))
        assert done == [1]
        # tlačítko: přepne i když tu hraje, a při chybě vysvětlí
        msg, pull = [], share.pull_queue
        pl.toast.connect(msg.append)
        share.pull_queue = lambda force: (ts, 1, 33.0, False, "Telefon", 9)
        pl.continue_remote()
        wait(lambda: len(res) == 2)
        assert res[1] == (ts[1], 33.0) and pl.current is ts[1]

        def no(force):
            raise LookupError("proč ne")
        share.pull_queue = no
        pl.continue_remote()
        wait(lambda: "proč ne" in msg)
        share.pull_queue = pull
        pl.toast.disconnect(msg.append)
    finally:
        pl.state, share.queue_file, pl._resolve = "stopped", keep, load
        del pl.__dict__["_resolve"]
        pl.active, pl.items, pl.current = False, [], None
        pl.history.clear()
        store.put("q_ts", 0)


def home_tracks(rows):
    from audioforge_app import home
    return home.tracks(rows)


def flow_checks(pg, rows):
    """Proud: výběr, dlaždice, prodlužování fronty a přeskakování."""
    from audioforge_app import home
    now = 1e9
    fav = [r._replace(plays=9, last=now - 20 * 86400) if r.artist in ("Interpret 0", "Interpret 1") else r._replace(plays=0, last=0) for r in rows]
    q = home.stream(fav, [], {}, 40, random.Random(3), now)
    assert len({r.path for r in q}) == 40 and "/s/set.mp3" not in {r.path for r in q}
    st = home.styles(rows)
    assert sum(st[a.path] != st[b.path] for a, b in zip(q, q[1:])) <= 14                       # styl drží po blocích
    assert all(len({r.artist for r in q[i:i + 3]}) == 3 for i in range(38))
    more = home.stream(fav, q, {}, 40, random.Random(4), now)
    assert len({r.path for r in q + more}) == 80

    def share(skips):
        return sum(r.artist == "Interpret 0" for s in range(15) for r in home.stream(fav, [], skips, 30, random.Random(s), now))
    assert share({"interpret 0": 6}) * 2 < share({}), (share({"interpret 0": 6}), share({}))
    assert len(home.stream(fav[:3], [], {}, 20, random.Random(1), now)) == 3 and home.stream([], [], {}, 5, random.Random(1), now) == []
    # co hrálo nedávno (i v mobilu nebo přeskočené), se nevrací, dokud se nevystřídá půlka stylu; remaster je pořád stejná skladba
    assert [home.core(x) for x in ("Hey (Remastered 2011)", "Hey - Radio Edit", "Hey (feat. Někdo) [Live]", "Hey (Part 2)", "(Live)", "Alive", "Hey feat. X")] == ["hey", "hey", "hey", "hey (part 2)", "(live)", "alive", "hey"]
    heard, seq = {}, []
    for i in range(6):
        l = home.stream(fav, [], {}, 5, random.Random(i), now + i * 3600, heard=heard)
        heard.update({home.song(r): now + i * 3600 for r in l})
        seq += [home.song(r) for r in l]
    assert len(set(seq)) == 30, len(set(seq))
    from audioforge_app import history, share as sh
    from audioforge_app.tags import Track
    phone = os.path.join(sh.folder(), "hrano-telefon1.json")
    try:
        store.write_json(phone, {"v": 1, "device": "T", "type": "android", "songs": {"abba|sos": 5e9, "x|y": 7, "z": "?"}})
        sh.note_heard(Track("/a.mp3", title="S.O.S. (Live)", artist="ABBA"))
        h = sh.heard()
        assert h["abba|sos"] == 5e9 and h["x|y"] == 7 and "z" not in h and abs(h["abba|s.o.s."] - time.time()) < 5 and history.device() in sh.own("hrano")
    finally:
        os.remove(phone)
    want = {"Eurodance": "dance", "Heavy Metal": "metal", "Pop Rock": "rock", "Hip Hop": "rap", "Therapy": "therapy", "Other": "", "Synthpop": "pop", "(17)": "(17)"}
    assert {g: home.style(g) for g in want} == want
    # dlaždice stojí první v řadě Daily Mix a hraje na jedno klepnutí
    v, pl = pg.shelves[0].tiles, W.pl
    assert v.m.items[0]["kind"] == "flow" and v.m.items[1]["title"] == "Daily Mix 1"
    keep, played = pl.play, []
    pl.play = lambda t=None, start=0.0: (played.append(t), pl._set_current(t))
    try:
        r = v.visualRect(v.m.index(0))
        QTest.mouseClick(v.viewport(), Qt.MouseButton.LeftButton, pos=r.topLeft() + QPoint(40, 40))
        wait(lambda: pl.flow and len(pl.items) == 25)
        assert played == [pl.items[0]] and pg.stack.currentIndex() == 0 and store.get("flow")
        store.put("shuffle", True)
        assert pl.pick_next() is pl.items[1]                        # pořadí Proudu míchání nemění
        store.put("shuffle", False)
        for n in range(1, 19):
            pl._set_current(pl.items[n])
            assert len(pl.items) == 25
        pl._set_current(pl.items[19])
        wait(lambda: len(pl.items) == 40)
        assert len({t.path for t in pl.items}) == 40
        # přeskočení ubere, doposlouchání vrací
        home.skipped(pl.items[0], 1)
        k = home.lead(pl.items[0])
        assert home.skips()[k] == 1
        home.skipped(pl.items[0], -.5)
        assert home.skips()[k] == .5
        home.skipped(pl.items[0], -.5)
        assert k not in home.skips()
        pl.set_flow(True)
        assert not W.grab().isNull()
        pl.replace([], play=False)                                  # jiná hudba Proud ukončí
        assert not pl.flow and not store.get("flow")
    finally:
        pl.play = keep
        del pl.__dict__["play"]
        pl.current = None
        pl.history.clear()


def test_home():
    from collections import Counter
    import random
    from audioforge_app import home, home_page, library
    pg = W.pages["home"]
    W.go("home")
    wait(lambda: pg.data is not None)
    db = library.connect()
    gs = ("House", "Rock/Pop", "Trance", "Folk", "Jazz", "Metal", "Techno", "")
    for a in range(112):
        for n in range(1, 9):
            t = tags.Track(path=f"/hudba/{a}/{n}.mp3", title=f"Skladba {a}-{n}", artist=f"Interpret {a // 2}", album=f"Album {a}", duration=200,
                           trackno=n, year=str(1975 + a % 50), genre=gs[a % 8])
            db.execute("INSERT INTO tracks(path,title,artist,album,albumartist,duration,trackno,year,genre,mtime,added,plays,last) VALUES(?,?,?,?,'',?,?,?,?,1,?,?,?)",
                       (t.path, t.title, t.artist, t.album, t.duration, n, t.year, t.genre, a * 86400, a % 5, 9 if a == 7 else 0))
    db.execute("INSERT INTO tracks(path,title,artist,album,albumartist,duration,genre,mtime,added) VALUES('/s/set.mp3','Hodinový set','DJ','','',4000,'House',1,1)")
    db.commit()
    db.close()
    rows = home.load()
    d1 = home.daily(rows, "2026-12-23", 1e9)
    assert len(d1) == 6 and [m["title"] for m in d1][:2] == ["Daily Mix 1", "Daily Mix 2"]
    ps = [r.path for m in d1 for r in m["rows"]]
    assert len(ps) == len(set(ps)) and "/s/set.mp3" not in ps                       # nic dvakrát, žádné hodinové sety
    for m in d1:
        assert 25 <= len(m["rows"]) <= 50 and len(m["covers"]) in (1, 4)
        ar = [r.artist for r in m["rows"]]
        assert sum(x == y for x, y in zip(ar, ar[1:])) <= 3
    # každý mix drží jeden styl a má název
    st = home.styles(rows)
    for day in range(30):
        ms = home._make_daily(rows, f"s{day}", 1e9)
        assert len(ms) == 6 and len({m["style"] for m in ms}) >= 4
        for m in ms:
            assert len({st[x] for x in m["paths"]}) == 1 or m["style"] == "oldies" and {st[x] for x in m["paths"]} <= {"rock", "pop", ""}
        gr = [m["style"] if m["style"] == "oldies" else st[m["paths"][0]] for m in ms]
        assert len([1 for a, b in zip(gr, gr[1:]) if a != b]) == len(set(gr)) - 1             # stejný styl vedle sebe
    names = {home.theme_name(k, d) for _g, k, d, _r in home.themes(home.told(rows))}
    assert {"House", "Trance", "Folk a country"} <= names, names
    # jediný styl v knihovně: pořád šest mixů, i když se skladby začnou opakovat
    metal = [r._replace(genre="Metal", year="") for r in rows[:260]]
    ms = home._make_daily(metal, "x", 1e9)
    assert len(ms) == 6 and {home.theme_name(m["style"], m["decade"]) for m in ms} == {"Metal"} and len({tuple(sorted(m["paths"])) for m in ms}) == 6
    # velký styl se rozdělí na období; bez žánru rozhodne interpret; bez značek se do mixů nic nedostane
    rock = [rows[0]._replace(path=f"/r/{n}", title=f"R{n}", artist=f"B{n // 2}", album=f"X{n}", genre="Rock", year="1994" if n < 100 else "2005") for n in range(200)]
    assert [home.theme_name(k, d) for _g, k, d, _r in home.themes(rock)] == ["Rock · 1990–1999", "Rock · 2000–2009"]
    assert [home.theme_name(k, d) for _g, k, d, _r in home.themes([x._replace(year="1968") for x in rock])] == ["Oldies"]
    assert home.styles([rock[0], rock[1]._replace(genre="")])["/r/1"] == "rock"
    assert len(home._make_daily([x._replace(genre="", year="") for x in rock], "d", 1e9)) >= 3
    assert home._make_daily([x._replace(bare=1) for x in rock], "d", 1e9) == []
    # žánr, ve kterém je jediné album, není na mix; ani když má album spoustu hostů
    one = [rows[0]._replace(path=f"/at/{n}.mp3", title=f"T{n}", artist="A*Teens" if n % 2 else f"A*Teens feat. Host {n}", album="Teen Spirit",
                            genre="Europop", plays=20) for n in range(60)]
    for day in range(40):
        ms = home._make_daily(rows + one, f"d{day}", 1e9)
        assert len(ms) == 6
        for m in ms:
            by = {r.path: r for r in rows + one}
            rs = [by[x] for x in m["paths"]]
            assert len(rs) >= 25 and max(Counter(map(home.lead, rs)).values()) <= 3 and max(Counter(r.album for r in rs).values()) <= 4
    assert home._make_daily(one, "d", 1e9) and len(home.lead(one[0])) == 7                 # malá knihovna: aspoň něco
    big = home.pick(home.songs(rows), 50, random.Random(1))
    assert max(Counter(r.artist for r in big).values()) <= 3
    key = [[r.path for r in m["rows"]] for m in d1]
    assert [[r.path for r in m["rows"]] for m in home.daily(home.load(), "2026-12-23")] == key       # přes den stejné
    assert [[r.path for r in m["rows"]] for m in home.daily(rows, "2026-12-24")] != key               # zítra jiné
    gone = {r.path for r in d1[0]["rows"][:40]}
    left = [r for r in rows if r.path not in gone]
    home.daily(rows, "2026-12-25")
    assert all(r.path not in gone for m in home.daily(left, "2026-12-25") for r in m["rows"])
    als = home.albums(rows, "různí")
    assert [r.trackno for r in next(a for a in als if a["title"] == "Album 3")["rows"]] == list(range(1, 9))
    # stránka
    from audioforge_app import playlistio, tracktable
    playlistio.save(os.path.join(tracktable.playlist_dir(), "Můj výběr.m3u8"), home.tracks(rows[:5]), relative=False)
    W.pages["list"].load_saved()
    wait(lambda: [s.sid for s in pg.shelves] == ["daily", "recent", "added", "random", "saved"])
    assert pg.shelves[1].tiles.m.items[0]["title"] == "Album 7" and pg.shelves[2].tiles.m.items[0]["title"] == "Album 111"
    got = []
    W.pl.replace, keep = (lambda ts, play=True, start=None: got.append((ts, start))), W.pl.replace
    try:
        v = pg.shelves[0].tiles
        pg.sc.ensureWidgetVisible(v)
        QTest.qWait(60)
        r = v.visualRect(v.m.index(1))
        QTest.mouseClick(v.viewport(), Qt.MouseButton.LeftButton, pos=v.d.play_at(r).toPoint())
        assert len(got) == 1 and len(got[-1][0]) == len(v.m.items[1]["rows"]) and pg.stack.currentIndex() == 0
        QTest.mouseClick(v.viewport(), Qt.MouseButton.LeftButton, pos=r.topLeft() + QPoint(40, 40))
        assert pg.stack.currentIndex() == 1 and len(pg.table.m.rows) == len(v.m.items[1]["rows"]) and len(got) == 1
        assert not W.grab().isNull()
        W.nav["home"].click()
        assert pg.stack.currentIndex() == 0
    finally:
        W.pl.replace = keep
        del W.pl.__dict__["replace"]
    flow_checks(pg, rows)
    best_checks(pg, rows)
    resume_checks(rows)
    heart_checks(rows)
    go_on_checks(pg, rows)
    # velikosti
    hs = {}
    for k, *_x in home_page.VIEWS:
        pg.views[k][0].click()
        QTest.qWait(40)
        v = pg.shelves[2].tiles
        hs[k] = v.d.sizeHint(None, None).height()
        assert store.get("home_view") == k and pg.views[k][0].isChecked() and not W.grab().isNull()
        n = home_page.LIMIT.get(k)
        assert len(v.m.items) == (n or 20) and pg.shelves[2].more.isVisible() == bool(n)
        if n:
            last = v.visualRect(v.m.index(n - 1))
            assert last.bottom() <= v.viewport().height() and last.right() <= v.viewport().width()     # nic neuříznuté
            pg.shelves[2].more.click()
            assert len(v.m.items) == 20 and v.visualRect(v.m.index(19)).bottom() <= v.height()
            pg.shelves[2].more.click()
            assert len(v.m.items) == n
    assert hs["big"] > hs["grid"] > hs["small"] > hs["list"] > hs["compact"]
    pg.views["grid"][0].click()
    # půlnoc při puštěném programu
    import datetime
    pg.day, a0 = datetime.date(2000, 1, 1), pg.seed
    pg.midnight()
    assert pg.seed != a0 and pg.day == datetime.date.today()
    wait(lambda: not pg.stale and pg.shelves)
    # úprava řad
    d = home_page.LayoutDialog(W, [("folk", "Folk")])
    assert d.ls.item(0).data(Qt.ItemDataRole.UserRole) == "daily"
    d.ls.item(0).setCheckState(Qt.CheckState.Unchecked)
    d.add()
    d.save()
    pg.load()
    wait(lambda: [s.sid for s in pg.shelves][:2] == ["genre:folk#folk", "recent"])
    store.put("home", [])
    db = library.connect()
    db.execute("DELETE FROM tracks WHERE path LIKE '/hudba/%' OR path LIKE '/s/%'")
    db.commit()
    db.close()
    playlistio.calm(os.remove, os.path.join(tracktable.playlist_dir(), "Můj výběr.m3u8"))
    W.pages["list"].load_saved()
    wait(lambda: not pg.shelves)
    assert pg.welcome.isVisible()
    W.go("list")


def test_identify_dialog():
    from audioforge_app import dialogs, identify
    a, b = tone("id/x1.mp3", 3), tone("id/x2.mp3", 3)
    old = identify.identify

    def fake(path, t=None, step=None):
        step("acoustid")
        if path == b:
            raise identify.IdentifyError("user")
        return {"title": "Název", "artist": "Interpret", "album": "Deska", "albumartist": "Interpret", "year": "1999", "trackno": 2,
                "genre": "Rock", "rg": "", "score": .97, "how": "sound"}
    identify.identify = fake
    try:
        d = dialogs.IdentifyDialog(W, [tags.read(a), tags.read(b)])
        d.show()
        # dlouhá práce ve frontě Last.fm nesmí rozpoznávání zdržet
        from audioforge_app import workers
        workers.run(lambda: time.sleep(3), pool="serial")
        t0 = time.monotonic()
        wait(lambda: d.ok.isEnabled())
        assert time.monotonic() - t0 < 2 and d.t.item(1, 6).text() == "chyba"
        assert d.again.isVisible()
        d.again.click()                                     # zopakuje jen neúspěšné
        assert d.todo == [1]
        wait(lambda: d.ok.isEnabled())
        assert d.t.item(0, 0).checkState() == Qt.CheckState.Checked and d.t.item(1, 0).checkState() == Qt.CheckState.Unchecked
        assert "osobní klíč" in d.info.text() and tags.read(a).bare         # bez potvrzení se nic nezapíše
        d.t.item(0, 3).setText("Opravený název")
        d.write()
        wait(lambda: d.done_paths)
        t = tags.read(a)
        assert (t.title, t.artist, t.album, t.trackno) == ("Opravený název", "Interpret", "Deska", 2) and tags.read(b).bare
        # soubor, který už značky má: zapíše se, co je vidět v tabulce; staré zůstanou jen na přání
        tags.write(a, {"artist": "Starý", "title": "Stará", "album": ""})
        d = dialogs.IdentifyDialog(W, [tags.read(a)])
        d.show()
        wait(lambda: d.ok.isEnabled())
        cell = lambda c: d.t.item(0, c).text()  # noqa: E731
        assert (cell(2), cell(3), cell(4)) == ("Interpret", "Název", "Deska") and "Starý" in d.t.item(0, 2).toolTip()
        d.t.item(0, 5).setText("1987")
        d.keep.setChecked(True)
        assert (cell(2), cell(3), cell(4), cell(5)) == ("Starý", "Stará", "Deska", "1987")
        d.keep.setChecked(False)
        assert (cell(2), cell(5)) == ("Interpret", "1987")
        d.t.item(0, 0).setCheckState(Qt.CheckState.Unchecked)
        d.write()
        assert "Nic není zaškrtnuté" in d.info.text() and d.isVisible()
        d.t.item(0, 0).setCheckState(Qt.CheckState.Checked)
        d.write()
        wait(lambda: d.done_paths)
        t = tags.read(a)
        assert (t.artist, t.title, t.album, t.year) == ("Interpret", "Název", "Deska", "1987")
        d = dialogs.IdentifyDialog(W, [tags.read(a)] * 3)                    # zavření uprostřed hledání
        d.reject()
        QTest.qWait(150)
    finally:
        identify.identify = old


def test_command_line():
    W.command("enqueue", [files[1]])
    W.command("enqueue", [files[0]])
    n = len(W.pl.items)
    wait(lambda: len(W.pl.items) == n + 2)
    assert [t.path for t in W.pl.items[-2:]] == [files[0], files[1]]      # Průzkumník posílá soubory po jednom


def test_save_restore():
    W.pl.save_queue()
    n, cur = len(W.pl.items), W.pl.index()
    W.pl.items, W.pl.current = [], None
    W.pl.load_queue()
    assert len(W.pl.items) == n and W.pl.index() == cur


run(globals())
W.pl.stop()
W.quit_app()
app.processEvents()
assert not ERR, ERR
print("hotovo")
os._exit(0)
