"""Minimal touch widgets: Button and scrollable LogView."""
import pygame

from . import theme as T
from .theme import P


_overflow_surface = None
_overflow_regions = None


def capture_overflow(surface=None, regions=None):
    global _overflow_surface, _overflow_regions
    _overflow_surface, _overflow_regions = surface, regions


def register_overflow(surface, rect, full):
    if surface is _overflow_surface and _overflow_regions is not None:
        visible = pygame.Rect(rect).inflate(P(8),P(6)).clip(surface.get_clip())
        if visible.w and visible.h:
            _overflow_regions.append((visible,str(full)))


def clipped_text(surface, font, full, pos, colour, width, anchor='topleft'):
    short = ellipsize(font,str(full),width)
    image = font.render(short,True,colour)
    rect = image.get_rect(**{anchor:pos})
    surface.blit(image,rect)
    if short != str(full):
        register_overflow(surface,rect,full)
    return rect


def ellipsize(f, txt, max_w):
    if f.size(txt)[0] <= max_w:
        return txt
    while txt and f.size(txt + "…")[0] > max_w:
        txt = txt[:-1]
    return txt + "…"


def fit_font(txt, max_w, size, bold=False, min_size=10, mono=False):
    while size > min_size and T.font(size, bold, mono).size(txt)[0] > max_w:
        size -= 1
    return T.font(size, bold, mono)


def text(s, txt, pos, size=14, color=T.FG, bold=False, mono=False, anchor="topleft", max_w=None):
    full = str(txt)
    f = T.font(size, bold, mono)
    if max_w:
        txt = ellipsize(f, txt, max_w)
    img = f.render(txt, True, color)
    r = img.get_rect(**{anchor: pos})
    s.blit(img, r)
    if txt != full:
        register_overflow(s,r,full)
    return r


ACRONYMS = {"DHCP", "VLAN", "LLDP", "HTTPS", "HTTP", "ICMP", "IPV4", "IPV6", "SSID", "RSSI",
            "PCAP", "DORA", "IEEE", "NBNS", "MDNS", "SNMP", "UUID", "EDDYSTONE"}


def nice_title(title):
    """Sentence case for shouted card labels, keeping protocol acronyms intact."""
    title = str(title)
    words = title.split(" ")
    out = []
    for w in words:
        core = "".join(ch for ch in w if ch.isalnum())
        if core.isupper() and len(core) >= 4 and core.upper() not in ACRONYMS and core.isalpha():
            w = w.lower()
        out.append(w)
    title = " ".join(out)
    return title[:1].upper() + title[1:] if title else title


def lighten(c, n=40):
    return tuple(min(255, v + n) for v in c)


class Widget:
    def __init__(self, rect):
        self.rect = pygame.Rect(rect)
        self.visible = True

    def draw(self, s):
        pass

    def touch(self, kind, x, y):
        return False


STYLES = {
    #          bg              fg
    "normal": (T.PANEL2, T.FG, None),
    "primary": (None, T.INK_ON_ACCENT, None),      # filled with the screen's category colour
    "stop": (T.BAD, T.INK_ON_ACCENT, None),
    "danger": ((86, 38, 36), T.FG, None),
    "chip": (T.PANEL, T.FG, None),
    "active": (None, T.FG, None),                 # selected option: tinted, accent outline
    "field": (T.LOG_BG, T.FG, T.BORDER),
    "tile": (T.PANEL, T.FG, None),
    "key": (T.PANEL2, T.FG, None),
    "segment": (T.PANEL, T.FG, None),
    "back": (T.PANEL, T.FG, None),
}


def button_colours(style, enabled=True, pressed=False):
    bg, fg, line = STYLES.get(style, STYLES["normal"])
    if style == "primary":
        bg = T.CAT
    elif style == "active":
        bg, line = T.tint(T.CAT, .28), T.CAT
    if not enabled:
        bg, fg = (T.PANEL if style not in ("field",) else T.LOG_BG), T.FAINT
        line = T.BORDER if style in ("field", "active") else None
    elif pressed:
        bg = lighten(bg, 28)
        if line:
            line = lighten(line, 24)
    return bg, fg, line


def draw_segments(s, r, labels, active, enabled=True, pressed=False, size=None):
    """Two-way view switch drawn as a segmented control inside one tap target."""
    pygame.draw.rect(s, lighten(T.PANEL, 10) if pressed else T.PANEL, r, border_radius=P(7))
    n = len(labels)
    inset = P(2)
    w = (r.w - 2 * inset) // n
    f = T.font(size or 12, True)
    for i, label in enumerate(labels):
        seg = pygame.Rect(r.x + inset + i * w, r.y + inset,
                          w if i < n - 1 else r.right - inset - (r.x + inset + i * w), r.h - 2 * inset)
        on = i == active
        if on:
            pygame.draw.rect(s, T.PANEL2, seg, border_radius=P(5))
            pygame.draw.rect(s, T.CAT, (seg.x + P(6), seg.bottom - P(3), seg.w - P(12), P(2)), border_radius=1)
        col = (T.FG if on else T.DIM) if enabled else T.FAINT
        shown = ellipsize(f, label, seg.w - P(8))
        img = f.render(shown, True, col)
        s.blit(img, img.get_rect(center=(seg.centerx, seg.centery - (P(1) if on else 0))))


class Button(Widget):
    def __init__(self, rect, label, on_tap=None, style="normal", sub=None,
                 font_size=None, align="center", radius=7):
        super().__init__(rect)
        self.label = label
        self.sub = sub
        self.on_tap = on_tap
        self.style = style
        self.font_size = font_size
        self.align = align
        self.radius = P(radius)
        self.pressed = False
        self.enabled = True
        self.segments = None      # (labels, active index) draws a segmented view switch

    def draw(self, s):
        r = self.rect
        if self.segments:
            labels, active = self.segments
            draw_segments(s, r, labels, active, self.enabled, self.pressed, self.font_size)
            return
        bg, fg, line = button_colours(self.style, self.enabled, self.pressed)
        pygame.draw.rect(s, bg, r, border_radius=self.radius)
        if line:
            pygame.draw.rect(s, line, r, 2 if self.style == "active" else 1, border_radius=self.radius)
        if self.style == "tile":
            pygame.draw.rect(s, T.CAT, (r.x, r.y + P(6), P(3), r.h - P(12)), border_radius=P(2))
        pad = P(11) if self.style in ("tile", "field") else P(6)
        size = self.font_size or max(11, min(18, int(T.U(r.h) * 0.42)))
        label = str(self.label)
        if self.sub:
            size = self.font_size or max(12, min(20, int(T.U(r.h) * 0.26)))
            f1 = fit_font(label, r.w - 2 * pad, size, bold=True)
            f2 = T.font(max(11, size - 4))
            sub = ellipsize(f2, self.sub, r.w - 2 * pad)
            if sub != self.sub:
                register_overflow(s,r,label + "\n\n" + self.sub)
            shown = ellipsize(f1,label,r.w-2*pad)
            if shown != label:
                register_overflow(s,r,label + "\n\n" + self.sub)
            i1 = f1.render(shown, True, fg)
            i2 = f2.render(sub, True, (T.DIM if self.style not in ("primary", "stop") else fg) if self.enabled else fg)
            gap = -1
            th = i1.get_height() + gap + i2.get_height()
            y = r.centery - th // 2
            if self.align == "left" or self.style == "tile":
                s.blit(i1, (r.x + pad, y))
                s.blit(i2, (r.x + pad, y + i1.get_height() + gap))
            else:
                s.blit(i1, i1.get_rect(midtop=(r.centerx, y)))
                s.blit(i2, i2.get_rect(midtop=(r.centerx, y + i1.get_height() + gap)))
            return
        if self.style == "back":
            from .icons import draw_glyph
            draw_glyph(s, "←", pygame.Rect(r.centerx - P(8), r.centery - P(7), P(16), P(14)), fg)
            return
        bold = self.style not in ("field",)
        f = fit_font(label, r.w - 2 * pad, size, bold=bold)
        full_label = label
        label = ellipsize(f, label, r.w - 2 * pad)
        if label != full_label:
            register_overflow(s,r,full_label)
        img = f.render(label, True, fg)
        if self.align == "left" or self.style == "field":
            s.blit(img, img.get_rect(midleft=(r.x + pad, r.centery)))
        else:
            s.blit(img, img.get_rect(center=r.center))

    def touch(self, kind, x, y):
        if kind == "down":
            if self.enabled and self.rect.collidepoint(x, y):
                self.pressed = True
                return True
            return False
        if not self.pressed:
            return False
        inside = self.rect.inflate(P(20), P(20)).collidepoint(x, y)
        if kind == "move":
            return True
        if kind == "up":
            self.pressed = False
            if inside and self.on_tap:
                self.on_tap()
            return True
        return False


class LogView(Widget):
    """Scrollable, auto-following text view. Drag to scroll, tap to jump to live tail."""

    MAX_LINES = 3000

    def __init__(self, rect, size=13, cont_indent=2):
        super().__init__(rect)
        self.font = T.font(size, mono=True)
        self.lh = self.font.get_linesize()
        self.cw = max(1, self.font.size("M" * 10)[0] // 10)
        self.pad = P(4)
        self.cols = max(12, (self.rect.w - 2 * self.pad - P(6)) // self.cw)
        self.rows = max(1, (self.rect.h - 2 * self.pad) // self.lh)
        self.cont_indent = cont_indent
        self.src = []
        self.wrapped = []
        self.top = 0
        self.follow = True
        self.drag = None
        self._cache = {}

    def clear(self):
        self.src, self.wrapped = [], []
        self.top = 0
        self.follow = True

    def append(self, txt, color=None):
        self.src.append((txt, color))
        self._wrap(txt, color)
        if len(self.wrapped) > self.MAX_LINES:
            cut = len(self.wrapped) - self.MAX_LINES + 500
            self.wrapped = self.wrapped[cut:]
            self.src = self.src[-self.MAX_LINES:]
            self.top = max(0, self.top - cut)
        if self.follow:
            self.top = self.max_top()

    def extend(self, lines):
        for t, c in lines:
            self.append(t, c)

    def set_lines(self, lines, keep_scroll=True):
        top, follow = self.top, self.follow
        self.clear()
        self.follow = False
        self.extend(lines)
        if keep_scroll:
            self.top = min(top, self.max_top())
            self.follow = follow and self.top >= self.max_top()
        else:
            self.top = 0

    def _wrap(self, txt, color):
        txt = txt.expandtabs(4).rstrip()
        if not txt:
            self.wrapped.append(("", color))
            return
        first = True
        ind = " " * self.cont_indent
        while txt:
            n = self.cols if first else self.cols - self.cont_indent
            if len(txt) <= n:
                chunk, txt = txt, ""
            else:
                cut = txt.rfind(" ", n // 2, n + 1)
                if cut <= 0:
                    cut = n
                chunk, txt = txt[:cut], txt[cut:].lstrip()
            self.wrapped.append((chunk if first else ind + chunk, color))
            first = False

    def max_top(self):
        return max(0, len(self.wrapped) - self.rows)

    def _render(self, txt, color):
        key = (txt, color)
        img = self._cache.get(key)
        if img is None:
            if len(self._cache) > 600:
                self._cache.clear()
            img = self.font.render(txt, True, color or T.FG)
            self._cache[key] = img
        return img

    def draw(self, s):
        r = self.rect
        pygame.draw.rect(s, T.LOG_BG, r, border_radius=P(4))
        clip = s.get_clip()
        s.set_clip(r.inflate(-2, -2))
        y = r.y + self.pad
        for i in range(self.top, min(len(self.wrapped), self.top + self.rows)):
            t, c = self.wrapped[i]
            if t:
                s.blit(self._render(t, c), (r.x + self.pad, y))
            y += self.lh
        s.set_clip(clip)
        n = len(self.wrapped)
        if n > self.rows:
            track = pygame.Rect(r.right - P(5), r.y + P(3), P(3), r.h - P(6))
            pygame.draw.rect(s, T.PANEL, track)
            th = max(P(12), int(track.h * self.rows / n))
            ty = track.y + int((track.h - th) * (self.top / max(1, self.max_top())))
            pygame.draw.rect(s, T.DIM, (track.x, ty, track.w, th))
            if not self.follow and self.top < self.max_top():
                f = T.font(11, True)
                img = f.render(" ▼ more ", True, T.WHITE)
                b = img.get_rect(bottomright=(r.right - P(8), r.bottom - P(3)))
                pygame.draw.rect(s, T.ACCENT_DK, b, border_radius=P(4))
                s.blit(img, b)

    def touch(self, kind, x, y):
        if kind == "down":
            if self.rect.collidepoint(x, y):
                self.drag = [y, self.top, False]
                return True
            return False
        if self.drag is None:
            return False
        if kind == "move":
            dy = y - self.drag[0]
            if abs(dy) > P(6):
                self.drag[2] = True
            if self.drag[2]:
                self.top = min(max(0, self.drag[1] - int(dy / self.lh)), self.max_top())
                self.follow = self.top >= self.max_top()
            return True
        if kind == "up":
            if not self.drag[2]:
                self.top = self.max_top()
                self.follow = True
            self.drag = None
            return True
        return False


class ListView(Widget):
    """Scrollable list of tappable rows. render(surface, rect, item, pressed) draws one row."""

    def __init__(self, rect, row_h, render, on_tap=None, empty="Nothing to show"):
        super().__init__(rect)
        self.row_h = row_h
        self.render = render
        self.on_tap = on_tap
        self.items = []
        self.offset = 0
        self.drag = None
        self.pressed = None
        self.empty = empty

    def set_items(self, items):
        self.items = list(items)
        self.offset = min(self.offset, self.max_offset())

    def max_offset(self):
        return max(0, len(self.items) * self.row_h - self.rect.h)

    def _index(self, y):
        i = (y - self.rect.y + self.offset) // self.row_h
        return i if 0 <= i < len(self.items) else None

    def draw(self, s):
        r = self.rect
        pygame.draw.rect(s, T.LOG_BG, r, border_radius=P(4))
        if not self.items:
            text(s, self.empty, r.center, 13, T.DIM, anchor="center", max_w=r.w - P(12))
            return
        clip = s.get_clip()
        s.set_clip(r.inflate(-2, -2))
        first = self.offset // self.row_h
        y = r.y - (self.offset % self.row_h)
        for i in range(first, len(self.items)):
            if y > r.bottom:
                break
            row = pygame.Rect(r.x + P(2), y + 1, r.w - P(10), self.row_h - 2)
            self.render(s, row, self.items[i], i == self.pressed)
            y += self.row_h
        s.set_clip(clip)
        total = len(self.items) * self.row_h
        if total > r.h:
            track = pygame.Rect(r.right - P(5), r.y + P(3), P(3), r.h - P(6))
            pygame.draw.rect(s, T.PANEL, track)
            th = max(P(12), int(track.h * r.h / total))
            ty = track.y + int((track.h - th) * self.offset / max(1, self.max_offset()))
            pygame.draw.rect(s, T.DIM, (track.x, ty, track.w, th))

    def touch(self, kind, x, y):
        if kind == "down":
            if not self.rect.collidepoint(x, y):
                return False
            self.drag = [y, self.offset, False]
            self.pressed = self._index(y)
            return True
        if self.drag is None:
            return False
        if kind == "move":
            dy = y - self.drag[0]
            if abs(dy) > P(8):
                self.drag[2] = True
                self.pressed = None
            if self.drag[2]:
                self.offset = min(max(0, self.drag[1] - dy), self.max_offset())
            return True
        if kind == "up":
            idx = self.pressed
            moved = self.drag[2] or abs(y - self.drag[0]) > P(8)
            self.drag = None
            self.pressed = None
            if (not moved and idx is not None and self.on_tap
                    and self.rect.collidepoint(x, y) and self._index(y) == idx):
                self.on_tap(self.items[idx])
            return True
        return False


def signal_bars(s, x, y, dbm, h=12):
    """Draw 4 signal bars for a dBm value; returns width used."""
    h = P(h)
    level = 0 if dbm is None else (4 if dbm >= -55 else 3 if dbm >= -65 else 2 if dbm >= -72
                                   else 1 if dbm >= -80 else 0)
    col = T.GOOD if level >= 3 else (T.WARN if level == 2 else T.BAD)
    for i in range(4):
        bh = int(h * (i + 1) / 4)
        pygame.draw.rect(s, col if i < level else T.PANEL2, (x + i * P(4), y + h - bh, P(3), bh))
    return P(16)


class PagedGrid(Widget):
    """Fixed result cards with immediate previous/next page jumps."""
    def __init__(self, rect, render, on_tap=None, columns=2):
        super().__init__(rect)
        self.render, self.on_tap, self.columns = render, on_tap, columns
        self.items = []
        self.page = 0
        self.pressed = None
        self.origin = None
        self.rows = max(1, (self.rect.h-P(27))//P(68))
        self.capacity = self.rows*columns
        self.prev = Button((self.rect.x,self.rect.bottom-P(27),P(82),P(27)),'‹ Previous',lambda:self.turn(-1),style='chip',font_size=11)
        self.next = Button((self.rect.right-P(82),self.rect.bottom-P(27),P(82),P(27)),'Next ›',lambda:self.turn(1),style='chip',font_size=11)

    @property
    def offset(self):
        return self.page*self.capacity

    @offset.setter
    def offset(self,value):
        self.page=min(max(0,int(value)//self.capacity),self.pages()-1)

    def max_offset(self):
        return (self.pages()-1)*self.capacity

    def pages(self):
        return max(1,(len(self.items)+self.capacity-1)//self.capacity)

    def set_items(self, items):
        self.items=list(items)
        self.page=min(self.page,self.pages()-1)

    def turn(self,delta):
        self.page=min(max(0,self.page+delta),self.pages()-1)

    def boxes(self):
        gap=P(6)
        width=(self.rect.w-(self.columns-1)*gap)//self.columns
        height=(self.rect.h-P(33)-(self.rows-1)*gap)//self.rows
        for local in range(self.capacity):
            index=self.page*self.capacity+local
            if index>=len(self.items):
                return
            yield index,pygame.Rect(self.rect.x+(local%self.columns)*(width+gap),
                self.rect.y+(local//self.columns)*(height+gap),width,height)

    def draw(self,s):
        old=s.get_clip();s.set_clip(self.rect)
        if not self.items:
            text(s,"Ready when you are",(self.rect.centerx,self.rect.centery-P(24)),14,T.FG,True,anchor="center")
            text(s,"Start a test to see results",(self.rect.centerx,self.rect.centery),11,T.DIM,anchor="center")
        for index,r in self.boxes():
            self.render(s,r,self.items[index],self.pressed==index)
        self.prev.enabled=self.page>0
        self.next.enabled=self.page<self.pages()-1
        if self.pages()>1:
            self.prev.draw(s);self.next.draw(s)
            text(s,f'{self.page+1} / {self.pages()}',(self.rect.centerx,self.rect.bottom-P(14)),10,T.DIM,anchor='center')
        else:
            text(s,'Tap a card for details',(self.rect.centerx,self.rect.bottom-P(14)),10,T.DIM,anchor='center')
        s.set_clip(old)

    def touch(self,kind,x,y):
        for button in (self.prev,self.next):
            if button.touch(kind,x,y):
                return True
        if kind=='down' and self.rect.collidepoint(x,y):
            self.origin=(x,y)
            self.pressed=next((i for i,r in self.boxes() if r.collidepoint(x,y)),None)
            return True
        if self.origin:
            if kind=='move' and abs(x-self.origin[0])+abs(y-self.origin[1])>P(12):
                self.pressed=None
            if kind=='up':
                index=self.pressed
                moved=abs(x-self.origin[0])+abs(y-self.origin[1])>P(12)
                self.origin=self.pressed=None
                if not moved and index is not None and self.on_tap:
                    if any(i==index and r.collidepoint(x,y) for i,r in self.boxes()):
                        self.on_tap(self.items[index])
            return True
        return False


class PagedLogView(LogView):
    """RAW text pages; no continuous drag repainting on slow SPI panels."""
    def __init__(self,rect,size=11,cont_indent=2):
        super().__init__(rect,size,cont_indent)
        self.rows=max(1,(self.rect.h-P(35))//self.lh)
        self.prev=Button((self.rect.x,self.rect.bottom-P(27),P(82),P(27)),'‹ Previous',lambda:self.turn(-1),style='chip',font_size=11)
        self.next=Button((self.rect.right-P(82),self.rect.bottom-P(27),P(82),P(27)),'Next ›',lambda:self.turn(1),style='chip',font_size=11)

    def turn(self,delta):
        self.top=min(max(0,self.top+delta*self.rows),self.max_top())
        self.follow=False

    def draw(self,s):
        super().draw(s)
        pygame.draw.rect(s,T.BG,(self.rect.x,self.rect.bottom-P(31),self.rect.w,P(31)))
        if self.max_top()==0:
            return
        self.prev.enabled=self.top>0
        self.next.enabled=self.top<self.max_top()
        self.prev.draw(s);self.next.draw(s)
        start=self.top+1 if self.wrapped else 0
        text(s,f'{start}–{min(self.top+self.rows,len(self.wrapped))}',(self.rect.centerx,self.rect.bottom-P(14)),10,T.DIM,anchor='center')

    def touch(self,kind,x,y):
        for button in (self.prev,self.next):
            if button.touch(kind,x,y):
                return True
        return self.rect.collidepoint(x,y)
