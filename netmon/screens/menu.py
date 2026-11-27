"""Instant, fixed-page navigation for a small SPI touchscreen."""
import pygame
from .. import __version__, theme as T
from ..icons import tool_icon
from ..widgets import Button, Widget, fit_font, text
from .base import Screen


class MenuTab(Button):
    def __init__(self,rect,label,colour,callback):
        super().__init__(rect,label,callback,style='chip',font_size=12,radius=9)
        self.colour=colour
        self.selected=False

    def draw(self,s):
        colour=self.colour
        bg=colour if self.selected else T.PANEL
        if self.pressed:
            bg=tuple(min(255,v+12) for v in bg)
        pygame.draw.rect(s,bg,self.rect,border_radius=9)
        pygame.draw.rect(s,colour,self.rect,2 if self.selected else 1,border_radius=9)
        text(s,self.label,self.rect.center,12,T.BG if self.selected else colour,
             True,anchor='center',max_w=self.rect.w-8)


class ToolTile(Button):
    def __init__(self, rect, label, subtitle, icon, colour, callback):
        super().__init__(rect, label, callback)
        self.subtitle, self.icon, self.colour = subtitle, icon, colour
        self.origin = None
        self.moved = False

    def touch(self, kind, x, y):
        if kind == 'down':
            self.origin, self.moved = (x, y), False
        elif kind == 'move' and self.origin:
            self.moved = self.moved or abs(x-self.origin[0])+abs(y-self.origin[1]) > 12
        elif kind == 'up' and self.origin:
            moved = self.moved or abs(x-self.origin[0])+abs(y-self.origin[1]) > 12
            self.origin = None
            if moved:
                self.pressed = False
                return True
        return super().touch(kind, x, y)

    def draw(self, s):
        r, col = self.rect, self.colour
        blend = .22 if self.pressed else .09
        bg = tuple(round(base*(1-blend)+accent*blend) for base,accent in zip(T.PANEL,col))
        pygame.draw.rect(s, bg, r, border_radius=10)
        pygame.draw.rect(s, col, r, 2 if self.pressed else 1, border_radius=10)
        box = pygame.Rect(r.x+10, r.y+10, 28, 25)
        tint = tuple(int(v*.20) for v in col)
        pygame.draw.rect(s, tint, box, border_radius=7)
        tool_icon(s,self.label,box,col)
        text(s, '›', (r.right-15, r.y+22), 19, col, anchor='center')
        f = fit_font(self.label, r.w-20, 14, True, 11)
        s.blit(f.render(self.label, True, T.FG), (r.x+10, r.y+42))
        text(s, self.subtitle, (r.x+10, r.y+63), 10, T.DIM, max_w=r.w-20)


class MenuScreen(Screen):
    title = 'PiNetMon'
    back = False

    def build(self):
        from .portinfo import PortInfoScreen
        from .cable import CableScreen
        from .dhcp import DhcpScreen
        from .diagnostics import MtuScreen, DuplicateScreen, ConnectivityScreen
        from .ping import PingScreen
        from .trace import TraceScreen
        from .dns import DnsScreen
        from .speed import SpeedScreen
        from .netscan import NetScanScreen
        from .portscan import PortScanScreen
        from .capture import CaptureScreen
        from .wol import WolScreen
        from .wifi import WifiScreen
        from .bluetooth import BluetoothScreen
        from .interfaces import InterfaceScreen
        from .settings import SettingsScreen
        magenta, orange, cyan, green = (232,163,216), (246,189,139), (147,220,234), (166,219,171)
        self.pages = [
            ('Link', 'Cable & connection', magenta, [
                ('Port Info','Switch · VLAN · PoE','P',PortInfoScreen),
                ('Cable Test','Pi 4 copper diagnostics','C',CableScreen),
                ('DHCP Test','Offers & leases','D',DhcpScreen),
                ('Duplicate IP','Find address conflicts','IP',DuplicateScreen),
                ('Connectivity','Gateway to HTTPS','↗',ConnectivityScreen)]),
            ('Tests', 'Measure the network', orange, [
                ('Ping','Latency & packet loss','~',PingScreen),
                ('Traceroute','Follow every hop','→',TraceScreen),
                ('DNS Lookup','Resolve & compare','@',DnsScreen),
                ('Speed Test','Internet & LAN','↗',SpeedScreen),
                ('MTU / Path MTU','Find packet size limits','M',MtuScreen)]),
            ('Discover', 'Explore & capture', cyan, [
                ('Network Scan','Find nearby devices','N',NetScanScreen),
                ('Port Scan','Services & certificates',':',PortScanScreen),
                ('Capture','Record & inspect traffic','≋',CaptureScreen),
                ('Wake-on-LAN','Wake a sleeping device','W',WolScreen),
                ('Wi-Fi','Survey & connect','W',WifiScreen),
                ('Bluetooth','Devices & beacons','B',BluetoothScreen)]),
            ('Device', 'Make it yours', green, [
                ('Interfaces','Choose a network adapter','⇄',InterfaceScreen),
                ('Settings','Display, system & power','⚙',SettingsScreen)])]
        self.tab = 0
        self.tabs = []
        gap, margin = 5, 8
        width = (self.W - margin*2 - gap*3)//4
        for i, (name, _, colour, _) in enumerate(self.pages):
            self.tabs.append(self.add(MenuTab((margin+i*(width+gap),54,width,36), name,colour,
                lambda n=i:self.select_tab(n))))
        self.tiles = []
        self.select_tab(0)

    def select_tab(self, number):
        self.tab = number
        for tile in self.tiles:
            self.widgets.remove(tile)
        self.tiles = []
        _, _, colour, specs = self.pages[number]
        cols = 2 if self.portrait else 3
        rows = 3 if self.portrait else 2
        gap, margin, top = 8, 8, 120
        width = (self.W-2*margin-(cols-1)*gap)//cols
        height = (self.H-top-20-(rows-1)*gap)//rows
        for i, (name, subtitle, icon, cls) in enumerate(specs):
            tile = self.add(ToolTile((margin+(i%cols)*(width+gap),top+(i//cols)*(height+gap),width,height),
                name, subtitle, icon, colour, lambda screen=cls:self.app.push(screen(self.app))))
            self.tiles.append(tile)
        for i, button in enumerate(self.tabs):
            button.selected = i == number
        self.app.dirty = True

    def draw_header(self, s):
        pygame.draw.rect(s,T.HEADER,(0,0,self.W,46))
        pygame.draw.rect(s,self.pages[self.tab][2],(10,12,4,20),border_radius=2)
        text(s,'PiNetMon',(22,8),21,T.FG,True)
        text(s,'FIELD TOOLKIT',(23,32),8,T.DIM)
        colour, status = self.app.status_text(short=True)
        text(s,status,(self.W-12,15),11,T.DIM,anchor='topright',max_w=self.W-183)
        pygame.draw.circle(s,colour,(self.W-15,37),3)

    def draw_body(self,s):
        _, title, col, specs = self.pages[self.tab]
        text(s,title,(10,99),12,col,True)
        text(s,f'{len(specs)} tools',(self.W-10,100),10,T.DIM,anchor='topright')
        text(s,f'PiNetMon {__version__}',(10,self.H-14),9,T.DIM)
        text(s,'Tap a tab to switch',(self.W-10,self.H-14),9,T.DIM,anchor='topright')
