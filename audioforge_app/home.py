"""Výběr hudby pro kartu Domů: jen z místní knihovny a uložených playlistů. Bez Qt."""
import datetime
import os
import random
import re
import time
from collections import Counter, defaultdict, namedtuple

from . import library, playlistio, store
from .library import COLS, fold
from .tags import Track

Row = namedtuple("Row", COLS + ("mtime", "added", "plays", "last"))
MIX_LEN, MIXES, MIN_POOL = 50, 6, 15
NOGENRE = {"", "other", "unknown", "misc", "genre", "none", "ostatni", "jine", "neznamy", "undefined", "unclassifiable", "default"}


def load():
    db = library.connect()
    try:
        text = {"title", "artist", "album", "albumartist", "year", "genre"}
        sel = ",".join(c if c in ("path", "gain") else f"COALESCE({c},{chr(39) * 2 if c in text else 0})" for c in Row._fields)
        return [Row(*r) for r in db.execute(f"SELECT {sel} FROM tracks ORDER BY path")]
    finally:
        db.close()


def tracks(rows):
    return [Track(**{c: getattr(r, c) for c in COLS}, tagged=True) for r in rows]


def item(kind, key, title, sub, rows, covers=None):
    return {"kind": kind, "key": key, "title": title, "sub": sub, "rows": rows,
            "covers": covers if covers is not None else [(rows[0].path, rows[0].mtime)] if rows else []}


def mosaic(rows):
    """Čtyři různé obaly do jednoho čtverce."""
    out, seen = [], set()
    for r in rows:
        k = fold(r.album) or os.path.dirname(r.path)
        if k not in seen:
            seen.add(k)
            out.append((r.path, r.mtime))
        if len(out) == 4:
            return out
    return out[:1]


def names(rows, n=3):
    """Nejčastější interpreti."""
    return [a for a, _c in Counter(r.artist for r in rows if r.artist).most_common(n)]


def albums(rows, various):
    """Alba v pořadí stop. Bez interpreta alba se drží pohromadě podle složky (výběry)."""
    g = defaultdict(list)
    for r in rows:
        if r.album:
            g[(fold(r.album), fold(r.albumartist) or os.path.dirname(r.path))].append(r)
    out = []
    for k, rs in g.items():
        rs.sort(key=lambda r: (r.discno or 0, r.trackno or 0, r.path))
        who = rs[0].albumartist or (rs[0].artist if len({fold(r.artist) for r in rs}) == 1 else various)
        year = max((r.year for r in rs), default="")
        out.append(item("album", "|".join(k), rs[0].album, " · ".join(x for x in (who, year) if x), rs))
    return out


def genres(rows):
    """{klíč: (název, skladby)}; „House/Dance“ patří do obou."""
    g, nm = defaultdict(list), defaultdict(Counter)
    for r in rows:
        for x in {y.strip() for y in re.split(r"[/;,|\\]+", r.genre or "")}:
            k = fold(x)
            if k not in NOGENRE and not k.isdigit():
                g[k].append(r)
                nm[k][x] += 1
    return {k: (nm[k].most_common(1)[0][0], rs) for k, rs in g.items()}


def decades(rows):
    g = defaultdict(list)
    for r in rows:
        if re.fullmatch(r"(19|20)\d\d", r.year or ""):
            g[int(r.year) // 10 * 10].append(r)
    return dict(g)


def songs(rows):
    """Bez hodinových setů a krátkých zvuků."""
    return [r for r in rows if not r.duration or 60 <= r.duration <= 900]


PER_ARTIST, PER_ALBUM, MIN_MIX = 3, 4, 25


def lead(r):
    """Hlavní interpret: „A*Teens, Host“ i „A*Teens feat. Host“ jsou pořád A*Teens."""
    a = re.split(r"\s*(?:,|;|/| & | feat\.? | ft\.? | featuring | vs\.? | x )\s*", fold(r.artist), maxsplit=1)[0].strip()
    return a or "?" + (fold(r.album) or os.path.dirname(r.path))


def variety(pool):
    """Kolik skladeb jde z výběru vzít, aby v něm nepřevládl jeden interpret nebo album."""
    al = defaultdict(Counter)
    for r in pool:
        al[fold(r.album) or r.path][lead(r)] += 1
    per = Counter()
    for c in al.values():
        left = PER_ALBUM
        for a, n in c.items():
            k = min(n, left, PER_ARTIST)
            per[a] += k
            left -= k
    return sum(min(n, PER_ARTIST) for n in per.values())


def pick(pool, n, rng, now=0.0, loose=False):
    """Náhodně, ale častěji to, co posluchač hraje. Od interpreta i z alba jen pár skladeb a ne za sebou.
    loose: malá knihovna, radši opakovat interprety než mít krátký mix."""
    def weight(r):
        w = 1 + min(r.plays or 0, 20) * .5
        return w * (.3 if now - (r.last or 0) < 86400 else 1)
    order = sorted(pool, key=lambda r: rng.random() ** (1 / weight(r)), reverse=True)
    out, seen = [], set()
    for k in (1, 3, 10 ** 6) if loose else (1,):
        c, al = Counter(lead(r) for r in out), Counter(fold(r.album) for r in out if r.album)
        for r in order:
            if len(out) >= n:
                break
            a, b, song = lead(r), fold(r.album), (lead(r), fold(r.title))
            if r.path in seen or song in seen or c[a] >= PER_ARTIST * k or b and al[b] >= PER_ALBUM * k:
                continue
            out.append(r)
            seen |= {r.path, song}
            c[a] += 1
            al[b] += 1
    rng.shuffle(out)
    for i in range(1, len(out)):
        if out[i].artist and out[i].artist == out[i - 1].artist:
            j = next((j for j in range(i + 1, len(out)) if out[j].artist != out[i].artist), None)
            if j:
                out[i], out[j] = out[j], out[i]
    return out


def decade_name(d):
    return f"{d}–{d + 9}"


def _make_daily(rows, day, now):
    rng, pool = random.Random(day), songs(rows)
    themes = [(n, rs) for _k, (n, rs) in sorted(genres(pool).items()) if variety(rs) >= MIN_MIX]
    # oblíbené žánry mají větší šanci, ale každý den to vyjde jinak
    themes.sort(key=lambda t: rng.random() ** (1 / sum(1 + 2 * min(r.plays or 0, 20) for r in t[1]) ** .5), reverse=True)
    rest = [(decade_name(d), rs) for d, rs in sorted(decades(pool).items()) if variety(rs) >= MIN_MIX]
    rng.shuffle(rest)
    small = variety(pool) < MIN_MIX * 2
    used, out = set(), []
    for name, rs in themes + rest + [("", pool)] * MIXES:
        if len(out) == MIXES:
            break
        free = [r for r in rs if r.path not in used]
        if variety(free) >= MIN_MIX or small and not name and len(free) >= MIN_POOL:
            m = pick(free, MIX_LEN, rng, now, small)
            used |= {r.path for r in m}
            out.append({"name": name, "paths": [r.path for r in m]})
    return out


def daily(rows, today=None, now=None):
    """Mixy na dnešek: přes den zůstávají stejné, o půlnoci se složí nové."""
    today = today or datetime.date.today().isoformat()
    f = os.path.join(store.data_dir(), "daily.json")
    d = store.read_json(f, {})
    d = d if isinstance(d, dict) else {}
    by = {r.path: r for r in rows}

    def build():
        return [(m["name"], [by[p] for p in m["paths"] if p in by]) for m in d.get("mixes", [])]
    ms = build() if d.get("day") == today and d.get("v") == 2 else []
    # složka s hudbou se mezitím změnila: mix, ze kterého zbylo málo, nemá cenu ukazovat
    if not ms or any(len(rs) < len(m["paths"]) * .7 for (_n, rs), m in zip(ms, d["mixes"])):
        d = {"v": 2, "day": today, "mixes": _make_daily(rows, today, time.time() if now is None else now)}
        store.write_json(f, d)
        ms = build()
    return [item("mix", f"daily{i}", f"Daily Mix {i}", " · ".join(x for x in (n, ", ".join(names(rs))) if x), rs, mosaic(rs))
            for i, (n, rs) in enumerate(ms, 1) if rs]


def saved(rows, folder):
    """Uložené playlisty; co z nich je v knihovně, má i obal."""
    by, out = {r.path: r for r in rows}, []
    try:
        fs = sorted((f for f in os.listdir(folder) if f.lower().endswith(".m3u8")), key=str.lower)
    except OSError:
        return out
    for f in fs:
        try:
            ts = playlistio.load(os.path.join(folder, f))
        except (OSError, ValueError):
            continue
        rs = [by[t.path] for t in ts if t.path in by]
        if ts:
            it = item("saved", f, f[:-5], ", ".join(names(rs)), rs, mosaic(rs))
            it["tracks"] = ts
            out.append(it)
    return out


def random_playlist(rows, lists, rng, anything, avoid=None):
    """Uložený playlist, nebo namátkou složený z jednoho žánru, desetiletí či ze všeho. avoid: co je vidět teď."""
    pool = songs(rows)
    lists = [x for x in lists if x["key"] != avoid]
    g = [(n, rs) for _k, (n, rs) in sorted(genres(pool).items()) if variety(rs) >= MIN_MIX]
    d = [(decade_name(k), rs) for k, rs in sorted(decades(pool).items()) if variety(rs) >= MIN_MIX]
    g, d, rest = ([t for t in x if "random:" + t[0] != avoid] for x in (g, d, [(anything, pool)] if pool else []))
    kinds = [lists] * min(2, len(lists)) + [g] * min(2, len(g)) + [x for x in (d, rest) if x]
    if not kinds:
        return None
    k = rng.choice(kinds)
    if k is lists:
        return rng.choice(lists)
    name, rs = rng.choice(k)
    m = pick(rs, MIX_LEN, rng, loose=variety(rs) < MIN_MIX)
    return item("mix", "random:" + name, name, ", ".join(names(m)), m, mosaic(m))


def random_album(als, rng, avoid=None):
    als = [a for a in als if a["key"] != avoid]
    big = [a for a in als if len(a["rows"]) >= 4] or als
    return rng.choice(big) if big else None


# id řady, název, výchozí zapnuto
SECTIONS = [("daily", "Daily Mix", True), ("recent", "Naposledy hrané", True), ("added", "Nově přidaná alba", True),
            ("random", "Náhodný výběr alb", True), ("saved", "Moje playlisty", True), ("top_genres", "Nejčastější žánry (4 řady)", False),
            ("top", "Nejhranější skladby", False), ("forgotten", "Dlouho nehrané", False), ("decades", "Desetiletí", False)]


def layout():
    """Uložené pořadí doplněné o řady, které přibyly v nové verzi."""
    known = {k for k, _n, _on in SECTIONS}
    lay = [{"id": x["id"], "on": bool(x.get("on"))} for x in store.get("home") if isinstance(x, dict)
           and (x.get("id") in known or str(x.get("id")).startswith("genre:"))]
    have = {x["id"] for x in lay}
    return lay + [{"id": k, "on": on} for k, _n, on in SECTIONS if k not in have]


def build(seed, folder, text):
    """Všechno pro kartu Domů. text: přeložené popisky. Volá se na pozadí."""
    rows = load()
    als = albums(rows, text["various"])
    lists = saved(rows, folder)
    rng, now = random.Random(seed), time.time()
    out = []
    gs = None
    for x in layout():
        if not x["on"]:
            continue
        k, its, name = x["id"], [], None
        if k == "daily":
            its = daily(rows)
        elif k == "recent":
            its = sorted((a for a in als if any(r.last for r in a["rows"])), key=lambda a: -max(r.last for r in a["rows"]))[:20]
        elif k == "added":
            its = sorted(als, key=lambda a: (-max(r.added for r in a["rows"]) // 86400, -max(r.mtime for r in a["rows"])))[:20]
        elif k == "random":
            big = [a for a in als if len(a["rows"]) >= 4] or als
            its = rng.sample(big, min(20, len(big)))
        elif k == "saved":
            its = lists
        elif k == "top":
            rs = sorted((r for r in rows if r.plays), key=lambda r: -r.plays)[:20]
            its = [item("song", r.path, r.title, r.artist, [r]) for r in rs]
        elif k == "forgotten":
            rs = sorted((r for r in rows if r.plays and now - (r.last or 0) > 60 * 86400), key=lambda r: (-r.plays, r.last))[:20]
            its = [item("song", r.path, r.title, r.artist, [r]) for r in rs]
        elif k == "decades":
            for d, rs in sorted(decades(songs(rows)).items()):
                if variety(rs) >= MIN_MIX:
                    m = pick(rs, MIX_LEN, rng)
                    its.append(item("mix", f"d{d}", decade_name(d), ", ".join(names(m)), m, mosaic(m)))
        else:
            gs = genres(songs(rows)) if gs is None else gs
            want = sorted(gs, key=lambda g: -len(gs[g][1]))[:4] if k == "top_genres" else [k[6:]]
            for g in want:
                if g in gs:
                    ga = albums(gs[g][1], text["various"])
                    m = pick(gs[g][1], MIX_LEN, rng, loose=True)
                    mix = item("mix", "g:" + g, text["mix"].format(n=gs[g][0]), ", ".join(names(m)), m, mosaic(m))
                    out.append((f"{k}#{g}", gs[g][0], [mix] + rng.sample(ga, min(19, len(ga)))))
            continue
        if its:
            out.append((k, name, its))
    return {"rows": rows, "albums": als, "lists": lists, "shelves": out}
