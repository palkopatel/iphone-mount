#!/usr/bin/env bash
# build-deb.sh — build the iphone-mount .deb package
set -e

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$SCRIPT_DIR"

echo "==> Cleaning previous build artefacts..."
rm -f ../iphone-mount_*.deb ../iphone-mount_*.buildinfo ../iphone-mount_*.changes
rm -f dist/iphone-mount_*.deb

echo "==> Building .deb..."
dpkg-buildpackage -us -uc -b

# dpkg-buildpackage writes output one directory UP from the project root.
# Copy everything into dist/ inside the project for convenience.
mkdir -p dist
cp ../iphone-mount_*.deb dist/
cp ../iphone-mount_*.buildinfo dist/ 2>/dev/null || true
cp ../iphone-mount_*.changes  dist/ 2>/dev/null || true

DEB=$(ls dist/iphone-mount_*.deb | head -1)
echo ""
echo "==> Built: $DEB"
echo "    Size:  $(du -h "$DEB" | cut -f1)"
echo ""
echo "Install on this machine:   sudo dpkg -i $DEB"
echo "Install on another PC:     copy the .deb there, then sudo apt install ./<file>"
echo "Uninstall:                 sudo apt remove iphone-mount"
