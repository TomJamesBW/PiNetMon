#!/bin/bash
# NetMon installer for Raspberry Pi OS Lite / Debian (Bookworm or Trixie).
#   sudo ./install.sh              install app + dependencies + service
#   sudo ./install.sh --piscreen   also enable the common ILI9486/XPT2046 3.5" overlay
set -euo pipefail
SRC="$(cd "$(dirname "$0")" && pwd)"
ORIGINAL_ARGS=("$@")
PISCREEN=0
DRIVER_PROFILE=""
usage() {
  echo "Usage: sudo ./install.sh [--piscreen] [--drivers standard|extended]"
  echo "Without --drivers, interactive installs prompt; unattended installs use standard."
}
while [ "$#" -gt 0 ]; do
  case "$1" in
    --piscreen) PISCREEN=1; shift ;;
    --drivers)
      [ "$#" -ge 2 ] || { usage; exit 1; }
      DRIVER_PROFILE="$2"; shift 2 ;;
    --drivers=*) DRIVER_PROFILE="${1#*=}"; shift ;;
    -h|--help) usage; exit 0 ;;
    *) echo "unknown option $1"; usage; exit 1 ;;
  esac
done
case "$DRIVER_PROFILE" in
  ""|standard|extended) ;;
  *) echo "Driver profile must be standard or extended"; exit 1 ;;
esac
[ "$(id -u)" -eq 0 ] || exec sudo "$0" "${ORIGINAL_ARGS[@]}"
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
  bluez python3-dbus tcpdump kmod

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
install -m 644 "$SRC/netmon-console.service" /etc/systemd/system/netmon-console.service
install -m 644 "$SRC/netmon.service" /etc/systemd/system/netmon.service
install -m 644 "$SRC/netmon-splash.service" /etc/systemd/system/netmon-splash.service
mkdir -p /usr/lib/systemd/system-shutdown
install -m 755 "$SRC/tools/netmon-shutdown" /usr/lib/systemd/system-shutdown/netmon-screen

if [ "$PISCREEN" -eq 1 ]; then
  CFG=/boot/firmware/config.txt
  [ -f "$CFG" ] || CFG=/boot/config.txt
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
echo "Done. Useful commands:"
echo "  sudo netmon --info           # show detected framebuffer + touch device"
echo "  journalctl -u netmon -f      # live log"
echo "  journalctl -u netmon-console   # framebuffer console protection"
echo "  journalctl -u netmon-splash  # SPI boot screen log"
echo "  sudo systemctl restart netmon"
if [ "${NEED_REBOOT:-0}" -eq 1 ]; then
  echo
  echo "Reboot required for the display overlay:  sudo reboot"
fi
