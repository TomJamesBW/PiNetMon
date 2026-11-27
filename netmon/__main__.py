import argparse
import os
import signal
import sys


def main():
    from . import __version__
    ap = argparse.ArgumentParser(prog="netmon", description="Touchscreen network toolkit")
    ap.add_argument("--version", action="version", version=f"PiNetMon {__version__}")
    ap.add_argument("--window", action="store_true", help="run in a desktop window (dev)")
    ap.add_argument("--size", default="480x320", help="window size, e.g. 320x480 or 480x320")
    ap.add_argument("--scale", type=int, default=1, help="window zoom factor")
    ap.add_argument("--config", help="config file path")
    ap.add_argument("--calibrate", action="store_true", help="force touch calibration")
    ap.add_argument("--info", action="store_true", help="list framebuffers / touch devices and exit")
    args = ap.parse_args()

    os.environ["PATH"] = os.environ.get("PATH", "/usr/bin:/bin") + ":/usr/sbin:/sbin"
    if not args.window:
        os.environ["SDL_VIDEODRIVER"] = "dummy"
    os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
    os.environ["PYGAME_HIDE_SUPPORT_PROMPT"] = "1"

    import pygame
    pygame.font.init()

    from .config import Config
    from . import display as D
    from . import touch as TI
    from .app import App
    from .screens.menu import MenuScreen
    from .screens.calibrate import CalibrateScreen

    if args.info:
        for fb in D.list_framebuffers():
            print("framebuffer:", *fb)
        print("auto-selected framebuffer:", D.find_framebuffer())
        dev = TI.find_touch()
        print("touch device:", f"{dev.name} {dev.path}" if dev else "none found")
        return 0

    cfg = Config(args.config)
    if args.window:
        w, h = (int(v) for v in args.size.lower().split("x"))
        disp = D.WindowDisplay((w, h), args.scale)
    else:
        fb = D.wait_framebuffer(cfg.get("framebuffer"))
        if not fb:
            print("netmon: no framebuffer found - is the LCD overlay configured?", file=sys.stderr)
            return 2
        disp = D.FBDisplay(fb, cfg.get("rotation", "portrait"))
        print("netmon: display", disp.describe(), flush=True)

    from .splash import render_splash, prepare_power_frames
    boot = pygame.Surface(disp.size)
    render_splash(boot)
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

    def stop(*_):
        app.power_action = app.power_action or "stopping"
        app.running = False
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)

    app.push(MenuScreen(app))
    if app.touch and (args.calibrate or not cfg.get("calibration")):
        app.push(CalibrateScreen(app))
    try:
        code = app.run()
    finally:
        if not args.window and app.power_action:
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
