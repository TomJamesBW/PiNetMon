#!/bin/bash
# Build the release package that update.sh downloads.
#
#   ./tools/make_package.sh            writes dist/PiNetMon-<version>.tar.gz,
#                                      dist/PiNetMon-latest.tar.gz and a .sha256 for each
#
# To publish: commit dist/ and push to GitHub (main). netmon-update downloads from the
# repository's dist/ folder. Uploading the four files to https://thevarietyshow.co.uk/PiNetMon/
# as well keeps the fallback mirror current.
# Works on macOS and Linux.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
VERSION="$(sed -nE 's/^__version__ *= *["'"'"']([^"'"'"']+)["'"'"'].*/\1/p' "$ROOT/netmon/__init__.py" | head -n 1)"
[ -n "$VERSION" ] || { echo "Could not read __version__ from netmon/__init__.py"; exit 1; }
NAME="PiNetMon-$VERSION"
DIST="$ROOT/dist"
STAGE="$(mktemp -d)"
trap 'rm -rf "$STAGE"' EXIT

mkdir -p "$STAGE/$NAME/tools" "$DIST"
for item in netmon devices install.sh update.sh uninstall.sh netmon.service netmon-console.service \
            netmon-splash.service THIRD_PARTY_NOTICES.md README.md CHANGELOG.md; do
  cp -R "$ROOT/$item" "$STAGE/$NAME/"
done
cp "$ROOT/tools/netmon-shutdown" "$STAGE/$NAME/tools/"
find "$STAGE" \( -name '__pycache__' -o -name '.DS_Store' -o -name '._*' \) -prune -exec rm -rf {} +
chmod 755 "$STAGE/$NAME/install.sh" "$STAGE/$NAME/update.sh" "$STAGE/$NAME/uninstall.sh" \
          "$STAGE/$NAME/tools/netmon-shutdown"

# COPYFILE_DISABLE stops macOS tar adding AppleDouble (._) files.
COPYFILE_DISABLE=1 tar -czf "$DIST/$NAME.tar.gz" -C "$STAGE" "$NAME"
cp "$DIST/$NAME.tar.gz" "$DIST/PiNetMon-latest.tar.gz"

checksum() {
  if command -v sha256sum >/dev/null 2>&1; then sha256sum "$1"; else shasum -a 256 "$1"; fi
}
for file in "$NAME.tar.gz" PiNetMon-latest.tar.gz; do
  (cd "$DIST" && checksum "$file" > "$file.sha256")
done
echo "Built:"
ls -l "$DIST/$NAME.tar.gz" "$DIST/PiNetMon-latest.tar.gz" "$DIST"/*.sha256
echo "Publish: commit dist/ and push to GitHub (main). Optionally upload the same files to"
echo "https://thevarietyshow.co.uk/PiNetMon/ to keep the fallback mirror current."
