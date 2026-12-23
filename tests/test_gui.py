"""Okno od začátku do konce: přehrávání, fronta, Auto DJ, skiny, překlad, volání z příkazové řádky."""
from common import TMP, tone, run
import ast
import glob
import io
import os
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

SAME = {"AcoustID…", "MusicBrainz…", "T", "#", "+ −", "Album", "Auto DJ", "Chillout", "Cloud", "Country", "Ctrl+W", "Dance", "F11", "Folk", "Hip hop",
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
