#!/bin/bash
[ "$(id -u)" -eq 0 ] || { echo "Spusťte jako root"; exit 1; }
rm -rf /usr/share/audioforge /usr/bin/audioforge /usr/share/applications/audioforge.desktop \
       /usr/share/kio/servicemenus/audioforge.desktop /usr/share/icons/hicolor/scalable/apps/audioforge.svg \
       /usr/share/pixmaps/audioforge.svg
echo "Odinstalováno."
