"""Branded boot frame on the SPI LCD; no desktop, network or touch input required."""
import argparse
import os


def _wire(surface, rect, colour, stripe=(240, 238, 232)):
    import pygame
    rect = pygame.Rect(rect)
    pygame.draw.rect(surface, colour, rect, border_radius=2)
    clip = surface.get_clip()
    surface.set_clip(rect)
    h = rect.h
    for i in range(-h, rect.w + h, h + 4):
        x = rect.x + i
        pygame.draw.polygon(surface, stripe, [(x, rect.bottom), (x + 3, rect.bottom),
                                              (x + 3 + h, rect.y), (x + h, rect.y)])
    surface.set_clip(clip)


def _jack(surface, cx, cy, k, colour, contacts):
    """RJ45 socket, front view: the thing every PiNetMon job starts at."""
    import pygame
    def P(a, b):
        return (round(cx + a * k), round(cy + b * k))
    outline = [P(-24, -16), P(24, -16), P(24, 12), P(10, 12), P(10, 20), P(-10, 20), P(-10, 12), P(-24, 12)]
    pygame.draw.polygon(surface, (37, 41, 47), outline)
    pygame.draw.lines(surface, colour, True, outline, max(2, round(2.2 * k / 2)))
    for i in range(8):
        x = -15.75 + i * 4.5
        pygame.draw.line(surface, contacts, P(x, -16), P(x, -6), max(2, round(k)))


def _arc(surface, colour, centre, r, start, stop, width):
    """Thick arc as one polygon; pygame's wide arcs leave pinholes on small panels."""
    import math
    import pygame
    cx, cy = centre
    steps = max(8, int(abs(stop - start) * r / 4))
    outer, inner = [], []
    for i in range(steps + 1):
        a = start + (stop - start) * i / steps
        outer.append((cx + (r + width / 2) * math.cos(a), cy - (r + width / 2) * math.sin(a)))
        inner.append((cx + (r - width / 2) * math.cos(a), cy - (r - width / 2) * math.sin(a)))
    pygame.draw.polygon(surface, colour, outer + inner[::-1])
    for a in (start, stop):
        pygame.draw.circle(surface, colour, (round(cx + r * math.cos(a)), round(cy - r * math.sin(a))), width // 2)


def render_splash(surface, state="boot", device_name=""):
    import math
    import pygame
    from . import __version__, device as DEV, theme as T
    from .theme import P
    from .widgets import text, ellipsize

    profile = DEV.current()
    w, h = surface.get_size()
    portrait = h > w
    surface.fill(T.BG)
    cx = w // 2
    cy = int(h * (0.36 if portrait else 0.29))
    gold = (214, 178, 96)

    # Signature: the four T568B pairs along the foot of every boot and power screen.
    pairs = [T.ORANGE, T.GREEN, T.BLUE, T.BROWN]
    gap = P(6)
    seg = (w - P(48) - 3 * gap) // 4
    lit = {"boot": 4, "restart": 4, "stopping": 4, "safe": 4}[state]
    for i, colour in enumerate(pairs):
        rect = pygame.Rect(P(24) + i * (seg + gap), h - P(18), seg, P(7))
        if i < lit:
            _wire(surface, rect, colour)

    if state == "boot":
        _jack(surface, cx, cy, (2.4 if portrait else 2.1) * T.UI, T.FG, gold)
    elif state == "restart":
        r, a = P(36), 0.75
        _arc(surface, T.BLUE, (cx, cy), r, a + 0.25, a + 5.2, P(8))
        px, py = cx + r * math.cos(a), cy - r * math.sin(a)
        dx, dy = math.sin(a), math.cos(a)            # clockwise tangent
        nx, ny = math.cos(a), -math.sin(a)           # outward normal
        k, b = P(13), P(4)
        pygame.draw.polygon(surface, T.BLUE, [(px + dx * k, py + dy * k),
                                              (px - dx * b + nx * k, py - dy * b + ny * k),
                                              (px - dx * b - nx * k, py - dy * b - ny * k)])
    elif state == "safe":
        pygame.draw.circle(surface, T.GOOD, (cx, cy), P(42))
        pygame.draw.lines(surface, T.BG, False, [(cx - P(20), cy + P(1)), (cx - P(5), cy + P(16)),
                                                (cx + P(22), cy - P(15))], P(8))
    else:
        _arc(surface, T.WARN, (cx, cy + P(4)), P(34), -0.85, math.pi + 0.85, P(8))
        pygame.draw.line(surface, T.WARN, (cx, cy - P(40)), (cx, cy - P(2)), P(8))
        for y in (cy - P(40), cy - P(2)):
            pygame.draw.circle(surface, T.WARN, (cx, y), P(4))

    title_y = int(h * (0.62 if portrait else 0.60))
    switch_off = bool(profile.power_off_hint)
    heading = {"boot": "PiNetMon", "restart": "Restarting", "stopping": "Shutting down",
               "safe": "Safe to switch off" if switch_off else "Safe to unplug"}[state]
    f = T.fontpx(42, "bold")
    if f.size(heading)[0] > w - P(40):
        f = T.fontpx(34, "bold")
    title = f.render(heading, True, T.FG)
    surface.blit(title, title.get_rect(center=(cx, title_y - P(6))))

    subtitle = {"boot": "Network field toolkit", "restart": "Back in a moment",
                "stopping": "Keep the power connected", "safe": "PiNetMon has shut down"}[state]
    name = " ".join(str(device_name or "").split())[:80]
    if state == "boot" and name:
        subtitle = name
    sf = T.fontpx(17)
    tone = T.GOOD if state == "safe" else T.WARN if state == "stopping" else T.FG if name and state == "boot" else T.DIM
    sub = sf.render(ellipsize(sf, subtitle, w - P(44)), True, tone)
    surface.blit(sub, sub.get_rect(center=(cx, title_y + P(33))))

    if switch_off:
        stopping = "Wait for “Safe to switch off” before using the power button."
        safe = profile.power_off_hint
    else:
        stopping = "Wait for “Safe to unplug” before removing power."
        safe = "You can remove power now."
    message = {"boot": "Starting up…", "restart": "Keep the power connected.",
               "stopping": stopping, "safe": safe}[state]
    text(surface, message, (cx, h - P(52)), 12, T.FG if state != "boot" else T.DIM,
         anchor="center", max_w=w - P(30))
    text(surface, f"v{__version__}", (w - P(24), h - P(30)), 10, T.FAINT, anchor="midright")


def main(argv=None):
    ap = argparse.ArgumentParser(description="PiNetMon SPI boot screen")
    ap.add_argument("--config", help="config file path")
    ap.add_argument("--wait", type=float, default=10, help="seconds to wait for the SPI framebuffer")
    ap.add_argument("--preview", help="save a PNG instead of opening a framebuffer")
    ap.add_argument("--size", default="320x480", help="preview dimensions")
    ap.add_argument("--state", choices=("boot", "restart", "stopping", "safe"), default="boot", help="preview screen")
    ap.add_argument("--device", help="hardware profile (default: the one chosen at install time)")
    args = ap.parse_args(argv)
    os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
    os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
    os.environ["PYGAME_HIDE_SUPPORT_PROMPT"] = "1"
    import pygame
    pygame.font.init()
    from .config import Config
    from . import device as DEV, theme as T
    profile = DEV.set_current(args.device) if args.device else DEV.current()
    cfg = Config(args.config)
    if args.preview:
        size = tuple(int(v) for v in args.size.lower().split("x"))
        T.set_ui_scale(profile.ui_scale(size))
        surface = pygame.Surface(size)
        render_splash(surface, args.state, cfg.get("device_name"))
        os.makedirs(os.path.dirname(os.path.abspath(args.preview)), exist_ok=True)
        pygame.image.save(surface, args.preview)
        return 0

    from . import display as D
    dev = D.wait_framebuffer(cfg.get("framebuffer"), min(15, max(0, args.wait)), lcd_only=True,
                             panel=profile.panel)
    if not dev:
        print("netmon-splash: display framebuffer not available; continuing boot", flush=True)
        return 0
    display = None
    try:
        display = D.FBDisplay(dev, cfg.get("rotation", "portrait") if profile.rotate else 0)
        T.set_ui_scale(profile.ui_scale(display.size))
        surface = pygame.Surface(display.size)
        render_splash(surface, args.state, cfg.get("device_name"))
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
