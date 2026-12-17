import argparse
import os
import signal
import sys


def main():
    from . import __version__
    ap = argparse.ArgumentParser(prog="netmon", description="Touchscreen network toolkit")
    ap.add_argument("--version", action="version", version=f"PiNetMon {__version__}")
    ap.add_argument("--window", action="store_true", help="run in a desktop window (dev)")
    ap.add_argument("--size", help="window size, e.g. 480x320, 320x480 or 640x480")
    ap.add_argument("--scale", type=int, default=1, help="window zoom factor")
    ap.add_argument("--config", help="config file path")
    ap.add_argument("--calibrate", action="store_true", help="force touch calibration")
    ap.add_argument("--info", action="store_true", help="list framebuffers / touch devices and exit")
    ap.add_argument("--device", help="hardware profile (standard or pocketterm35); "
                    "default: the one chosen at install time")
    args = ap.parse_args()

    os.environ["PATH"] = os.environ.get("PATH", "/usr/bin:/bin") + ":/usr/sbin:/sbin"
    if not args.window:
        os.environ["SDL_VIDEODRIVER"] = "dummy"
    os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
    os.environ["PYGAME_HIDE_SUPPORT_PROMPT"] = "1"

    import pygame
    pygame.font.init()

    from .config import Config
    from . import device as DEV
    from . import display as D
    from . import theme as T
    from . import touch as TI
    from .app import App
    from .screens.menu import MenuScreen
    from .screens.calibrate import CalibrateScreen

    profile = DEV.set_current(args.device) if args.device else DEV.current()

    if args.info:
        print("device profile:", profile.name, f"({profile.label})")
        for fb in D.list_framebuffers():
            print("framebuffer:", *fb)
        print("auto-selected framebuffer:", D.find_framebuffer(panel=profile.panel))
        dev = TI.find_touch()
        print("touch device:", f"{dev.name} {dev.path}" if dev else "none found")
        if profile.keyboard:
            from .keys import find_keyboards
            boards = find_keyboards()
            print("keyboard:", ", ".join(f"{k.name} {k.path}" for k in boards) or "none found")
        return 0

    cfg = Config(args.config)
    # Devices without rotation always use the panel's native landscape orientation.
    rotation = cfg.get("rotation", "portrait") if profile.rotate else 0
    if args.window:
        size = args.size or ("x".join(map(str, profile.panel)) if profile.panel else "480x320")
        w, h = (int(v) for v in size.lower().split("x"))
        disp = D.WindowDisplay((w, h), args.scale)
    else:
        fb = D.wait_framebuffer(cfg.get("framebuffer"), panel=profile.panel)
        if not fb:
            print("netmon: no framebuffer found - is the LCD overlay configured?", file=sys.stderr)
            return 2
        disp = D.FBDisplay(fb, rotation, vsync=cfg.get("fb_vsync", True))
        print("netmon: display", disp.describe(), flush=True)
    T.set_ui_scale(profile.ui_scale(disp.size))
    print(f"netmon: device {profile.name}, interface scale {T.UI:.2f}", flush=True)

    from .splash import render_splash, prepare_power_frames
    boot = pygame.Surface(disp.size)
    render_splash(boot, device_name=cfg.get("device_name"))
    disp.show(boot)
    if not args.window:
        prepare_power_frames(disp)

    app = App(cfg, disp)
    if not args.window:
        dev = TI.find_touch(cfg.get("touch_device"))
        if dev:
            app.touch = TI.TouchInput(dev, disp.size, cfg.get("calibration"), app.events)
            print("netmon: touch", app.touch.describe(), flush=True)
        else:
            print("netmon: no touch device found", file=sys.stderr, flush=True)
        if profile.keyboard:
            from .keys import KeyboardInput
            app.keyboard = KeyboardInput(app.events)
            print("netmon: keyboard", app.keyboard.describe(), flush=True)

    def stop(*_):
        app.power_action = app.power_action or "stopping"
        app.running = False
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)

    app.push(MenuScreen(app))
    # Capacitive panels report screen coordinates directly; --calibrate stays available
    # as a repair tool if a panel's axes ever need correcting.
    if app.touch and (args.calibrate or (profile.calibrate and not cfg.get("calibration"))):
        app.push(CalibrateScreen(app))
    reader_watcher = None
    if not args.window and cfg.get("usb_report_reader"):
        from .reports import USBReaderWatcher
        reader_watcher = USBReaderWatcher()
        reader_watcher.start()
    try:
        code = app.run()
    finally:
        if reader_watcher:
            reader_watcher.stop()
        from .screens.autotest import finish_autotest_jobs
        if not finish_autotest_jobs(app):
            print("netmon: AutoTest cleanup exceeded exit grace period",flush=True)
        if not args.window and app.power_action and app.power_action != "shell":
            render_splash(boot, "restart" if app.power_action == "reboot" else "stopping")
            disp.show(boot)
            disp.close(restore_console=False)
        elif not args.window:
            # Keep the last frame through application restarts and rotations.
            disp.close(restore_console=False)
        else:
            disp.close()
    return code


if __name__ == "__main__":
    sys.exit(main())
