# PiNetMon (/etc/profile.d/netmon-shell.sh): a reminder after logging in from Settings > Console.
if [ "$(tty 2>/dev/null)" = /dev/tty1 ] && systemctl -q is-active netmon-shell.service 2>/dev/null; then
  printf '\nPiNetMon console. Type  exit  to return to PiNetMon.\n\n'
fi
