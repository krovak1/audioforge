"""DJ pult: sync, smyčky, cue, zámek tóniny, efekty a záznam – počítáno bez zvukové karty."""
from common import TMP, run
import os
import time
import numpy as np
from audioforge_app import autodj, djmix, streams, tags

R = 44100
N = 512


def beatfile(name, bpm, off, secs=60, tone=220):
    t = np.arange(int(secs * R)) / R
    x = np.sin(2 * np.pi * tone * t) * .12
    k = np.arange(int(.12 * R)) / R
    kick = np.sin(2 * np.pi * 55 * k) * np.exp(-k * 28) * .8
    kick[:60] += np.linspace(.5, 0, 60)
    for i in range(int((secs - off - 1) * bpm / 60)):
        a = int((off + i * 60 / bpm) * R)
        x[a:a + len(kick)] += kick * (1 if i % 4 == 0 else .85)
    p = os.path.join(TMP, name)
    q = streams.popen([streams.ffmpeg(), "-y", "-v", "error", "-f", "s16le", "-ar", str(R), "-ac", "1", "-i", "pipe:0", p], stdin=-1)
    q.communicate((np.clip(x, -1, 1) * 32767).astype("<i2").tobytes())
    return tags.read(p)


A = djmix.Loaded(beatfile("a.wav", 124, .4), os.path.join(TMP, "a.wav"), R)
B = djmix.Loaded(beatfile("b.wav", 128, .9, tone=330), os.path.join(TMP, "b.wav"), R)


def mixer():
    m = djmix.Mixer(R)
    m.a.load(A)
    m.b.load(B)
    return m


def go(m, secs):
    return np.concatenate([m.render(N)[0] for _i in range(int(secs * R / N))])


def freq(y):
    y = y.mean(1)[-32768:] * np.hanning(32768)
    s = np.abs(np.fft.rfft(y))
    lo = int(150 * 32768 / R)
    return (s[lo:].argmax() + lo) * R / 32768


def test_analysis():
    assert abs(A.ana["bpm"] - 124) < .05 and abs(B.ana["bpm"] - 128) < .05 and len(A.wave) > 60 * 149


def test_sync():
    for key in (True, False):
        m = mixer()
        m.b.key = key
        m.a.toggle()
        go(m, 3)
        assert m.sync(m.b)
        m.b.toggle()
        go(m, 12)
        assert abs(m.b.bpm_now() - 124) < .1
        assert abs(m.error(m.b)) * 60 / 124 < .003, m.error(m.b)       # pod 3 ms
        m.a.pitch = 1.05                                                 # vedoucí deck zrychlí, druhý ho následuje
        go(m, 10)
        assert abs(m.b.bpm_now() - 130.2) < .1 and abs(m.error(m.b)) * 60 / 130 < .004, m.error(m.b)


def test_keylock():
    m = mixer()
    m.cross = 0
    m.a.pitch = 1.08
    m.a.toggle()
    y = go(m, 5)
    assert abs(freq(y) - 220) < 2, freq(y)
    want = (A.ana["grid_in"] + 5 * 1.08)
    assert abs(m.a.secs() - want) < .1
    m.a.key = False
    assert abs(freq(go(m, 3)) - 237.6) < 2
    assert np.abs(np.diff(y.mean(1))).max() < .5         # žádné lupance


def test_loop_cue():
    m = mixer()
    d = m.a
    d.toggle()
    go(m, 2.1)
    d.set_loop(4)
    a, b = d.loop
    assert abs((b - a) / d.beat_len() - 4) < 1e-6 and abs(d.beat(a) - round(d.beat(a))) < .01
    go(m, 9)
    assert a <= d.pos < b
    d.resize_loop(.5)
    go(m, 2)
    assert a <= d.pos < a + 2 * d.beat_len() + N
    d.loop_on = False
    go(m, 3)
    assert d.pos > b
    d.hot_cue(2)
    t = d.hot[2]
    ph = d.beat() % 1
    go(m, 4 * 60 / 124)
    d.hot_cue(2)
    m.render(N)
    assert abs(d.secs() - t) < .3 and abs(((d.beat() - ph + .5) % 1) - .5) < .1      # skok drží rytmus
    assert djmix.Loaded(A.track, A.track.path, R).hot[2] == t                           # cue body se pamatují
    d.hot_cue(2, clear=True)
    d.cue_press()
    m.render(N)
    assert not d.playing and abs(d.pos - d.cue) < 2
    d.cue_press()
    go(m, 1)
    d.cue_release()
    m.render(N)
    assert not d.playing and abs(d.pos - d.cue) < 2


def test_scratch():
    m = mixer()
    d = m.a
    d.toggle()
    go(m, 2)
    p = d.pos
    for i in range(40):
        d.scratch = p - i * 900
        m.render(N)
    assert d.pos < p - 20000 and d.vel < 0
    d.scratch = None
    go(m, 1)
    assert abs(d.vel - 1) < .001
    d.toggle()
    go(m, 1)
    assert d.vel == 0 and np.abs(go(m, .2)).max() < 1e-3


def test_channel_fx_record():
    m = mixer()
    m.cross = 0
    m.a.toggle()
    base = go(m, 3)

    def low(y):
        s = np.abs(np.fft.rfft(y.mean(1)[-32768:]))
        return s[20:140].sum()
    m.a.low = -40
    assert low(go(m, 3)) < low(base) * .05
    m.a.low = 0
    m.a.sweep = .8
    assert np.abs(go(m, 2)[-R:]).mean() < np.abs(base[-R:]).mean() * .3
    m.a.sweep = 0
    p = os.path.join(TMP, "set.mp3")
    m.record(p)
    for fx in djmix.FX:
        m.a.fx, m.a.fx_on = fx, True
        for _i in range(200):
            y, cue = m.render(N)
            assert np.isfinite(y).all()
            m.rec.feed(y)
    m.a.pfl = True
    m.a.fader = 0
    go(m, .1)
    y, cue = m.render(N)
    assert np.abs(y).max() < 1e-4 and np.abs(cue).max() > .01       # ve sluchátkách je slyšet i se staženým faderem
    assert m.stop_record() == p and abs(tags.read(p).duration - 600 * N / R) < .1


def test_speed():
    m = mixer()
    m.sync(m.b)
    for d in m.decks:
        d.toggle()
        d.low, d.fx_on, d.pitch = -6, True, 1.03
    t = time.perf_counter()
    go(m, 5)
    x = 5 / (time.perf_counter() - t)
    print("rychlost proti reálnému času: %.0f×" % x)
    assert x > 4


run(globals())
