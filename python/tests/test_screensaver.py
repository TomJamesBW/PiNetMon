"""Isolated adapter for the original standalone regression script."""
from _script_runner import load_script_tests


def load_tests(loader, tests, pattern):
    return load_script_tests(__file__)


def main():
    import os, sys
    os.environ["SDL_VIDEODRIVER"] = "dummy"
    os.environ["NETMON_CONFIG"] = "/tmp/netmon-saver.json"
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
    if os.path.exists("/tmp/netmon-saver.json"):
        os.remove("/tmp/netmon-saver.json")
    import pygame
    pygame.font.init()
    from netmon.config import Config
    from netmon.display import HeadlessDisplay
    from netmon.app import App
    from netmon.screens.menu import MenuScreen
    from netmon.screens.screensaver import ScreensaverScreen
    from netmon.screens.calibrate import CalibrateScreen

    app = App(Config(), HeadlessDisplay((480, 320)))
    app.status = {"iface": "eth0", "ip": "10.100.12.6/24", "exists": True, "up": True}
    menu = MenuScreen(app); app.push(menu)
    menu.select_tab(1)
    ping_tile=menu.tiles[0]
    ping_pos=ping_tile.rect.center
    fired=[]
    ping_tile.on_tap=lambda:fired.append(1)

    app.step(0.01); assert app.stack[-1] is menu                       # not idle yet
    app.last_input -= 4 * 60; app.step(0.01); assert app.stack[-1] is menu
    app.last_input -= 61; app.step(0.01)
    ss = app.stack[-1]; assert isinstance(ss, ScreensaverScreen), "screensaver should start after 5 min"
    pos = []
    for i in range(60):                                                 # ~1.2 s of animation
        app.step(0.02)
        if app.dirty: app.render()
        pos.append((round(ss.x), round(ss.y)))
        if i == 30: pygame.image.save(app.display.frame, "/tmp/saver.png")
    assert len(set(pos)) > 30, "ball should move"
    xs = [p[0] for p in pos]; ys = [p[1] for p in pos]
    assert min(xs) >= ss.r and max(xs) <= 480 - ss.r and min(ys) >= ss.r and max(ys) <= 300 - ss.r
    # wake by tapping exactly where the Ping tile is: it must NOT fire
    x, y = ping_pos
    app.handle(("down", x, y, x, y)); app.step(0.01)
    app.handle(("move", x, y, x, y)); app.handle(("up", x, y, x, y)); app.step(0.01)
    assert app.stack[-1] is menu and not fired, "wake tap leaked to the menu"
    app.handle(("down", x, y, x, y)); app.handle(("up", x, y, x, y)); app.step(0.01)
    assert fired == [1], "next tap should work normally"
    # bounce stress: run physics long enough to hit every wall
    ss2 = ScreensaverScreen(app); hits = set()
    for _ in range(4000):
        ss2.last -= 0.02; ss2.update()
        if ss2.x <= ss2.r + 0.01: hits.add("L")
        if ss2.x >= 480 - ss2.r - 0.01: hits.add("R")
        if ss2.y <= ss2.r + 0.01: hits.add("T")
        if ss2.y >= 300 - ss2.r - 0.01: hits.add("B")
    assert hits == {"L", "R", "T", "B"}, hits
    # disabled
    app.cfg.set("screensaver_minutes", 0); app.last_input -= 3600; app.step(0.01)
    assert app.stack[-1] is menu
    # never interrupts calibration
    app.cfg.set("screensaver_minutes", 5); app.push(CalibrateScreen(app)); app.last_input -= 3600; app.step(0.01)
    assert isinstance(app.stack[-1], CalibrateScreen)
    print("screensaver: ALL PASS")


if __name__ == "__main__":
    main()
