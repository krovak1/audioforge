#!/bin/bash
# Sestaví balíčky AudioForge: tar.gz + DEB (+ RPM a Arch/Manjaro, pokud jsou k dispozici nástroje)
set -e
cd "$(dirname "$0")"
VER=$(python3 -c "import re;print(re.search(r'VERSION = \"([^\"]+)\"', open('audioforge_app/config.py').read()).group(1))")
DIST="$PWD/dist"; rm -rf "$DIST"; mkdir -p "$DIST"
echo "== AudioForge $VER =="

TMP=$(mktemp -d)
mkdir "$TMP/audioforge-$VER"
cp -r audioforge.py audioforge_app data packaging README.md README.cs.md CHANGELOG.md LICENSE install.sh uninstall.sh "$TMP/audioforge-$VER/"
find "$TMP" -name "__pycache__" -type d -prune -exec rm -rf {} +
tar -C "$TMP" -czf "$DIST/audioforge-$VER.tar.gz" "audioforge-$VER"
echo "✔ $DIST/audioforge-$VER.tar.gz"

# DEB
if command -v dpkg-deb >/dev/null; then
  R="$TMP/deb"; mkdir -p "$R/DEBIAN"
  bash packaging/install-files.sh "$R"
  sed "s/@VERSION@/$VER/" packaging/debian/control.in > "$R/DEBIAN/control"
  install -m 0755 packaging/debian/postinst packaging/debian/prerm "$R/DEBIAN/"
  dpkg-deb --root-owner-group --build "$R" "$DIST/audioforge_${VER}_all.deb" >/dev/null
  echo "✔ $DIST/audioforge_${VER}_all.deb"
fi

# RPM (Fedora, openSUSE…)
if command -v rpmbuild >/dev/null; then
  RB="$TMP/rpmbuild"; mkdir -p "$RB"/{SOURCES,SPECS,BUILD,RPMS,SRPMS}
  cp "$DIST/audioforge-$VER.tar.gz" "$RB/SOURCES/"
  sed "s/^Version:.*/Version:        $VER/" packaging/audioforge.spec > "$RB/SPECS/audioforge.spec"
  rpmbuild --define "_topdir $RB" -bb "$RB/SPECS/audioforge.spec" >/dev/null
  cp "$RB"/RPMS/noarch/*.rpm "$DIST/"
  echo "✔ RPM: $(ls "$DIST"/*.rpm)"
fi

# Arch / Manjaro
if command -v makepkg >/dev/null && [ "$(id -u)" -ne 0 ]; then
  A="$TMP/arch"; mkdir -p "$A"
  sed "s/^pkgver=.*/pkgver=$VER/" packaging/PKGBUILD > "$A/PKGBUILD"
  cp "$DIST/audioforge-$VER.tar.gz" "$A/"
  (cd "$A" && makepkg -f --nodeps >/dev/null)
  cp "$A"/*.pkg.tar.zst "$DIST/"
  echo "✔ Arch/Manjaro: $(ls "$DIST"/*.pkg.tar.zst)"
fi
rm -rf "$TMP"
echo "Hotovo → $DIST"
