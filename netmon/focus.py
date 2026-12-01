"""D-pad navigation: a visible focus ring that moves between on-screen controls.

Every screen is touch-first, so focus does not need per-screen code: the targets are
found from the screen's widgets (buttons, list rows, result cards, page buttons) and a
press is delivered as a tap at the target's centre, through the same path as a finger.
A screen can add or replace targets by defining ``focus_targets()``.

Key map (PocketTerm35 stock keyboard firmware):
    D-pad / arrow keys      move the focus
    Start (Pause), A, X,    press the focused control
    Enter, Space
    Select (SysRq), B, Y,   back
    Esc, Backspace
    L / R, PgUp / PgDn      scroll the list, log or result pages
"""
import pygame

from . import theme as T
from .theme import P
from .widgets import Button, ListView, LogView, PagedGrid, PagedLogView

MOVE = {"up": (0, -1), "down": (0, 1), "left": (-1, 0), "right": (1, 0)}
PRESS = {"pause", "enter", "space", "a", "x"}
BACK = {"sysrq", "esc", "backspace", "b", "y"}
SCROLL = {"l": -1, "pageup": -1, "r": 1, "pagedown": 1}


class Target:
    __slots__ = ("key", "rect", "activate", "widget", "index")

    def __init__(self, key, rect, activate, widget=None, index=None):
        self.key, self.rect, self.activate = key, pygame.Rect(rect), activate
        self.widget, self.index = widget, index


def tap(screen, rect):
    """Deliver a tap at the centre of rect to the screen, exactly as a finger would."""
    x, y = pygame.Rect(rect).center
    screen.touch_ev(("down", x, y, x, y))
    screen.touch_ev(("up", x, y, x, y))


def _row_rect(view, index):
    r = view.rect
    y = r.y - view.offset + index * view.row_h
    return pygame.Rect(r.x + P(2), y + 1, r.w - P(10), view.row_h - 2)


def widget_targets(screen, widgets):
    out = []
    back = getattr(screen, "back_button", None)
    clip = pygame.Rect(0, 0, screen.W, screen.H)
    for w in widgets:
        if not getattr(w, "visible", True) or w is back or not getattr(w, "focusable", True):
            continue
        if isinstance(w, ListView):
            for i in range(len(w.items)):
                row = _row_rect(w, i)
                if row.colliderect(w.rect):
                    out.append(Target(("row", id(w), i), row.clip(w.rect),
                                      lambda r=row.clip(w.rect): tap(screen, r), w, i))
            continue
        if isinstance(w, PagedGrid):
            for i, box in w.boxes():
                out.append(Target(("card", id(w), i), box, lambda b=box: tap(screen, b), w, i))
            if w.pages() > 1:
                for b in (w.prev, w.next):
                    if b.enabled:
                        out.append(Target(("page", id(w), b.label), b.rect,
                                          lambda b=b: tap(screen, b.rect), w))
            continue
        if isinstance(w, PagedLogView):
            if w.max_top() > 0:
                for b in (w.prev, w.next):
                    if b.enabled:
                        out.append(Target(("page", id(w), b.label), b.rect,
                                          lambda b=b: tap(screen, b.rect), w))
            continue
        if isinstance(w, LogView):
            continue
        if isinstance(w, Button) and (not w.enabled or w.on_tap is None and type(w) is Button):
            continue
        if not w.rect.colliderect(clip) or w.rect.w < 4 or w.rect.h < 4:
            continue
        out.append(Target(("w", id(w)), w.rect, lambda w=w: tap(screen, w.rect), w))
    return out


def targets_for(screen):
    custom = getattr(screen, "focus_targets", None)
    if custom is not None:
        return list(custom())
    return widget_targets(screen, screen.widgets)


def _reading_order(targets):
    return sorted(targets, key=lambda t: (t.rect.y // P(12), t.rect.x))


def _best(current, targets, dx, dy):
    c = current.center
    best, best_score = None, None
    for t in targets:
        tc = t.rect.center
        ax, ay = tc[0] - c[0], tc[1] - c[1]
        along = ax * dx + ay * dy
        if along <= P(4):
            continue
        # Prefer controls that overlap the current one across the direction of travel.
        if dx:
            overlap = min(current.bottom, t.rect.bottom) - max(current.top, t.rect.top)
            gap = (t.rect.left - current.right) if dx > 0 else (current.left - t.rect.right)
        else:
            overlap = min(current.right, t.rect.right) - max(current.left, t.rect.left)
            gap = (t.rect.top - current.bottom) if dy > 0 else (current.top - t.rect.bottom)
        across = abs(ay if dx else ax)
        score = max(gap, 0) + (0 if overlap > 0 else across * 2 + P(40)) + across * 0.25
        if best_score is None or score < best_score:
            best, best_score = t, score
    return best


class Focus:
    """Per-application focus state; the focused target is remembered on each screen."""

    def __init__(self, app):
        self.app = app
        self.visible = False

    # --- state ---------------------------------------------------------------------
    def _owner(self):
        return self.app.popup if self.app.popup is not None else (
            self.app.stack[-1] if self.app.stack else None)

    def _targets(self):
        popup = self.app.popup
        if popup is not None:
            return popup_targets(popup)
        top = self.app.stack[-1] if self.app.stack else None
        return targets_for(top) if top is not None else []

    def current(self, targets=None):
        owner = self._owner()
        if owner is None:
            return None
        targets = self._targets() if targets is None else targets
        if not targets:
            return None
        key = getattr(owner, "_focus_key", None)
        for t in targets:
            if t.key == key:
                return t
        last = getattr(owner, "_focus_rect", None)
        if last is not None:
            # The control was rebuilt (for example a new menu page): stay close to it.
            cx, cy = last.center
            t = min(targets, key=lambda t: abs(t.rect.centerx - cx) + abs(t.rect.centery - cy))
        else:
            t = _reading_order(targets)[0]
        self._remember(owner, t)
        return t

    def _remember(self, owner, target):
        owner._focus_key = target.key
        owner._focus_rect = pygame.Rect(target.rect)

    # --- actions -------------------------------------------------------------------
    def move(self, direction):
        targets = self._targets()
        cur = self.current(targets)
        if cur is None:
            return False
        if not self.visible:
            self.visible = True             # first press only reveals where focus is
            return True
        dx, dy = MOVE[direction]
        nxt = None
        view = cur.widget
        if isinstance(view, ListView) and cur.index is not None and dy:
            nxt = self._list_step(view, cur.index + dy)
        if nxt is None:
            nxt = _best(cur.rect, [t for t in targets if t.key != cur.key], dx, dy)
        if nxt is None and isinstance(view, PagedGrid) and dy > 0 and view.page < view.pages() - 1:
            view.turn(1)
            nxt = self._first_card(view)
        if nxt is None:
            return False
        self._remember(self._owner(), nxt)
        return True

    def _list_step(self, view, index):
        if not 0 <= index < len(view.items):
            return None
        row = _row_rect(view, index)
        if row.top < view.rect.top:
            view.offset = max(0, view.offset - (view.rect.top - row.top))
        elif row.bottom > view.rect.bottom:
            view.offset = min(view.max_offset(), view.offset + row.bottom - view.rect.bottom + 2)
        for t in self._targets():
            if t.widget is view and t.index == index:
                return t
        return None

    def _first_card(self, grid):
        for t in self._targets():
            if t.widget is grid and t.key[0] == "card":
                return t
        return None

    def press(self):
        cur = self.current()
        if cur is None:
            return False
        if not self.visible:
            self.visible = True
            return True
        cur.activate()
        return True

    def scroll(self, delta):
        owner = self._owner()
        hook = getattr(owner, "scroll", None)
        if callable(hook) and hook(delta):
            return True
        cur = self.current()
        widget = cur.widget if cur is not None else None
        if not _scrollable(widget):
            widget = None
            widgets = popup_widgets(owner) if self.app.popup is not None else (
                owner.widgets if owner is not None else [])
            views = [w for w in widgets if getattr(w, "visible", True) and _scrollable(w)]
            if views:
                widget = max(views, key=lambda w: w.rect.w * w.rect.h)
        if widget is None:
            return False
        scroll_widget(widget, delta)
        return True

    # --- drawing -------------------------------------------------------------------
    def draw(self, s):
        if not self.visible:
            return
        cur = self.current()
        if cur is None:
            return
        r = cur.rect.inflate(P(4), P(4))
        radius = P(9)
        pygame.draw.rect(s, (0, 0, 0), r.inflate(P(4), P(4)), P(2), border_radius=radius + P(2))
        pygame.draw.rect(s, T.WHITE, r, P(3), border_radius=radius)


def _scrollable(w):
    return isinstance(w, (ListView, LogView, PagedGrid))


def scroll_widget(w, delta):
    if isinstance(w, (PagedGrid, PagedLogView)):
        w.turn(delta)
    elif isinstance(w, ListView):
        step = max(w.row_h, w.rect.h - w.row_h)
        w.offset = min(max(0, w.offset + delta * step), w.max_offset())
    elif isinstance(w, LogView):
        w.top = min(max(0, w.top + delta * max(1, w.rows - 1)), w.max_top())
        w.follow = w.top >= w.max_top()


def popup_widgets(popup):
    return [w for w in (popup.close, popup.open, popup.log) if w is not None]


def popup_targets(popup):
    out = []
    for b in (popup.close, popup.open):
        if b is not None and b.enabled:
            out.append(Target(("popup", b.label), b.rect, lambda b=b: b.on_tap(), b))
    log = popup.log
    if log.max_top() > 0:
        for b in (log.prev, log.next):
            if b.enabled:
                out.append(Target(("page", b.label), b.rect, lambda b=b: b.on_tap(), log))
    return out
