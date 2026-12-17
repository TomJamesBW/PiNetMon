#!/bin/bash
# PiNetMon installer for Raspberry Pi OS Lite / Debian (Bookworm or Trixie).
#
#   sudo ./install.sh          asks three questions (device, app, Ethernet drivers), then installs
#
# Every choice can also be given up front (nothing is asked for a choice that is given):
#   --device standard|pocketterm35   3.5" touch screen (SPI LCD) or Waveshare PocketTerm35 (Pi 4B)
#   --app python|native              Python app, or the compiled native (C#) app
#   --drivers standard|extended      OS Ethernet support, or also load extra USB Ethernet modules
#   --piscreen                       also enable the common ILI9486/XPT2046 3.5" overlay
#   --yes                            don't ask; keep the previous choices (or the defaults)
#
# Without a terminal (updates, scripts) nothing is asked: the choices from the last install are
# kept, and a new install uses touch screen + Python + standard drivers.
set -euo pipefail
SRC="$(cd "$(dirname "$0")" && pwd)"
ORIGINAL_ARGS=("$@")
PISCREEN=0
ASSUME_YES=0
DRIVER_PROFILE=""
DEVICE=""
APP=""
DEVICE_FILE="${NETMON_DEVICE_FILE:-/etc/netmon/device}"
APP_FILE="${NETMON_APP_FILE:-/etc/netmon/app}"
DRIVER_CONF="${NETMON_DRIVER_CONF:-/etc/modules-load.d/netmon-ethernet.conf}"
usage() {
  echo "Usage: sudo ./install.sh [--device standard|pocketterm35] [--app python|native]"
  echo "                         [--drivers standard|extended] [--piscreen] [--yes]"
  echo "On a terminal, anything not given is asked (Enter keeps the current choice)."
  echo "Without a terminal, the choices from the last install are kept."
}
while [ "$#" -gt 0 ]; do
  case "$1" in
    --piscreen) PISCREEN=1; shift ;;
    --yes|-y) ASSUME_YES=1; shift ;;
    --drivers)
      [ "$#" -ge 2 ] || { usage; exit 1; }
      DRIVER_PROFILE="$2"; shift 2 ;;
    --drivers=*) DRIVER_PROFILE="${1#*=}"; shift ;;
    --device)
      [ "$#" -ge 2 ] || { usage; exit 1; }
      DEVICE="$2"; shift 2 ;;
    --device=*) DEVICE="${1#*=}"; shift ;;
    --app)
      [ "$#" -ge 2 ] || { usage; exit 1; }
      APP="$2"; shift 2 ;;
    --app=*) APP="${1#*=}"; shift ;;
    -h|--help) usage; exit 0 ;;
    *) echo "unknown option $1"; usage; exit 1 ;;
  esac
done
case "$DRIVER_PROFILE" in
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
[ "$(id -u)" -eq 0 ] || exec sudo "$0" "${ORIGINAL_ARGS[@]}"

# --- where the two apps are in this folder --------------------------------------------
# Release package: netmon/ (Python) and native/<rid>/pinetmon beside install.sh.
# Git checkout:    python/netmon and native/dist/pinetmon-<rid>/ (after native/publish.sh).
if [ -d "$SRC/netmon" ]; then PY_SRC="$SRC/netmon"; else PY_SRC="$SRC/python/netmon"; fi
case "$(uname -m)" in
  aarch64|arm64) NATIVE_RID=linux-arm64 ;;
  armv7l|armv8l) NATIVE_RID=linux-arm ;;
  *) NATIVE_RID="" ;;
esac
NATIVE_SRC=""
if [ -n "$NATIVE_RID" ]; then
  for candidate in "$SRC/native/$NATIVE_RID" "$SRC/native/dist/pinetmon-$NATIVE_RID"; do
    if [ -x "$candidate/pinetmon" ] || [ -f "$candidate/pinetmon" ]; then NATIVE_SRC="$candidate"; break; fi
  done
fi

# --- choices: given > asked > kept from the last install > defaults ---------------------
CURRENT_DEVICE="$(tr -d '[:space:]' 2>/dev/null < "$DEVICE_FILE" || true)"
case "$CURRENT_DEVICE" in standard|pocketterm35) ;; *) CURRENT_DEVICE=standard ;; esac
CURRENT_APP="$(tr -d '[:space:]' 2>/dev/null < "$APP_FILE" || true)"
case "$CURRENT_APP" in python|native) ;; *) CURRENT_APP=python ;; esac   # units installed before 2.0.0 run Python
if [ -f "$DRIVER_CONF" ] && grep -q '^# Managed by PiNetMon:' "$DRIVER_CONF"; then
  CURRENT_DRIVERS=extended
else
  CURRENT_DRIVERS=standard
fi

# choose VAR "Question" current "value|Label" "value|Label": numbered menu, Enter keeps current.
choose() {
  local var="$1" question="$2" current="$3"; shift 3
  local i=1 default=1 option answer
  echo
  echo "$question"
  for option in "$@"; do
    if [ "${option%%|*}" = "$current" ]; then default=$i; fi
    printf '  %d) %s%s\n' "$i" "${option#*|}" "$([ "${option%%|*}" = "$current" ] && echo '  (current)')"
    i=$((i + 1))
  done
  while :; do
    answer=""
    read -r -p "Choose [1-$#, Enter = $default]: " answer || answer=""
    answer="${answer:-$default}"
    if [[ "$answer" =~ ^[0-9]+$ ]] && [ "$answer" -ge 1 ] && [ "$answer" -le "$#" ]; then
      option="${!answer}"
      printf -v "$var" '%s' "${option%%|*}"
      return
    fi
    echo "Enter a number from 1 to $#."
  done
}

ASKED=0
if [ -t 0 ] && [ "$ASSUME_YES" -eq 0 ]; then
  if [ -z "$DEVICE" ]; then
    choose DEVICE "Which hardware is this?" "$CURRENT_DEVICE" \
      "standard|Touch screen - Raspberry Pi with a 3.5\" SPI touch LCD" \
      "pocketterm35|PocketTerm35 - Waveshare PocketTerm35 (Pi 4B, keyboard)"
    ASKED=1
  fi
  if [ -z "$APP" ]; then
    native_note=" (downloaded, ~35 MB)"
    [ -n "$NATIVE_SRC" ] && native_note=""
    [ -z "$NATIVE_RID" ] && native_note=" (not available on $(uname -m))"
    choose APP "Which version of PiNetMon?" "$CURRENT_APP" \
      "python|Python - the established app (pygame)" \
      "native|Native - compiled C# app, faster start and smoother drawing$native_note"
    ASKED=1
  fi
  if [ -z "$DRIVER_PROFILE" ]; then
    choose DRIVER_PROFILE "Ethernet driver support:" "$CURRENT_DRIVERS" \
      "standard|Standard - the OS's normal Ethernet support" \
      "extended|Extended - also enable ASIX, Realtek, Aquantia, SMSC and CDC USB modules"
    ASKED=1
  fi
fi
if [ -z "$DEVICE" ]; then DEVICE="$CURRENT_DEVICE"; fi
if [ -z "$APP" ]; then APP="$CURRENT_APP"; fi
if [ -z "$DRIVER_PROFILE" ]; then
  DRIVER_PROFILE="$CURRENT_DRIVERS"
  [ -t 0 ] || echo "No interactive terminal: keeping $DRIVER_PROFILE Ethernet support. Use --drivers to change it."
fi

if [ "$DEVICE" = pocketterm35 ] && [ "$PISCREEN" -eq 1 ]; then
  echo "--piscreen is for the SPI 3.5\" panel; the PocketTerm35 uses its own HDMI panel."
  exit 1
fi
if [ "$DEVICE" = pocketterm35 ]; then
  MODEL="$(tr -d '\0' 2>/dev/null < /proc/device-tree/model || true)"
  case "$MODEL" in
    "Raspberry Pi 4"*|"") ;;
    *) echo "The PocketTerm35 build supports the Raspberry Pi 4B only (this is: $MODEL)."
       exit 1 ;;
  esac
fi
DEVICE_LABEL="Touch screen (3.5\" SPI LCD)"
[ "$DEVICE" = pocketterm35 ] && DEVICE_LABEL="PocketTerm35"
echo
echo "PiNetMon will be installed as:"
echo "  Hardware:  $DEVICE_LABEL"
echo "  App:       $([ "$APP" = native ] && echo "Native ($NATIVE_RID)" || echo Python)"
echo "  Ethernet:  $([ "$DRIVER_PROFILE" = extended ] && echo Extended || echo Standard) driver support"
if [ "$ASKED" -eq 1 ]; then
  answer=""
  read -r -p "Continue? [Y/n]: " answer || answer=""
  case "$answer" in
    ""|y|Y|yes|YES) ;;
    *) echo "Nothing was changed."; exit 1 ;;
  esac
fi
# The native app is a separate download per CPU, published as GitHub Release assets: the
# release matching this installer first, then the mirror. PINETMON_NATIVE_BASE
# (space-separated) replaces these locations. A build must be this installer's version, so a
# unit that updates before the release is published stops instead of recording an older build
# as the new version.
GITHUB_RELEASES="https://github.com/TomJamesBW/PiNetMon/releases"
RELEASE_VERSION="$(tr -d '[:space:]' 2>/dev/null < "$SRC/VERSION" || true)"
if [ -n "${PINETMON_NATIVE_BASE:-}" ]; then
  read -r -a NATIVE_BASES <<< "$PINETMON_NATIVE_BASE"
else
  NATIVE_BASES=()
  [ -n "$RELEASE_VERSION" ] && NATIVE_BASES+=("$GITHUB_RELEASES/download/v$RELEASE_VERSION")
  NATIVE_BASES+=("https://thevarietyshow.co.uk/PiNetMon/native")
fi
# Packages built on a Mac before 2.0.2 carry macOS attributes that GNU tar warns about.
TAR_READ=(tar)
if tar --warning=no-unknown-keyword --version >/dev/null 2>&1; then
  TAR_READ=(tar --warning=no-unknown-keyword)
fi
NATIVE_TMP=""
trap 'rm -f "${DRIVER_TMP:-}"; rm -rf "${NATIVE_TMP:-}"' EXIT
download_native() {
  local base expected actual built
  NATIVE_TMP="$(mktemp -d)"
  for base in "${NATIVE_BASES[@]}"; do
    echo "==> Downloading the native app: $base/pinetmon-$NATIVE_RID.tar.gz"
    curl -fsSL --retry 2 --connect-timeout 15 -o "$NATIVE_TMP/native.tar.gz" "$base/pinetmon-$NATIVE_RID.tar.gz" || continue
    if curl -fsSL --connect-timeout 15 -o "$NATIVE_TMP/native.sha256" "$base/pinetmon-$NATIVE_RID.tar.gz.sha256" 2>/dev/null; then
      expected="$(awk '{print $1; exit}' "$NATIVE_TMP/native.sha256")"
      actual="$(sha256sum "$NATIVE_TMP/native.tar.gz" | awk '{print $1}')"
      if [ "$expected" != "$actual" ]; then echo "    Checksum mismatch; trying the next location."; continue; fi
      echo "    Checksum verified."
    fi
    if grep -qE '(^/|(^|/)\.\.(/|$))' < <("${TAR_READ[@]}" -tzf "$NATIVE_TMP/native.tar.gz"); then
      echo "    Unsafe paths in the download; trying the next location."; continue
    fi
    rm -rf "$NATIVE_TMP/pinetmon-$NATIVE_RID"
    "${TAR_READ[@]}" -xzf "$NATIVE_TMP/native.tar.gz" -C "$NATIVE_TMP" --no-same-owner
    built="$(tr -d '[:space:]' 2>/dev/null < "$NATIVE_TMP/pinetmon-$NATIVE_RID/VERSION" || true)"
    if [ -n "$RELEASE_VERSION" ] && [ "$built" != "$RELEASE_VERSION" ]; then
      echo "    That build is version ${built:-unknown}, not $RELEASE_VERSION; trying the next location."; continue
    fi
    if [ -f "$NATIVE_TMP/pinetmon-$NATIVE_RID/pinetmon" ]; then
      NATIVE_SRC="$NATIVE_TMP/pinetmon-$NATIVE_RID"
      return 0
    fi
  done
  return 1
}
if [ "$APP" = native ] && [ -z "$NATIVE_SRC" ]; then
  if [ -z "$NATIVE_RID" ]; then
    echo "The native app runs on 32-bit (armv7) or 64-bit Raspberry Pi OS; this is $(uname -m)."
    echo "Nothing was changed. Choose --app python."
    exit 1
  fi
  if ! download_native; then
    echo "No native build for $NATIVE_RID could be downloaded (and none is in native/$NATIVE_RID here)."
    echo "Nothing was changed. Choose --app python, or check the network connection."
    exit 1
  fi
fi
if [ "$APP" = native ] && [ -f "$NATIVE_SRC/VERSION" ] && [ -f "$SRC/VERSION" ] && \
   [ "$(tr -d '[:space:]' < "$NATIVE_SRC/VERSION")" != "$(tr -d '[:space:]' < "$SRC/VERSION")" ]; then
  echo "Note: the native build is version $(tr -d '[:space:]' < "$NATIVE_SRC/VERSION"); this installer is $(tr -d '[:space:]' < "$SRC/VERSION")."
fi
if [ "$APP" = python ] && [ ! -f "$PY_SRC/__init__.py" ]; then
  echo "This package has no Python app (expected $PY_SRC). Nothing was changed."
  exit 1
fi

echo

echo "==> Installing packages"
export DEBIAN_FRONTEND=noninteractive
echo "iperf3 iperf3/start_daemon boolean false" | debconf-set-selections
apt-get update -q
# Tools both apps drive (Wi-Fi, LLDP, capture, SMB, USB formatting...).
COMMON_PACKAGES="iputils-ping iputils-arping curl ca-certificates traceroute dnsutils iperf3 lldpd ethtool iproute2 iw rfkill ieee-data coreutils bluez tcpdump kmod exfatprogs dosfstools samba"
if [ "$APP" = native ]; then
  # Native: drawing libraries and OpenSSL for HTTPS; no Python stack needed.
  APP_PACKAGES="libcairo2 libfreetype6 openssl"
else
  APP_PACKAGES="python3 python3-pygame python3-numpy python3-evdev python3-dbus fonts-dejavu-core"
fi
# shellcheck disable=SC2086
apt-get install -y -q --no-install-recommends $APP_PACKAGES $COMMON_PACKAGES
if [ "$DEVICE" = pocketterm35 ]; then
  # I2C tools let a future battery-gauge check (i2cdetect) run without another install.
  apt-get install -y -q --no-install-recommends i2c-tools || true
fi

# Extended support uses the running kernel's modules; never replaces a working NIC driver.
# Debian / Raspberry Pi OS normally include these in the kernel image package.
# Some distributions split extra modules into a package matching the exact kernel release.
DRIVER_CONF=/etc/modules-load.d/netmon-ethernet.conf
if [ "$DRIVER_PROFILE" = extended ]; then
  echo "==> Enabling extended Ethernet support"
  EXTRA_PACKAGE="linux-modules-extra-$(uname -r)"
  if apt-cache show "$EXTRA_PACKAGE" >/dev/null 2>&1; then
    apt-get install -y -q "$EXTRA_PACKAGE"
  fi
  if apt-cache show firmware-realtek >/dev/null 2>&1; then
    apt-get install -y -q firmware-realtek
  fi
  depmod -a || true
  mkdir -p /etc/modules-load.d
  DRIVER_TMP=$(mktemp /etc/modules-load.d/.netmon-ethernet.XXXXXX)
  printf '# Managed by PiNetMon: available extended USB networking modules\n' > "$DRIVER_TMP"
  missing=""
  for module in asix ax88179_178a r8152 aqc111 smsc75xx lan78xx smsc95xx cdc_ether cdc_ncm cdc_mbim; do
    if modprobe "$module"; then
      echo "$module" >> "$DRIVER_TMP"
      echo "  $module: available"
    else
      echo "  $module: unavailable or could not load on this kernel"
      missing="$missing $module"
    fi
  done
  chmod 644 "$DRIVER_TMP"
  mv "$DRIVER_TMP" "$DRIVER_CONF"
  if [ -n "$missing" ]; then
    echo "Extended modules not enabled:$missing"
    echo "Use an OS/kernel package providing these modules; an installed kernel update may need a reboot."
  fi
  echo "AX88179A/B support depends on the adapter revision, USB mode and installed kernel."
  echo "CDC MBIM is a modem transport driver; loading it does not configure a cellular connection."
else
  echo "==> Keeping standard OS Ethernet support"
  # Remove only our own extended preload list; never unload an active adapter's driver.
  if [ -f "$DRIVER_CONF" ] && grep -q '^# Managed by PiNetMon:' "$DRIVER_CONF"; then
    rm -f "$DRIVER_CONF"
  fi
fi

# Raspberry Pi OS ships pi-bluetooth (hciuart) for the onboard radio; install it where available
if apt-cache show pi-bluetooth >/dev/null 2>&1; then
  apt-get install -y -q pi-bluetooth || true
fi
# Firmware for common USB Bluetooth dongles (Realtek RTL8761B/BU, e.g. TP-Link UB500).
# On plain Debian this needs the non-free-firmware component; skipped if unavailable.
if apt-cache show firmware-realtek >/dev/null 2>&1; then
  apt-get install -y -q firmware-realtek || true
fi
systemctl enable bluetooth >/dev/null 2>&1 || true
systemctl start bluetooth >/dev/null 2>&1 || true

echo "==> Configuring lldpd (LLDP + CDP/EDP/FDP/SONMP receive)"
if [ -f /etc/default/lldpd ] && grep -q '^DAEMON_ARGS=' /etc/default/lldpd; then
  sed -i 's/^DAEMON_ARGS=.*/DAEMON_ARGS="-c -e -f -s"/' /etc/default/lldpd
else
  echo 'DAEMON_ARGS="-c -e -f -s"' >> /etc/default/lldpd
fi
systemctl enable lldpd >/dev/null 2>&1 || true
systemctl restart lldpd || true

# Device > Host SMB runs its own temporary smbd (config and passwords under /run, gone at
# reboot). The distribution's always-on Samba services would hold port 445, so turn them off.
echo "==> Preparing Host SMB"
systemctl disable --now smbd nmbd samba-ad-dc >/dev/null 2>&1 || true
# Share logins map to this locked account; it owns nothing and cannot log in.
if ! id pinetmon-smb >/dev/null 2>&1; then
  useradd --system --no-create-home --home-dir /nonexistent --shell /usr/sbin/nologin pinetmon-smb
fi

echo "==> Installing PiNetMon ($APP) to /opt/netmon"
mkdir -p /opt/netmon /etc/netmon
# Only one app is installed at a time; config, reports and surveys in /etc/netmon are shared.
rm -rf /opt/netmon/netmon /opt/netmon/native
if [ "$APP" = native ]; then
  mkdir -p /opt/netmon/native
  cp -R "$NATIVE_SRC/." /opt/netmon/native/
  chmod 755 /opt/netmon/native/pinetmon
else
  cp -R "$PY_SRC" /opt/netmon/netmon
  find /opt/netmon -name '__pycache__' -prune -exec rm -rf {} +
fi
install -m 644 "$SRC/THIRD_PARTY_NOTICES.md" /opt/netmon/THIRD_PARTY_NOTICES.md
[ -f "$SRC/VERSION" ] && install -m 644 "$SRC/VERSION" /opt/netmon/VERSION
mkdir -p "$(dirname "$APP_FILE")"
echo "$APP" > "$APP_FILE"
# One launcher for both apps: the services and `sudo netmon ...` call this.
cat > /usr/local/bin/netmon <<'EOF'
#!/bin/sh
# PiNetMon launcher: runs the app chosen at install time (/etc/netmon/app).
#   netmon [options]          the touchscreen app (netmon.service)
#   netmon --boot-splash      boot screen (netmon-splash.service)
#   netmon --console-watch    keep the text console off the panel (netmon-console.service)
#   netmon --console-restore  give the panel back to the text console
#   netmon --console-open     show the tty1 login on the panel (netmon-shell.service)
APP="$(tr -d '[:space:]' 2>/dev/null < /etc/netmon/app)"
if [ "$APP" = native ] && [ -x /opt/netmon/native/pinetmon ]; then
  case "${1:-}" in
    --boot-splash) shift; exec /opt/netmon/native/pinetmon --splash --wait 10 "$@" ;;
    *) exec /opt/netmon/native/pinetmon "$@" ;;
  esac
fi
cd /opt/netmon || exit 1
case "${1:-}" in
  --boot-splash) shift; exec /usr/bin/python3 -m netmon.splash --wait 10 "$@" ;;
  --console-watch) shift; exec /usr/bin/python3 -m netmon.console --watch "$@" ;;
  --console-restore) shift; exec /usr/bin/python3 -m netmon.console --restore "$@" ;;
  --console-open) shift; exec /usr/bin/python3 -m netmon.console --open "$@" ;;
  *) exec /usr/bin/python3 -m netmon "$@" ;;
esac
EOF
chmod 755 /usr/local/bin/netmon
if [ -f "$SRC/update.sh" ]; then
  install -m 755 "$SRC/update.sh" /usr/local/bin/netmon-update
fi
install -m 644 "$SRC/netmon-console.service" /etc/systemd/system/netmon-console.service
install -m 644 "$SRC/netmon.service" /etc/systemd/system/netmon.service
install -m 644 "$SRC/netmon-splash.service" /etc/systemd/system/netmon-splash.service
# Settings > Console: started on demand (not enabled); `exit` brings PiNetMon back.
if [ -f "$SRC/netmon-shell.service" ]; then
  install -m 644 "$SRC/netmon-shell.service" /etc/systemd/system/netmon-shell.service
  [ -f "$SRC/tools/netmon-profile.sh" ] && install -m 644 "$SRC/tools/netmon-profile.sh" /etc/profile.d/netmon-shell.sh
fi
mkdir -p /usr/lib/systemd/system-shutdown
install -m 755 "$SRC/tools/netmon-shutdown" /usr/lib/systemd/system-shutdown/netmon-screen

CFG=/boot/firmware/config.txt
[ -f "$CFG" ] || CFG=/boot/config.txt
OVERLAYS="$(dirname "$CFG")/overlays"
PT_BEGIN="# >>> PiNetMon PocketTerm35 (managed by install.sh)"
PT_END="# <<< PiNetMon PocketTerm35"

# Remove the managed PocketTerm35 block; prints whether anything was removed.
remove_pocketterm_block() {
  [ -f "$CFG" ] && grep -qF "$PT_BEGIN" "$CFG" || return 1
  awk -v b="$PT_BEGIN" -v e="$PT_END" '$0==b{skip=1;next} skip&&$0==e{skip=0;next} !skip' \
    "$CFG" > "$CFG.netmon.tmp"
  mv "$CFG.netmon.tmp" "$CFG"
  return 0
}

mkdir -p "$(dirname "$DEVICE_FILE")"
echo "$DEVICE" > "$DEVICE_FILE"
if [ "$DEVICE" = pocketterm35 ]; then
  echo "==> Configuring the Waveshare PocketTerm35"
  DTBO="$SRC/devices/pocketterm35/overlays/waveshare-35dpi-4b.dtbo"
  if [ ! -f "$DTBO" ]; then
    echo "Missing $DTBO - the package is incomplete."
    exit 1
  fi
  mkdir -p "$OVERLAYS"
  if ! cmp -s "$DTBO" "$OVERLAYS/waveshare-35dpi-4b.dtbo"; then
    install -m 644 "$DTBO" "$OVERLAYS/waveshare-35dpi-4b.dtbo"
    NEED_REBOOT=1
  fi
  if [ -f "$CFG" ]; then
    [ -f "$CFG.netmon.bak" ] || cp "$CFG" "$CFG.netmon.bak"
    BEFORE="$(cat "$CFG")"
    remove_pocketterm_block || true
    # Touch (Goodix GT911 on I2C1 at 0x14 or 0x5d) and USB host mode for the keyboard.
    # [all] keeps the lines active even if config.txt ends inside a model-specific section.
    printf '%s\n%s\n%s\n%s\n%s\n%s\n' "$PT_BEGIN" "[all]" "dtparam=i2c_arm=on" \
      "dtoverlay=waveshare-35dpi-4b" "dtoverlay=dwc2,dr_mode=host" "$PT_END" >> "$CFG"
    [ "$BEFORE" = "$(cat "$CFG")" ] || NEED_REBOOT=1
    if grep -q '^dtoverlay=piscreen' "$CFG"; then
      echo "Note: $CFG still enables the SPI piscreen overlay; remove it if no SPI panel is fitted."
    fi
  else
    echo "Could not find config.txt; add the PocketTerm35 lines by hand (see README)."
  fi
elif remove_pocketterm_block; then
  echo "==> Removed the PocketTerm35 settings from $CFG"
  NEED_REBOOT=1
fi

if [ "$PISCREEN" -eq 1 ]; then
  if ! grep -q '^dtoverlay=piscreen' "$CFG"; then
    echo "==> Adding piscreen overlay to $CFG"
    cp "$CFG" "$CFG.netmon.bak"
    printf '\n# PiNetMon 3.5" LCD (ILI9486 + XPT2046)\ndtparam=spi=on\ndtoverlay=piscreen,speed=16000000,rotate=0\n' >> "$CFG"
    NEED_REBOOT=1
  fi
fi

# Raspberry Pi OS with desktop: the display manager (lightdm) competes for the screen PiNetMon
# draws on and can hold up shutdown for minutes. PiNetMon is an appliance, so boot to the console.
# uninstall.sh restores the desktop from the record kept here.
DM_UNIT="$(basename "$(readlink -f /etc/systemd/system/display-manager.service 2>/dev/null)" 2>/dev/null || true)"
[ "$DM_UNIT" = display-manager.service ] && DM_UNIT=""
if [ "$(systemctl get-default 2>/dev/null)" = graphical.target ] || [ -n "$DM_UNIT" ]; then
  echo "==> Desktop found: booting to the console instead (PiNetMon uses the whole screen)"
  mkdir -p /etc/netmon
  [ -f /etc/netmon/desktop-disabled ] || printf 'default=%s\ndm=%s\n' \
    "$(systemctl get-default 2>/dev/null)" "$DM_UNIT" > /etc/netmon/desktop-disabled
  systemctl set-default multi-user.target >/dev/null 2>&1 || true
  [ -z "$DM_UNIT" ] || systemctl disable "$DM_UNIT" >/dev/null 2>&1 || true
  NEED_REBOOT=1
fi

systemctl daemon-reload
systemctl enable netmon-console
systemctl restart netmon-console
systemctl enable netmon-splash
systemctl enable netmon
systemctl restart netmon || true

echo
echo "Installed: $DEVICE_LABEL · $([ "$APP" = native ] && echo Native || echo Python) app · $DRIVER_PROFILE Ethernet support"
echo "Done. Useful commands:"
echo "  sudo netmon --info           # show detected framebuffer + touch device"
echo "  journalctl -u netmon -f      # live log"
echo "  journalctl -u netmon-console   # framebuffer console protection"
echo "  journalctl -u netmon-splash  # boot screen log"
echo "  sudo systemctl restart netmon"
echo "  sudo systemctl start netmon-shell   # text console on the panel; exit returns"
if [ "${NEED_REBOOT:-0}" -eq 1 ]; then
  echo
  echo "Reboot required for the display/touch settings:  sudo reboot"
fi
