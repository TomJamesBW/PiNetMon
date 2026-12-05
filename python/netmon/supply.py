"""Supply voltage watch: the Pi's own under-voltage flag.

The PocketTerm35 has no battery gauge the Pi can read (its four LEDs are driven by the
UPS board). When the battery is nearly flat it can no longer hold the Pi's 5 V rail and
the firmware raises its under-voltage flag, so that flag is used as the low-power
warning. It is a warning, not a charge level: a weak USB-C supply raises it too.

Sources, in order: the kernel's rpi_volt hwmon alarm (no subprocess), then
``vcgencmd get_throttled``. A reading stays "now" for HOLD seconds after the last
low sample, so a marker does not flicker on and off with load.
"""
import glob
import os
import subprocess
import time

HOLD = 20.0
VCGENCMD_EVERY = 10.0
SYSFS = "/sys"

_last_low = 0.0
_seen = False
_vc_at = 0.0
_vc_value = None


def _hwmon_alarm(sysfs=None):
    for d in sorted(glob.glob(os.path.join(sysfs or SYSFS, "class/hwmon/hwmon*"))):
        try:
            with open(os.path.join(d, "name")) as f:
                if f.read().strip() != "rpi_volt":
                    continue
            with open(os.path.join(d, "in1_lcrit_alarm")) as f:
                return f.read().strip() == "1"
        except OSError:
            continue
    return None


def parse_throttled(text):
    """'throttled=0x50005' -> (under-voltage now, under-voltage since boot)."""
    try:
        value = int(text.strip().split("=", 1)[-1], 16)
    except (ValueError, IndexError):
        return None
    return bool(value & 0x1), bool(value & 0x10000)


def _vcgencmd():
    global _vc_at, _vc_value
    now = time.monotonic()
    if now - _vc_at < VCGENCMD_EVERY:
        return _vc_value
    _vc_at = now
    try:
        out = subprocess.run(["vcgencmd", "get_throttled"], capture_output=True, text=True,
                             timeout=3).stdout
        _vc_value = parse_throttled(out)
    except (OSError, subprocess.SubprocessError):
        _vc_value = None
    return _vc_value


def read(sysfs=None, clock=time.monotonic):
    """{"now": bool, "seen": bool, "source": str}, or {} when the Pi cannot say."""
    global _last_low, _seen
    low = _hwmon_alarm(sysfs)
    source = "rpi_volt"
    seen_since_boot = None
    if low is None:
        reading = _vcgencmd()
        if reading is None:
            return {}
        low, seen_since_boot = reading
        source = "vcgencmd"
    t = clock()
    if low:
        _last_low = t
        _seen = True
    if seen_since_boot:
        _seen = True
    return {"now": bool(low) or bool(_last_low and t - _last_low < HOLD),
            "seen": _seen, "source": source}


def reset():
    global _last_low, _seen, _vc_at, _vc_value
    _last_low, _seen, _vc_at, _vc_value = 0.0, False, 0.0, None
