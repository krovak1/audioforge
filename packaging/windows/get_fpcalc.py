"""Stáhne oficiální fpcalc (Chromaprint, https://acoustid.org/chromaprint, LGPL 2.1+): python get_fpcalc.py CÍLOVÁ_SLOŽKA

ffmpeg z balíčku imageio-ffmpeg pro Windows otisky zvuku neumí.
"""
import hashlib
import io
import os
import sys
import urllib.request
import zipfile

VER = "1.6.2"
URL = f"https://github.com/acoustid/chromaprint/releases/download/v{VER}/chromaprint-fpcalc-{VER}-windows-x86_64.zip"
SHA256 = "b74369726676670af3ab0eadff45f960cf969fdf4a87a971ba37eaf8d530e874"


def get(folder):
    p = os.path.join(folder, "fpcalc.exe")
    if not os.path.isfile(p):
        with urllib.request.urlopen(URL, timeout=60) as r:
            b = r.read(50_000_000)
        h = hashlib.sha256(b).hexdigest()
        print("fpcalc", VER, "sha256", h)
        if SHA256 and h != SHA256:
            raise SystemExit("fpcalc: nesouhlasí kontrolní součet")
        with zipfile.ZipFile(io.BytesIO(b)) as z:
            n = next(x for x in z.namelist() if x.endswith("/fpcalc.exe") or x == "fpcalc.exe")
            os.makedirs(folder, exist_ok=True)
            with open(p, "wb") as f:
                f.write(z.read(n))
    return p


if __name__ == "__main__":
    print(get(sys.argv[1]))
