#!/bin/bash
set -e
[ "$(id -u)" -eq 0 ] || exec sudo "$0" "$@"
systemctl disable --now netmon 2>/dev/null || true
systemctl disable --now netmon-splash 2>/dev/null || true
systemctl disable --now netmon-console 2>/dev/null || true
# Stop all owners before restoring the saved text-console bindings.
if [ -f /opt/netmon/netmon/console.py ]; then
  (cd /opt/netmon && /usr/bin/python3 -m netmon.console --restore) || true
fi
rm -f /etc/systemd/system/netmon-console.service /etc/systemd/system/netmon.service /etc/systemd/system/netmon-splash.service /usr/local/bin/netmon
rm -f /usr/lib/systemd/system-shutdown/netmon-screen
if [ -f /etc/modules-load.d/netmon-ethernet.conf ] && grep -q '^# Managed by PiNetMon:' /etc/modules-load.d/netmon-ethernet.conf; then
  rm -f /etc/modules-load.d/netmon-ethernet.conf
fi
rm -rf /opt/netmon
systemctl daemon-reload
echo "NetMon removed. Config kept in /etc/netmon (delete it manually if wanted)."
echo "Packages (lldpd, iperf3, ...) were left installed."
