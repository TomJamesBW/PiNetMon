"""Reserve framebuffer graphics for the appliance; leave serial/SSH logging available.

fbcon can repaint a framebuffer even when a previous process selected KD_GRAPHICS.
Detach only the framebuffer console driver (not the framebuffer device itself), and
remember its original binding in /run so an administrator can restore it.
"""
import argparse
from pathlib import Path
import re
import signal
import time

SYSROOT = Path('/sys/class/vtconsole')
STATE = Path('/run/netmon/console-bindings')


class ConsoleGuard:
    def __init__(self, sysroot=SYSROOT, state=STATE):
        self.sysroot, self.state = Path(sysroot), Path(state)
        self.detached = False
        self._warning_at = 0

    def _saved(self):
        try:
            return {name for name in self.state.read_text().splitlines()
                    if re.fullmatch(r'vtcon[0-9]+', name)}
        except FileNotFoundError:
            return set()

    @property
    def revision(self):
        try:
            return self.state.stat().st_mtime_ns
        except OSError:
            return 0

    def _remember(self, name):
        # Multiple processes (guard, splash, app) can claim the console. Append-only
        # records avoid losing another process's saved binding during handover.
        self.state.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with self.state.open('a') as stream:
            stream.write(name + '\n')

    def hold(self):
        changed = False
        self.detached = True
        try:
            for entry in self.sysroot.glob('vtcon[0-9]*'):
                name = (entry / 'name').read_text().lower()
                if not ('frame buffer' in name or 'framebuffer' in name):
                    continue
                bind = entry / 'bind'
                if bind.read_text().strip() != '1':
                    continue
                # Also updates the shared revision on a later rebind, so the app
                # can repaint even when the watcher detached the console first.
                self._remember(entry.name)
                bind.write_text('0\n')
                if bind.read_text().strip() == '1':
                    raise OSError('kernel did not detach framebuffer console')
                changed = True
        except OSError as error:
            self.detached = False
            if time.monotonic() >= self._warning_at:
                print(f'netmon: framebuffer console protection unavailable: {error}', flush=True)
                self._warning_at = time.monotonic() + 30
        return changed

    def restore(self):
        """Restore only bindings that PiNetMon changed; keep failed records for retry."""
        remaining = []
        for name in sorted(self._saved()):
            entry = self.sysroot / name
            try:
                driver = (entry / 'name').read_text().lower()
                if 'frame buffer' not in driver and 'framebuffer' not in driver:
                    remaining.append(name)
                    continue
                (entry / 'bind').write_text('1\n')
            except OSError:
                remaining.append(name)
        if self.state.exists():
            if remaining:
                self.state.write_text('\n'.join(remaining) + '\n')
            else:
                self.state.unlink()
        return not remaining


def main(argv=None):
    parser = argparse.ArgumentParser(description='PiNetMon framebuffer console ownership')
    parser.add_argument('--watch', action='store_true', help='keep fbcon detached through startup/shutdown')
    parser.add_argument('--restore', action='store_true', help='restore saved text-console bindings')
    args = parser.parse_args(argv)
    guard = ConsoleGuard()
    if args.restore:
        # Recover the graphics-mode fallback used when sysfs detachment failed.
        import fcntl
        import os
        for tty in ('/dev/tty0', '/dev/tty1'):
            try:
                fd = os.open(tty, os.O_RDWR)
            except OSError:
                continue
            try:
                fcntl.ioctl(fd, 0x4B3A, 0)  # KDSETMODE, KD_TEXT
                os.write(fd, b'\033[?25h')
            except OSError:
                pass
            finally:
                os.close(fd)
        return 0 if guard.restore() else 1
    if not args.watch:
        parser.error('choose --watch or --restore')
    running = True
    def stop(*_):
        nonlocal running
        running = False
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    while running:
        guard.hold()
        time.sleep(.25)
    # Keep fbcon detached: shutdown still needs the raw final frame to remain visible.
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
