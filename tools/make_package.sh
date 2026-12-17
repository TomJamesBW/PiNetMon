#!/bin/bash
# Build and publish a release.
#
#   ./tools/make_package.sh                 run the lint checks, then write
#                                           dist/PiNetMon-latest.tar.gz (committed: units update from it),
#                                           dist/PiNetMon-<version>.tar.gz, a .sha256 for each, and the
#                                           native app in dist/native/ (needs the .NET 8 SDK)
#   ./tools/make_package.sh --python-only   skip the native build (keeps the last one in dist/native)
#   ./tools/make_package.sh --publish       after committing and pushing: create the GitHub Release
#                                           v<version> with the versioned package and native builds
#
# The main package holds the installer and the Python app (same layout as before 2.0.0, so units
# with an older netmon-update can still install it). The native app is a separate download per
# CPU that install.sh fetches from the GitHub Release only when Native is chosen.
#
# Only dist/PiNetMon-latest.tar.gz and its .sha256 are committed; the versioned package and the
# native builds are Release assets, so the repository does not grow by ~60 MB per release.
# Uploading the files to https://thevarietyshow.co.uk/PiNetMon/ (native builds in native/)
# keeps the fallback mirror current.
# Works on macOS and Linux.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
NATIVE=1
PUBLISH=0
case "${1:-}" in
  --python-only) NATIVE=0 ;;
  --publish) PUBLISH=1 ;;
  "") ;;
  *) echo "Usage: $0 [--python-only | --publish]"; exit 1 ;;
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

if [ "$PUBLISH" -eq 1 ]; then
  TAG="v$VERSION"
  command -v gh >/dev/null 2>&1 || { echo "Publishing needs the GitHub CLI (brew install gh; gh auth login)."; exit 1; }
  ASSETS=("$DIST/$NAME.tar.gz" "$DIST/$NAME.tar.gz.sha256")
  for rid in linux-arm64 linux-arm; do
    ASSETS+=("$DIST/native/pinetmon-$rid.tar.gz" "$DIST/native/pinetmon-$rid.tar.gz.sha256")
  done
  for file in "${ASSETS[@]}"; do
    [ -f "$file" ] || { echo "Missing $file: run $0 first."; exit 1; }
  done
  [ "$(tr -d '[:space:]' < "$DIST/native/VERSION" 2>/dev/null)" = "$VERSION" ] || {
    echo "dist/native is not version $VERSION: run $0 (without --python-only) first."; exit 1; }
  # The tag must point at the pushed commit that holds this release's dist/PiNetMon-latest.tar.gz.
  [ -z "$(git -C "$ROOT" status --porcelain)" ] || { echo "Commit your changes first."; exit 1; }
  git -C "$ROOT" fetch -q origin main
  [ "$(git -C "$ROOT" rev-parse HEAD)" = "$(git -C "$ROOT" rev-parse origin/main)" ] || {
    echo "Push main first: the release is tagged at origin/main."; exit 1; }
  cmp -s "$DIST/$NAME.tar.gz" "$DIST/PiNetMon-latest.tar.gz" || {
    echo "dist/PiNetMon-latest.tar.gz is not $NAME: run $0 again and commit."; exit 1; }
  NOTES="$(awk -v v="$VERSION" '$0 ~ "^## " v "( |$)" {on=1; next} /^## / {on=0} on' "$ROOT/CHANGELOG.md")"
  [ -n "$NOTES" ] || NOTES="PiNetMon $VERSION"
  gh release create "$TAG" "${ASSETS[@]}" --repo TomJamesBW/PiNetMon --target "$(git -C "$ROOT" rev-parse HEAD)" \
    --title "PiNetMon $VERSION" --notes "$NOTES" --latest
  echo "Published $TAG: https://github.com/TomJamesBW/PiNetMon/releases/tag/$TAG"
  exit 0
fi

echo "==> Lint checks"
if command -v ruff >/dev/null 2>&1; then RUFF=(ruff)
elif python3 -m ruff --version >/dev/null 2>&1; then RUFF=(python3 -m ruff)
else
  echo "The release checks need ruff (pip3 install ruff, or brew install ruff)."
  exit 1
fi
"${RUFF[@]}" check "$ROOT/python"     # rules in python/ruff.toml
# The native build fails on unused code by itself (native/.editorconfig).
# macOS tar (bsdtar) stores Finder/Gatekeeper attributes such as com.apple.provenance as
# pax headers, and Linux tar warns about every one. Leave them out.
TAR_CREATE=(tar)
if grep -q bsdtar < <(tar --version 2>/dev/null); then
  TAR_CREATE=(tar --no-xattrs --no-mac-metadata --no-acls)
fi
STAGE="$(mktemp -d)"
trap 'rm -rf "$STAGE"' EXIT

mkdir -p "$STAGE/$NAME/tools" "$DIST"
# Flat layout (netmon/ beside install.sh): older netmon-update copies require it.
cp -R "$ROOT/python/netmon" "$STAGE/$NAME/netmon"
for item in devices install.sh update.sh uninstall.sh netmon.service netmon-console.service \
            netmon-splash.service netmon-shell.service VERSION THIRD_PARTY_NOTICES.md README.md CHANGELOG.md; do
  cp -R "$ROOT/$item" "$STAGE/$NAME/"
done
cp "$ROOT/tools/netmon-shutdown" "$ROOT/tools/netmon-profile.sh" "$STAGE/$NAME/tools/"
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
  echo "Note: dist/native is from $(cat "$DIST/native/VERSION"); --publish needs it rebuilt for $VERSION."
fi
echo "Publish: commit dist/PiNetMon-latest.tar.gz and its .sha256, push to main, then run"
echo "  $0 --publish"
echo "to create the GitHub Release with the versioned package and native builds. Optionally upload"
echo "the same files to https://thevarietyshow.co.uk/PiNetMon/ to keep the fallback mirror current."
