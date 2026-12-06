#!/usr/bin/env bash
# Builds the self-contained native app for the Pi (no .NET needed on the Pi):
#   native/dist/pinetmon-linux-arm64/       64-bit Raspberry Pi OS
#   native/dist/pinetmon-linux-arm/         32-bit Raspberry Pi OS
# and a .tar.gz of each. Needs the .NET 8 SDK (macOS: brew install --cask dotnet-sdk@8,
# or the installer from https://dotnet.microsoft.com/download/dotnet/8.0).
# ../tools/make_package.sh runs this and publishes the tarballs with the release.
set -euo pipefail
cd "$(dirname "$0")"
VERSION="$(tr -d '[:space:]' < ../VERSION)"
# macOS tar (bsdtar) stores Finder/Gatekeeper attributes such as com.apple.provenance as
# pax headers, and Linux tar warns about every one. Leave them out.
TAR_CREATE=(tar)
if grep -q bsdtar < <(tar --version 2>/dev/null); then
  TAR_CREATE=(tar --no-xattrs --no-mac-metadata --no-acls)
fi
rm -rf dist
mkdir -p dist
for rid in linux-arm64 linux-arm; do
  echo "== $rid"
  # Single compressed file plus assets/; no trimming (JSON and D-Bus code use reflection).
  dotnet publish PiNetMon.Native.csproj -c Release -r "$rid" --self-contained true \
    -p:PublishSingleFile=true -p:EnableCompressionInSingleFile=true \
    -p:IncludeNativeLibrariesForSelfExtract=true -p:DebugType=none \
    -o "dist/pinetmon-$rid"
  echo "$VERSION" > "dist/pinetmon-$rid/VERSION"
  command -v xattr >/dev/null 2>&1 && xattr -rc "dist/pinetmon-$rid" 2>/dev/null || true
  cp trial.sh "dist/pinetmon-$rid/"
  # COPYFILE_DISABLE stops macOS tar adding AppleDouble (._) files.
  COPYFILE_DISABLE=1 "${TAR_CREATE[@]}" -C dist -czf "dist/pinetmon-$rid.tar.gz" "pinetmon-$rid"
done
ls -l dist/*.tar.gz
