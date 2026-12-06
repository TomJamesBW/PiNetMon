#!/bin/bash
# PiNetMon updater: download the latest release package, unpack it and run its install.sh.
#
#   sudo ./update.sh                       update from the default release location
#   sudo ./update.sh --check               find, download and verify the package; install nothing
#   sudo ./update.sh --force               reinstall even if the version is unchanged
#   sudo ./update.sh --url <package-url>   use a specific .tar.gz
#   sudo ./update.sh --drivers extended    pass an Ethernet driver choice to install.sh
#   sudo ./update.sh --device pocketterm35 change the device build (normally kept)
#   sudo ./update.sh --app native          switch between the Python and native apps (normally kept)
#
# Installed copies are also available as: sudo netmon-update
#
# The package is found in this order:
#   1. --url, or the PINETMON_UPDATE_URL environment variable
#   2. PiNetMon-latest.tar.gz in each release location, in turn:
#        the dist/ folder of the public GitHub repository (published by git push), then
#        the mirror at thevarietyshow.co.uk
#      PINETMON_UPDATE_BASE replaces both with a single location of your own.
#   3. the newest PiNetMon*.tar.gz / .tgz linked from a location's directory listing
#      (web servers that list folders; GitHub doesn't)
# If a matching "<package>.sha256" file is published beside the package it is verified.
set -euo pipefail

GITHUB_URL="https://raw.githubusercontent.com/TomJamesBW/PiNetMon/main/dist"
MIRROR_URL="https://thevarietyshow.co.uk/PiNetMon"
if [ -n "${PINETMON_UPDATE_BASE:-}" ]; then
  SOURCES=("${PINETMON_UPDATE_BASE%/}")
else
  SOURCES=("$GITHUB_URL" "$MIRROR_URL")
fi
PACKAGE_URL="${PINETMON_UPDATE_URL:-}"
CHECK=0
FORCE=0
DRIVERS=""
DEVICE=""
APP=""
ORIGINAL_ARGS=("$@")

usage() {
  echo "Usage: sudo $0 [--check] [--force] [--url <package.tar.gz>] [--drivers standard|extended] [--device standard|pocketterm35] [--app python|native]"
}
while [ "$#" -gt 0 ]; do
  case "$1" in
    --check) CHECK=1; shift ;;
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
    --app)
      [ "$#" -ge 2 ] || { usage; exit 1; }
      APP="$2"; shift 2 ;;
    --app=*) APP="${1#*=}"; shift ;;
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
case "$APP" in
  ""|python|native) ;;
  *) echo "App must be python or native"; exit 1 ;;
esac
[ "$CHECK" -eq 1 ] || [ "$(id -u)" -eq 0 ] || exec sudo "$0" "${ORIGINAL_ARGS[@]}"

for tool in curl tar gzip; do
  command -v "$tool" >/dev/null 2>&1 || { echo "$tool is required (sudo apt-get install $tool)"; exit 1; }
done

# Packages built on a Mac before 2.0.2 carry macOS attributes that GNU tar warns about.
TAR_READ=(tar)
if tar --warning=no-unknown-keyword --version >/dev/null 2>&1; then
  TAR_READ=(tar --warning=no-unknown-keyword)
fi
WORK="$(mktemp -d /tmp/pinetmon-update.XXXXXX)"
trap 'rm -rf "$WORK"' EXIT
CURL=(curl -fsSL --proto '=https' --tlsv1.2 --retry 3 --retry-delay 2 --connect-timeout 15 --max-time 600)

# --- find the package ---------------------------------------------------------------
find_package() {   # print the package URL found at location $1, or fail
  local base="$1" listing name
  if "${CURL[@]}" -o /dev/null -r 0-0 "$base/PiNetMon-latest.tar.gz" 2>/dev/null; then
    echo "$base/PiNetMon-latest.tar.gz"
    return 0
  fi
  listing="$("${CURL[@]}" "$base/" 2>/dev/null || true)"
  name="$(printf '%s' "$listing" \
    | grep -oiE 'href="[^"]*(pinetmon|netmon)[^"/]*\.(tar\.gz|tgz)"' \
    | sed -E 's/^href="//I; s/"$//; s#.*/##' \
    | sort -uV | tail -n 1 || true)"
  [ -n "$name" ] || return 1
  echo "$base/$name"
}

if [ -z "$PACKAGE_URL" ]; then
  for base in "${SOURCES[@]}"; do
    echo "==> Looking for the latest PiNetMon package at $base/"
    if PACKAGE_URL="$(find_package "$base")"; then
      break
    fi
    echo "    Not available there"
  done
  if [ -z "$PACKAGE_URL" ]; then
    echo "No PiNetMon package found. Check the network, or run: sudo $0 --url <package-url>"
    exit 1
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
    case "$PACKAGE_URL" in
      https://raw.githubusercontent.com/*)
        echo "If a release was pushed in the last few minutes, GitHub may still be serving an older"
        echo "copy of one of the files. Try again in 5 minutes." ;;
    esac
    exit 1
  fi
  echo "    Checksum verified"
else
  echo "    No .sha256 published beside the package; skipping checksum check"
fi

# Reject archives that would write outside the unpack folder.
# grep reads a process substitution: with pipefail, an early grep -q exit would SIGPIPE tar
# and turn a match into a failed pipeline.
if grep -qE '(^/|(^|/)\.\.(/|$))' < <("${TAR_READ[@]}" -tzf "$PACKAGE"); then
  echo "The package contains unsafe paths. Nothing was installed."
  exit 1
fi

# --- unpack ---------------------------------------------------------------------------
echo "==> Unpacking"
mkdir -p "$WORK/src"
"${TAR_READ[@]}" -xzf "$PACKAGE" -C "$WORK/src" --no-same-owner --no-same-permissions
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
release_of() {   # VERSION file (2.0.0+), else the Python package's __version__
  if [ -f "$1/VERSION" ]; then tr -d '[:space:]' < "$1/VERSION"; else version_of "$1/netmon/__init__.py"; fi
}
NEW_VERSION="$(release_of "$SRC" || true)"
OLD_VERSION="$(release_of /opt/netmon || true)"
CURRENT_APP="$(tr -d '[:space:]' 2>/dev/null < /etc/netmon/app || true)"
case "$CURRENT_APP" in python|native) ;; *) CURRENT_APP=python ;; esac
TARGET_APP="${APP:-$CURRENT_APP}"
# Python: compare the app files. Native: its binary is downloaded by install.sh, so compare versions.
installed_matches() {
  [ "$TARGET_APP" = "$CURRENT_APP" ] || return 1
  if [ "$TARGET_APP" = native ]; then
    [ -x /opt/netmon/native/pinetmon ] && [ -n "$NEW_VERSION" ] && [ "$NEW_VERSION" = "$OLD_VERSION" ]
  else
    [ "$(tree_hash "$SRC")" = "$(tree_hash /opt/netmon)" ]
  fi
}
echo "    Installed: ${OLD_VERSION:-none}   Package: ${NEW_VERSION:-unknown}"
if [ "$CHECK" -eq 1 ]; then
  if installed_matches; then
    echo "Check only: the installed PiNetMon already matches this package."
  else
    echo "Check only: an update is available. Install it with Device → Update, or sudo netmon-update."
  fi
  exit 0
fi
CURRENT_DEVICE="$(tr -d '[:space:]' 2>/dev/null < /etc/netmon/device || true)"
if [ -n "$DEVICE" ] && [ "$DEVICE" != "${CURRENT_DEVICE:-standard}" ]; then
  FORCE=1          # switching device builds always reinstalls
fi
if [ "$TARGET_APP" != "$CURRENT_APP" ]; then
  FORCE=1          # switching between the Python and native apps always reinstalls
fi
if [ "$FORCE" -eq 0 ] && installed_matches; then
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
  DEVICE="$(tr -d '[:space:]' 2>/dev/null < /etc/netmon/device || true)"
  DEVICE="${DEVICE:-standard}"
fi

# --- install --------------------------------------------------------------------------
echo "==> Running the package installer (drivers: $DRIVERS, device: $DEVICE, app: $TARGET_APP)"
chmod 755 "$INSTALLER"
(cd "$SRC" && bash ./install.sh --drivers "$DRIVERS" --device "$DEVICE" --app "$TARGET_APP")
echo
echo "PiNetMon updated to ${NEW_VERSION:-the downloaded version}. Settings in /etc/netmon were kept."
