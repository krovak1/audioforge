"""Výběr hudby pro kartu Domů: jen z místní knihovny a uložených playlistů. Bez Qt."""
import datetime
import os
import random
import math
import re
import time
from collections import Counter, defaultdict, namedtuple

from . import library, playlistio, store
from .library import COLS, fold
from .tags import Track



class Row(namedtuple("Row", COLS + ("mtime", "added", "plays", "last", "fav"), defaults=(0,))):
    __slots__ = ()

    @property
    def kind(self):
        return "dav" if library.is_cloud(self.path) else "file"


# odkud Domů vybírá; „first“ = přednost, z druhého zdroje jen trochu
FROM = [("local_first", "Hlavně počítač"), ("cloud_first", "Hlavně cloud"), ("local", "Jen počítač"), ("cloud", "Jen cloud"), ("all", "Všechno stejně")]
MIX_LEN, MIXES, MIN_POOL = 50, 6, 15
NOGENRE = {"", "other", "unknown", "misc", "genre", "none", "ostatni", "jine", "neznamy", "undefined", "unclassifiable", "default"}


def load(src="all"):
    """Celá knihovna; skladba, která je v počítači i v cloudu, jen jednou."""
    db = library.connect()
    try:
        text = {"title", "artist", "album", "albumartist", "year", "genre"}
        sel = ",".join(c if c in ("path", "gain") else f"COALESCE({c},{chr(39) * 2 if c in text else 0})" for c in Row._fields)
        return [Row(*r) for r in db.execute(f"SELECT {sel} FROM tracks WHERE {library.visible(src)} ORDER BY path")]
    finally:
        db.close()


def tracks(rows):
    return [Track(**{c: getattr(r, c) for c in COLS}, tagged=True, kind=r.kind) for r in rows]


def chosen():
    """Řádky knihovny podle nastavení „Domů vybírá hudbu“."""
    m = store.get("home_from")
    return load(m if m in ("local", "cloud") else "all")


def source(rows, day=None):
    """Z čeho se skládají výběry: přednostní zdroj a k němu trochu hudby z druhého (nejvýš čtvrtina, u malé knihovny víc)."""
    m = store.get("home_from")
    if m == "all":
        return rows
    first = [r for r in rows if (r.kind == "dav") == m.startswith("cloud")]
    rest = [r for r in rows if (r.kind == "dav") != m.startswith("cloud")]
    if m in ("local", "cloud") or not rest:
        return first
    if not first:
        return rest
    g, room = defaultdict(list), max(len(first) // 4, 300 - len(first))
    for r in rest:
        g[fold(r.album) or os.path.dirname(r.path)].append(r)
    ks = sorted(g)
    random.Random(day or datetime.date.today().isoformat()).shuffle(ks)
    for k in ks:
        if len(g[k]) <= room:
            first = first + g[k]
            room -= len(g[k])
    return first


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
        w = 1 + min(r.plays or 0, 20) * .5 + (6 if r.fav else 0)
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


# příbuzné žánry patří k sobě; rozhoduje první shoda, proto je Metal před Rockem a Taneční před Popem
STYLES = [
    ("kids", "child kids detsk pohad"), ("xmas", "christmas xmas vanoc koled"),
    ("film", "classic klasi soundtrack score film opera baro symphon ost"), ("metal", "metal djent grindcore"),
    ("calm", "ambient chill lounge downtempo relax meditat trip-hop"), ("rap", "hip-hop hiphop rap r&b rnb trap soul funk urban"),
    ("dance", "dance euro house techno trance edm electro disco drum dnb hardstyle rave dubstep club bass breakbeat jungle hardcore tanec"),
    ("reggae", "reggae ska latin salsa dub bachata"), ("jazz", "jazz blues swing bossa"),
    ("folk", "folk country tramp bluegrass acoustic celtic singer pisnickar"), ("brass", "dechov lidov polka cimbal"),
    ("rock", "rock punk grunge indie alternativ bigbit emo"), ("pop", "pop schlager chanson oldies")]
STYLES = [(k, w.split()) for k, w in STYLES]
STYLE_NAMES = {"kids": "Pro děti", "xmas": "Vánoce", "film": "Film a klasika", "metal": "Metal", "calm": "Klidná", "rap": "Hip-hop a R&B", "dance": "Taneční",
               "reggae": "Reggae a latino", "jazz": "Jazz a blues", "folk": "Folk a country", "brass": "Dechovka a lidové", "rock": "Rock", "pop": "Pop", "oldies": "Oldies"}


def style(genre):
    """„Eurodance“, „Vocal Trance“ i „House“ jsou jeden styl. Neznámý žánr je styl sám pro sebe, prázdný nic."""
    for g in re.split(r"[/;,|\\]", genre or ""):
        k = fold(g.strip()).replace("hip hop", "hip-hop").replace("trip hop", "trip-hop")
        if k in NOGENRE or k.isdigit():
            continue
        words = set(re.split(r"[ _-]", k))      # krátká slova jen celá: „rap“ není v „therapy“
        return next((s for s, ws in STYLES if any((w in words or k == w or w == "pop" and k.endswith(w)) if len(w) <= 3 else w in k for w in ws)), k)
    return ""


def styles(rows):
    """{cesta: styl}; chybí-li žánr, převezme se ten, který má interpret nejčastěji."""
    memo, who, own = {}, defaultdict(Counter), {}
    for r in rows:
        if r.genre not in memo:
            memo[r.genre] = style(r.genre)
        own[r.path] = memo[r.genre]
        if own[r.path]:
            who[lead(r)][own[r.path]] += 1
    return {r.path: own[r.path] or (who[lead(r)].most_common(1)[0][0] if lead(r) in who else "") for r in rows}


def told(rows):
    """Jen skladby, které mají v souboru vyplněného interpreta i název; ostatní do výběrů nepatří."""
    return [r for r in songs(rows) if r.artist and r.title and not r.bare]


def theme_name(style_, decade, names_=STYLE_NAMES):
    """Styl z tabulky, nebo přímo žánr („genre:Eurodance“)."""
    s = style_[6:] if style_.startswith("genre:") else names_.get(style_) or style_[:1].upper() + style_[1:]
    return " · ".join(x for x in (s, decade_name(decade) if decade else "") if x)


OLD = 1980          # starší pop a rock jsou Oldies


def themes(pool):
    """[(skupina, téma, desetiletí nebo 0, skladby)]: styl, jeho období, užší žánr (Eurodance v Taneční) a Oldies.
    Skladby různých stylů se v jednom tématu nikdy nesejdou, jen Oldies berou starý pop i rock."""
    st, g, out = styles(pool), defaultdict(list), []
    old = [r for r in pool if (r.year or "").isdigit() and 1900 < int(r.year) < OLD and st[r.path] in ("pop", "rock", "")]
    if variety(old) >= MIN_POOL:
        out.append(("oldies", "oldies", 0, old))
        gone = {r.path for r in old}
        pool = [r for r in pool if r.path not in gone]
    for r in pool:
        g[st[r.path]].append(r)
    for k, rs in sorted(g.items()):
        dec = {d: x for d, x in sorted(decades(rs).items()) if variety(x) >= MIN_MIX}
        out += [(k, k, d, x) for d, x in dec.items()]
        if not k:
            continue
        rest = [r for r in rs if not (r.year or "").isdigit() or int(r.year) // 10 * 10 not in dec]
        if variety(rest) >= MIN_POOL:
            out.append((k, k, 0, rest))
        for gk, (nm, x) in sorted(genres(rs).items()):
            # „Rock“ ve stylu Rock není nic navíc; „Rock/Pop“ rozhodl už styl
            if gk != k and fold(STYLE_NAMES.get(k, "")) != gk and style(nm) == k and len(x) < .9 * len(rs) and variety(x) >= MIN_MIX:
                out.append((k, "genre:" + nm, 0, x))
    return out


def _make_daily(rows, day, now):
    rng, pool = random.Random(day), told(rows)
    # oblíbené styly mají větší šanci, ale každý den to vyjde jinak
    th = sorted(themes(pool), key=lambda t: rng.random() ** (1 / sum(1 + 2 * min(r.plays or 0, 20) + (20 if r.fav else 0) for r in t[3]) ** .5), reverse=True)
    used, per, out = Counter(), Counter(), []

    def take(rs, g, k, d, n=MIX_LEN, loose=False):
        m = pick(rs, n, rng, now, loose)
        used.update(r.path for r in m)
        per[g] += 1
        out.append((g, {"style": k, "decade": d, "paths": [r.path for r in m]}))
    # nejdřív každý styl jednou, pak víckrát stejný styl s jinými skladbami, nakonec i menší výběry
    for cap, least in ((1, MIN_MIX), (2, MIN_MIX), (MIXES, MIN_MIX), (MIXES, MIN_POOL)):
        for g, k, d, rs in th:
            free = [r for r in rs if not used[r.path]]
            if len(out) < MIXES and per[g] < cap and variety(free) >= least:
                take(free, g, k, d)
    # pořád málo: stejný styl znovu, přednost mají skladby, které dnes ještě v žádném mixu nejsou
    big = [t for t in th if variety(t[3]) >= MIN_MIX]
    for i in range(MIXES - len(out) if big else 0):
        g, k, d, rs = big[i % len(big)]
        order = sorted(rs, key=lambda r: (used[r.path], rng.random()))
        take(order[:max(60, len(order) // 2)], g, k, d, 30, True)
    # hudba bez žánrů a roků nebo úplně malá knihovna: radši něco než nic
    while not th and len(out) < MIXES:
        free = [r for r in pool if not used[r.path]]
        small = variety(free) < MIN_MIX
        if small and len(free) < MIN_POOL:
            break
        take(free, "", "", 0, loose=small)
    order = list(dict.fromkeys(g for g, _m in out))        # mixy stejného stylu vedle sebe
    return [m for _g, m in sorted(out, key=lambda x: order.index(x[0]))]


def daily(rows, today=None, now=None, names_=STYLE_NAMES):
    """Mixy na dnešek: přes den zůstávají stejné, o půlnoci se složí nové."""
    today = today or datetime.date.today().isoformat()
    f = os.path.join(store.data_dir(), "daily.json")
    d = store.read_json(f, {})
    d = d if isinstance(d, dict) else {}
    by = {r.path: r for r in rows}

    def build():
        return [(theme_name(m["style"], m["decade"], names_), [by[p] for p in m["paths"] if p in by]) for m in d.get("mixes", [])]
    ms = build() if d.get("day") == today and d.get("v") == 4 else []
    # složka s hudbou se mezitím změnila: mix, ze kterého zbylo málo, nemá cenu ukazovat
    if not ms or any(len(rs) < len(m["paths"]) * .7 for (_n, rs), m in zip(ms, d["mixes"])):
        d = {"v": 4, "ts": int(time.time() * 1000), "day": today, "mixes": _make_daily(rows, today, time.time() if now is None else now)}
        store.write_json(f, d)
        ms = build()
    from . import share
    ms = share.mixes(rows, today, d.get("ts") or 0) or ms       # stejné mixy jako na zařízení, které je dnes složilo první
    return [item("mix", f"daily{i}", f"Daily Mix {i}", " · ".join(x for x in (n, ", ".join(names(rs))) if x), rs, mosaic(rs))
            for i, (n, rs) in enumerate(ms, 1) if rs]


# --- Proud: hudba podle posluchače, která nekončí ---
TAIL = re.compile(r"\s*(?:[(\[][^()\[\]]*\b(?:{0})\b[^()\[\]]*[)\]]|\s-\s[^-]*\b(?:{0})\b[^-]*|\s(?:feat|ft)\.?\s.*)$".format(
    r"remaster\w*|version|verze|edit|mix|remix|live|mono|stereo|feat|ft|bonus|single|album|explicit|original|extended|radio|club|demo|acoustic"))


def core(title):
    """Název bez „(Remastered 2011)“, „- Radio Edit“ a podobně: jiné vydání je pořád stejná skladba."""
    t = fold(title)
    while True:
        k = TAIL.sub("", t).strip()
        if not k or k == t:
            return t
        t = k


def song(r):
    """Klíč skladby společný pro všechny kopie i zařízení; stejný dělá Home.song v mobilu."""
    return lead(r) + "|" + core(r.title)


MONTH = 30 * 86400


def stream(rows, last, skips, n, rng, now, keep=False, heard=None):
    """Dalších n skladeb Proudu za last (konec fronty). Vychází z oblíbených interpretů a stylů, přeskakované ubere a každou třetí
    vybere z těch, které ještě nehrály. Co hrálo za posledních čtrnáct dní (heard: {klíč skladby: čas}, ze všech zařízení), se nevrátí, dokud se
    nevystřídá půlka jeho stylu. Styl drží několik skladeb za sebou; keep: drží ho pořád (pokračování po konci playlistu)."""
    pool = told(rows)
    st = styles(pool)
    key = {r.path: song(r) for r in pool}
    who, liked, when = Counter(), Counter(), dict(heard or {})
    for r in pool:
        n0 = min(r.plays or 0, 30) + (10 if r.fav else 0)      # srdíčko platí jako deset poslechů interpreta i stylu
        if n0:
            who[lead(r)] += n0
            liked[st[r.path]] += n0
        if r.last and r.last > when.get(key[r.path], 0):
            when[key[r.path]] = r.last
    group, acts = defaultdict(set), defaultdict(set)
    for r in pool:
        group[st[r.path]].add(key[r.path])
        acts[st[r.path]].add(lead(r))
    rested = set()          # odpočívají: naposledy hrané skladby, nejvýš půlka každého stylu
    for g in group.values():
        rested.update(sorted((k for k in g if when.get(k, 0) > now - MONTH / 2), key=lambda k: -when[k])[:len(g) // 2])
    today = Counter(k.split("|", 1)[0] for k, t in when.items() if t > now - 86400)

    def weight(r):
        a, k = lead(r), key[r.path]
        w = 1 + min(16, 2.4 * who[a] ** .5) + (.5 * liked[st[r.path]] ** .5 if st[r.path] else 0) + .3 * min(r.plays or 0, 20) + (4 if r.fav else 0)
        age = now - when.get(k, 0)
        rest = 1e-4 if k in rested else .01 if age < 14400 else .1 if age < 86400 else .5 if age < 7 * 86400 else .7 if age < MONTH else 1
        return w * rest * .75 ** min(today[a], 8) * .5 ** min(skips.get(a, 0), 6)

    def luck(w):            # vážené losování: vyhrává největší; logaritmus se nezaokrouhlí na nulu ani u malých vah
        return math.log(1 - rng.random()) / w
    used = {r.path for r in last}
    had = {song(r) for r in last}
    base = [(r, weight(r)) for r in pool if r.path not in used and key[r.path] not in had]
    if len(base) > 2000:        # velká knihovna: stačí losovat z předvýběru
        base.sort(key=lambda x: luck(x[1]), reverse=True)
        base = base[:1600] + rng.sample([x for x in base[1600:] if key[x[0].path] not in when] or base[1600:], 200)
    base = [(r, w, lead(r), fold(r.album), st[r.path], int(r.year) if (r.year or "").isdigit() else 0) for r, w in base]
    by = {r.path: r for r in pool}
    out = [by.get(r.path, r) for r in last[-20:]]
    skip = len(out)
    for i in range(n):
        disc = {fold(r.album) for r in out[-8:]} - {""}
        # skladba mimo výběr (jiná kopie, bez značek) má styl aspoň podle žánru
        ref = out[skip - 1 if keep and skip else -1] if out else None        # keep: pořád podle konce původní fronty
        cur = (st.get(ref.path) or style(ref.genre)) if ref is not None else ""
        year = int(out[-1].year) if out and (out[-1].year or "").isdigit() else 0
        near = {lead(r) for r in out[-4:]}
        far = {lead(r) for r in out[-min(8, max(4, len(acts[cur]) // 3)):]}       # kde je interpretů dost, vrací se až po osmi
        run = 0
        for r in reversed(out):
            if keep or not cur or st.get(r.path) != cur:
                break
            run += 1

        def draw(ok):
            best, top = None, -math.inf
            for x in base:
                r, w, a, al, s, y = x
                if r.path in used or not ok(x) or key[r.path] in had:
                    continue
                if cur:
                    w *= (.02 if s == cur else 1) if run >= 6 else 1 if s == cur else .0005 if keep else .02
                if year and y and abs(year - y) > 10:
                    w *= .5
                v = luck(w)
                if best is None or v > top:
                    best, top = r, v
            return best

        def other(x):
            return x[2] not in far and x[3] not in disc
        r = draw(lambda x: not x[0].plays and key[x[0].path] not in when and other(x) and (not cur or x[4] == cur)) if (skip + i) % 3 == 2 else None
        r = r or draw(other) or draw(lambda x: x[2] not in near and x[3] not in disc) or draw(lambda x: not out or x[2] != lead(out[-1])) or draw(lambda x: True)
        if r is None:
            break
        out.append(r)
        used.add(r.path)
        had.add(key[r.path])
    return out[skip:]


def _skipfile():
    return os.path.join(store.data_dir(), "flow.json")


def skips():
    d = store.read_json(_skipfile(), {})
    return {k: float(v) for k, v in d.items() if isinstance(v, (int, float))} if isinstance(d, dict) else {}


def skipped(t, by):
    """Přeskočený interpret bude v Proudu řidší, doposlouchaný se zase vrací."""
    d, k = skips(), lead(t)
    v = min(6.0, max(0.0, d.get(k, 0) + by))
    if v != d.get(k, 0):
        d[k] = v
        store.write_json(_skipfile(), {a: x for a, x in d.items() if x})


def flow(last, n):
    """Další skladby pro přehrávač; volat z pracovního vlákna."""
    from . import share
    return tracks(stream(source(chosen()), last, skips(), n, random.Random(), time.time(), heard=share.heard()))


def next_mix(last, mixes):
    """Fronta skončila Daily Mixem: pořadí dalšího, ze kterého ještě nic nehrálo. last a mixes jsou cesty. None: fronta není Daily Mix."""
    end, had = last[-10:], set(last)
    for i, m in enumerate(mixes):
        s = set(m)
        if s and len(s & had) >= .6 * len(s) and sum(p in s for p in end) >= .9 * len(end):
            return next((j % len(mixes) for j in range(i + 1, i + len(mixes)) if len(set(mixes[j % len(mixes)]) - had) >= .5 * len(set(mixes[j % len(mixes)]))), None)
    return None


def follow(last):
    """Co hrát, když fronta dojde: po Daily Mixu další Daily Mix, jinak hudba ve stylu toho, co hrálo naposledy. (název mixu, skladby)"""
    pool = source(chosen())
    ms = daily(pool)
    paths = [t.path for t in last]
    i = next_mix(paths, [[r.path for r in m["rows"]] for m in ms])
    if i is not None:
        had = set(paths)
        return ms[i]["title"], tracks([r for r in ms[i]["rows"] if r.path not in had])
    from . import share
    return "", tracks(stream(pool, last, skips(), 15, random.Random(), time.time(), True, share.heard()))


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


# id řady, název, výchozí zapnuto
SECTIONS = [("daily", "Daily Mix", True), ("best", "Best of", True), ("recent", "Naposledy hrané", True), ("added", "Nově přidaná alba", True),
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
    from . import history
    rows = chosen()
    pool = source(rows)
    als = albums(rows, text["various"])
    fresh = albums(pool, text["various"]) if len(pool) < len(rows) else als
    good = {r.path for r in told(pool)}
    best = [a for a in fresh if any(r.path in good for r in a["rows"])] or fresh       # náhodně jen alba s vyplněnými značkami
    lists = saved(rows, folder)
    from . import share
    ts, rs = share.fav_tracks(rows)
    if ts:
        lists.insert(0, {**item("fav", "fav", text["fav"], ", ".join(names(rs)), rs), "tracks": ts})
    rng, now = random.Random(seed), time.time()
    out = []
    gs = None
    for x in layout():
        if not x["on"]:
            continue
        k, its, name = x["id"], [], None
        if k == "daily":
            its = daily(pool, names_=text["styles"])
            if its:         # Proud stojí před Daily Mixy
                its.insert(0, item("flow", "flow", text["flow"], text["flow_sub"], []))
        elif k == "best":
            its = history.recaps(history.data(), rows, text=text["best"])
        elif k == "recent":
            its = sorted((a for a in als if any(r.last for r in a["rows"])), key=lambda a: -max(r.last for r in a["rows"]))[:20]
        elif k == "added":
            its = sorted(fresh, key=lambda a: (-max(r.added for r in a["rows"]) // 86400, -max(r.mtime for r in a["rows"])))[:20]
        elif k == "random":
            big = [a for a in best if len(a["rows"]) >= 4] or best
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
            for d, rs in sorted(decades(songs(pool)).items()):
                if variety(rs) >= MIN_MIX:
                    m = pick(rs, MIX_LEN, rng)
                    its.append(item("mix", f"d{d}", decade_name(d), ", ".join(names(m)), m, mosaic(m)))
        else:
            gs = genres(songs(pool)) if gs is None else gs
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
    return {"rows": pool, "lists": lists, "shelves": out}
