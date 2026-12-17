"""Native line icons and inline symbols, drawn at the panel's real resolution.

Tool icons sit on a 24-unit grid with 2 px strokes so they stay crisp on the SPI LCD.
Inline symbols (▶ ■ ↻ ✓ …) are drawn here too, so labels never depend on a font having
the glyph.
"""
import math
import pygame


def _pen(s, colour, cx, cy, k, w):
    def P(a, b):
        return (round(cx + a * k), round(cy + b * k))

    def line(*pts, width=w):
        pygame.draw.lines(s, colour, False, [P(*p) for p in pts], width)

    def poly(*pts, width=w):
        pygame.draw.lines(s, colour, True, [P(*p) for p in pts], width)

    def fill(*pts):
        pygame.draw.polygon(s, colour, [P(*p) for p in pts])

    def rect(a, b, ww, hh, width=w, r=2):
        pygame.draw.rect(s, colour, (*P(a, b), round(ww * k), round(hh * k)), width, border_radius=r)

    def circle(a, b, r, width=w):
        pygame.draw.circle(s, colour, P(a, b), max(1, round(r * k)), width)

    def dot(a, b, r=1.6):
        pygame.draw.circle(s, colour, P(a, b), max(1, round(r * k)))

    def arc(a, b, r, start, stop, width=w):
        rr = round(r * k)
        x, y = P(a, b)
        pygame.draw.arc(s, colour, (x - rr, y - rr, 2 * rr, 2 * rr), start, stop, width)

    return line, poly, fill, rect, circle, dot, arc


def tool_icon(s, name, box, colour, width=2):
    """Draw a tool's icon centred in box (a pygame.Rect)."""
    box = pygame.Rect(box)
    k = min(box.w, box.h) / 24
    from . import theme
    if theme.UI > 1 and width == 2:
        width = 3                       # keep the stroke weight on denser panels
    line, poly, fill, rect, circle, dot, arc = _pen(s, colour, box.centerx, box.centery, k, width)
    if name == 'AutoTest':
        rect(-7, -9, 14, 19)
        rect(-3, -11, 6, 4, r=1)
        line((-3.5, 1), (-1, 3.5), (4, -2.5))
    elif name == 'Port Info':          # RJ45 jack, front view
        poly((-9, -6), (9, -6), (9, 6), (4, 6), (4, 9), (-4, 9), (-4, 6), (-9, 6))
        for a in (-5, -2, 1, 4):
            line((a + .5, -6), (a + .5, -2))
    elif name == 'Cable Test':         # plug on a cable with a pulse
        rect(-5, -10, 10, 10)
        for a in (-2.5, 0, 2.5):
            line((a, -10), (a, -7))
        line((0, 0), (0, 4), (-6, 4), (-6, 10))
        line((2, 7), (4, 4), (6, 9), (9, 6))
    elif name == 'DHCP Test':          # one server handing out to two clients
        rect(-3.5, -10, 7, 6)
        line((0, -4), (0, 0))
        line((-7, 4), (-7, 0), (7, 0), (7, 4))
        rect(-10, 4, 6, 6)
        rect(4, 4, 6, 6)
    elif name == 'Duplicate IP':
        rect(-9, -8, 12, 11)
        rect(-3, -2, 12, 11)
        line((-1, 3.5), (7, 3.5))
    elif name == 'Connectivity':
        circle(0, 0, 9.5)
        pygame.draw.ellipse(s, colour, (round(box.centerx - 4 * k), round(box.centery - 9.5 * k),
                                        round(8 * k), round(19 * k)), width)
        line((-9, 0), (9, 0))
    elif name == 'Ping':
        line((-11, 1), (-6, 1), (-3, -8), (1, 9), (5, -4), (7, 1), (11, 1))
    elif name == 'Traceroute':
        line((-9, 8), (-9, -2), (0, -2), (0, 6), (9, 6), (9, -8))
        for a, b in ((-9, 8), (0, -2), (9, 6)):
            dot(a, b, 2.6)
        fill((9, -10), (6, -6), (12, -6))
    elif name == 'DNS Lookup':         # name tag resolving to an address
        poly((-11, -5), (1, -5), (5, -1), (1, 3), (-11, 3))
        dot(-7, -1, 1.6)
        line((-4, 7), (10, 7))
        line((7, 4), (10, 7), (7, 10))
    elif name == 'Speed Test':
        arc(0, 3, 11, 0, math.pi)
        line((0, 3), (6, -4))
        dot(0, 3, 2.4)
        for a in (-8, 8):
            dot(a, 3, 1.2)
    elif name == 'MTU / Path MTU':
        rect(-5, -7, 10, 14)
        line((-11, 0), (-7, 0))
        line((7, 0), (11, 0))
        line((-9, -3), (-12, 0), (-9, 3))
        line((9, -3), (12, 0), (9, 3))
    elif name == 'Port Spoof':         # two port switches: one open, one shut
        rect(-11, -10, 22, 9, r=4)
        dot(6.5, -5.5, 2.8)
        rect(-11, 1, 22, 9, r=4)
        circle(-6.5, 5.5, 2.6)
    elif name == '365 / Teams':        # four tiles with one lifted: an app launcher
        rect(-10, -10, 9, 9, r=1)
        rect(1, -10, 9, 9, r=1)
        rect(-10, 1, 9, 9, r=1)
        line((5.5, 2), (5.5, 10))
        line((1.5, 6), (9.5, 6))
    elif name == 'NAT / STUN':         # two hosts behind one public address
        rect(-11, 3, 7, 6, r=1)
        rect(4, 3, 7, 6, r=1)
        line((-7.5, 3), (-7.5, 0), (0, -4))
        line((7.5, 3), (7.5, 0), (0, -4))
        line((0, -4), (0, -10))
        dot(0, -4, 2.2)
        line((-3, -7), (0, -10), (3, -7))
    elif name == 'NTP Check':          # clock face
        circle(0, 0, 10)
        line((0, -6), (0, 0), (5, 3))
        dot(0, 0, 1.6)
    elif name == 'Meraki Cloud':       # device linked up to a cloud
        lumps = ((-5, -2, 4.5), (1, -5, 5.5), (6, -1, 4))
        top = []
        for i in range(40):
            x = -9.5 + i * 19.5 / 39
            ys = [cy - math.sqrt(r * r - (x - cx) ** 2) for cx, cy, r in lumps if abs(x - cx) <= r]
            top.append((x, min(ys + [3])))
        poly(*top, (10, 3), (-9.5, 3))
        line((0, 3), (0, 7))
        rect(-4, 7, 8, 4, r=1)
    elif name == 'Proxy / Captive':    # a padlock sitting in the path
        line((-11, 3), (-6, 3))
        line((6, 3), (11, 3))
        rect(-6, -1, 12, 9, r=1)
        arc(0, -1, 4, 0, math.pi)
        dot(0, 3.5, 1.6)
    elif name == 'Egress Ports':       # an arrow leaving through a gap in a wall
        line((3, -11), (3, -4), width=width + 1)
        line((3, 4), (3, 11), width=width + 1)
        line((-11, 0), (10, 0))
        line((6, -4), (10, 0), (6, 4))
    elif name == 'SNMP':               # a switch with one port picked out
        rect(-11, -3, 22, 10, r=2)
        for a in (-8, -3, 2):
            rect(a, 0, 3, 3, width=max(1, width - 1), r=0)
        fill((7, 0), (10, 0), (10, 3), (7, 3))
        line((8.5, -11), (8.5, -6))
        fill((5.5, -7), (11.5, -7), (8.5, -4))
    elif name == 'Network Scan':       # radar sweep
        arc(-8, 8, 8, 0, math.pi / 2)
        arc(-8, 8, 14, 0, math.pi / 2)
        arc(-8, 8, 20, 0.15, math.pi / 2 - .15)
        dot(-8, 8, 2.4)
        dot(3, -3, 2)
    elif name == 'Port Scan':
        circle(-2, -2, 7)
        line((3, 3), (10, 10), width=width + 1)
        line((-5, -2), (1, -2))
        line((-2, -5), (-2, 1))
    elif name == 'Capture':            # traffic dropping into storage
        line((-8, -10), (-8, -4))
        line((0, -10), (0, -2))
        line((8, -10), (8, -4))
        line((-3, -5), (0, -2), (3, -5))
        rect(-10, 2, 20, 8)
        dot(6, 6, 1.4)
    elif name == 'Wake-on-LAN':
        arc(0, 1, 9, -.95, math.pi + .95)
        line((0, -10), (0, 0))
    elif name == 'Wi-Fi':
        for r in (5, 10, 15):
            arc(0, 8, r, math.pi / 4, 3 * math.pi / 4)
        dot(0, 8, 2.2)
    elif name == 'Bluetooth':
        line((-6, -5), (6, 5), (0, 10), (0, -10), (6, -5), (-6, 5))
    elif name == 'Interfaces':
        line((-10, -4), (8, -4))
        line((4, -8), (8, -4), (4, 0))
        line((10, 4), (-8, 4))
        line((-4, 0), (-8, 4), (-4, 8))
    elif name == 'Make USB ready':     # USB stick with a tick
        rect(-5, -11, 10, 6, r=1)
        line((-2, -9), (-2, -8))
        line((2, -9), (2, -8))
        rect(-8, -5, 16, 16, r=3)
        line((-3.5, 3), (-1, 5.5), (4, .5))
    elif name == 'Host SMB':           # folder shared to the network
        poly((-10, -8), (-3, -8), (-1, -5), (10, -5), (10, 5), (-10, 5))
        line((0, 5), (0, 9))
        line((-8, 9), (8, 9))
        dot(-8, 9, 1.6)
        dot(8, 9, 1.6)
    elif name == 'Update':             # download into a tray
        line((0, -10), (0, 3))
        line((-5, -2), (0, 3), (5, -2))
        line((-10, 3), (-10, 9), (10, 9), (10, 3))
    else:                               # Settings gear
        circle(0, 0, 6.5)
        circle(0, 0, 2.2)
        for i in range(8):
            a = i * math.pi / 4
            line((math.cos(a) * 7, math.sin(a) * 7), (math.cos(a) * 10, math.sin(a) * 10),
                 width=width + 1)


# --- inline symbols -------------------------------------------------------------------
GLYPHS = set("▶■↻⏏⚡●★✓✗⚠⇄▸▼→←↔↗⇧⌫⚙≋")


def draw_glyph(s, ch, rect, colour):
    """Draw an inline symbol inside rect (roughly cap-height square)."""
    r = pygame.Rect(rect)
    h = max(6, r.h)
    cx, cy = r.centerx, r.centery
    k = h / 12
    from . import theme
    w = 3 if theme.UI > 1 and h >= 15 else 2 if h >= 9 else 1

    def P(a, b):
        return (round(cx + a * k), round(cy + b * k))

    def lines(*pts, closed=False, width=w):
        pygame.draw.lines(s, colour, closed, [P(*p) for p in pts], width)

    if ch == '▶':
        pygame.draw.polygon(s, colour, [P(-4, -5.5), P(5, 0), P(-4, 5.5)])
    elif ch == '■':
        pygame.draw.rect(s, colour, (*P(-4.5, -4.5), round(9 * k), round(9 * k)), border_radius=1)
    elif ch == '●':
        pygame.draw.circle(s, colour, P(0, 0), round(4.8 * k))
    elif ch == '↻':
        rr = round(5 * k)
        pygame.draw.arc(s, colour, (cx - rr, cy - rr, 2 * rr, 2 * rr), 0.5, 5.3, w)
        pygame.draw.polygon(s, colour, [P(1, -7.5), P(6, -4.5), P(1, -1.5)])
    elif ch == '⏏':
        pygame.draw.polygon(s, colour, [P(0, -6), P(6, 1), P(-6, 1)])
        pygame.draw.rect(s, colour, (*P(-6, 3.5), round(12 * k), max(2, round(2.5 * k))))
    elif ch == '⚡':
        pygame.draw.polygon(s, colour, [P(1.5, -7), P(-4, 1), P(0, 1), P(-1.5, 7), P(4, -1), P(0, -1)])
    elif ch == '★':
        pts = []
        for i in range(10):
            a = -math.pi / 2 + i * math.pi / 5
            rad = 6 if i % 2 == 0 else 2.6
            pts.append(P(math.cos(a) * rad, math.sin(a) * rad))
        pygame.draw.polygon(s, colour, pts)
    elif ch == '✓':
        lines((-5, 0), (-1.5, 4), (5.5, -4.5), width=w + (1 if h >= 12 else 0))
    elif ch == '✗':
        lines((-4.5, -4.5), (4.5, 4.5))
        lines((-4.5, 4.5), (4.5, -4.5))
    elif ch == '⚠':
        pygame.draw.polygon(s, colour, [P(0, -6.5), P(7, 6), P(-7, 6)])
        bg = (0, 0, 0, 0) if s.get_flags() & pygame.SRCALPHA else (23, 26, 30)
        pygame.draw.line(s, bg, P(0, -2), P(0, 2), max(1, w))
        pygame.draw.circle(s, bg, P(0, 4), max(1, round(k)))
    elif ch in '▸→':
        if ch == '→':
            lines((-6, 0), (5, 0))
        lines((0, -4.5), (5, 0), (0, 4.5))
    elif ch == '←':
        lines((6, 0), (-5, 0))
        lines((0, -4.5), (-5, 0), (0, 4.5))
    elif ch == '▼':
        pygame.draw.polygon(s, colour, [P(-5, -3), P(5, -3), P(0, 4)])
    elif ch == '↔':
        lines((-6, 0), (6, 0))
        lines((-2.5, -3.5), (-6, 0), (-2.5, 3.5))
        lines((2.5, -3.5), (6, 0), (2.5, 3.5))
    elif ch == '↗':
        lines((-5, 5), (5, -5))
        lines((-1, -5), (5, -5), (5, 1))
    elif ch == '⇄':
        lines((-6, -2.5), (6, -2.5))
        lines((3, -5.5), (6, -2.5), (3, .5))
        lines((6, 2.5), (-6, 2.5))
        lines((-3, -.5), (-6, 2.5), (-3, 5.5))
    elif ch == '⇧':
        lines((0, -6), (6, 0), (3, 0), (3, 6), (-3, 6), (-3, 0), (-6, 0), closed=True)
    elif ch == '⌫':
        lines((-7, 0), (-3, -5), (7, -5), (7, 5), (-3, 5), closed=True)
        lines((0, -2), (4, 2))
        lines((0, 2), (4, -2))
    elif ch == '⚙':
        pygame.draw.circle(s, colour, P(0, 0), round(4 * k), w)
        for i in range(8):
            a = i * math.pi / 4
            pygame.draw.line(s, colour, P(math.cos(a) * 4, math.sin(a) * 4),
                             P(math.cos(a) * 6.5, math.sin(a) * 6.5), w + 1)
    elif ch == '≋':
        for b in (-4, 0, 4):
            lines((-6, b + 1), (-3, b - 1), (0, b + 1), (3, b - 1), (6, b + 1))
