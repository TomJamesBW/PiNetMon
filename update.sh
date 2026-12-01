#!/bin/bash
# PiNetMon updater: download the latest release package, unpack it and run its install.sh.
#
#   sudo ./update.sh                       update from the default release location
#   sudo ./update.sh --force               reinstall even if the version is unchanged
#   sudo ./update.sh --url <package-url>   use a specific .tar.gz
#   sudo ./update.sh --drivers extended    pass an Ethernet driver choice to install.sh
#   sudo ./update.sh --device pocketterm35 change the device build (normally kept)
#
# Installed copies are also available as: sudo netmon-update
#
# The package is found in this order:
#   1. --url, or the PINETMON_UPDATE_URL environment variable
#   2. $BASE_URL/PiNetMon-latest.tar.gz
#   3. the newest PiNetMon*.tar.gz / .tgz linked from the $BASE_URL directory listing
# If a matching "<package>.sha256" file is published beside the package it is verified.
set -euo pipefail

BASE_URL="${PINETMON_UPDATE_BASE:-https://thevarietyshow.co.uk/PiNetMon}"
BASE_URL="${BASE_URL%/}"
PACKAGE_URL="${PINETMON_UPDATE_URL:-}"
FORCE=0
DRIVERS=""
DEVICE=""
ORIGINAL_ARGS=("$@")

usage() {
  echo "Usage: sudo $0 [--force] [--url <package.tar.gz>] [--drivers standard|extended] [--device standard|pocketterm35]"
}
while [ "$#" -gt 0 ]; do
  case "$1" in
    --force) FORCE=1; shift ;;
    --url)
      [ "$#" -ge 2 ] || { usage; exit 1; }
      PACKAGE_URL="$2"; shift 2 ;;
    --url=*) PACKAGE_URL="${1#*=}"; shift ;;
    --drivers)
      [ "$#" -ge 2 ] || { usage; exit 1; }
      DRIVERS="$2"; shift 2 ;;
    --drivers=*) DRIVERS="${1#*=}"; shift ;;
    --device)
      [ "$#" -ge 2 ] || { usage; exit 1; }
      DEVICE="$2"; shift 2 ;;
    --device=*) DEVICE="${1#*=}"; shift ;;
    -h|--help) usage; exit 0 ;;
    *) echo "Unknown option: $1"; usage; exit 1 ;;
  esac
done
case "$DRIVERS" in
  ""|standard|extended) ;;
  *) echo "Driver profile must be standard or extended"; exit 1 ;;
esac
case "$DEVICE" in
  ""|standard|pocketterm35) ;;
  *) echo "Device must be standard or pocketterm35"; exit 1 ;;
esac
[ "$(id -u)" -eq 0 ] || exec sudo "$0" "${ORIGINAL_ARGS[@]}"

for tool in curl tar gzip; do
  command -v "$tool" >/dev/null 2>&1 || { echo "$tool is required (sudo apt-get install $tool)"; exit 1; }
done

WORK="$(mktemp -d /tmp/pinetmon-update.XXXXXX)"
trap 'rm -rf "$WORK"' EXIT
CURL=(curl -fsSL --proto '=https' --tlsv1.2 --retry 3 --retry-delay 2 --connect-timeout 15 --max-time 600)

# --- find the package ---------------------------------------------------------------
if [ -z "$PACKAGE_URL" ]; then
  echo "==> Looking for the latest PiNetMon package at $BASE_URL/"
  if "${CURL[@]}" -o /dev/null -r 0-0 "$BASE_URL/PiNetMon-latest.tar.gz" 2>/dev/null; then
    PACKAGE_URL="$BASE_URL/PiNetMon-latest.tar.gz"
  else
    listing="$("${CURL[@]}" "$BASE_URL/" 2>/dev/null || true)"
    name="$(printf '%s' "$listing" \
      | grep -oiE 'href="[^"]*(pinetmon|netmon)[^"/]*\.(tar\.gz|tgz)"' \
      | sed -E 's/^href="//I; s/"$//; s#.*/##' \
      | sort -uV | tail -n 1 || true)"
    if [ -z "$name" ]; then
      echo "No PiNetMon .tar.gz package found at $BASE_URL/"
      echo "Publish PiNetMon-latest.tar.gz there, or run: sudo $0 --url <package-url>"
      exit 1
    fi
    PACKAGE_URL="$BASE_URL/$name"
  fi
fi
case "$PACKAGE_URL" in
  https://*) ;;
  *) echo "Refusing to download over a non-HTTPS URL: $PACKAGE_URL"; exit 1 ;;
esac

# --- download and verify ------------------------------------------------------------
PACKAGE="$WORK/package.tar.gz"
echo "==> Downloading $PACKAGE_URL"
"${CURL[@]}" -o "$PACKAGE" "$PACKAGE_URL" || { echo "Download failed."; exit 1; }
gzip -t "$PACKAGE" 2>/dev/null || { echo "The download is not a valid .tar.gz package."; exit 1; }

if "${CURL[@]}" -o "$WORK/package.sha256" "$PACKAGE_URL.sha256" 2>/dev/null; then
  expected="$(grep -oiE '^[0-9a-f]{64}' "$WORK/package.sha256" | head -n 1 || true)"
  actual="$(sha256sum "$PACKAGE" | cut -d' ' -f1)"
  if [ -z "$expected" ] || [ "${expected,,}" != "$actual" ]; then
    echo "Checksum mismatch: the package does not match $PACKAGE_URL.sha256. Nothing was installed."
    exit 1
  fi
  echo "    Checksum verified"
else
  echo "    No .sha256 published beside the package; skipping checksum check"
fi

# Reject archives that would write outside the unpack folder.
if tar -tzf "$PACKAGE" | grep -qE '(^/|(^|/)\.\.(/|$))'; then
  echo "The package contains unsafe paths. Nothing was installed."
  exit 1
fi

# --- unpack ---------------------------------------------------------------------------
echo "==> Unpacking"
mkdir -p "$WORK/src"
tar -xzf "$PACKAGE" -C "$WORK/src" --no-same-owner --no-same-permissions
INSTALLER="$(find "$WORK/src" -maxdepth 3 -type f -name install.sh | sort | head -n 1)"
if [ -z "$INSTALLER" ] || [ ! -d "$(dirname "$INSTALLER")/netmon" ]; then
  echo "The package does not contain install.sh beside a netmon/ folder. Nothing was installed."
  exit 1
fi
SRC="$(dirname "$INSTALLER")"

version_of() {
  sed -nE 's/^__version__ *= *["'"'"']([^"'"'"']+)["'"'"'].*/\1/p' "$1" 2>/dev/null | head -n 1
}
tree_hash() {   # fingerprint of an app folder, ignoring Python caches
  [ -d "$1/netmon" ] || { echo none; return; }
  (cd "$1" && find netmon -type f ! -path '*/__pycache__/*' -print0 | sort -z \
     | xargs -0 sha256sum | sha256sum | cut -d' ' -f1)
}
NEW_VERSION="$(version_of "$SRC/netmon/__init__.py" || true)"
OLD_VERSION="$(version_of /opt/netmon/netmon/__init__.py || true)"
echo "    Installed: ${OLD_VERSION:-none}   Package: ${NEW_VERSION:-unknown}"
CURRENT_DEVICE="$(tr -d '[:space:]' < /etc/netmon/device 2>/dev/null || true)"
if [ -n "$DEVICE" ] && [ "$DEVICE" != "${CURRENT_DEVICE:-standard}" ]; then
  FORCE=1          # switching device builds always reinstalls
fi
if [ "$FORCE" -eq 0 ] && [ "$(tree_hash "$SRC")" = "$(tree_hash /opt/netmon)" ]; then
  echo "The installed PiNetMon already matches this package. Use --force to reinstall it."
  exit 0
fi

# Keep the current Ethernet driver choice unless one was given.
if [ -z "$DRIVERS" ]; then
  if [ -f /etc/modules-load.d/netmon-ethernet.conf ] && \
     grep -q '^# Managed by PiNetMon:' /etc/modules-load.d/netmon-ethernet.conf; then
    DRIVERS=extended
  else
    DRIVERS=standard
  fi
fi

# Keep the device build chosen at install time unless one was given.
if [ -z "$DEVICE" ]; then
  DEVICE="$(tr -d '[:space:]' < /etc/netmon/device 2>/dev/null || true)"
  DEVICE="${DEVICE:-standard}"
fi

# --- install --------------------------------------------------------------------------
echo "==> Running the package installer (drivers: $DRIVERS, device: $DEVICE)"
chmod 755 "$INSTALLER"
(cd "$SRC" && bash ./install.sh --drivers "$DRIVERS" --device "$DEVICE")
echo
echo "PiNetMon updated to ${NEW_VERSION:-the downloaded version}. Settings in /etc/netmon were kept."
