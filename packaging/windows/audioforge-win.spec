# PyInstaller: AudioForge.exe a ffmpeg.exe v jedné složce (pro instalátor a zip) a přenosný program v jediném .exe.
import os
import re
import shutil
import sys

import imageio_ffmpeg
from PyInstaller.utils.hooks import collect_submodules
from PyInstaller.utils.win32.versioninfo import (FixedFileInfo, StringFileInfo, StringStruct, StringTable, VarFileInfo,
                                                 VarStruct, VSVersionInfo)

ROOT = os.path.abspath(os.path.join(SPECPATH, "..", ".."))
with open(os.path.join(ROOT, "audioforge_app", "config.py"), encoding="utf-8") as f:
    VER = re.search(r'VERSION = "([^"]+)"', f.read()).group(1)
NUM = tuple((list(map(int, VER.split("."))) + [0] * 4)[:4])
ICON = os.path.join(SPECPATH, "audioforge.ico")
os.makedirs(workpath, exist_ok=True)
FF = os.path.join(workpath, "ffmpeg.exe")
shutil.copyfile(imageio_ffmpeg.get_ffmpeg_exe(), FF)
sys.path.insert(0, SPECPATH)
from get_fpcalc import get  # noqa: E402
FP = get(workpath)

info = VSVersionInfo(ffi=FixedFileInfo(filevers=NUM, prodvers=NUM), kids=[
    StringFileInfo([StringTable("040504B0", [StringStruct(k, v) for k, v in (
        ("CompanyName", "Marek Chromý"), ("FileDescription", "AudioForge"), ("FileVersion", VER),
        ("LegalCopyright", "GPL-3.0-or-later"), ("OriginalFilename", "AudioForge.exe"), ("ProductName", "AudioForge"),
        ("ProductVersion", VER))])]), VarFileInfo([VarStruct("Translation", [0x0405, 1200])])])

a = Analysis([os.path.join(ROOT, "audioforge.py")], pathex=[ROOT],
             binaries=[(FF, "."), (FP, ".")], datas=[(os.path.join(ROOT, "audioforge_app", "audioforge.svg"), "audioforge_app")],
             hiddenimports=collect_submodules("keyring.backends") + ["win32timezone"] + collect_submodules("winrt"),
             excludes=["tkinter", "unittest", "pydoc", "test", "imageio_ffmpeg", "PyQt6.QtQml", "PyQt6.QtQuick", "PyQt6.QtPdf"])
a.binaries = [b for b in a.binaries if os.path.basename(b[0]).lower() != "opengl32sw.dll"]
a.datas = [d for d in a.datas if "translations" not in d[0].replace("\\", "/")
           or os.path.basename(d[0]) in ("qtbase_cs.qm", "qtbase_en.qm")]
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, exclude_binaries=True, name="AudioForge", console=False, icon=ICON, version=info, upx=False)
COLLECT(exe, a.binaries, a.datas, name="AudioForge", upx=False)
EXE(pyz, a.scripts, a.binaries, a.datas, name=f"AudioForge-{VER}-portable", console=False, icon=ICON, version=info, upx=False)
