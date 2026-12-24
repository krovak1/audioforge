"""Uložení skladby ze SoundCloudu do vybrané složky v cloudu nebo v počítači a rovnou do knihovny. Bez Qt."""
import os
import shutil
import tempfile

from . import library, soundcloud, store, webdav
from .i18n import tr as _
from .recorder import safe_name

DIR = "SoundCloud"
MUSIC = ("hudba", "music", "muzika")


def place():
    """(účet nebo None = počítač, složka): vybraná uživatelem, jinak SoundCloud ve složce s hudbou. Může sahat na síť."""
    d = store.get("sc_dir")
    if d:
        a = webdav.account(d["acc"]) if d["acc"] else None
        if a or not d["acc"]:
            return a, d["path"]
    ok = sorted((a for a in store.get("clouds") if webdav.writable(a)), key=lambda a: "pcloud.com" not in a.get("url", ""))
    for a in ok:
        r = next((r["path"] for r in store.get("cloud_library") if r["acc"] == a["id"]), None)
        if r:
            return a, sub(r)
    if ok:          # nic z cloudu v knihovně: složka Hudba v kořeni, jinak kořen
        return ok[0], sub(next((p for n, p, isdir, *_x in webdav.listdir(ok[0], "/") if isdir and library.fold(n) in MUSIC), "/"))
    raise LookupError(_("Nejdřív vyberte, kam se má hudba ukládat."))


def sub(path):
    p = [x for x in path.split("/") if x]
    # po prvním uložení může být v knihovně přímo složka SoundCloud, další se v ní nezakládá
    return "/" + "/".join(p if p and p[-1].lower() == DIR.lower() else p + [DIR])


def text(acc, path):
    return f"{acc['name']}: {path}" if acc else path


def put(page):
    """Stáhne a uloží jednu skladbu. Vrací (název, nově?)."""
    acc, folder = place()
    with tempfile.TemporaryDirectory(prefix="audioforge-sc-") as tmp:
        f, t = soundcloud.save(page, tmp)
        name = safe_name(f"{t.artist} - {t.title}" if t.artist else t.title) + os.path.splitext(f)[1].lower()
        if acc:
            path, new, st = webdav.upload(acc, folder, name, f)
            if not library.in_cloud_library(acc["id"], path):
                library.add_cloud(acc["id"], folder)
            path = f"dav://{acc['id']}{path}"
        else:
            os.makedirs(folder, exist_ok=True)
            path = os.path.join(folder, name)
            new = not os.path.exists(path)
            if new:
                shutil.copyfile(f, path + ".part")
                os.replace(path + ".part", path)
            if not any(path.startswith(os.path.join(r, "")) for r in store.get("library")):
                store.put("library", store.get("library") + [folder])
            st = os.stat(path)
    if new or not library.by_path([path]):
        library.add_file(t, path, st)
    return t.label(), new
