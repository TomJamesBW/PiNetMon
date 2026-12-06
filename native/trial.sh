#!/usr/bin/env bash
# Try the native build on the Pi without uninstalling anything: pauses the Python
# service, runs the native app, then brings the Python app back when it exits.
# Leave with Settings -> Restart app, or Ctrl+C over SSH.
# Extra arguments are passed through, e.g.  ./trial.sh --device pocketterm35
set -u
cd "$(dirname "$0")" || exit 1
dpkg -s libcairo2 >/dev/null 2>&1 || sudo apt-get install -y libcairo2 libfreetype6
sudo systemctl stop netmon
sudo ./pinetmon "$@"
echo "pinetmon exited with $?"
sudo systemctl start netmon
