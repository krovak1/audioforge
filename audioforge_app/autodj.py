"""Auto DJ: rozbor skladby (tempo, doby, tónina, vhodná místa) a plán přechodu. Bez Qt."""
import hashlib
import math
import os
import subprocess

import numpy as np

from . import store
from .streams import ffmpeg, NOWIN

RATE, HOP, WIN = 11025, 64, 512
FPS = RATE / HOP
VER = 3
# Camelotovo kolo: C dur = 8B, a moll = 8A
CAM_MAJ = [8, 3, 10, 5, 12, 7, 2, 9, 4, 11, 6, 1]
CAM_MIN = [5, 12, 7, 2, 9, 4, 11, 6, 1, 8, 3, 10]
KS_MAJ = np.array([6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88])
KS_MIN = np.array([6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17])


def _cache(path):
    try:
        st = os.stat(path)
        k = f"{VER}|{path}|{st.st_mtime}|{st.st_size}"
    except OSError:
        k = f"{VER}|{path}"
    return os.path.join(store.data_dir("analysis"), hashlib.sha1(k.encode()).hexdigest() + ".json")


def _decode(src, headers=None):
    p = subprocess.run([ffmpeg(), "-nostdin", "-v", "error", "-i", src, "-map", "0:a:0", "-ac", "1", "-ar", str(RATE),
                        "-t", "1500", "-f", "f32le", "pipe:1"], capture_output=True, timeout=300, **NOWIN)
    return np.frombuffer(p.stdout[:len(p.stdout) // 4 * 4], np.float32)


def _frames(x, win, hop):
    n = max(0, (len(x) - win) // hop + 1)
    return np.lib.stride_tricks.sliding_window_view(x, win)[::hop][:n]


def _onset(x):
    """Křivka úderů (celé pásmo) a zvlášť basů."""
    w = np.hanning(WIN).astype(np.float32)
    full, bass, prev = [], [], None
    fr = _frames(x, WIN, HOP)
    for i in range(0, len(fr), 4096):
        m = np.log1p(200 * np.abs(np.fft.rfft(fr[i:i + 4096] * w, axis=1)).astype(np.float32) / WIN)
        d = np.diff(m, axis=0, prepend=(prev if prev is not None else m[:1]))
        d = np.maximum(d, 0)
        full.append(d.sum(1))
        bass.append(d[:, 1:8].sum(1))
        prev = m[-1:]
    if not full:
        return np.zeros(1), np.zeros(1)
    a, b = np.concatenate(full), np.concatenate(bass)
    k = int(FPS * .4)
    box = np.ones(k) / k
    return (np.maximum(a - np.convolve(a, box, "same"), 0), np.maximum(b - np.convolve(b, box, "same"), 0))


def _score(env, T, step):
    """Pro periodu T (v rámcích) najde nejlepší posun mřížky; vrací (skóre, posun)."""
    ph = np.arange(0, T, step)
    k = np.arange(int((len(env) - 2) // T) - 1)
    if len(k) < 4:
        return 0.0, 0.0
    t = ph[:, None] + k[None, :] * T
    i = t.astype(int)
    f = t - i
    v = (env[i] * (1 - f) + env[i + 1] * f).mean(1)
    j = int(v.argmax())
    return float(v[j]), float(ph[j])


def _tempo(env):
    e = env - env.mean()
    n = 1 << int(math.ceil(math.log2(len(e) * 2)))
    ac = np.fft.irfft(np.abs(np.fft.rfft(e, n)) ** 2, n)[:int(FPS * 4)]
    if ac[0] <= 0:
        return 0.0, 0.0
    ac = ac / ac[0]
    bpm = np.arange(70, 185, .25)
    lag = 60 * FPS / bpm

    def at(m):
        return np.interp(lag * m, np.arange(len(ac)), ac)
    s = at(1) + .6 * at(2) + .4 * at(4) + .25 * at(.5)
    s *= np.exp(-.5 * (np.log2(bpm / 124) / .55) ** 2)
    b0 = bpm[int(s.argmax())]
    best = (0, b0, 0)
    seg = env[len(env) // 2 - int(FPS * 60):][:int(FPS * 120)] if len(env) > FPS * 130 else env
    for span, st in ((.02, .1), (.0016, .01)):
        c = best[1]
        best = max(_score(seg, 60 * FPS / b, 1 if st > .05 else .5) + (b,)
                   for b in np.arange(c * (1 - span), c * (1 + span), st))
        best = (best[0], best[2], best[1])
    # taneční hudba má celá čísla – malou chybu měření srovnáme
    b = best[1]
    if abs(b - round(b)) < .04:
        b = float(round(b))
    conf = best[0] / (seg.mean() * 1 + 1e-9)
    return float(b), float(conf)


def _grid(env, bass, bpm, a, b):
    """Přesná poloha první doby taktu v úseku a–b (sekundy)."""
    ia, ib = int(a * FPS), int(b * FPS)
    e = env[ia:ib]
    T = 60 * FPS / bpm
    _s, ph = _score(e, T, .25)
    bs = bass[ia:ib]
    k = np.arange(int((len(bs) - 2) // T) - 1)
    lift = [bs[(ph + (k[k % 4 == q]) * T).astype(int)].mean() if (k % 4 == q).any() else 0 for q in range(4)]
    q = int(np.argmax(lift)) if max(lift) > 1.15 * (np.mean(lift) + 1e-9) else 0
    return (ia + ph + q * T + WIN / 2 / HOP) / FPS + .008     # střed okna + zpoždění náběhu = skutečný čas úderu


def _key(x):
    n = 8192
    x = x[len(x) // 4: len(x) // 4 + RATE * 90]
    if len(x) < n:
        return ""
    m = np.abs(np.fft.rfft(_frames(x, n, n // 2) * np.hanning(n), axis=1)).mean(0)
    f = np.fft.rfftfreq(n, 1 / RATE)
    ok = (f > 110) & (f < 2000)
    pc = np.round(12 * np.log2(f[ok] / 261.626)).astype(int) % 12
    ch = np.bincount(pc, np.sqrt(m[ok]), 12) / np.maximum(np.bincount(pc, minlength=12), 1)
    ch = ch - ch.mean()
    r = [(float(np.corrcoef(np.roll(p, k), ch)[0, 1]), t[k], s) for k in range(12)
         for p, t, s in ((KS_MAJ, CAM_MAJ, "B"), (KS_MIN, CAM_MIN, "A"))]
    _c, num, s = max(r)
    return f"{num}{s}"


def analyze(track, src=None):
    """Slovník s rozborem; výsledek se ukládá, podruhé je hned."""
    cp = _cache(track.path)
    d = store.read_json(cp)
    if d:
        return d
    x = _decode(src or track.path)
    if len(x) < RATE * 20:
        d = {"bpm": 0, "conf": 0, "dur": len(x) / RATE, "key": "", "wave": [], "in": 0, "out": len(x) / RATE}
        if len(x):
            store.write_json(cp, d)
        return d
    dur = len(x) / RATE
    n = len(x) // RATE * RATE
    rms = np.sqrt((x[:n].reshape(-1, RATE // 5) ** 2).mean(1))       # po 0,2 s
    loud = np.percentile(rms, 85) + 1e-9
    act = np.nonzero(rms > loud * .12)[0]
    first, last = act[0] * .2, (act[-1] + 1) * .2
    env, bass = _onset(x)
    bpm, conf = _tempo(env)
    d = {"dur": round(dur, 3), "bpm": round(bpm, 3), "conf": round(conf, 2), "key": _key(x),
         "in": round(float(first), 3), "out": round(float(last), 3)}
    if bpm and conf > 1.6:
        span = min(50, (last - first) / 2)
        d["grid_in"] = round(_grid(env, bass, bpm, first, first + span), 4)
        d["grid_out"] = round(_grid(env, bass, bpm, last - span, last), 4)
        # konec s plnou energií: odtud dál už jen dohrává
        s = np.convolve(rms, np.ones(20) / 20, "same")
        hi = np.nonzero(s > loud * .55)[0]
        d["full_out"] = round(float(min(last, (hi[-1] + 1) * .2)) if len(hi) else float(last), 3)
    k = max(1, len(rms) // 240)
    w = rms[:len(rms) // k * k].reshape(-1, k).max(1)
    d["wave"] = [round(float(v), 3) for v in np.clip(w / (w.max() + 1e-9), 0, 1)]
    store.write_json(cp, d)
    return d


def ratio(a, b):
    """Poměr rychlosti pro srovnání tempa b na a; poloviční a dvojnásobné tempo sedí taky."""
    if not a or not b:
        return 0
    return min((a / b * k for k in (.5, 1, 2)), key=lambda r: abs(math.log(r)))


def key_distance(a, b):
    """0 = harmonicky sedí, 1 = ujde, 2 = tluče se."""
    if not a or not b:
        return 1
    na, nb, sa, sb = int(a[:-1]), int(b[:-1]), a[-1], b[-1]
    step = min((na - nb) % 12, (nb - na) % 12)
    if sa == sb and step <= 1 or sa != sb and step == 0:
        return 0
    return 1 if step <= 2 else 2


def matchable(a, b, limit=.08):
    return "grid_out" in a and "grid_in" in b and abs(ratio(a["bpm"], b["bpm"]) - 1) <= limit


STYLES = ("auto", "bass", "smooth", "filter", "echo", "cut")


def plan(a, b, beats=16, now=None, limit=.08, style="auto", latest=None):
    """(Plan, začátek další skladby v s). now = mixnout co nejdřív od této pozice,
    latest = nejpozději začít tady (hraje se jen část skladby)."""
    from .engine import Plan
    if style == "auto":         # tóniny se tlučou: krátce přes filtr, jinak dlouhé prolnutí s prohozením basů
        clash = key_distance(a.get("key"), b.get("key")) == 2
        style, beats = ("filter", min(beats, 16)) if clash else ("bass", beats)
    if style != "echo" and matchable(a, b, limit):
        r = ratio(a["bpm"], b["bpm"])
        beat = 60 / a["bpm"]
        length = beats * beat
        start_in = b["grid_in"]
        bar_b = 240 / b["bpm"]
        while start_in - bar_b >= max(0.0, b["in"] - .05):
            start_in -= bar_b
        bar = beat * 4
        if now is None:
            end = max(a["grid_out"], min(a["out"], a["full_out"] + length * .5))
            want = end - length
            if latest is not None:
                want = min(want, latest)
        else:
            want = now
        g = a["grid_out"]
        k = (want - g) / bar
        out_at = g + (math.ceil(k) if now is not None else math.floor(k)) * bar
        if out_at < 0 or out_at + length > a["dur"]:
            out_at = max(0, out_at - bar) if out_at > bar else out_at
        # skutečné tempo b po vynásobení: Plan počítá speed = bpm_out / bpm_in
        return Plan("beat", out_at, length, beat, a["bpm"], a["bpm"] / r, style), max(0.0, start_in)
    if now is None and latest is not None and latest < a["out"] - 8:
        now = latest
    if now is not None or "grid_out" in a and a["conf"] > 2:
        beat = 60 / a["bpm"] if a.get("bpm") else .5
        if "grid_out" in a:
            bar = beat * 4
            k = ((now if now is not None else a["full_out"]) - a["grid_out"]) / bar
            at = a["grid_out"] + (math.ceil(k) if now is not None else math.floor(k)) * bar
        else:
            at = now
        return Plan("echo", max(.1, at), beat * 6, beat), max(0.0, b.get("grid_in", b["in"]) if "grid_in" in b and b["grid_in"] - b["in"] < 4 else b["in"])
    return Plan("fade", max(0, a["out"] - 6), 6), b["in"]


def order(items, start=None):
    """Seřadí [(klíč, rozbor)] tak, aby se tempo a tónina měnily co nejméně. Bez rozboru na konec."""
    good = [i for i in items if i[1] and i[1].get("bpm")]
    bad = [i for i in items if i not in good]
    if not good:
        return items
    cur = next((i for i in good if i[0] == start), None) or min(good, key=lambda i: i[1]["bpm"])
    out = [cur]
    good.remove(cur)
    while good:
        a = out[-1][1]
        cur = min(good, key=lambda i: abs(math.log(ratio(a["bpm"], i[1]["bpm"]))) * 12
                  + key_distance(a["key"], i[1]["key"]) * .35 + (0 if i[1]["bpm"] >= a["bpm"] else .1))
        out.append(cur)
        good.remove(cur)
    return out + bad
