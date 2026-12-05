import queue
import threading
import time

import pygame

from . import device as DEV
from . import netutil
from . import supply
from . import theme as T
from .focus import BACK, MOVE, PRESS, SCROLL, Focus

from . import __version__


class App:
    HOLD_RECAL_SECONDS = 6.0

    def __init__(self, cfg, display, touch=None):
        self.cfg = cfg
        self.display = display
        self.touch = touch
        self.W, self.H = display.size
        self.profile = DEV.current()
        self.hdr_h = T.P(36)
        self.focus = Focus(self)
        self.keyboard = None
        self.surf = pygame.Surface((self.W, self.H))
        self.events = queue.Queue()
        self.stack = []
        self.popup = None
        self.overflow_regions = []
        self._overflow_press = None
        self.dirty = True
        self._animating = False
        self.running = True
        self.power_action = None
        self.exit_code = 0
        self.status = {}
        self.status_version = 0
        self._seen_status = -1
        self._hold = None
        self._auto_iface = None
        self.last_input = time.monotonic()
        threading.Thread(target=self._status_loop, daemon=True).start()

    # --- screen stack ------------------------------------------------------
    def push(self, screen):
        self.stack.append(screen)
        screen.on_enter()
        self.dirty = True

    def pop(self):
        if len(self.stack) > 1:
            s = self.stack.pop()
            s.on_exit()
            self.stack[-1].on_resume()
            self.dirty = True

    def quit(self, code=0):
        self.exit_code = code
        self.running = False

    # --- status bar ----------------------------------------------------------
    @property
    def iface(self):
        """The interface tools should use (resolves 'auto')."""
        if self.cfg.get("interface") == "auto":
            return self._auto_iface or self.resolve_iface()
        return self.cfg.get("interface")

    def resolve_iface(self):
        want = self.cfg.get("interface")
        if want == "auto":
            self._auto_iface = netutil.pick_auto()
            return self._auto_iface
        return want

    def refresh_status(self):
        iface = self.resolve_iface()
        li = netutil.link_info(iface)
        st = {"iface": iface, "auto": self.cfg.get("interface") == "auto",
              "exists": li.get("exists", False),
              "up": li.get("carrier", False), "speed": li.get("speed"),
              "duplex": li.get("duplex", ""), "wireless": li.get("wireless", False),
              "ip": netutil.ipv4_cidr(iface) if li.get("exists") else ""}
        if self.profile.supply_monitor:
            st["supply"] = supply.read()
        if st != self.status:
            self.status = st
            self.status_version += 1

    def _status_loop(self):
        while True:
            try:
                self.refresh_status()
            except Exception:
                pass
            time.sleep(2)

    def supply_warning(self):
        """Header marker text when the supply (PocketTerm35: battery) is too low, else ''."""
        state = self.status.get("supply") or {}
        return "Low power" if state.get("now") else ""

    def status_text(self, short=False):
        st = self.status
        iface = st.get("iface", "?")
        if len(iface) > 8:
            iface = iface[:7] + "…"
        if st.get("auto"):
            iface = "A:" + iface
        if not st.get("exists"):
            return T.BAD, f"{iface} missing"
        if not st.get("up"):
            return T.BAD, f"{iface} no link"
        ip = st.get("ip", "").split("/")[0] or "no IP"
        color = T.GOOD if st.get("ip") else T.WARN
        if short or not st.get("speed"):
            return color, f"{iface} {ip}"
        dup = {"full": "/F", "half": "/H"}.get(st.get("duplex"), "")
        sp = st["speed"]
        sp = f"{sp // 1000}G" if sp >= 1000 else f"{sp}M"
        return color, f"{iface} {sp}{dup}  {ip}"

    # --- main loop -----------------------------------------------------------
    def handle(self, ev):
        if ev[0] == "redraw":
            self.dirty = True
            return
        if ev[0] == "quit":
            self.running = False
            return
        self.last_input = time.monotonic()
        if ev[0] == "key":
            self.handle_key(ev)
            self.dirty = True
            return
        self.focus.visible = False
        if self.popup is not None:
            self.popup.touch(ev)
            self.dirty = True
            return
        if ev[0] == 'down':
            hit = next(((r,value) for r,value in reversed(self.overflow_regions) if r.collidepoint(ev[1],ev[2])),None)
            self._overflow_press = (hit,ev[1],ev[2]) if hit else None
        elif ev[0] == 'move' and self._overflow_press:
            _,x,y=self._overflow_press
            if abs(ev[1]-x)+abs(ev[2]-y)>T.P(12):
                self._overflow_press=None
        elif ev[0] == 'up' and self._overflow_press and self.stack:
            (rect,value),x,y = self._overflow_press
            self._overflow_press = None
            if rect.collidepoint(ev[1],ev[2]) and abs(ev[1]-x)+abs(ev[2]-y) <= T.P(12):
                from .popup import TextPopup, activation
                screen=self.stack[-1]
                widget=screen.captured
                action=activation(widget,ev[1],ev[2])
                if getattr(screen,'_hdr_tap',False):
                    action=screen.open_interfaces
                if widget is not None:
                    for name in ('pressed','drag','origin'):
                        if hasattr(widget,name):setattr(widget,name,None)
                screen.captured=None
                screen._hdr_tap=False
                self._hold=None
                self.popup=TextPopup(self,value,action,screen)
                if self.popup.open is not None:
                    from .widgets import PagedGrid, Button
                    if isinstance(widget,PagedGrid):
                        self.popup.open.label='Details'
                    elif isinstance(widget,Button) and widget.style=='field':
                        self.popup.open.label='Edit'
                self.dirty=True
                return
        self._track_hold(ev)
        if self.stack:
            self.stack[-1].touch_ev(ev)
        self.dirty = True

    def handle_key(self, ev):
        """Keyboard and D-pad: text entry first, then focus, press, back and scroll."""
        from .screens.screensaver import ScreensaverScreen
        name = ev[1]
        top = self.stack[-1] if self.stack else None
        if isinstance(top, ScreensaverScreen):
            self.wake_from_screensaver()
            return
        if self.popup is None and top is not None:
            handler = getattr(top, "key_input", None)
            if handler is not None and handler(ev):
                return
        if name in MOVE:
            self.focus.move(name)
        elif name in PRESS:
            self.focus.press()
        elif name in BACK:
            if self.popup is not None:
                self.popup.dismiss()
            elif top is not None and top.back and len(self.stack) > 1:
                top.go_back()
        elif name in SCROLL:
            self.focus.scroll(SCROLL[name])

    def _track_hold(self, ev):
        if not self.profile.calibrate:
            return
        if not self.touch or len(ev) < 5:
            return
        kind = ev[0]
        if kind == "down":
            self._hold = (time.time(), ev[3], ev[4])
        elif kind == "move" and self._hold:
            span = self.touch.raw_span() * 0.06
            if abs(ev[3] - self._hold[1]) > span or abs(ev[4] - self._hold[2]) > span:
                self._hold = None
        elif kind == "up":
            self._hold = None

    def check_idle(self):
        """Start the screensaver after `screensaver_minutes` without a touch (0 = never)."""
        mins = self.cfg.get("screensaver_minutes") or 0
        if not mins or not self.stack:
            return
        from .screens.screensaver import ScreensaverScreen
        from .screens.calibrate import CalibrateScreen
        top = self.stack[-1]
        if isinstance(top, (ScreensaverScreen, CalibrateScreen)) or getattr(top, "keep_awake", False):
            return
        if time.monotonic() - self.last_input >= mins * 60:
            self.push(ScreensaverScreen(self))

    def wake_from_screensaver(self):
        from .screens.screensaver import ScreensaverScreen
        if self.stack and isinstance(self.stack[-1], ScreensaverScreen):
            self.stack.pop()
            self.last_input = time.monotonic()
            self.dirty = True

    def check_hold(self):
        if self._hold and time.time() - self._hold[0] > self.HOLD_RECAL_SECONDS:
            self._hold = None
            from .screens.calibrate import CalibrateScreen
            if not isinstance(self.stack[-1], CalibrateScreen):
                self.push(CalibrateScreen(self))

    def render(self):
        from .widgets import capture_overflow
        self.overflow_regions=[]
        capture_overflow(self.surf,self.overflow_regions)
        try:
            self.stack[-1].draw(self.surf)
        finally:
            capture_overflow()
        if self.popup is not None:
            self.popup.draw(self.surf)
        self.focus.draw(self.surf)
        self.display.show(self.surf)
        self.dirty = False

    def step(self, timeout=0.05):
        self.display.poll(self.events)
        try:
            ev = self.events.get(timeout=timeout)
            pending = [ev]
            while True:
                try:
                    pending.append(self.events.get_nowait())
                except queue.Empty:
                    break
            # coalesce consecutive moves
            for i, e in enumerate(pending):
                if e[0] == "move" and i + 1 < len(pending) and pending[i + 1][0] == "move":
                    continue
                self.handle(e)
        except queue.Empty:
            pass
        self.check_hold()
        self.check_idle()
        top = self.stack[-1]
        self._animating = bool(top.update())
        if self._animating:
            self.dirty = True
        if self.status_version != self._seen_status:
            self._seen_status = self.status_version
            self.dirty = True

    def run(self):
        last = 0.0
        while self.running:
            top = self.stack[-1]
            fps = getattr(top, "fps", None)
            period = getattr(self.display, "vsync_period", None)
            if fps and self._animating:
                # Animated screens get a steady frame clock instead of waiting out the
                # 50 ms input poll. Without vsync, frames are due at fixed intervals from
                # the previous frame's start. With vsync the panel sets the beat: `last`
                # is just after the previous vblank, so start drawing one refresh early
                # and the vblank wait in show() lands on schedule.
                frame = 1.0 / fps
                lead = period if period and frame > 1.5 * period else 0.0
                due = last + frame - lead + (0.001 if period else 0.0)
                # Wake a little early (timer slack), then top up on the next pass.
                self.step(min(0.05, max(0.0, due - time.monotonic() - 0.003)))
            else:
                due = last + 1 / 25
                self.step()
            now = time.monotonic()
            if self.dirty and now >= due - 0.0005:
                self.render()
                if period:
                    last = time.monotonic()
                else:
                    # Keep to the schedule; restart it if we've fallen a frame behind.
                    last = due if now - due < 0.02 else now
        for s in reversed(self.stack):
            try:
                s.on_exit()
            except Exception:
                pass
        return self.exit_code
