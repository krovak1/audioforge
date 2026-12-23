import os
import subprocess
import sys
import tempfile
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
TMP = tempfile.mkdtemp(prefix="af-test-")
for k in ("XDG_CONFIG_HOME", "XDG_DATA_HOME", "APPDATA", "LOCALAPPDATA"):
    os.environ[k] = os.path.join(TMP, k)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
# testy nikdy nesahají do skutečné klíčenky
sys.modules["keyring"] = None


def tone(name, secs=5, freq=440, *extra):
    from audioforge_app.streams import ffmpeg
    p = os.path.normpath(os.path.join(TMP, name))
    os.makedirs(os.path.dirname(p), exist_ok=True)
    subprocess.run([ffmpeg(), "-y", "-v", "error", "-f", "lavfi", "-i", f"sine={freq}:duration={secs}", "-ac", "2",
                    *extra, p], check=True)
    return p


def run(ns):
    for k, f in list(ns.items()):
        if k.startswith("test_"):
            f()
            print("ok", k)
