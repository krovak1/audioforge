#!/bin/bash
# Nainstaluje soubory AudioForge do DESTDIR (používají ho DEB, RPM, Arch i install.sh)
set -e
SRC="$(cd "$(dirname "$0")/.." && pwd)"
D="${1:-}"
install -d "$D/usr/share/audioforge" "$D/usr/bin"
cp -r "$SRC/audioforge_app" "$D/usr/share/audioforge/"
find "$D/usr/share/audioforge" -name "__pycache__" -type d -prune -exec rm -rf {} +
install -m 0755 "$SRC/audioforge.py" "$D/usr/share/audioforge/audioforge.py"
install -m 0755 "$SRC/data/audioforge.sh" "$D/usr/bin/audioforge"
install -Dm 0644 "$SRC/data/audioforge.desktop" "$D/usr/share/applications/audioforge.desktop"
install -Dm 0755 "$SRC/data/audioforge-dolphin.desktop" "$D/usr/share/kio/servicemenus/audioforge.desktop"
install -Dm 0644 "$SRC/data/audioforge.svg" "$D/usr/share/icons/hicolor/scalable/apps/audioforge.svg"
install -Dm 0644 "$SRC/data/audioforge.svg" "$D/usr/share/pixmaps/audioforge.svg"
