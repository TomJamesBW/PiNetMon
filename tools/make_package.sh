#!/bin/bash
# Build the release package that update.sh downloads.
#
#   ./tools/make_package.sh            writes dist/PiNetMon-<version>.tar.gz,
#                                      dist/PiNetMon-latest.tar.gz and a .sha256 for each,
#                                      plus the native app: dist/native/pinetmon-linux-arm64.tar.gz
#                                      and pinetmon-linux-arm.tar.gz (needs the .NET 8 SDK)
#   ./tools/make_package.sh --python-only   skip the native build (keeps the last one in dist/native)
#
# The main package holds the installer and the Python app (same layout as before 2.0.0, so units
# with an older netmon-update can still install it). The native app is a separate download per
# CPU that install.sh fetches only when Native is chosen.
#
# To publish: commit dist/ and push to GitHub (main). netmon-update downloads from the
# repository's dist/ folder. Uploading the four files to https://thevarietyshow.co.uk/PiNetMon/
# as well keeps the fallback mirror current.
# Works on macOS and Linux.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
NATIVE=1
case "${1:-}" in
  --python-only) NATIVE=0 ;;
  "") ;;
  *) echo "Usage: $0 [--python-only]"; exit 1 ;;
esac
VERSION="$(tr -d '[:space:]' < "$ROOT/VERSION")"
PY_VERSION="$(sed -nE 's/^__version__ *= *["'"'"']([^"'"'"']+)["'"'"'].*/\1/p' "$ROOT/python/netmon/__init__.py" | head -n 1)"
[ -n "$VERSION" ] || { echo "VERSION is empty"; exit 1; }
[ "$VERSION" = "$PY_VERSION" ] || { echo "VERSION ($VERSION) and python/netmon/__init__.py ($PY_VERSION) differ"; exit 1; }
if [ "$NATIVE" -eq 1 ] && ! command -v dotnet >/dev/null 2>&1; then
  echo "The native build needs the .NET 8 SDK (macOS: brew install --cask dotnet-sdk@8)."
  echo "Install it, or run with --python-only to publish only the Python app."
  exit 1
fi
NAME="PiNetMon-$VERSION"
DIST="$ROOT/dist"
# macOS tar (bsdtar) stores Finder/Gatekeeper attributes such as com.apple.provenance as
# pax headers, and Linux tar warns about every one. Leave them out.
TAR_CREATE=(tar)
if tar --version 2>/dev/null | grep -q bsdtar; then
  TAR_CREATE=(tar --no-xattrs --no-mac-metadata --no-acls)
fi
STAGE="$(mktemp -d)"
trap 'rm -rf "$STAGE"' EXIT

mkdir -p "$STAGE/$NAME/tools" "$DIST"
# Flat layout (netmon/ beside install.sh): older netmon-update copies require it.
cp -R "$ROOT/python/netmon" "$STAGE/$NAME/netmon"
for item in devices install.sh update.sh uninstall.sh netmon.service netmon-console.service \
            netmon-splash.service VERSION THIRD_PARTY_NOTICES.md README.md CHANGELOG.md; do
  cp -R "$ROOT/$item" "$STAGE/$NAME/"
done
cp "$ROOT/tools/netmon-shutdown" "$STAGE/$NAME/tools/"
find "$STAGE" \( -name '__pycache__' -o -name '.DS_Store' -o -name '._*' \) -prune -exec rm -rf {} +
chmod 755 "$STAGE/$NAME/install.sh" "$STAGE/$NAME/update.sh" "$STAGE/$NAME/uninstall.sh" \
          "$STAGE/$NAME/tools/netmon-shutdown"

# COPYFILE_DISABLE stops macOS tar adding AppleDouble (._) files.
COPYFILE_DISABLE=1 "${TAR_CREATE[@]}" -czf "$DIST/$NAME.tar.gz" -C "$STAGE" "$NAME"
cp "$DIST/$NAME.tar.gz" "$DIST/PiNetMon-latest.tar.gz"

checksum() {
  if command -v sha256sum >/dev/null 2>&1; then sha256sum "$1"; else shasum -a 256 "$1"; fi
}
for file in "$NAME.tar.gz" PiNetMon-latest.tar.gz; do
  (cd "$DIST" && checksum "$file" > "$file.sha256")
done

if [ "$NATIVE" -eq 1 ]; then
  echo "==> Building the native app"
  "$ROOT/native/publish.sh"
  mkdir -p "$DIST/native"
  for rid in linux-arm64 linux-arm; do
    cp "$ROOT/native/dist/pinetmon-$rid.tar.gz" "$DIST/native/"
    (cd "$DIST/native" && checksum "pinetmon-$rid.tar.gz" > "pinetmon-$rid.tar.gz.sha256")
  done
  echo "$VERSION" > "$DIST/native/VERSION"
fi
echo "Built:"
ls -l "$DIST/$NAME.tar.gz" "$DIST/PiNetMon-latest.tar.gz" "$DIST"/*.sha256
[ -d "$DIST/native" ] && ls -l "$DIST/native"
if [ "$NATIVE" -eq 0 ] && [ -f "$DIST/native/VERSION" ] && [ "$(cat "$DIST/native/VERSION")" != "$VERSION" ]; then
  echo "Note: dist/native is from $(cat "$DIST/native/VERSION"); Native installs get that build until it is rebuilt."
fi
echo "Publish: commit dist/ and push to GitHub (main). Optionally upload the same files to"
echo "https://thevarietyshow.co.uk/PiNetMon/ to keep the fallback mirror current."
