"""Instant, fixed-page navigation for a small SPI touchscreen."""
import pygame
from .. import __version__, theme as T
from ..theme import P
from ..icons import tool_icon
from ..widgets import Button, ellipsize, fit_font, text
from .base import Screen, draw_wire


class MenuTab(Button):
    """Category tab: a side rail in landscape, a top row in portrait."""
    # Shorter names for when five tabs share a narrow portrait row.
    SHORT = {'Discover': 'Scan'}

    def __init__(self,rect,label,colour,callback):
        super().__init__(rect,label,callback,style='chip',font_size=12,radius=8)
        self.colour=colour
        self.selected=False
        self.rail=False

    def draw(self,s):
        r=self.rect
        if self.selected or self.pressed:
            pygame.draw.rect(s,T.PANEL2 if self.selected else T.PANEL,r,border_radius=P(8))
        weight='bold' if self.selected else 'semibold'
        px=19 if self.rail else 17
        pad=P(16) if self.rail else P(8)
        label=self.label
        if T.fontpx(13,'bold').size(label)[0]>r.w-pad:
            label=self.SHORT.get(label,label)
        while px>13 and T.fontpx(px,weight).size(label)[0]>r.w-pad:
            px-=1
        f=T.fontpx(px,weight)
        col=T.FG if self.selected else T.DIM
        label=ellipsize(f,label,r.w-pad)
        img=f.render(label,True,col)
        if self.rail:
            s.blit(img,(r.x+P(12),r.y+P(10)))
            bar=pygame.Rect(r.x+P(12),r.bottom-P(15),r.w-P(24) if self.selected else P(22),P(6) if self.selected else P(4))
        else:
            s.blit(img,img.get_rect(midtop=(r.centerx,r.y+P(6))))
            w=r.w-P(20) if self.selected else P(22)
            bar=pygame.Rect(r.centerx-w//2,r.bottom-P(11),w,P(6) if self.selected else P(4))
        if self.selected:
            draw_wire(s,bar,self.colour)
        else:
            pygame.draw.rect(s,self.colour,bar,border_radius=2)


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
            self.moved = self.moved or abs(x-self.origin[0])+abs(y-self.origin[1]) > P(12)
        elif kind == 'up' and self.origin:
            moved = self.moved or abs(x-self.origin[0])+abs(y-self.origin[1]) > P(12)
            self.origin = None
            if moved:
                self.pressed = False
                return True
        return super().touch(kind, x, y)

    def draw(self, s):
        r, col = self.rect, self.colour
        pygame.draw.rect(s, T.tint(col, .24) if self.pressed else T.PANEL, r, border_radius=P(8))
        if self.pressed:
            pygame.draw.rect(s, col, r, P(2), border_radius=P(8))
        stacked = r.w < P(170)
        if stacked:
            tool_icon(s, self.label, pygame.Rect(r.x+P(12), r.y+P(12), P(26), P(26)), col)
            x, y, w = r.x+P(12), r.y+P(46), r.w-P(20)
        else:
            tool_icon(s, self.label, pygame.Rect(r.x+P(10), r.centery-P(13), P(26), P(26)), col)
            x, w = r.x+P(46), r.w-P(54)
            y = r.centery-P(21)
        f = fit_font(self.label, w, 17, True, 13)
        s.blit(f.render(ellipsize(f, self.label, w), True, T.FG), (x, y))
        # Subtitles are decorative hints: shorten quietly rather than offering a popup.
        fs = T.fontpx(14) if T.fontpx(14).size(self.subtitle)[0] <= w else T.fontpx(13)
        s.blit(fs.render(ellipsize(fs, self.subtitle, w), True, T.DIM), (x, y+P(23)))


class MenuScreen(Screen):
    title = 'PiNetMon'
    back = False

    def build(self):
        from .portinfo import PortInfoScreen
        from .cable import CableScreen
        from .dhcp import DhcpScreen
        from .diagnostics import (MtuScreen, DuplicateScreen, ConnectivityScreen, NtpScreen, NatScreen, M365Screen,
                                  MerakiScreen, ProxyScreen, EgressScreen)
        from .snmp import SnmpScreen
        from .ping import PingScreen
        from .trace import TraceScreen
        from .dns import DnsScreen
        from .speed import SpeedScreen
        from .netscan import NetScanScreen
        from .portscan import PortScanScreen
        from .portspoof import PortSpoofScreen
        from .capture import CaptureScreen
        from .wol import WolScreen
        from .wifi import WifiScreen
        from .bluetooth import BluetoothScreen
        from .interfaces import InterfaceScreen
        from .settings import SettingsScreen
        from .update import UpdateScreen
        from .usbprep import UsbPrepScreen
        from .smbshare import SmbShareScreen
        from .autotest import AutoTestScreen
        link, tests, cloud, discover, device = (T.CATEGORIES[k] for k in ('link', 'tests', 'cloud', 'discover', 'device'))
        self.pages = [
            ('Link', 'Cable & connection', link, [
                ('AutoTest','Run, diagnose, report','A',AutoTestScreen),
                ('Port Info','Switch, VLAN, PoE','P',PortInfoScreen),
                ('Cable Test','Pi 4 copper diagnostics','C',CableScreen),
                ('DHCP Test','Offers & leases','D',DhcpScreen),
                ('Duplicate IP','Find address conflicts','IP',DuplicateScreen),
                ('Connectivity','Gateway to HTTPS','↗',ConnectivityScreen)]),
            ('Tests', 'Measure the network', tests, [
                ('Ping','Latency & packet loss','~',PingScreen),
                ('Traceroute','Follow every hop','→',TraceScreen),
                ('DNS Lookup','Resolve & compare','@',DnsScreen),
                ('Speed Test','Internet & LAN','↗',SpeedScreen),
                ('MTU / Path MTU','Find packet size limits','M',MtuScreen),
                ('Port Spoof','Open & shut ports here','⇅',PortSpoofScreen)]),
            ('Cloud', 'Internet services & firewalls', cloud, [
                ('365 / Teams','Microsoft 365 readiness','↗',M365Screen),
                ('NAT / STUN','NAT type & UDP path','⇄',NatScreen),
                ('NTP Check','Time sources & offset','◷',NtpScreen),
                ('Meraki Cloud','Dashboard & AutoVPN','M',MerakiScreen),
                ('Proxy / Captive','Portals, proxies & TLS','P',ProxyScreen),
                ('Egress Ports','Outbound firewall rules','E',EgressScreen)]),
            ('Discover', 'Explore & capture', discover, [
                ('Network Scan','Find nearby devices','N',NetScanScreen),
                ('Port Scan','Services & certificates',':',PortScanScreen),
                ('Capture','Record & inspect traffic','≋',CaptureScreen),
                ('Wi-Fi','Survey & connect','W',WifiScreen),
                ('Bluetooth','Devices & beacons','B',BluetoothScreen),
                ('SNMP','Switch info & MAC to port','S',SnmpScreen)]),
            ('Device', 'Connect & configure', device, [
                ('Wake-on-LAN','Wake a sleeping device','W',WolScreen),
                ('Interfaces','Choose a network adapter','⇄',InterfaceScreen),
                ('Settings','Display, system & power','⚙',SettingsScreen),
                ('Update','Get the latest PiNetMon','↓',UpdateScreen),
                ('Make USB ready','Set up a USB drive','U',UsbPrepScreen),
                ('Host SMB','Share files over SMB','S',SmbShareScreen)])]
        self.tab = 0
        self.tabs = []
        top = P(42)
        n = len(self.pages)
        if self.portrait:
            gap, margin = P(3), P(4)
            width = (self.W - margin*2 - gap*(n-1))//n
            rects = [(margin+i*(width+gap), top, width, P(44)) for i in range(n)]
        else:
            height = (self.H - top - P(22)) // n
            rects = [(P(6), top+i*height, P(100), height-P(4)) for i in range(n)]
        for i, (name, _, colour, _) in enumerate(self.pages):
            tab = self.add(MenuTab(rects[i], name, colour, lambda n=i:self.select_tab(n)))
            tab.rail = not self.portrait
            self.tabs.append(tab)
        self.tiles = []
        self.select_tab(0)

    def select_tab(self, number):
        self.tab = number
        for tile in self.tiles:
            self.widgets.remove(tile)
        self.tiles = []
        _, _, colour, specs = self.pages[number]
        cols, rows = 2, 3
        gap = P(6)
        if self.portrait:
            left, top, right = P(6), P(94), self.W - P(6)
        else:
            left, top, right = P(112), P(42), self.W - P(6)
        bottom = self.H - P(22)
        width = (right-left-(cols-1)*gap)//cols
        height = (bottom-top-(rows-1)*gap)//rows
        for i, (name, subtitle, icon, cls) in enumerate(specs):
            tile = self.add(ToolTile((left+(i%cols)*(width+gap),top+(i//cols)*(height+gap),width,height),
                name, subtitle, icon, colour, lambda screen=cls:self.app.push(screen(self.app))))
            self.tiles.append(tile)
        self.accent = colour
        for i, button in enumerate(self.tabs):
            button.selected = i == number
        self.app.dirty = True

    def draw_header(self, s):
        cy = P(21)
        pygame.draw.rect(s,T.HEADER,(0,0,self.W,P(40)))
        name = T.fontpx(22,'bold').render('PiNetMon',True,T.FG)
        s.blit(name,name.get_rect(midleft=(P(12),cy)))
        colour, status = self.app.status_text(short=True)
        f = T.fontpx(14)
        device = ' '.join(str(self.cfg.get('device_name') or '').split())
        right = self.W - P(12)
        supply = self.app.supply_warning()
        if supply:
            from .base import draw_supply_pill
            right = draw_supply_pill(s, right, cy, supply).x - P(10)
        status_w = right - name.get_width() - P(28)
        status = ellipsize(f, status, status_w)
        img = f.render(status,True,T.DIM)
        r = img.get_rect(midright=(right,cy))
        s.blit(img,r)
        pygame.draw.circle(s,colour,(r.x-P(9),cy),P(4))
        if device and not self.portrait:
            room = r.x - P(24) - (name.get_width()+P(22))
            if room > P(40):
                text(s, device, (name.get_width()+P(22), P(22)), 11, T.FAINT, anchor='midleft', max_w=room)

    def draw_body(self,s):
        _, title, col, specs = self.pages[self.tab]
        left = P(6) if self.portrait else P(112)
        text(s,title,(left+P(2),self.H-P(11)),11,T.DIM,anchor='midleft')
        text(s,f'v{__version__}',(self.W-P(8),self.H-P(11)),11,T.FAINT,anchor='midright')
