"""Physical keyboard input (PocketTerm35 built-in keyboard and D-pad) via evdev.

The PocketTerm35's RP2040 enumerates as an ordinary USB keyboard. Its stock firmware
sends plain keycodes for the gaming keys: the D-pad sends the arrow keys, A/B/X/Y and
L/R send those letters, Start sends Pause and Select sends SysRq (Print Screen).

Events are queued for the application as ``("key", name, char)``: ``name`` is the
lower-case key name ("up", "enter", "pause", "a" ...) and ``char`` the printable
character it types, if any (US layout, Shift and Caps Lock applied).
"""
import threading
import time

try:
    import evdev
    from evdev import ecodes
except ImportError:  # dev machines without python3-evdev
    evdev = None
    ecodes = None

_LETTERS = "abcdefghijklmnopqrstuvwxyz"
_SHIFTED = {"1": "!", "2": "@", "3": "#", "4": "$", "5": "%", "6": "^", "7": "&", "8": "*",
            "9": "(", "0": ")", "-": "_", "=": "+", "[": "{", "]": "}", ";": ":", "'": '"',
            "`": "~", "\\": "|", ",": "<", ".": ">", "/": "?"}
_NAMED = {"UP": "up", "DOWN": "down", "LEFT": "left", "RIGHT": "right", "ENTER": "enter",
          "KPENTER": "enter", "ESC": "esc", "BACKSPACE": "backspace", "DELETE": "delete",
          "TAB": "tab", "SPACE": "space", "PAUSE": "pause", "SYSRQ": "sysrq",
          "PRINT": "sysrq", "PAGEUP": "pageup", "PAGEDOWN": "pagedown", "HOME": "home",
          "END": "end", "INSERT": "insert"}
_PUNCT = {"MINUS": "-", "EQUAL": "=", "LEFTBRACE": "[", "RIGHTBRACE": "]", "SEMICOLON": ";",
          "APOSTROPHE": "'", "GRAVE": "`", "BACKSLASH": "\\", "COMMA": ",", "DOT": ".",
          "SLASH": "/", "SPACE": " "}
_MODIFIERS = {"LEFTSHIFT", "RIGHTSHIFT", "LEFTCTRL", "RIGHTCTRL", "LEFTALT", "RIGHTALT",
              "LEFTMETA", "RIGHTMETA", "CAPSLOCK", "FN"}


def key_event(code_name, shift=False, caps=False):
    """Map an evdev key name such as KEY_A to ("key", name, char), or None."""
    base = code_name[4:] if code_name.startswith("KEY_") else code_name
    if base in _MODIFIERS:
        return None
    if len(base) == 1 and base.lower() in _LETTERS:
        ch = base.lower()
        return ("key", ch, ch.upper() if shift != caps else ch)
    if len(base) == 1 and base.isdigit():
        return ("key", base, _SHIFTED[base] if shift else base)
    if base in _PUNCT:
        ch = _PUNCT[base]
        return ("key", "space" if ch == " " else ch, _SHIFTED.get(ch, ch) if shift else ch)
    if base in _NAMED:
        return ("key", _NAMED[base], "")
    return None


def _has_bit(bitmap, bit):
    """Test one bit of a sysfs capability bitmap (hex words, most significant first)."""
    import os
    words = bitmap.split()[::-1]
    # Words are the kernel's unsigned long: 64-bit kernels are common under 32-bit Pi OS.
    width = 64 if os.uname().machine in ("aarch64", "arm64", "x86_64") else 32
    index = bit // width
    if index >= len(words):
        return False
    try:
        return bool((int(words[index], 16) >> (bit % width)) & 1)
    except ValueError:
        return False


def keyboard_present(sysroot="/sys/class/input"):
    """True when an input device can type letters, Enter and arrows (no evdev, no grab)."""
    import glob
    for d in glob.glob(f"{sysroot}/event*"):
        try:
            with open(f"{d}/device/capabilities/key") as f:
                bitmap = f.read().strip()
        except OSError:
            continue
        if _has_bit(bitmap, 30) and _has_bit(bitmap, 28) and _has_bit(bitmap, 103):   # A, Enter, Up
            return True
    return False


def find_keyboards():
    """Every input device that can type letters and Enter; the PocketTerm35 one first."""
    if evdev is None:
        return []
    found = []
    for path in evdev.list_devices():
        try:
            dev = evdev.InputDevice(path)
            keys = set(dev.capabilities().get(ecodes.EV_KEY, []))
        except OSError:
            continue
        if ecodes.KEY_A in keys and ecodes.KEY_ENTER in keys and ecodes.KEY_UP in keys:
            score = 2 if "pico keyboard" in dev.name.lower() else 1
            found.append((score, dev))
        else:
            try:
                dev.close()
            except Exception:
                pass
    return [dev for _, dev in sorted(found, key=lambda item: -item[0])]


class KeyboardInput:
    """Reads one or more keyboards in background threads and queues key events.

    Devices are grabbed so typing reaches PiNetMon only, never a login prompt behind it.
    A keyboard that disappears (USB reset) is looked for again every few seconds.
    """

    def __init__(self, q, devices=None):
        self.q = q
        self.devices = list(devices if devices is not None else find_keyboards())
        self.shift = set()
        self.caps = False
        self._open = {dev.path for dev in self.devices}
        for dev in self.devices:
            self._start(dev)
        threading.Thread(target=self._rescan, daemon=True).start()

    def describe(self):
        return ", ".join(f"{d.name} ({d.path})" for d in self.devices) or "none"

    def _start(self, dev):
        try:
            dev.grab()
        except OSError:
            pass
        threading.Thread(target=self._loop, args=(dev,), daemon=True).start()

    def _rescan(self):
        while True:
            time.sleep(3)
            try:
                for dev in find_keyboards():
                    if dev.path in self._open:
                        dev.close()
                        continue
                    self._open.add(dev.path)
                    self.devices.append(dev)
                    self._start(dev)
            except Exception:
                pass

    def _loop(self, dev):
        try:
            for ev in dev.read_loop():
                if ev.type != ecodes.EV_KEY:
                    continue
                self.feed(ecodes.KEY.get(ev.code), ev.value)
        except OSError:
            pass
        self._open.discard(dev.path)
        try:
            self.devices.remove(dev)
        except ValueError:
            pass

    def feed(self, name, value):
        """Handle one key transition: value 1 = press, 2 = auto-repeat, 0 = release."""
        if isinstance(name, (list, tuple)):
            name = name[0]
        if not name:
            return
        base = name[4:] if name.startswith("KEY_") else name
        if base in ("LEFTSHIFT", "RIGHTSHIFT"):
            (self.shift.add if value else self.shift.discard)(base)
            return
        if base == "CAPSLOCK":
            if value == 1:
                self.caps = not self.caps
            return
        if value == 0:
            return
        ev = key_event(name, bool(self.shift), self.caps)
        if ev:
            self.q.put(ev)


def pygame_key_event(e):
    """Desktop window keys, mapped the same way (F5 stands in for Start, F6 for Select)."""
    import pygame
    special = {pygame.K_UP: "up", pygame.K_DOWN: "down", pygame.K_LEFT: "left",
               pygame.K_RIGHT: "right", pygame.K_RETURN: "enter", pygame.K_KP_ENTER: "enter",
               pygame.K_ESCAPE: "esc", pygame.K_BACKSPACE: "backspace", pygame.K_DELETE: "delete",
               pygame.K_TAB: "tab", pygame.K_PAUSE: "pause", pygame.K_F5: "pause",
               pygame.K_SYSREQ: "sysrq", pygame.K_PRINTSCREEN: "sysrq", pygame.K_F6: "sysrq",
               pygame.K_PAGEUP: "pageup", pygame.K_PAGEDOWN: "pagedown",
               pygame.K_HOME: "home", pygame.K_END: "end"}
    if e.key in special:
        return ("key", special[e.key], "")
    ch = e.unicode or ""
    if ch == " ":
        return ("key", "space", " ")
    if len(ch) == 1 and ch.isprintable():
        name = pygame.key.name(e.key)
        return ("key", name if len(name) == 1 else ch.lower(), ch)
    return None
