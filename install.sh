#!/bin/bash
# NetMon installer for Raspberry Pi OS Lite / Debian (Bookworm or Trixie).
#   sudo ./install.sh                         install app + dependencies + service
#   sudo ./install.sh --piscreen              also enable the common ILI9486/XPT2046 3.5" overlay
#   sudo ./install.sh --device pocketterm35   build for the Waveshare PocketTerm35 (Pi 4B)
set -euo pipefail
SRC="$(cd "$(dirname "$0")" && pwd)"
ORIGINAL_ARGS=("$@")
PISCREEN=0
DRIVER_PROFILE=""
DEVICE=""
DEVICE_FILE="${NETMON_DEVICE_FILE:-/etc/netmon/device}"
usage() {
  echo "Usage: sudo ./install.sh [--device standard|pocketterm35] [--piscreen] [--drivers standard|extended]"
  echo "Without --drivers, interactive installs prompt; unattended installs use standard."
  echo "Without --device, the device chosen at the last install is kept (standard on a new install)."
}
while [ "$#" -gt 0 ]; do
  case "$1" in
    --piscreen) PISCREEN=1; shift ;;
    --drivers)
      [ "$#" -ge 2 ] || { usage; exit 1; }
      DRIVER_PROFILE="$2"; shift 2 ;;
    --drivers=*) DRIVER_PROFILE="${1#*=}"; shift ;;
    --device)
      [ "$#" -ge 2 ] || { usage; exit 1; }
      DEVICE="$2"; shift 2 ;;
    --device=*) DEVICE="${1#*=}"; shift ;;
    -h|--help) usage; exit 0 ;;
    *) echo "unknown option $1"; usage; exit 1 ;;
  esac
done
case "$DRIVER_PROFILE" in
  ""|standard|extended) ;;
  *) echo "Driver profile must be standard or extended"; exit 1 ;;
esac
if [ -z "$DEVICE" ]; then
  DEVICE="$(tr -d '[:space:]' < "$DEVICE_FILE" 2>/dev/null || true)"
  DEVICE="${DEVICE:-standard}"
fi
case "$DEVICE" in
  standard|pocketterm35) ;;
  *) echo "Device must be standard or pocketterm35"; exit 1 ;;
esac
if [ "$DEVICE" = pocketterm35 ] && [ "$PISCREEN" -eq 1 ]; then
  echo "--piscreen is for the SPI 3.5\" panel; the PocketTerm35 uses its own HDMI panel."
  exit 1
fi
[ "$(id -u)" -eq 0 ] || exec sudo "$0" "${ORIGINAL_ARGS[@]}"
if [ "$DEVICE" = pocketterm35 ]; then
  MODEL="$(tr -d '\0' < /proc/device-tree/model 2>/dev/null || true)"
  case "$MODEL" in
    "Raspberry Pi 4"*|"") ;;
    *) echo "The PocketTerm35 build supports the Raspberry Pi 4B only (this is: $MODEL)."
       exit 1 ;;
  esac
fi
if [ -z "$DRIVER_PROFILE" ]; then
  if [ -t 0 ]; then
    echo "Ethernet driver support:"
    echo "  1) Standard - use the OS's normal Ethernet support (default)"
    echo "  2) Extended - enable available ASIX, Realtek, Aquantia, SMSC and CDC modules"
    while :; do
      answer=""
      read -r -p "Choose [1/2, default 1]: " answer || answer=1
      case "$answer" in
        ""|1|standard) DRIVER_PROFILE=standard; break ;;
        2|extended) DRIVER_PROFILE=extended; break ;;
        *) echo "Enter 1 (standard) or 2 (extended)." ;;
      esac
    done
  else
    DRIVER_PROFILE=standard
    echo "No interactive terminal: using standard Ethernet support. Use --drivers extended to opt in."
  fi
fi

echo "==> Installing packages"
export DEBIAN_FRONTEND=noninteractive
echo "iperf3 iperf3/start_daemon boolean false" | debconf-set-selections
apt-get update -q
apt-get install -y -q --no-install-recommends \
  python3 python3-pygame python3-numpy python3-evdev fonts-dejavu-core \
  iputils-ping iputils-arping curl ca-certificates traceroute dnsutils iperf3 lldpd ethtool iproute2 iw rfkill ieee-data coreutils \
  bluez python3-dbus tcpdump kmod exfatprogs dosfstools samba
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
  trap 'rm -f "${DRIVER_TMP:-}"' EXIT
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

echo "==> Installing NetMon to /opt/netmon"
rm -rf /opt/netmon/netmon
mkdir -p /opt/netmon /etc/netmon
cp -r "$SRC/netmon" /opt/netmon/
install -m 644 "$SRC/THIRD_PARTY_NOTICES.md" /opt/netmon/THIRD_PARTY_NOTICES.md
find /opt/netmon -name '__pycache__' -prune -exec rm -rf {} +
cat > /usr/local/bin/netmon <<'EOF'
#!/bin/sh
cd /opt/netmon && exec /usr/bin/python3 -m netmon "$@"
EOF
chmod 755 /usr/local/bin/netmon
if [ -f "$SRC/update.sh" ]; then
  install -m 755 "$SRC/update.sh" /usr/local/bin/netmon-update
fi
install -m 644 "$SRC/netmon-console.service" /etc/systemd/system/netmon-console.service
install -m 644 "$SRC/netmon.service" /etc/systemd/system/netmon.service
install -m 644 "$SRC/netmon-splash.service" /etc/systemd/system/netmon-splash.service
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
    # Touch (Goodix GT911 on I2C1) and USB host mode for the keyboard, as Waveshare documents.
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

systemctl daemon-reload
systemctl enable netmon-console
systemctl restart netmon-console
systemctl enable netmon-splash
systemctl enable netmon
systemctl restart netmon || true

echo
echo "Installed for device: $DEVICE"
echo "Done. Useful commands:"
echo "  sudo netmon --info           # show detected framebuffer + touch device"
echo "  journalctl -u netmon -f      # live log"
echo "  journalctl -u netmon-console   # framebuffer console protection"
echo "  journalctl -u netmon-splash  # boot screen log"
echo "  sudo systemctl restart netmon"
if [ "${NEED_REBOOT:-0}" -eq 1 ]; then
  echo
  echo "Reboot required for the display/touch settings:  sudo reboot"
fi
