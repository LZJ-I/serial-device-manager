#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
VERSION="$(sed -n 's/^version = "\([^"]*\)"/\1/p' "$ROOT_DIR/pyproject.toml" | head -n 1)"
if [[ -z "$VERSION" ]]; then
  echo "Unable to read version from pyproject.toml" >&2
  exit 1
fi

BUILD_DIR="$ROOT_DIR/build/deb"
STAGE_DIR="$BUILD_DIR/stage"
DIST_DIR="$ROOT_DIR/dist"
PACKAGE_ROOT="$STAGE_DIR/usr/lib/serial-device-manager"

rm -rf "$BUILD_DIR"
mkdir -p "$PACKAGE_ROOT" "$STAGE_DIR/DEBIAN" "$STAGE_DIR/usr/bin" \
  "$STAGE_DIR/usr/share/applications" "$STAGE_DIR/usr/share/icons/hicolor/scalable/apps" \
  "$STAGE_DIR/usr/share/doc/serial-device-manager" "$DIST_DIR"

cp -a "$ROOT_DIR/serial_device_manager" "$PACKAGE_ROOT/"
find "$PACKAGE_ROOT" -type d -name __pycache__ -prune -exec rm -rf {} +

cat > "$STAGE_DIR/usr/bin/serial-device-manager" <<'LAUNCHER'
#!/bin/sh
set -eu
export PYTHONPATH=/usr/lib/serial-device-manager${PYTHONPATH:+:$PYTHONPATH}
exec /usr/bin/python3 -m serial_device_manager "$@"
LAUNCHER
chmod 0755 "$STAGE_DIR/usr/bin/serial-device-manager"

cp "$ROOT_DIR/packaging/io.github.lzj_i.SerialDeviceManager.desktop" \
  "$STAGE_DIR/usr/share/applications/"
cp "$ROOT_DIR/assets/io.github.lzj_i.SerialDeviceManager.svg" \
  "$STAGE_DIR/usr/share/icons/hicolor/scalable/apps/"
cp "$ROOT_DIR/README.md" "$ROOT_DIR/LICENSE" "$STAGE_DIR/usr/share/doc/serial-device-manager/"

cat > "$STAGE_DIR/DEBIAN/control" <<CONTROL
Package: serial-device-manager
Version: $VERSION
Section: devel
Priority: optional
Architecture: all
Maintainer: LZJ-I
Depends: python3 (>= 3.10), python3-gi, gir1.2-gtk-4.0, policykit-1, udev
Description: GTK4 manager for Linux USB serial devices
 Serial Device Manager assigns stable udev paths to Linux USB serial devices.
 It provides a graphical interface for identifying devices by serial number or
 physical USB path and keeps the selected name available across reconnects.
CONTROL

cp "$STAGE_DIR/DEBIAN/control" "$STAGE_DIR/usr/share/doc/serial-device-manager/"
OUTPUT="$DIST_DIR/serial-device-manager_${VERSION}_all.deb"
rm -f "$OUTPUT"
dpkg-deb --build --root-owner-group "$STAGE_DIR" "$OUTPUT" >/dev/null
echo "$OUTPUT"
