"""Serialize report maintenance and capture mount/eject operations."""
import threading

USB_IO_LOCK = threading.RLock()
EJECTED_PATHS = set()  # Suppress automatic remounts until the drive is removed.
