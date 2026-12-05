"""Hardware profile chosen at install time (``install.sh --device``).

The installer records the profile in /etc/netmon/device. Everything that differs
between supported hardware is described here, so screens ask a feature question
("can this unit rotate?") rather than testing for a product name.
"""
import os

DEVICE_FILE = "/etc/netmon/device"


class Profile:
    def __init__(self, name, label, panel=None, design_height=None, rotate=True,
                 calibrate=True, keyboard=False, supply_monitor=False, power_off_hint=None):
        self.name = name
        self.label = label
        self.panel = panel                    # native framebuffer size, or None for auto
        self.design_height = design_height    # logical layout height the UI is scaled from
        self.rotate = rotate                  # Rotate screen offered
        self.calibrate = calibrate            # resistive touch: calibration + 6 s hold
        self.keyboard = keyboard              # built-in keyboard / D-pad navigation
        self.supply_monitor = supply_monitor  # show under-voltage as a low power warning
        self.power_off_hint = power_off_hint  # what to do once the OS has stopped

    def ui_scale(self, size):
        """Scale factor for fonts and spacing on a panel of the given size."""
        if not self.design_height or not size:
            return 1.0
        return max(1.0, min(size) / self.design_height)

    def __repr__(self):
        return f"Profile({self.name!r})"


PROFILES = {
    "standard": Profile(
        "standard", "3.5-inch SPI touchscreen"),
    # Waveshare PocketTerm35: Pi 4B, 640 x 480 HDMI IPS panel, Goodix GT911 capacitive
    # touch, RP2040 USB keyboard with D-pad, UPS battery board with charge LEDs only.
    "pocketterm35": Profile(
        "pocketterm35", "Waveshare PocketTerm35", panel=(640, 480), design_height=360,
        rotate=False, calibrate=False, keyboard=True, supply_monitor=True,
        power_off_hint="Double-press the power button to switch off."),
}
NAMES = tuple(PROFILES)

_current = None


def read_name(path=None):
    """Profile name from NETMON_DEVICE or the installer's file; standard when absent."""
    name = os.environ.get("NETMON_DEVICE", "").strip().lower()
    if not name:
        try:
            with open(path or DEVICE_FILE) as f:
                name = f.read().strip().lower()
        except OSError:
            name = ""
    return name if name in PROFILES else "standard"


def current():
    global _current
    if _current is None:
        _current = PROFILES[read_name()]
    return _current


def set_current(name):
    """Select a profile explicitly (command line, tests, screenshots)."""
    global _current
    if name not in PROFILES:
        raise ValueError(f"unknown device profile {name!r}; choose from {', '.join(NAMES)}")
    _current = PROFILES[name]
    return _current
