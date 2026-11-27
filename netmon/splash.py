"""Branded boot frame on the SPI LCD; no desktop, network or touch input required."""
import argparse
import os


def render_splash(surface, state="boot"):
    import pygame
    from . import __version__, theme as T
    from .widgets import text, fit_font

    w, h = surface.get_size()
    surface.fill((9, 17, 28))
    frame = pygame.Rect(12, 12, w - 24, h - 24)
    pygame.draw.rect(surface, (31, 83, 105), frame, 1, border_radius=12)
    pygame.draw.rect(surface, T.ACCENT, (28, 28, w - 56, 3), border_radius=1)
    text(surface, "NETWORK DIAGNOSTICS", (w // 2, 55 if h > w else 49), 11,
         T.HEAD, True, anchor="center")

    # A network junction, drawn natively for a sharp image at either panel size.
    cx, cy = w // 2, int(h * (0.37 if h > w else 0.34))
    upper, lower = (40, 58) if h > w else (24, 40)
    peers = [(cx - 68, cy - upper), (cx + 68, cy - upper), (cx, cy + lower)]
    for x, y in peers if state == "boot" else []:
        pygame.draw.line(surface, (43, 124, 158), (cx, cy), (x, y), 3)
        pygame.draw.circle(surface, (16, 36, 52), (x, y), 13)
        pygame.draw.circle(surface, T.HEAD, (x, y), 13, 2)
        pygame.draw.circle(surface, T.GOOD, (x, y), 4)
    if state == "boot":
        hub = pygame.Rect(cx - 33, cy - 24, 66, 48)
        pygame.draw.rect(surface, (18, 56, 77), hub, border_radius=9)
        pygame.draw.rect(surface, T.ACCENT, hub, 2, border_radius=9)
        for i in range(4):
            pygame.draw.rect(surface, T.HEAD, (cx - 20 + i * 11, cy - 9, 7, 13), border_radius=1)
        pygame.draw.line(surface, T.GOOD, (cx - 18, cy + 12), (cx + 18, cy + 12), 2)
    elif state == "restart":
        ring = pygame.Rect(cx - 43, cy - 43, 86, 86)
        pygame.draw.arc(surface, T.HEAD, ring, 0.4, 5.5, 6)
        pygame.draw.polygon(surface, T.HEAD, [(cx + 28, cy + 36), (cx + 50, cy + 27), (cx + 29, cy + 14)])
    elif state == "safe":
        pygame.draw.circle(surface, (16, 52, 42), (cx, cy), 48)
        pygame.draw.circle(surface, T.GOOD, (cx, cy), 48, 3)
        pygame.draw.lines(surface, T.GOOD, False, [(cx - 25, cy), (cx - 6, cy + 19), (cx + 27, cy - 22)], 7)
    else:
        import math
        pygame.draw.arc(surface, T.WARN, (cx - 39, cy - 39, 78, 78), -1.0, math.pi + 1.0, 5)
        pygame.draw.line(surface, T.WARN, (cx, cy - 50), (cx, cy - 5), 6)

    title_y = int(h * (0.62 if h > w else 0.60))
    heading = {"boot": "PiNetMon", "restart": "Pi Restarting", "stopping": "Pi Shutting Down", "safe": "Pi Shutdown"}[state]
    f = fit_font(heading, w - 44, 36 if h > w else 33, bold=True)
    title = f.render(heading, True, T.WHITE)
    surface.blit(title, title.get_rect(center=(cx, title_y)))
    subtitle = {"boot": "Your network. In view.", "restart": "We'll be back shortly.",
                "stopping": "Please keep the power connected.", "safe": "It's now safe to remove power."}[state]
    text(surface, subtitle, (cx, title_y + 33), 13, T.GOOD if state == "safe" else T.HEAD, anchor="center", max_w=w - 30)
    message = {"boot": "Starting PiNetMon…", "restart": "Please keep the power connected.",
               "stopping": "Waiting for shutdown to finish…", "safe": "PiNetMon"}[state]
    text(surface, message, (cx, h - 76), 12, T.FG, anchor="center", max_w=w - 30)
    for i in range(3):
        pygame.draw.circle(surface, T.ACCENT if i == 1 else (39, 75, 94), (cx - 16 + i * 16, h - 52), 3)
    text(surface, f"VERSION {__version__}", (cx, h - 28), 10, T.DIM, True, anchor="center")


def main(argv=None):
    ap = argparse.ArgumentParser(description="PiNetMon SPI boot screen")
    ap.add_argument("--config", help="config file path")
    ap.add_argument("--wait", type=float, default=10, help="seconds to wait for the SPI framebuffer")
    ap.add_argument("--preview", help="save a PNG instead of opening a framebuffer")
    ap.add_argument("--size", default="320x480", help="preview dimensions")
    ap.add_argument("--state", choices=("boot", "restart", "stopping", "safe"), default="boot", help="preview screen")
    args = ap.parse_args(argv)
    os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
    os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
    os.environ["PYGAME_HIDE_SUPPORT_PROMPT"] = "1"
    import pygame
    pygame.font.init()
    if args.preview:
        size = tuple(int(v) for v in args.size.lower().split("x"))
        surface = pygame.Surface(size)
        render_splash(surface, args.state)
        os.makedirs(os.path.dirname(os.path.abspath(args.preview)), exist_ok=True)
        pygame.image.save(surface, args.preview)
        return 0

    from .config import Config
    from . import display as D
    cfg = Config(args.config)
    dev = D.wait_framebuffer(cfg.get("framebuffer"), min(15, max(0, args.wait)), lcd_only=True)
    if not dev:
        print("netmon-splash: SPI framebuffer not available; continuing boot", flush=True)
        return 0
    display = None
    try:
        display = D.FBDisplay(dev, cfg.get("rotation", "portrait"))
        surface = pygame.Surface(display.size)
        render_splash(surface, args.state)
        display.show(surface)
        prepare_power_frames(display)
        print("netmon-splash:", display.describe(), flush=True)
    except (OSError, ValueError) as e:
        print(f"netmon-splash: could not draw boot screen: {e}", flush=True)
    finally:
        if display:
            # Leave the frame and graphics mode in place for the main application's handover.
            display.close(restore_console=False)
    return 0


def prepare_power_frames(display, directory="/run/netmon"):
    """Prepare raw frames while Python and fonts are available; final hook needs only dd."""
    if not hasattr(display, "frame_bytes"):
        return
    import pygame
    try:
        os.makedirs(directory, mode=0o700, exist_ok=True)
        # Remove the readiness marker until every frame has been atomically replaced.
        marker = os.path.join(directory, "framebuffer")
        if os.path.exists(marker):
            os.unlink(marker)
        for filename, state in (("restart.fb", "restart"), ("shutdown.fb", "safe")):
            frame = pygame.Surface(display.size)
            render_splash(frame, state)
            path = os.path.join(directory, filename)
            with open(path + ".tmp", "wb") as f:
                f.write(display.frame_bytes(frame))
            os.replace(path + ".tmp", path)
        with open(marker + ".tmp", "w") as f:
            f.write(display.dev + "\n")
        os.replace(marker + ".tmp", marker)
    except OSError as e:
        print(f"netmon: power screen preparation unavailable: {e}", flush=True)


if __name__ == "__main__":
    raise SystemExit(main())
