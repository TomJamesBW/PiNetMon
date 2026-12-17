"""Build the illustrated PiNetMon guide from current docs/screenshots. Requires ReportLab and Pillow."""
from pathlib import Path
from reportlab.pdfgen import canvas
from reportlab.lib import colors
from reportlab.lib.styles import ParagraphStyle
from reportlab.platypus import Paragraph
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.lib.utils import ImageReader
from PIL import Image
import re
import sys

ROOT=Path(__file__).resolve().parents[1]
SHOTS=ROOT.parent/'docs/screenshots'
OUT=Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT.parent/'output/pdf/PiNetMon-Installation-and-User-Guide.pdf'
OUT.parent.mkdir(parents=True, exist_ok=True)
EDITION=(ROOT.parent/'VERSION').read_text().strip()
_rel=re.search(r'^## (\S+) \S (.+)$',(ROOT.parent/'CHANGELOG.md').read_text(),re.M)
PREPARED=_rel.group(2).strip() if _rel else ''
FONT=Path('/System/Library/Fonts/Supplemental')
# macOS fonts first; on Linux, Liberation Sans (metric-compatible with Arial) and DejaVu Sans Mono.
LINUX={'Arial.ttf':'/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf',
       'Arial Bold.ttf':'/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf',
       'Arial Italic.ttf':'/usr/share/fonts/truetype/liberation/LiberationSans-Italic.ttf',
       'Andale Mono.ttf':'/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf'}
for name,file in [('Body','Arial.ttf'),('Bold','Arial Bold.ttf'),('Italic','Arial Italic.ttf'),('Mono','Andale Mono.ttf')]:
    path=FONT/file
    if not path.exists():path=Path(LINUX[file])
    pdfmetrics.registerFont(TTFont(name,str(path)))
pdfmetrics.registerFontFamily('Body',normal='Body',bold='Bold',italic='Italic',boldItalic='Bold')
W,H=595.276,841.89
NAVY=colors.HexColor('#10263C'); TEAL=colors.HexColor('#007E87'); INK=colors.HexColor('#263C50'); GREY=colors.HexColor('#617589'); PALE=colors.HexColor('#EDF4F7'); LINE=colors.HexColor('#D7E3E9')
c=None
page_no=0
page_context=None
SECTION=''
TOC=[]        # (section, title, page) for the contents page, in page order
def p(text,x,y,w,size=10.2,color=INK,leading=None,font='Body'):
    st=ParagraphStyle('p',fontName=font,fontSize=size,leading=leading or size*1.43,textColor=color,spaceAfter=0)
    ob=Paragraph(text,st); _,h=ob.wrap(w,1000)
    if y-h < 53: raise ValueError(f'Page {page_no}: content below footer: {text[:70]} at {y-h}')
    ob.drawOn(c,x,y-h); return y-h
def label(t,x,y,color=TEAL,size=9):
    c.setFillColor(color); c.setFont('Bold',size); c.drawString(x,y,t)
def page(section,title,desc=''):
    global page_no, page_context
    page_context=(section,title,desc)
    page_no+=1
    c.setFillColor(colors.white);c.rect(0,0,W,H,fill=1,stroke=0)
    c.setFillColor(TEAL);c.rect(0,H-8,W,8,fill=1,stroke=0)
    label('PiNetMon',42,H-40,NAVY,12)
    c.setFont('Body',8);c.setFillColor(GREY);c.drawRightString(W-42,H-39,'INSTALLATION & USER GUIDE')
    label(SECTION.upper(),42,755)
    p(title,42,737,515,27,NAVY,31,'Bold')
    if desc:p(desc,42,694,510,10.3,GREY)
    c.setStrokeColor(LINE);c.line(42,46,W-42,46)
    label('PiNetMon  /  Raspberry Pi touchscreen toolkit',42,30,GREY,7.5)
    c.setFont('Bold',8);c.drawRightString(W-42,30,f'{page_no:02d}')
    key=f'page{page_no}';c.bookmarkPage(key)
    if SECTION!='Contents' and not (TOC and TOC[-1][1]==title):     # continuation pages share one entry
        if not TOC or TOC[-1][0]!=SECTION:
            c.bookmarkPage('section'+key);c.addOutlineEntry(SECTION.split(' / ')[-1],'section'+key,level=0)
        c.addOutlineEntry(title,key,level=1)
        TOC.append((SECTION,title,page_no))
def end():c.showPage()
def note(title,text,y=108):
    c.setFillColor(PALE);c.roundRect(42,y-48,511,64,6,fill=1,stroke=0)
    label(title.upper(),54,y+1,size=8)
    p(text,54,y-8,486,9,INK,12)
def shot(file,x,y,w=265):
    im=Image.open(SHOTS/file)
    if im.size==(640,480):
        # PocketTerm35-specification screenshots (4:3) keep the height the 3:2 layouts were
        # designed for, centred in the same slot.
        nw=w*(4/3)/1.5
        x+= (w-nw)/2
        w=nw
    h=w*im.height/im.width
    c.setFillColor(NAVY);c.roundRect(x-3,y-h-3,w+6,h+6,5,fill=1,stroke=0)
    c.drawImage(ImageReader(im),x,y-h,width=w,height=h)
    return h
def module(title,file,body,y=652,caption='Current UI - illustrative sample data'):
    if y < 600:
        context=page_context
        end()
        page(*context)
    label(title,42,652,NAVY,14)
    image=Image.open(SHOTS/file)
    if image.width>image.height:
        h=shot(file,97,635,400)
        p(caption,97,627-h,400,7.5,GREY,10)
        yy=602-h
        for head,txt in body:
            yy=p(f'<b>{head}</b> {txt}',42,yy,511,10.5,INK,15)-12
        if yy<132:raise ValueError(f'module overflow p{page_no}: {title} {yy}')
    else:
        h=shot(file,42,635,240)
        p(caption,42,627-h,240,7.5,GREY,10)
        yy=635
        for head,txt in body:
            yy=p(f'<b>{head}</b> {txt}',304,yy,249,10.5,INK,15)-14
        if yy<180:raise ValueError(f'module overflow p{page_no}: {title} {yy}')


def gallery(title,description,entries,section='04 / How to use'):
    page(section,title,description)
    for y,(file,heading,caption) in zip((635,332),entries):
        label(heading,42,y+18,NAVY,13)
        h=shot(file,117,y,360)
        p(caption,117,y-h-8,360,8.2,GREY,11)
    end()


def bodyblock(title,text,y):
    label(title,42,y,NAVY,14)
    return p(text,42,y-14,511,10.5,INK,15)-24
def code(lines,y):
    height=20+len(lines)*15
    c.setFillColor(NAVY);c.roundRect(42,y-height,511,height,5,fill=1,stroke=0)
    for n,line in enumerate(lines):
        c.setFillColor(colors.HexColor('#D8F4F0'));c.setFont('Mono',9);c.drawString(55,y-20-n*15,line)
    return y-height-24
def row(left,right,y,h=59):
    c.setFillColor(PALE);c.roundRect(42,y-h,511,h-4,4,fill=1,stroke=0)
    p(left,54,y-12,126,10,TEAL,14,'Bold')
    p(right,192,y-12,348,10,INK,14)
    return y-h-3


def pg_cover():
    global page_no
    page_no=1
    c.setFillColor(NAVY);c.rect(0,0,W,H,fill=1,stroke=0)
    c.setFillColor(TEAL);c.rect(0,H-10,W,10,fill=1,stroke=0)
    label('NETWORK DIAGNOSTICS  /  FIELD TOOLKIT',44,778,colors.HexColor('#73D8D0'),10)
    p('PiNetMon',42,718,510,54,colors.white,60,'Bold')
    p('Installation &amp;<br/>User Guide',44,642,500,30,colors.white,37,'Bold')
    p('Raspberry Pi 3 minimum. Raspberry Pi 4 recommended.<br/>A network toolkit with a 3.5-inch Waveshare touchscreen,<br/>or the Waveshare PocketTerm35 handheld.',44,553,500,13,colors.HexColor('#C6D8E6'),19)
    shot('01-menu.png',97,453,400)
    label('IDENTIFY  /  TEST  /  DISCOVER  /  CAPTURE',44,129,colors.HexColor('#73D8D0'),10)
    p('Requirements, features, installation and illustrated workflows.<br/>Prepared '+PREPARED+' | Edition '+EDITION,44,105,490,10,colors.HexColor('#C6D8E6'),15)
    c.bookmarkPage('page1');c.addOutlineEntry('PiNetMon', 'page1',0);end()

def pg_built_for_the_network_edge():
    page('01 / Name and requirements','Built for the network edge','A compact, standalone diagnostic console with touch-first operation.')
    y=bodyblock('What is PiNetMon?','PiNetMon provides touch-operated network monitoring and troubleshooting. It starts at boot and needs no desktop. Hardware-dependent tools vary by Raspberry Pi model.',650)
    for a,b,h in [
    ('Compute','<b>Minimum: Raspberry Pi 3.</b> Expect hardware-dependent features, including Cable Test, not to work.<br/><b>Recommended: Raspberry Pi 4.</b> Experimental cable testing is limited to its internal (onboard) Ethernet port. USB Ethernet adapters cannot use this cable-test backend.',96),
    ('Display and touch','3.5-inch Waveshare touchscreen, 320 x 480 pixels. The documented Waveshare 3.5 (A) / ILI9486 + XPT2046 combination uses the built-in piscreen overlay. Other controllers need their matching overlay.',83),
    ('Operating system','Raspberry Pi OS Lite, Bookworm or Trixie, 32- or 64-bit. A desktop environment is not required.',60),
    ('Deployment essentials','MicroSD card for the OS, a suitable Pi power supply, Ethernet cable and a computer to flash the OS and transfer the project. Internet access is needed to fetch installation packages.',74),
    ('Optional accessories','Stylus for accurate resistive touch; USB drive for packet captures; USB Ethernet, Wi-Fi or Bluetooth adapters for additional interfaces or radio capabilities.',73),
    ('Test infrastructure','An iperf3 server on a PC or NAS for LAN throughput tests. A switch mirror/SPAN port is needed to capture traffic between other devices.',58)]:y=row(a,b,y,h)
    note('Naming convention','PiNetMon is the product name. Existing screenshots, command names, service names and filesystem paths retain the documented netmon identifiers.',100);end()

def pg_one_toolkit_twenty_six_tools():
    page('02 / Features','One toolkit. Thirty tools.','Choose the tool that answers the next diagnostic question.')
    entries=[('Port Info / Cable','Switch, VLANs, PoE, Blink; experimental Pi 4 onboard cable diagnostics.','Link'),('Ping / Traceroute','Reachability, latency, loss and the routed path to a destination.','Tests'),('DNS Lookup','Record queries, resolver comparison, DoH and diagnosis of inconsistent answers.','Tests'),('Speed Test','Internet download/upload plus LAN iperf3 client and server modes.','Tests'),('Network / Port Scan / SNMP','Host discovery, names and vendors; open TCP ports and TLS certificates; switch details and MAC to port.','Discover'),('DHCP Test','Inspect DHCP offers, compare responding servers and optionally test full DORA.','Link'),('Packet Capture','Record to USB, inspect traffic summaries and reopen earlier captures.','Discover'),('Cloud checks','365 / Teams, NAT type, time sources, Meraki cloud ports, proxies and TLS inspection, outbound port rules.','Cloud'),('Wi-Fi / Bluetooth','Wireless surveys, channels, connection stats and coverage heat maps; device and beacon discovery.','Discover'),('IPv4 diagnostics / Port Spoof','MTU limits, duplicate-IP and staged connectivity checks; open test ports for firewall rules.','Link+Tests'),('Wake-on-LAN / Settings / USB','Wake a target by MAC; adapters and IP addressing; prepare USB drives and share them over SMB; manage the system.','Device')]
    entries.insert(0,('AutoTest / Reports','Saved or browser-built profiles, adapter-bound checks, Wi-Fi authentication and portable JSON/HTML reports.','Link'))
    y=650
    for a,b,pg in entries:
        c.setStrokeColor(LINE);c.line(42,y-42,553,y-42)
        p(a,42,y,133,10,TEAL,14,'Bold');p(b,185,y,318,9.7,INK,13)
        label(pg,508,y-10,GREY,8);y-=44
    note('Find your way','The contents page and PDF bookmarks follow the menu tabs, then each tool. The right column identifies its menu tab: Link (orange), Tests (green), Cloud (violet), Discover (blue) or Device (brown).',101);end()

def pg_prepare_the_pi_and_display():
    page('03 / Installation','Prepare the Pi and display','Complete these steps before deploying the application.')
    y=bodyblock('1. Flash Raspberry Pi OS Lite','Use Raspberry Pi Imager to write Bookworm or Trixie, in either 32- or 64-bit form. Set the hostname, user and SSH in Imager settings so you can reach the Pi to transfer the project and run the installer.',651)
    y=bodyblock('2. Enable the matching LCD overlay','For a Waveshare 3.5 (A), MPI3501 or LCD35-style case with an ILI9486 display and XPT2046 touch controller, use the installer option <b>--piscreen</b> on the next page. Alternatively, add these lines to <b>/boot/firmware/config.txt</b>, then reboot:',y)
    y=code(['dtparam=spi=on','dtoverlay=piscreen,speed=16000000,rotate=0'],y)
    y=bodyblock('3. Confirm the framebuffer','After the display configuration is active, list the framebuffer devices. The LCD normally appears as <b>/dev/fb1</b>, or <b>/dev/fb0</b> if HDMI is off.',y)
    y=code(['ls /dev/fb*'],y)
    y=bodyblock('4. Connect the deployment hardware','Fit the touchscreen, connect Ethernet and power, and boot the Pi. Keep SSH access available during setup. Insert a USB drive later if you intend to record packet captures.',y)
    note('Match the controller','For other display controllers, use the correct vendor overlay. The supplied README advises against the vendor LCD-show script because it installs a desktop and changes settings PiNetMon does not need.',104);end()

def pg_install_calibrate_and_verify():
    page('03 / Installation','Install, calibrate and verify','The installer sets up dependencies and automatic startup.')
    y=bodyblock('1. Transfer the supplied project folder','Copy the application folder to the Pi, or install from GitHub (next page). Here the folder is <b>netmon</b>; replace <b>&lt;user&gt;</b> and <b>&lt;pi-ip&gt;</b> with your login and address.',651)
    y=code(['scp -r netmon <user>@<pi-ip>:','ssh <user>@<pi-ip>','cd netmon','sudo ./install.sh --piscreen'],y)
    y=p('If the LCD is already configured, use <b>sudo ./install.sh</b> without the display option.',42,y,511,10.4)-25
    y=bodyblock('2. Answer the installer questions','It asks three numbered questions, Enter keeping the current choice: hardware (touch screen or PocketTerm35), app (Python or Native) and Ethernet drivers (Standard or Extended), then confirms. It installs the network tools plus pygame/NumPy/evdev for Python or Cairo/FreeType for Native, copies the app to <b>/opt/netmon</b> and enables the <b>netmon</b> service.',y)
    y=bodyblock('3. Calibrate and check first startup','Tap the five calibration crosshairs precisely, ideally with a stylus. The PiNetMon menu opens in landscape by default; choose Link > Port Info to begin listening. Confirm the header shows the intended interface, a link and an IP address. Tap the status to change interfaces.',y)
    y=bodyblock('Service and configuration reference','Use the commands below to inspect the service and follow its log. Saved configuration is in <b>/etc/netmon/config.json</b> (created on first save). After manual edits, restart the service.',y)
    y=code(['systemctl status netmon','journalctl -u netmon -f','sudo systemctl restart netmon'],y)
    note('Service behaviour','The documented service runs as root for raw network access and system controls. lldpd also advertises the Pi to the switch; Port Info can capture discovery frames itself.',100);end()

def pg_install_from_github():
    page('03 / Installation','Install from GitHub','Download the release onto the Pi over SSH: no file copying needed.')
    y=bodyblock('1. Download and check the release','From an SSH session on the Pi. The repository is public, so no GitHub login is needed; curl is included with Raspberry Pi OS Lite. sha256sum confirms the download is intact before anything runs.',651)
    y=code(['cd ~','U=https://raw.githubusercontent.com/TomJamesBW/PiNetMon/main/dist','curl -fsSLO $U/PiNetMon-latest.tar.gz','curl -fsSLO $U/PiNetMon-latest.tar.gz.sha256','sha256sum -c PiNetMon-latest.tar.gz.sha256','tar -xzf PiNetMon-latest.tar.gz','cd PiNetMon-*/','sudo ./install.sh'],y)
    y=bodyblock('2. Add installer options if needed','The installer asks for hardware, app and Ethernet drivers. Answer up front with <b>--device standard|pocketterm35</b>, <b>--app python|native</b> and <b>--drivers standard|extended</b>; <b>--yes</b> keeps the previous choices. <b>--piscreen</b> adds the 3.5-inch SPI display overlay. Reboot if the installer changed config.txt.',y)
    y=bodyblock('Or follow the development code','Cloning gets the latest code on main rather than the tested release. Install git first on Raspberry Pi OS Lite.',y)
    y=code(['sudo apt-get install -y git','git clone https://github.com/TomJamesBW/PiNetMon.git','cd PiNetMon && sudo ./install.sh'],y)
    note('Afterwards','The unit updates itself from GitHub: run sudo netmon-update or use Device &gt; Update. Calibrate touch and check first startup as described on the previous page.',100);end()

def pg_choose_ethernet_driver_support():
    page('03 / Installation','Choose Ethernet driver support','Select a profile when running install.sh; Enter chooses Standard.')
    p('<b>Standard</b> keeps normal OS Ethernet support. <b>Extended</b> installs available distribution firmware and any exact running-kernel extra-modules package, then loads supported ASIX, Realtek, Aquantia, SMSC and CDC modules. Unavailable modules are reported.',42,652,511,10.5,INK,15)
    y=code(['sudo ./install.sh --piscreen --drivers standard','sudo ./install.sh --piscreen --drivers extended'],565)
    for name,detail,height in [
    ('ASIX','asix for AX88772/AX88178; ax88179_178a for AX88179/178A. Newer A/B revisions depend on kernel support and USB mode.',58),
    ('Realtek','r8152 covers supported RTL8152, RTL8153 and RTL8156 variants. firmware-realtek is installed where available.',52),
    ('Aquantia / Marvell','aqc111 for supported AQC111U USB 5GbE adapters.',44),
    ('Microchip / SMSC','LAN75xx uses smsc75xx; LAN78xx uses lan78xx; LAN95xx uses smsc95xx. These are different driver families.',58),
    ('CDC networking','cdc_ether, cdc_ncm and cdc_mbim. MBIM is normally a modem transport; driver loading does not configure cellular service.',58)]:
        y=row(name,detail,y,height)
    p('Successfully loaded extended modules are saved in <b>/etc/modules-load.d/netmon-ethernet.conf</b>. Choosing Standard later removes only this managed preload list; it does not unload active interfaces. Non-interactive installs default to Standard unless --drivers is supplied.',42,y-12,511,10,INK,14)
    note('Kernel and hardware limits','No vendor/DKMS drivers are downloaded and active NIC drivers are not replaced. Missing support may require a suitable OS/kernel update and reboot. Driver coverage does not imply full USB line rate.',100);end()

def pg_choose_python_or_native():
    page('03 / Installation','Choose the Python or native app','Two builds with the same tools, screens, settings and files.')
    p('PiNetMon comes in two builds. Only one is installed at a time; the installer asks which, or use <b>--app python</b> / <b>--app native</b>. <b>/etc/netmon/app</b> records the choice.',42,652,511,10.5,INK,15)
    y=600
    for name,detail,height in [
    ('Python','The original app, built on Python and pygame. Established and used in the field; the default choice.',58),
    ('Native','A compiled C# / .NET 8 app drawn with Cairo: anti-aliased shapes and text and vector icons. It needs no Python or .NET on the Pi. New in 2.0.0 and still being proven on hardware.',72),
    ('Download','The native build is one download of about 35 MB for the Pi\'s CPU: arm64 for 64-bit Raspberry Pi OS, arm for 32-bit. The installer checks its .sha256 and falls back to the mirror.',72),
    ('Requirements','Native needs ARMv7 or newer: Pi 2 and later, not Pi Zero or Pi 1. It installs libcairo2 and libfreetype6; Python installs pygame, NumPy, evdev and D-Bus packages.',72)]:
        y=row(name,detail,y,height)
    y=bodyblock('Switch later','Configuration, calibration, reports and surveys in <b>/etc/netmon</b> are shared, so switching keeps everything.',y-22)
    y=code(['sudo netmon-update --app native      # or --app python'],y)
    note('Self-test','On a unit running the native build, <b>pinetmon --selftest</b> checks the command runner, Traceroute, Speed Test Stop and the Update screen.',100);end()

def pg_update_pinetmon():
    page('03 / Installation','Update PiNetMon','Install a new release from the unit itself or from a shell.')
    y=bodyblock('1. On the unit: Device > Update','The screen checks GitHub straight away and shows the installed and latest versions. Tap <b>Install update</b>, then again within 3 seconds to confirm. The log follows the install and PiNetMon restarts on the new version; when already current the button offers <b>Reinstall</b>.',651)
    y=bodyblock('2. From a shell','Over SSH, run the installed updater, or <b>sudo ./update.sh</b> from a copy of the project. It downloads the latest package from GitHub (falling back to the mirror), checks its .sha256 and runs that package\'s installer.',y)
    y=code(['sudo netmon-update'],y)
    y=bodyblock('Updater options','<b>--check</b> verifies the latest package without installing; <b>--force</b> reinstalls; <b>--app</b>, <b>--device</b> and <b>--drivers</b> change those choices; <b>--url</b> installs a specific package. Settings in /etc/netmon and the earlier choices are otherwise kept. The install runs as its own unit and logs to <b>/var/log/pinetmon-update.log</b>.',y)
    note('Units on 2.0.0','The native Update screen on 2.0.0 cannot finish its check. Update those units once from a shell with <b>sudo netmon-update</b>; later releases update from Device &gt; Update.',100);end()

def pg_install_on_a_pocketterm35():
    page('03 / Installation','Install on a PocketTerm35','A build for the Waveshare PocketTerm35 handheld with a Raspberry Pi 4B.')
    y=bodyblock('What changes','The PocketTerm35 has a 640 x 480 IPS panel over HDMI, capacitive touch, a built-in keyboard with a D-pad and a battery. Every tool works the same. Fonts and spacing are drawn natively at 4/3 scale, so text is sharper at the same physical size and result pages hold more. Touch needs no calibration, and the screen stays in landscape. <b>Raspberry Pi 4B only.</b>',651)
    y=bodyblock('1. Install with the device option','Flash Raspberry Pi OS Lite as usual, copy the project folder across, then run the installer with <b>--device pocketterm35</b> and reboot.',y)
    y=code(['sudo ./install.sh --device pocketterm35','sudo reboot'],y)
    y=bodyblock('2. What the installer configures','It copies Waveshare\'s touch overlay into the boot partition and adds a marked block to <b>config.txt</b>: I2C for the Goodix touch controller, the touch overlay, and USB host mode for the keyboard. Re-running replaces the block; <b>--device standard</b> removes it.',y)
    y=code(['dtparam=i2c_arm=on','dtoverlay=waveshare-35dpi-4b','dtoverlay=dwc2,dr_mode=host'],y)
    note('Kept on update','The choice is stored in /etc/netmon/device. Re-installs and sudo netmon-update keep it; netmon-update --device standard or pocketterm35 switches builds.',100);end()

def pg_navigate_link_and_tests():
    gallery('Navigate Link and Tests','Tap a tab for an immediate jump. Back returns to the same tab.',[
        ('01-menu.png','Link - orange','AutoTest, Port Info, Cable Test, DHCP Test, Duplicate IP and Connectivity.'),
        ('01b-menu-tests.png','Tests - green','Ping, Traceroute, DNS Lookup, Speed Test, MTU / Path MTU and Port Spoof.')])

def pg_navigate_cloud_and_discover():
    gallery('Navigate Cloud and Discover','Every menu tab fits on one screen; no dragging or animation is needed.',[
        ('01e-menu-cloud.png','Cloud - violet','365 / Teams, NAT / STUN, NTP Check, Meraki Cloud, Proxy / Captive and Egress Ports: the services and firewalls a site depends on beyond its own network.'),
        ('01c-menu-discover.png','Discover - blue','Network Scan, Port Scan, Capture, Wi-Fi, Bluetooth and SNMP.')])

def pg_connect_and_configure():
    gallery('Connect and configure','Device holds the tools that act on a device, and the settings for this Pi.',[
        ('01d-menu-device.png','Device - brown','Wake-on-LAN wakes a machine by MAC address. Interfaces selects network adapters. Settings controls display, preferences and power. Update installs a new release.'),
        ('16-wake-on-lan.png','Wake-on-LAN','Moved from Discover to Device. Each tool takes its tab colour, so its header marker and Start button are now brown.')])

def pg_use_the_common_controls():
    page('04 / How to use','Use the common controls','Compact controls leave more room for results in landscape.')
    module('Enter values and control a test','27-keyboard.png',[
    ('Tap a field.','The on-screen keyboard opens for hosts, addresses, passwords and filters. Use capitals or #+= symbols, then OK to accept.'),
    ('Tap a control.','Outlined chips cycle settings. Start changes to Stop while running. View: Cards / RAW, or the result-view bar, changes presentation without restarting the test.'),
    ('Choose the interface.','The header shows the selected interface and IPv4 address. Tap its status to open Interfaces. A green dot means an IP is present, amber means link only, red means no link.')])
    module('Keyboard symbols and numbers','28-keyboard-symbols.png',[
    ('Change the key layer.','Use the #+= symbol layer for punctuation, IP notation, filters and other values. The capitals control changes letter case.'),
    ('Finish or cancel.','OK accepts the value. Back returns without applying the keyboard edit. Target fields keep the tool results until a new test starts.')],y=370)
    note('Touch gestures','Result cards and RAW evidence use Previous / Next page jumps. Native device lists and some plain text logs can still be dragged. Hold for 6 seconds to recalibrate.',100);end()

def pg_read_every_result():
    gallery('Read every result','Page jumps and full-text overlays keep the test and your position intact.',[
        ('38-result-page.png','Jump to the next result page','Use Previous / Next beneath the cards. Landscape uses two columns; portrait uses a vertical stack.'),
        ('39-full-text-popup.png','Tap text that ends in an ellipsis','The popup shows the complete value. Close returns to the same page. Edit, Open item or Details preserves access to the original action.')])

def pg_open_complete_result_details():
    page('04 / How to use','Open complete result details','Tap a result card to inspect its retained value and context.')
    module('Full card details','40-result-detail.png',[
    ('Read the whole card.','Detail pages retain the complete value, related nodes and explanatory text. Page buttons handle longer content.'),
    ('Keep the test running.','Opening details or a text popup does not stop the background job. Close or Back returns to the original result page.'),
    ('Interpret RAW correctly.','RAW is the evidence retained by the tool: original commands where available, otherwise decoded fields. It is not automatically a byte-for-byte wire dump.')])
    note('Clipped controls','When a clipped field or list item opens a popup, choose Edit or Open item to continue to that control. Closing the popup does not trigger its action.',100);end()

def pg_choose_the_view_for_the_question():
    page('04 / How to use','Choose the view for the question','The Graphical/RAW switch changes presentation, not the running test.')
    module('DNS: inspect the original response','06-dns-raw.png',[
    ('Start with Graphical.','Answer cards show status, resolver, time, records and TTLs. Compare all highlights answers that differ from public DNS over HTTPS.'),
    ('Switch to RAW.','Read retained dig output or the DoH JSON response, followed by diagnostic messages. A new lookup is not needed.'),
    ('Keep your place.','Each view retains its own page position. New background results continue to arrive in either view.')])
    module('Capture: read individual decoded packets','15-packet-capture-results-raw.png',[
    ('Use the charts.','Protocol bars and talker cards help locate the next question to investigate.'),
    ('Read the listing.','RAW decodes up to the first 1,000 saved packets. This is decoded text, not original hex bytes; use the full PCAP in Wireshark for complete packet analysis.'),
    ('Other sections.','Port Info, DHCP and scans show decoded fields/options. Ping keeps command output; Speed keeps engine measurements; Wi-Fi keeps survey data and captured scan/link output.')],y=370)
    note('Available throughout','Port Info, DHCP Test, Network Scan, Port Scan, DNS, Ping, Speed Test, Wi-Fi, live Capture, Capture results, MTU, Duplicate IP, Connectivity, SNMP and the six Cloud tools have a View switch. Missing data remains unknown.',100);end()

def pg_choose_the_viewing_layout():
    page('04 / How to use','Choose the viewing layout','Landscape is the default for new installations; portrait remains supported.')
    h=shot('02-port-info.png',117,635,360)
    p('Screenshots in this guide use the PocketTerm35 specification: 640 x 480 at 1.33x scale',117,627-h,360,8.2,GREY,11)
    y=bodyblock('Choose what fits the enclosure','New installs use 480 x 320 landscape, compact controls and two-column result cards. Portrait uses a vertical stack. The PocketTerm35 draws the same layout at 640 x 480 with 4/3-scale type. Every layout retains every tool, RAW views, paging and full-text popups.',330)
    bodyblock('Keep or change an existing orientation','Saved portrait and explicit angles are preserved. Open Device > Settings > Rotate screen to change orientation. The app restarts and asks for touch calibration; automatic layout adapts to the native framebuffer dimensions.',y)
    note('Performance expectation','Page changes redraw immediately without animation. Transfer speed still depends on the LCD, SPI bus and driver; the layout cannot remove hardware bandwidth limits.',100);end()

def pg_touch_orientation_and_idle_mode():
    page('04 / How to use','Touch, orientation and idle mode','Adapt the device to its enclosure and keep it usable in the field.')
    module('Recalibrate touch','29-calibration.png',[
    ('Tap five crosshairs.','Calibration runs on first startup, from Settings or after holding anywhere for 6 seconds. A stylus improves precision.'),
    ('Let it correct the axes.','The calibration handles swapped, inverted or rotated touch axes. Inconsistent taps prompt another attempt.'),
    ('Landscape is the default.','New installs choose 480 x 320 automatically. Settings > Rotate screen changes orientation; existing portrait and explicit saved angles remain supported.')])
    module('Screensaver and unattended tests','30-screensaver.png',[
    ('Set the idle delay.','Choose 5, 10 or 30 minutes, or off. Default is 5 minutes without a touch.'),
    ('Wake with a tap.','The first touch dismisses the screensaver without pressing an underlying control.'),
    ('Tests continue.','Captures, scans and speed tests keep running behind the screensaver. The footer shows time, interface and IP.')],y=370)
    note('Useful field routine','Check power, interface and IP before testing. Stop captures, eject USB storage and use safe shutdown when finished. Save .pcap files for deeper review on a workstation.',100);end()

def pg_startup_reboot_and_shutdown():
    page('04 / How to use','Startup, reboot and shutdown','Lifecycle graphics use the selected display orientation.')
    p('The SPI screen appears when Linux initializes its framebuffer driver, after the earlier firmware stage. The console guard prevents normal boot/status text from overwriting the graphic.',42,652,511,10.5,INK,15)
    for file,x,y,caption in [
        ('00-boot-pocketterm35.png',42,596,'Boot - handed over to the app'),
        ('00-restarting-pocketterm35.png',317,596,'Reboot - keep power connected'),
        ('00-stopping-pocketterm35.png',42,382,'Shutdown in progress - keep power'),
        ('00-shutdown-pocketterm35.png',317,382,'Safe-removal stage - preview')]:
        h=shot(file,x,y,236)
        p(caption,x,y-h-8,236,8.2,GREY,11)
    p('Settings > Reboot and Shut down require a second tap to confirm. The safe-removal screen is drawn only after persistent-storage and swap checks pass. The LCD must remain powered and its driver active to retain the picture.',42,170,511,10,INK,14)
    note('Console ownership','netmon-console.service detaches framebuffer text consoles through shutdown. Local HDMI text consoles are hidden too; SSH and serial remain available. The README documents maintenance restoration.',100);end()

def pg_pocketterm35_keyboard_and_d_pad():
    page('04 / How to use','PocketTerm35 keyboard and D-pad','Every screen can be used without touching the screen.')
    module('Move, press and go back','45-dpad-focus.png',[
    ('D-pad:','moves the white focus ring between buttons, tiles, list rows and result cards. The first press shows where the focus is.'),
    ('Start, A or X:','presses the focused control. <b>Select, B or Y</b> goes back. <b>L / R</b> scroll lists and logs or turn result pages.'),
    ('Typing:','fields open a large text box for the built-in keyboard. Start or Enter saves; Select or Esc cancels. A, B, X and Y type letters while a text box is open.')],caption='PocketTerm35 build - illustrative sample data')
    note('Keyboard shortcuts','The keyboard handles brightness (Fn + - / =), volume (Fn + E / R / W) and screen off (Fn + C) itself; they keep working as usual. Any key wakes the screensaver.',100);end()

def pg_pocketterm35_battery_and_power():
    page('04 / How to use','PocketTerm35 battery and power','A low power warning, and a power button to finish.')
    module('Low power warning','46-low-power.png',[
    ('No charge gauge:','the battery board drives the four LEDs beside the screen; the Pi cannot read the charge level.'),
    ('Low power:','an amber marker appears in every header while the Pi reports under-voltage, which happens when the battery is nearly flat. A weak USB-C charger causes it too.'),
    ('Switching off:','use Settings > Shut down, wait for <b>Safe to switch off</b>, then double-press the power button.')],caption='PocketTerm35 build - illustrative sample data')
    note('Settings differences','Settings shows a Battery tile instead of Calibrate touch and Rotate screen. System info repeats the battery state and lists the keyboard.',100);end()

def pg_run_a_repeatable_outlet_test():
    page('04 / How to use','Run a repeatable outlet test','Link > AutoTest remembers the job, profile and report destination.')
    module('Set up AutoTest','41-autotest-setup.png',[
    ('Label the job.','Enter the site and optional outlet, technician and notes. Device name and date/time are included automatically. Auto resolves to one specific adapter at the start.'),
    ('Choose checks and expectations.','Quick, Office and Wi-Fi profiles are available. Profile edits create a saved custom copy. Set expected speed, subnet, gateway, VLAN and service targets.'),
    ('Choose storage and run.','Save locally or to a selected USB partition. The test freezes these choices for this run; Next outlet keeps the site/profile/storage and clears outlet-specific notes.')])
    note('Scope','Quick and Office inspect existing IPv4 configuration. Wi-Fi connection explicitly switches the Wi-Fi adapter temporarily. AutoTest does not change VLANs or run disruptive cable diagnostics.',100);end()

def pg_interpret_autotest_evidence():
    page('04 / How to use','Interpret AutoTest evidence','Cards and RAW show the same running test and retained measurements.')
    module('Read results and save reports','42-autotest-results.png',[
    ('Read each outcome.','Any Fail or Warning sets the overall result; a run that otherwise passed but has Unknown checks is Pass (with Unknown). Pass, Fail, Warning, Unknown and Skipped retain their meaning. Missing advertisements, ICMP silence and unsupported counters remain inconclusive. Tap cards for expected values and evidence.'),
    ('Separate VLAN observations.','Advertised VLAN is LLDP/CDP native/PVID information. Tagged VLANs are observed 802.1Q/QinQ traffic and do not require CDP. No observed tags does not prove an untagged port.'),
    ('Keep partial results.','Stop or Back cancels probes and saves a Cancelled report. Save / copy report retries a failed write or exports a local record to USB. Reports / storage also opens the local library.')])
    note('Adapter isolation','DNS binds both source address and device; TCP/HTTPS bind the selected adapter. Gateway checks never fall back to another interface. A failed/lost target Wi-Fi connection skips later checks.',100);end()

def pg_test_a_chosen_wi_fi_network():
    page('04 / How to use','Test a chosen Wi-Fi network','Choose SSID and credentials without putting the password into the report.')
    module('Configure the Wi-Fi connection check','44-autotest-wifi.png',[
    ('Select the network.','Choose Wi-Fi SSID to scan and select an AP, or enter a hidden SSID manually. Pick the Wi-Fi adapter and security mode. Open and WPA2/WPA3 Personal are supported through NetworkManager.'),
    ('Enter a session password.','The keyboard masks the value. Credentials stay in RAM for this app session and are excluded from configuration, persistent network profiles, JSON, HTML and RAW. Re-enter after restart.'),
    ('Read the stages.','Visibility/freshness, authentication, connect time and IPv4 readiness are separate. BSSID, signal and channel are recorded. Previous connection recovery is attempted and its outcome reported.')])
    note('Interpret failures carefully','Authentication failure is not proof of a wrong password: RF, AP policy and security support also matter. Enterprise/802.1X, WEP and OWE connection tests are not implemented in this workflow.',100);end()

def pg_take_the_reports_with_you():
    page('04 / How to use','Take the reports with you','Double-click reportreader.html on the USB stick to browse reports offline.')
    y=bodyblock('Save once; read on another computer','Each completed or cancelled run writes a unique versioned JSON record. The USB root reader is refreshed on supported drive insertion and after exports, with a snapshot of the stick reports embedded in the HTML.',652)
    y=code(['reportreader.html','PiNetMon/reports/<UTC>_<site>_<outlet>_<unique-id>.json'],y)
    y=bodyblock('Browse and share','Search site/outlet/device, filter outcomes, expand evidence, download JSON, or use Print / Save PDF in the laptop browser. Open JSON files / Open reports folder loads records added manually after the snapshot. Nothing is uploaded.',y)
    y=bodyblock('Keep timestamps honest','UTC start/end, Pi timezone and elapsed duration are recorded automatically. An unconfirmed clock is labelled Time unverified. Local clock synchronisation status is audited; that is not an NTP server reachability test.',y)
    y=bodyblock('Recover and eject','Local storage uses /var/lib/netmon/report-library, with a user-directory fallback and 100 MB cap. Browse saved reports and Save / copy to USB. Failed writes leave the last result in memory. Use AutoTest > Eject; automatic remounts are suppressed until removal.',y)
    p('The embedded snapshot is limited to 500 reports / 25 MB; original JSON remains. Each report is limited to 2 MB. JSON records are editable evidence, not signed certificates. The sample reader under docs/report-examples contains simulated data only.',42,y,511,9.8,INK,14)
    note('Power-loss limits','Atomic writes and file/directory flushing reduce interrupted-save risk but cannot guarantee survival of sudden power loss. Use safe shutdown and eject storage before removing it.',100);end()

def pg_build_autotest_profiles_on_a_laptop():
    page('04 / How to use','Build AutoTest profiles on a laptop','AutoTest-ProfileCreator.html runs offline in any browser; nothing is uploaded.')
    module('AutoTest Profile Creator','58-profile-creator.png',[
    ('Start and name it.','Open AutoTest-ProfileCreator.html from the USB drive. Start from Quick, Office, Wi-Fi or an empty profile and give it a name; it appears in the unit profile list and on every report.'),
    ('Tick checks, pick expectations.','Drop-downs set link speed, discovery window, VLAN source, test hostname, TCP port and ping count; boxes take subnet, gateway, VLAN and DNS override. The summary lists anything to fix.'),
    ('Save to the drive.','Save to PiNetMon USB (Chrome, Edge) writes PiNetMon/profiles on the drive. Other browsers download the file: copy it to PiNetMon/profiles. Open a profile edits an existing file and keeps its ID.')],
    caption='AutoTest-ProfileCreator.html in a desktop browser - illustrative profile')
    note('Passwords stay out','Profile files never contain Wi-Fi passwords. The unit asks for the password when a Wi-Fi connection test starts and keeps it in memory for that session only.',100);end()

def pg_import_a_profile_from_usb():
    page('04 / How to use','Import a profile from USB','AutoTest > Test profile > Import from USB copies the profile into the unit.')
    module('Import from USB','54-autotest-import.png',[
    ('Plug in the drive.','Open Link &gt; AutoTest, tap Test profile and choose Import from USB. Every USB drive is searched for PiNetMon/profiles/*.json.'),
    ('Tap a profile.','It is checked with the same rules as the touchscreen editor, copied into the on-device library and selected. The drive can then be removed.'),
    ('Update later.','A file with the same ID replaces the copy on the unit (shown as replaces). Files that are not valid profiles are listed as skipped with the reason.')])
    note('File format','pinetmon.autotest_profile version 1, at most 64 KB, one profile per file, named &lt;name&gt;_custom-&lt;id&gt;.json. Built-in profiles stay available and are never replaced by an import.',100);end()

def pg_identify_the_switch_connection():
    page('04 / How to use','Identify the switch connection','Port Info starts listening as soon as it opens.')
    module('Read the summary first','02-port-info.png',[
    ('Wait for announcements.','The default window is 65 seconds. The time chip also offers 35, 125 and 300 seconds; cached lldpd data may appear immediately.'),
    ('Identify the outlet.','Read the switch name, management IP, port ID and description. Data and voice VLANs help confirm the intended network.'),
    ('Check the link.','Compare local speed/duplex with switch-reported values. PoE fields reflect what the switch advertises.')])
    module('Inspect the detail list','03-port-info-detail.png',[
    ('Explore Layer 2.','LLDP, LLDP-MED, CDP and STP can reveal VLANs, root bridge, path cost and port role. Tagged frames indicate VLANs present on the wire.'),
    ('Look for context.','DTP, VTP, LACP and 802.1X appear when observed. Link counters include CRC errors and flaps.'),
    ('Page through the evidence.','Review IP, gateway MAC/vendor, DNS, DHCP lease details and public IP. View switches between connection/VLAN/PoE cards and decoded discovery fields. Rescan starts another listen window.')],y=370)
    note('Interpret absence carefully','Missing LLDP/CDP data can mean discovery is disabled. Check tagged VLANs and spanning tree too. The Pi only reports protocols and advertisements that reach its port.',100);end()

def pg_identify_the_connected_port():
    page('04 / How to use','Identify the connected port','Use traffic pulses to help locate the switch activity LED.')
    module('Port Info > Blink','34-blink-port.png',[
    ('Start the pulse.','Send timed unicast traffic for 10 seconds. Requires Ethernet link, IPv4 and a gateway on that same adapter.'),
    ('Watch the switch.','Look for a half-second activity pulse each second. Other traffic or switch LED settings may hide it.'),
    ('Stop when identified.','Tap Stop or Back. This does not command a managed switch locate LED and does not take the link down.')])
    note('Activity LED','This feature generates network traffic. It does not require switch management access; existing traffic may hide the pulse pattern.',100);end()

def pg_test_the_pi_4_copper_pairs():
    page('04 / How to use','Test the Pi 4 copper pairs','Experimental diagnostics use only the Pi 4 internal Ethernet port.')
    module('Cable Test - pair results','33-cable-test.png',[
    ('Choose the onboard port.','Open Link > Cable Test. The tool identifies the Pi 4 bcmgenet interface independently of the network adapter selected for other tests. Pi 3 and USB Ethernet adapters cannot use this backend.'),
    ('Run a measurement.','Select the cable NVP preset, then Test cable. Testing briefly interrupts Ethernet. Unplug the far end: a live switch disturbs the reading, so the test warns, retries invalid readings up to three times and says why if it still cannot measure.'),
    ('Read the verdict.','All pairs open at a similar distance reads as all 4 pairs reaching the far end, with the cable length. A short pair is reported as a break at that distance; shorts and cross-shorts name the pair; all terminated means a device is connected. Distances are estimates, not certification.')])
    note('Illustrative results','The screenshot is simulated. Hardware accuracy still needs validation on known cables. An active gigabit link is never substituted for a valid TDR measurement.',100);end()

def pg_inspect_cable_test_evidence():
    page('04 / How to use','Inspect cable-test evidence','Pairs and RAW views retain the same measurement.')
    module('Cable Test - RAW','33b-cable-raw.png',[
    ('Switch the view.','Tap RAW to read the PHY identity, diagnostic registers, pair results and recovery messages. Tap Pairs to return without rerunning the test.'),
    ('Use calibration carefully.','Presets are Cat5e 69%, Cat6 72% and Cat6A 76% NVP. Distance depends on cable propagation speed. Changing a preset affects the next test; existing results retain their measurement basis.'),
    ('Respect uncertainty.','Busy, invalid, unknown or timed-out results remain inconclusive. Recovery errors are displayed explicitly. Link renegotiation can take several seconds after a test.')])
    note('Hardware boundary','Raspberry Pi 3 is the minimum platform, with feature limitations. Raspberry Pi 4 is recommended; this cable-test method requires its internal Broadcom BCM54213PE Ethernet PHY.',100);end()

def pg_inspect_dhcp_offers():
    page('','Inspect DHCP offers','DHCP Test shows which servers answer and exactly what they offer.')
    module('DHCP Test: inspect offers','13-dhcp-test.png',[
    ('Choose the server.','Leave blank to broadcast and list responding servers. An explicit server IP uses relay-style unicast; it needs a scope for the Pi subnet.'),
    ('Choose the mode.','Random MAC and Discover only are defaults. Full DORA requests an address, shows ACK/NAK and releases it.'),
    ('Review every offer.','Follow the DORA timeline and server cards. Check offered address, DNS and timers; RAW retains DHCP options. Investigate unexpected servers.')])
    note('DHCP precautions','Broadcast discovery waits about 8 seconds. Multiple offers need investigation and may include intended redundancy. Full DORA with the Pi\'s own MAC may disrupt its current lease.',100);end()

def pg_look_for_address_conflicts():
    page('04 / How to use','Look for address conflicts','Duplicate IP checks ARP responders on the selected local subnet.')
    module('Duplicate IP','36-duplicate-ip.png',[
    ('Select the address.','Leave the field blank to check the Pi IPv4 on the selected interface. Enter another local host address to check its responders.'),
    ('Read the result.','A foreign responder for the Pi address, or multiple MAC addresses for another target, is a possible conflict. One owner for another target only means the address is in use.'),
    ('Review the evidence.','RAW shows broadcast ARP probes, replies and MAC addresses. No address settings are changed and no address ownership announcements are sent.')])
    note('Observation limits','Proxy ARP may resemble a duplicate. Sleeping, isolated or filtered hosts may remain silent; no replies do not prove an address is free. IPv4 only.',100);end()

def pg_check_connectivity_step_by_step():
    page('04 / How to use','Check connectivity step by step','Gateway, DNS, TCP and HTTPS results separate common failure points.')
    module('Connectivity','37-connectivity.png',[
    ('Choose a hostname.','The default is example.com. The test checks the selected interface gateway, queries an IPv4 DNS resolver, connects to TCP 443, then requests HTTPS.'),
    ('Read each stage.','A gateway ping timeout is inconclusive and later checks continue. DNS failure stops checks that require its answer. HTTPS uses that answer and verifies the TLS certificate.'),
    ('Interpret HTTP status.','Even HTTP 403 or 503 confirms an HTTPS response; it does not mean the website is healthy. RAW retains commands and errors. Stop or Back cancels remaining checks.')])
    note('Interface and scope','Ping, TCP and HTTPS use the chosen interface. DNS binds its IPv4 source address; routing still applies. Proxy environment settings are ignored. IPv4 only; no captive-portal verdict is inferred.',100);end()

def pg_test_reachability_and_routing():
    page('04 / How to use','Test reachability and routing','Use Ping for loss and latency; use Traceroute to locate the path.')
    module('Ping: verify a stable connection','04-ping.png',[
    ('Pick a target.','Enter a host/IP or use GW, 1.1.1.1, 8.8.8.8 or google.com. Count cycles through continuous, 5, 20 and 100 pings.'),
    ('Start and observe.','Review sent/received, loss and last/average/minimum/maximum round-trip time. Red graph bars show lost packets.'),
    ('Work outward.','Test the gateway first, then a public IP, then a hostname to help separate local, upstream and DNS issues.')])
    module('Traceroute: follow each hop','05-traceroute.png',[
    ('Set the destination.','Choose ICMP, UDP or TCP with the Proto chip. Names resolves hop hostnames; IP-only output avoids lookup delays.'),
    ('Read the route.','Each row represents a responding router. Latency colours highlight slower hops.'),
    ('Treat gaps in context.','Asterisks mean no reply. Some routers suppress replies while still forwarding traffic; later responding hops help interpret the gap.')],y=370)
    note('Compare like for like','Check the selected interface before repeating a test. A successful public-IP ping with a failing hostname lookup points you towards DNS rather than basic IP reachability.',100);end()

def pg_enlarge_the_ping_history():
    page('04 / How to use','Enlarge the ping history','The third Ping view makes loss and latency easier to follow.')
    module('Cards, RAW, then Chart','04b-ping-chart.png',[
    ('Cycle the view.','Tap the view control to move through Cards, RAW and Chart. Switching retains the running job and RAW page position. Start/Stop remains available.'),
    ('Read the expanded chart.','Loss percentage, average and last round-trip time appear above the bar chart. Each bar represents one ping: green for a reply, amber for a latency spike and red for no reply. The chart retains the latest 200 outcomes.'),
    ('Use the right units.','Average response time is latency in milliseconds, not throughput. Summary statistics cover the whole test even when older graph points leave the visible window.')])
    note('No reply is inconclusive','Routers and endpoints can suppress ICMP while forwarding other traffic. Compare targets and inspect RAW evidence before concluding that the network is down.',100);end()

def pg_query_and_compare_dns():
    page('04 / How to use','Query and compare DNS','Inspect individual records or compare the network view with public DNS.')
    module('Run a lookup','06-dns.png',[
    ('Enter the name.','Choose A, AAAA, MX, TXT, NS, CNAME, SOA, SRV, PTR or ANY. Entering an IP triggers a reverse PTR lookup.'),
    ('Choose the resolver.','Use system DNS, a public resolver, gateway, DoH or Compare all. View switches between answer cards and the retained dig/DoH responses.'),
    ('Read the response.','Check status, answering server, query time, record values and TTL. For MX, lower priority numbers are preferred.')])
    module('Investigate inconsistent results','07-dns-compare.png',[
    ('Compare all.','The same question is sent to each resolver and timed; public answers fetched over HTTPS provide a reference.'),
    ('Interception indication.','A response to a test query sent to a reserved documentation address suggests port-53 queries are being redirected.'),
    ('Internal-zone indication.','Without interception, a differing internal zone may explain missing public records. Review the reported SOA and try DoH.')],y=370)
    note('DoH context','DoH uses HTTPS on port 443 to avoid ordinary DNS port-53 redirection. Access still depends on network policy and connectivity; compare the actual answers and diagnostic messages.',100);end()

def pg_measure_throughput():
    page('04 / How to use','Measure throughput','Separate Internet performance from the local network path.')
    module('Internet speed test','08-speed-internet.png',[
    ('Choose Internet.','Cloudflare is built in and needs no account or additional test engine. The Engine field offers Ookla if its CLI is installed.'),
    ('Run the test.','Review ping, jitter, download and upload in Mbps, plus the server and public IP.'),
    ('Check the ceiling.','Read the notes beneath the tiles before concluding that a low result is a network fault.')])
    module('LAN iperf3 and server mode','09-speed-lan.png',[
    ('Prepare a peer.','On a wired PC or NAS run iperf3 -s. Enter its address in LAN iperf3 or Settings; host:port is accepted.'),
    ('Test both directions.','Download runs first, then upload. The active tile shows live speed and a progress bar.'),
    ('Reverse the roles.','Choose Be server on the Pi, then run iperf3 -c &lt;pi-ip&gt; from another machine.')],y=370)
    note('Hardware limits are approximate','Pi 3B onboard Ethernet: 94 Mbps. A USB gigabit adapter on Pi 3B: 300 Mbps via USB 2.0. A gigabit path can approach 940 Mbps. On Pi 4, use a USB 3 port for a USB 3 adapter.',100);end()

def pg_check_packet_size_limits():
    page('04 / How to use','Check packet size limits','MTU testing uses IPv4 probes with fragmentation disabled.')
    module('MTU / Path MTU','35-mtu.png',[
    ('Choose a destination.','Enter an IPv4 address, hostname or gateway. Start uses the selected interface and leaves its MTU unchanged.'),
    ('Read the measurement.','The search includes IPv4 and ICMP headers and stops at the local interface MTU. At least means the upper search limit worked; the path may support more.'),
    ('Treat silence carefully.','A timeout is inconclusive, because filtering or packet loss can hide replies. RAW retains the commands and responses; Stop or Back ends the test.')])
    note('Scope','This is an IPv4 path measurement to one destination. It does not measure physical wiring, and does not establish IPv6 MTU.',100);end()

def pg_test_firewall_rules_with_port_spoof():
    page('04 / How to use','Test firewall rules with Port Spoof','Open ports on this unit, then scan it from the other side of the rule.')
    module('Port Spoof','59-port-spoof.png',[
    ('Open the ports to test.','Tap a common port, or + Add ports for others (8000,9000-9005). Open ports listen on IPv4 and IPv6 and stay open after leaving the screen.'),
    ('Scan from the other side.','Use another PiNetMon\'s Port Scan, nmap or Test-NetConnection against the address on the top line. Each connection is counted with its source address and gets a banner naming this unit.'),
    ('Read the result.','Open here but filtered there means the path drops it; shut here and closed there means the path is open. IN USE ports belong to another service on the unit.')])
    note('Scope','TCP only. Ports close when shut, when PiNetMon restarts or at shutdown. Anyone who can reach the unit can connect to an open port.',100);end()

def pg_check_microsoft_365_and_teams():
    page('04 / How to use','Check Microsoft 365 and Teams','Cloud &gt; 365 / Teams tests the paths Microsoft 365 depends on.')
    module('365 / Teams','51-365-teams.png',[
    ('Add your tenant.','Optional: contoso, contoso.onmicrosoft.com or a SharePoint URL adds SharePoint and OneDrive to Entra sign-in, Exchange Online, Teams, the 365 portal and Graph.'),
    ('Read the verdicts first.','A firewall that re-signs Microsoft traffic is named, with Microsoft\'s advice to bypass inspection for Optimize/Allow endpoints. Paths over 100 ms are flagged as a distant breakout, proxy or VPN hairpin.'),
    ('Teams media.','UDP 3478 (control), 3479 (audio), 3480 (video) and 3481 (sharing) are probed at the Teams transport relay, then TCP 443. No UDP reply on any port means calls will fall back to TCP.')])
    note('Firewall rule','Allow outbound UDP 3478-3481 to 13.107.64.0/18, 52.112.0.0/14 and 52.122.0.0/15, without proxy or SSL inspection. One silent port is shown amber: the relay may not answer that probe.',100);end()

def pg_find_out_what_nat_the_site_is_behind():
    page('04 / How to use','Find out what NAT the site is behind','Cloud &gt; NAT / STUN compares what several STUN servers see.')
    module('NAT / STUN','52-nat-stun.png',[
    ('Run it as is.','Google and Cloudflare STUN servers are queried from one UDP socket; enter host[:port] to use your own.'),
    ('Friendly or symmetric.','The same public port for every server means endpoint-independent NAT: hole-punching works. A port that changes per server is symmetric NAT, which Meraki AutoVPN reports as Unfriendly; fix it with 1:1 NAT or a fixed source-port rule upstream.'),
    ('Other findings.','A public address that changes between servers (load-balanced WAN or carrier NAT pool), UDP blocked, carrier-grade NAT (100.64/10) and TCP and UDP leaving by different WANs are all reported.')])
    note('Scope','STUN shows how the NAT maps outgoing traffic. It does not test inbound port forwards or filtering rules for unsolicited traffic.',100);end()

def pg_check_time_sources():
    page('04 / How to use','Check time sources','Cloud &gt; NTP Check compares every time server it can reach.')
    module('NTP Check','53-ntp-check.png',[
    ('Add a server.','Optional: a domain controller or internal time source. The gateway, this Pi\'s configured servers and four public servers are always checked on UDP 123.'),
    ('Spot the wrong clock.','Each server shows Agrees or how far it is from the others, with stratum, reference and delay. Over a second apart is red. This Pi\'s own clock is compared with the consensus.'),
    ('Know the limit.','Over 5 minutes is red because Kerberos (Active Directory sign-in) fails beyond that. Unsynchronised and rate-limited (kiss-o\'-death) replies are reported.')])
    note('Blocked time','A gateway without NTP is amber, as many routers do not serve time. If no public server answers, outbound UDP 123 is blocked and devices need an internal time source.',100);end()

def pg_discover_devices_on_a_subnet():
    page('04 / How to use','Discover devices on a subnet','Network Scan combines host discovery with names, vendors and service hints.')
    module('Scan a network','10-network-scan.png',[
    ('Choose the target.','Auto scans the active subnet. You can enter a CIDR or range, such as 10.0.0.0/24 or 10.0.0.10-50.'),
    ('Review the list.','Device cards show role badges, IP, names, vendors and service hints. RAW exposes the decoded discovery fields. Sort by IP, name, vendor or newest; toggle Ports as needed.'),
    ('Understand the method.','Local ARP sweeps can find hosts that block ping. Routed ranges use ping and cannot reveal remote MAC addresses.')])
    module('Open a host detail','11-network-scan-host.png',[
    ('Tap a result.','Inspect names from reverse DNS, NetBIOS and mDNS, workgroup, vendor, response time and observed service hints.'),
    ('Continue the test.','Port scan, Ping, Trace and Wake jump straight to that host.'),
    ('Recognise limits.','Randomised MAC addresses may have no vendor. A device that does not reply to the chosen method can be missed.')],y=370)
    note('Scan scope','Scan only networks and hosts you manage. Auto narrows subnets larger than /22 to the Pi\'s surrounding /24. Manual CIDRs are supported up to /20; a typical /24 takes about 5-15 seconds.',100);end()

def pg_find_listening_services():
    page('04 / How to use','Find listening services','Port Scan lists open TCP ports, banners and TLS certificates.')
    module('Port Scan: find listening TCP services','12-port-scan.png',[
    ('Set scope.','Choose Common, 1-1024, All 1-65535 or Custom, such as 22,80,8000-8100. Raise Timeout for slow paths.'),
    ('Read detail.','Service cards show open ports and banners. TLS cards flag expired certificates; RAW lists scan fields, banners and certificate details.'),
    ('Interpret the totals.','Closed means actively refused; filtered means no reply. A full LAN scan typically takes 1-3 minutes.')])
    end()

def pg_capture_packets_to_usb():
    page('04 / How to use','Capture packets to USB','Keep a portable .pcap and review a summary directly on the touchscreen.')
    module('Select, filter and record','14-packet-capture.png',[
    ('Insert a USB drive.','Use FAT32, exFAT, ext4 or NTFS. The USB chip selects the destination; captures are written directly to USB, never the SD card.'),
    ('Choose traffic.','Select an interface or any. Leave Filter blank for all traffic, or enter port 53, host 10.0.0.5 or not port 22.'),
    ('Record.','The filter is checked first. Record to USB starts graphical counters. View switches to live decoded packets. Recording continues in either view.')])
    module('Stop and review the results','15-packet-capture-results.png',[
    ('Press Stop.','The file is synced and the results open automatically. Large files show analysis progress.'),
    ('Review the evidence.','Page through protocol bars, top talkers, conversations, services and DNS cards. RAW decodes the first 1,000 packets; the complete PCAP remains on USB.'),
    ('Check warnings.','Broadcast-heavy traffic, TCP resets and possible SYN scans/floods are indicators to investigate. Analysis summarises the first 300,000 packets.')],y=370)
    note('Capture visibility','To observe other devices\' unicast traffic, configure a switch SPAN/mirror session with the Pi port as destination. Without mirroring, the view is mainly the Pi\'s own traffic and broadcasts/multicasts reaching it.',100);end()

def pg_keep_and_reopen_captures():
    page('04 / How to use','Keep and reopen captures','Reopen previous recordings, then remove the drive safely.')
    module('Files and safe USB removal','15b-packet-capture-files.png',[
    ('Reopen a capture.','Files lists recordings newest first. Tap a file to view its results again; copy the .pcap to a computer for Wireshark.'),
    ('Know the path.','Files live in netmon-captures/ on the drive, named capture-&lt;date&gt;-&lt;time&gt;-&lt;iface&gt;.pcap.'),
    ('Eject before removal.','Use Eject. Leaving Capture also ejects drives that PiNetMon mounted.')])
    note('Recording limits','The default per-file cap is 1 GB (capture_max_mb: 1024); FAT32 caps are limited to 4 GB. Less than 64 MB free prevents starting. Check reported kernel drops after heavy captures, particularly on Pi 3B.',100);end()

def pg_survey_and_connect_to_wi_fi():
    page('04 / How to use','Survey and connect to Wi-Fi','Inspect nearby networks, then choose whether tools should use the wireless link.')
    module('Scan and choose a network','17-wifi.png',[
    ('Enable the radio.','Set the correct Wi-Fi country in Settings. If Radio is off, Enable applies that country and unblocks the radio.'),
    ('Scan.','Rows show SSID, security, channels, bands, advertised generation and AP count. Hidden joins an unadvertised SSID.'),
    ('Connect.','Tap the network and enter its password. Open and WPA/WPA2/WPA3-Personal are supported; Enterprise networks cannot be joined in the touch UI.')])
    module('Inspect access points and link health','18-wifi-network.png',[
    ('Review each BSSID.','See vendor, signal, channel, band, width and generation. Client count and utilisation appear if the AP reports them.'),
    ('Inspect the live link.','Check TX/RX rate, retries, failures and signal. High retry counts can accompany interference or weak signal.'),
    ('Use for tests.','This selects Wi-Fi for the tools. Auto continues to prefer wired links. Forget removes saved connection details.')],y=370)
    note('Radio capability','Pi 3B onboard: Wi-Fi 4, 2.4 GHz. Pi 4 onboard: Wi-Fi 5, 2.4/5 GHz. Wider-band surveys require an appropriate USB adapter. NetworkManager saves connections and reconnects at boot.',100);end()

def pg_compare_wi_fi_channels():
    page('04 / How to use','Compare Wi-Fi channels','The analyser shows which access points occupy each part of a band.')
    module('Read the channel analyser','19-wifi-channels.png',[
    ('Open Channels.','Curves represent access points. Their height reflects signal; their width reflects occupied bandwidth.'),
    ('Compare overlap.','The count beneath a channel shows how many APs use it. For a typical 2.4 GHz plan, compare channels 1, 6 and 11.'),
    ('Change bands.','The band chip cycles 2.4, 5 and 6 GHz. Interpret signal and occupancy together when surveying a location.')])
    module('Survey 6 GHz with suitable hardware','19b-wifi-channels-6ghz.png',[
    ('Check the adapter.','6 GHz needs a compatible Wi-Fi 6E or 7 USB adapter. The capability display is based on iw phy.'),
    ('Check country settings.','A supported band can still be blocked by the configured regulatory country. Set the correct country in Settings.'),
    ('Read support messages.','The chart explains unavailable bands. 6 GHz uses WPA3 or Enhanced Open (OWE), depending on the network.')],y=370)
    note('Adapter setup','The README identifies MediaTek MT7921AU-based adapters as a supported option and suggests firmware-mediatek if not detected. Actual availability depends on the OS, driver, firmware and configured country.',100);end()

def pg_map_wi_fi_coverage():
    page('04 / How to use','Map Wi-Fi coverage','Take a reading at each spot, then view the heat map on any computer.')
    module('Record a reading at each spot','49-heatmap-survey-grid.png',[
    ('Set up.','Wi-Fi > Heat map. Name the survey, optionally enter a grid such as 4x6, and choose the walk order, scans per point, adapter and where to save. Setup warns if the adapter cannot scan some 5 GHz channels the country permits. The Pi onboard radio misses 149-165, so use a USB adapter for those.'),
    ('Record.','Stand at the highlighted cell, or tap the cell you are in, and press Record. Every network heard is scanned and averaged. Without a grid, points are simply numbered in walk order.'),
    ('Correct and save.','Undo last removes a reading; recording a cell again replaces it. Save & export writes the survey; saving again updates the same file.')])
    note('Positions come from you','The unit cannot tell where it is. Use the grid on the unit, or numbered points that heatmap.html places in walk order. Drag a point there if one was taken in the wrong spot.',100);end()

def pg_read_the_heat_map():
    page('04 / How to use','Read the heat map','heatmap.html runs offline in any browser; nothing is uploaded.')
    module('Lay the survey over a floor plan','51-heatmap-viewer.png',[
    ('Grid and area.','Set rows, columns and the area in metres. Add a PNG or JPG floor plan; the depth follows its proportions.'),
    ('Choose the network.','Map the strongest signal from any network, one network name, one access point (every SSID and radio it broadcasts), one BSSID, or one band.'),
    ('Raw data and export.','The page names the adapter, its MAC and any channels it could not scan. The table lists every point and network heard. Save PDF report gives the map, summary and all readings in one A4 PDF; PNG and CSV are also available.')],caption='heatmap.html with the example survey in docs/heatmap-example')
    note('Reading the colours','Green is -67 dBm or better (the usual target for voice and video); red is below -80 dBm. Between points the heat is estimated, so take readings where people work.',100);end()

def pg_discover_bluetooth_devices():
    page('04 / How to use','Discover Bluetooth devices','Scan BLE and classic Bluetooth, decode beacons and inspect signal history.')
    module('Scan, filter and sort','20-bluetooth.png',[
    ('Open Bluetooth.','Scanning starts on entry and stops when you leave. Use Stop/Scan, Clear and filters for beacons, trackers, BLE, classic or named devices.'),
    ('Choose the adapter.','Auto prefers a USB dongle, otherwise onboard. The adapter chip or Settings can pin a specific radio.'),
    ('Read the tags.','Beacon tags are blue; recognised tracker advertisements are amber. Sort by signal, name, newest or address.')])
    module('Inspect a beacon or device','21-bluetooth-beacon.png',[
    ('Tap a row.','Review RSSI history, services and manufacturer/service data. Supported beacon formats include iBeacon, Eddystone and AltBeacon.'),
    ('Review decoded fields.','Depending on the beacon, see identifiers, calibrated power and telemetry such as battery and temperature.'),
    ('Interpret signal carefully.','Distance is a rough near/far estimate. Random rotating addresses may make one phone appear as several unnamed entries.')],y=370)
    module('Inspect a device','22-bluetooth-device.png',[
    ('Read retained details.','Review the address, classification, advertised services and signal history. The screen shows what the device broadcasts, not a guarantee of its identity.'),
    ('Interpret distance carefully.','Bluetooth distance is a rough signal-based estimate. Walls, antenna orientation and device power change it; it is unrelated to copper cable testing.'),
    ('Preserve discovery.','Back returns to the device list. Random rotating addresses may make a device appear under more than one entry.')],y=370)
    note('Discovery and performance','Classic devices usually need discoverable/pairing mode to appear. Pi 3B Bluetooth and Wi-Fi share radio resources; stop a long Bluetooth scan before measuring Wi-Fi throughput.',100);end()

def pg_wake_a_sleeping_device():
    page('','Wake a sleeping device','Device &gt; Wake-on-LAN sends a magic packet and can wait for the reply.')
    module('Wake-on-LAN','16-wake-on-lan.png',[
    ('Enter the target MAC.','Open Device &gt; Wake-on-LAN. Colon, hyphen and dotted formats are accepted. Choose the interface, broadcast destination and UDP 9 or 7.'),
    ('Optionally verify.','Enter an IP in Then ping to wait for the target to respond and report wake time. Recent targets support one-tap reuse.'),
    ('For another VLAN.','Use its directed broadcast address. The router must allow directed broadcasts; WoL must be enabled on the target.')])
    end()

def pg_choose_the_interface_and_ip():
    page('04 / How to use','Choose the interface and IP','Network tests use the selected adapter; Cable Test targets the Pi 4 onboard Ethernet port.')
    module('Interfaces: Auto or a specific adapter','23-interfaces.png',[
    ('Use Auto.','It prefers onboard Ethernet with link, then USB Ethernet, then connected Wi-Fi if no wired link is available.'),
    ('Pin an adapter.','Tap its row to select it explicitly. USB Ethernet may appear as eth1 or enx followed by a MAC address; lists refresh about every 2 seconds.'),
    ('Renew DHCP.','Use Renew DHCP for a fresh lease, or IP settings for a static Ethernet address.')])
    module('Apply a static address','24-ip-settings.png',[
    ('Select the port.','Choose DHCP or Static. Enter address, subnet (/24 or 255.255.255.0), optional gateway and space-separated DNS servers.'),
    ('Choose persistence.','Until reboot suits temporary site tests; permanently survives restarts. Apply checks the address and pings the gateway.'),
    ('Return to DHCP.','Use DHCP removes PiNetMon static settings. The last static values are remembered per port.')],y=370)
    note('Addressing detail','With NetworkManager, static settings use a separate netmon-&lt;port&gt; profile. Older dhcpcd systems use a marked configuration block; without either manager, changes last until reboot.',100);end()

def pg_manage_the_system():
    page('04 / How to use','Manage the system','Keep interface choices, screen behaviour and system health within reach.')
    module('Settings','25-settings.png',[
    ('Set preferences.','Set Device name for the boot graphic; blank restores the tagline. Choose interface, Wi-Fi country, Bluetooth adapter, screensaver delay and LAN iperf3 server.'),
    ('Adjust the display.','Calibrate touch or Rotate screen. Rotation restarts the app and prompts for calibration.'),
    ('Restart or power off.','Restart app reloads PiNetMon. Reboot and Shut down require a second tap within 3 seconds to confirm.')])
    module('System info','26-system-info.png',[
    ('Inspect the platform.','Review Pi model, OS, kernel, uptime, memory, disk, interface state and Bluetooth adapters.'),
    ('Check power and heat.','CPU temperature turns amber above 70 C. Under-voltage or throttling warnings can explain unstable behaviour.'),
    ('Check application details.','Review the installed version, display, touch and missing tools. Cloudflare is built in; an absent Ookla CLI is optional.')],y=370)
    note('Protect the SD card','Use Settings > Shut down before disconnecting power. If the Pi reports under-voltage, check its power supply and cable before relying on diagnostic results.',100);end()

def pg_make_a_pinetmon_usb_drive():
    page('04 / How to use','Make a PiNetMon USB drive','Device > Make USB ready erases a drive and lays it out for PiNetMon.')
    module('Make USB ready','55-make-usb-ready.png',[
    ('Choose the drive.','Plug in a USB drive and tap it in the list. The drive the Pi runs from is never offered. Tap Make USB ready, then tap again within four seconds: everything on the drive is erased.'),
    ('What you get.','One exFAT partition (FAT32 if exFAT tools are missing) labelled PiNetMonUSB, readable and writable on Windows, macOS and the Pi. Labels are limited to 11 characters, so PiNetMon-USB is not possible.'),
    ('Finish.','The drive is unmounted and safe to remove when the log shows ready. A drive that Host SMB is sharing cannot be erased.')])
    code(['reportreader.html   heatmap.html   capturereader.html','AutoTest-ProfileCreator.html   README.txt',
            'PiNetMon/reports/  PiNetMon/surveys/  PiNetMon/profiles/','netmon-captures/   Share/'],205)
    end()

def pg_share_files_over_smb():
    page('04 / How to use','Share files over SMB','Device > Host SMB shares the drive Share folder with laptops on the network.')
    module('Set up and turn on','56-host-smb-setup.png',[
    ('Choose the drive and login.','Only drives labelled PiNetMonUSB are offered. Set a username (letters, digits, dot, dash, underscore) and an 8-64 character password. The password is kept in memory only.'),
    ('Choose the minimum protocol.','SMB 2.0 or newer (default) works with Windows 8 and later, macOS and Linux. SMB 3.0 or newer refuses older clients and encrypts when the client supports it. SMB1 is never offered.'),
    ('Turn on sharing.','PiNetMon mounts the drive and starts its own Samba server with its configuration and password database under /run.')])
    module('Connect from a laptop','57-host-smb-on.png',[
    ('Use the address shown.','Windows: \\\\192.168.10.37\\Share in File Explorer. macOS: Finder &gt; Go &gt; Connect to Server, smb://192.168.10.37/Share. NetBIOS browsing is off, so connect by address.'),
    ('Leave it running.','The share stays on while you use other tools. It ends when you tap Turn off sharing, or at reboot or shutdown; the drive is then unmounted and safe to remove.')],y=370)
    note('Security','Anyone on the network with the username and password can read and change files in Share. Nothing outside Share is published and guests are refused. The installer turns off the always-on Samba services so they cannot hold port 445.',100);end()

def pg_raw_evidence_1_of_6():
    gallery('RAW evidence: 1 of 6','Switching views preserves results and the running test.',[('02-port-info-raw.png', 'Port Info RAW', 'Decoded discovery fields and adapter details.'), ('13-dhcp-test-raw.png', 'DHCP RAW', 'Response log, decoded options and option bytes where retained.')],section='05 / RAW reference')

def pg_raw_evidence_2_of_6():
    gallery('RAW evidence: 2 of 6','Switching views preserves results and the running test.',[('04-ping-raw.png', 'Ping RAW', 'Original ping output; graph and packet statistics remain in Cards.'), ('08-speed-internet-raw.png', 'Internet speed RAW', 'Engine measurements and retained command or JSON output.')],section='05 / RAW reference')

def pg_raw_evidence_3_of_6():
    gallery('RAW evidence: 3 of 6','Switching views preserves results and the running test.',[('09-speed-lan-raw.png', 'LAN speed RAW', 'Retained iperf3 or engine measurements.'), ('10-network-scan-raw.png', 'Network Scan RAW', 'Decoded discovery details; this is not a raw Ethernet byte dump.')],section='05 / RAW reference')

def pg_raw_evidence_4_of_6():
    gallery('RAW evidence: 4 of 6','Switching views preserves results and the running test.',[('12-port-scan-raw.png', 'Port Scan RAW', 'TCP results, service banners and certificate details.'), ('17-wifi-raw.png', 'Wi-Fi RAW', 'Decoded survey data plus retained scan/link command output.')],section='05 / RAW reference')

def pg_raw_evidence_5_of_6():
    gallery('RAW evidence: 5 of 6','Switching views preserves results and the running test.',[('14-packet-capture-raw.png', 'Live Capture RAW', 'Bounded decoded live listing; complete traffic stays in the PCAP.'), ('35-mtu-raw.png', 'MTU RAW', 'No-fragment probe commands and replies.')],section='05 / RAW reference')

def pg_raw_evidence_6_of_6():
    gallery('RAW evidence: 6 of 6','Switching views preserves results and the running test.',[('36-duplicate-ip-raw.png', 'Duplicate IP RAW', 'Broadcast ARP commands, responders and observation limits.'), ('37-connectivity-raw.png', 'Connectivity RAW', 'Gateway, DNS, TCP and HTTPS evidence with request errors.')],section='05 / RAW reference')

def pg_troubleshooting_and_provenance():
    page('06 / Support and reference','Troubleshooting and provenance','Use the local service log and device information to narrow down faults.')
    y=650
    for a,b,h in [
    ('Blank or wrong display','Run sudo netmon --info and journalctl -u netmon -f. Set framebuffer in /etc/netmon/config.json if auto-detection chose the wrong device; restart netmon after editing.',76),
    ('Touch or rotation','Hold anywhere for 6 seconds to recalibrate, or use Settings > Calibrate touch. For orientation, use Rotate screen or the LCD overlay rotation setting.',62),
    ('No switch information','Wait the full Port Info window. LLDP/CDP may be disabled; inspect tagged VLANs and spanning tree. Confirm the cable and active interface.',62),
    ('Wireless unavailable','For Wi-Fi, set country and tap Enable; inspect rfkill list and iw reg get. For Bluetooth, check systemctl status bluetooth and bluetoothctl list; a USB dongle may need firmware.',76),
    ('Missing USB or DHCP','Use ip link for adapters, or lsblk -o NAME,TRAN,FSTYPE,LABEL for capture drives. Unformatted or BitLocker drives are unsupported. No DHCP offer: check VLAN, relay and DHCP snooping.',76)]: y=row(a,b,y,h)
    y=bodyblock('Configuration and removal','Advanced settings are saved in <b>/etc/netmon/config.json</b>. Examples include interface, wifi_country, framebuffer, rotation, port_listen_seconds and capture_max_mb. Remove the application with <b>sudo ./uninstall.sh</b> from the supplied project folder.',y-10)
    label('DOCUMENT BASIS',42,y,NAVY,11)
    p('Prepared from the current <b>README.md</b>, <b>docs/SCREENSHOTS.md</b> and application source, with screenshots regenerated at the PocketTerm35 specification (640 x 480, 1.33x scale), including all current menu and result modes. The visible app is PiNetMon; backend netmon process, service, command and configuration names remain unchanged. Screenshot names, addresses and results are fictional sample data; this guide does not certify physical hardware testing.',42,y-14,511,9.4,INK,13)
    p('Optional Ookla CLI: <link href="https://www.speedtest.net/apps/cli" color="#007E87">speedtest.net/apps/cli</link>.<br/>Edition '+EDITION+' | '+PREPARED,42,100,511,8.8,GREY,12)
    end()


def pg_check_meraki_cloud_connectivity():
    page('04 / How to use','Check Meraki cloud connectivity','Cloud &gt; Meraki Cloud tests what a Meraki device on this port needs.')
    module('Meraki Cloud','60-meraki-cloud.png',[
    ('Run it as is.','DNS and TLS to dashboard.meraki.com and api.meraki.com, the backup cloud ports TCP 443, 80, 7734 and 7752, NTP to pool.ntp.org and the NAT type AutoVPN will see. For an exact port test, enter a cloud address from the dashboard\'s Help &gt; Firewall info.'),
    ('Read the ports.','Open passes. Refused is amber: the host or a rejecting firewall reset it. No answer is red: the firewall drops it.'),
    ('AutoVPN.','Unfriendly means the public port changes per destination, which Meraki reports as NAT unfriendly; fix it with 1:1 NAT or a fixed source port upstream.')])
    note('UDP 7351','The main device tunnel uses UDP 7351, which cannot be confirmed from a non-Meraki device. A device whose status says it is using the backup cloud connection has 7351 blocked.',100);end()

def pg_find_proxies_portals_and_inspection():
    page('04 / How to use','Find proxies, portals and inspection','Cloud &gt; Proxy / Captive looks for anything between the port and the internet.')
    module('Proxy / Captive','61-proxy-captive.png',[
    ('Captive portals.','The Google and Microsoft connectivity-check URLs are fetched without following redirects. A redirect or a different page means a sign-in portal is in the way.'),
    ('Proxies.','Proxy headers, HTTP leaving by a different public address than HTTPS, and WPAD entries in DNS are reported with the proxy they name.'),
    ('TLS inspection.','Certificates for Google, Microsoft, Cloudflare, GitHub and Wikipedia (plus a site you enter) must come from a public CA. A firewall\'s own CA is named, even when IT has deployed it as trusted.')])
    note('Why it matters','Inspection and proxies break apps that pin certificates or need direct paths: Teams media, Meraki devices, update services. Verdicts lead the results.',100);end()

def pg_test_outbound_firewall_rules():
    page('04 / How to use','Test outbound firewall rules','Cloud &gt; Egress Ports shows which outbound TCP ports the firewall allows.')
    module('Egress Ports','62-egress-ports.png',[
    ('Run it as is.','25 common ports are tried against portquiz.net, which answers on every port, 16 at a time.'),
    ('Choose ports or a server.','Enter a list or ranges (22,443,8000-8010), or a host and ports for your own server (vpn.example.com 443,1194). Up to 128 ports.'),
    ('Read each port.','Open; blocked by reset (the firewall rejects); blocked with no answer (it drops); or intercepted, when something other than the test server answered.')])
    note('Scope','TCP only. Port 25 is often intercepted or blocked by the ISP rather than the site firewall.',100);end()

def pg_find_a_device_switch_port():
    page('04 / How to use','Find which switch port a device is on','Discover &gt; SNMP reads a switch and searches its MAC tables.')
    module('SNMP','63-snmp.png',[
    ('Point it at a switch.','Enter its address (blank uses the gateway) and tap Community for the read community. SNMP v1 and v2c are supported, read-only; v3 is not.'),
    ('Read the device.','Name, vendor, description, uptime, location and contact, then how many interfaces are up. RAW lists every interface with its state, speed and description.'),
    ('Find the port.','Blank Find looks for this Pi; or enter a MAC or an IP. The VLAN-aware and standard bridge tables are read, plus Cisco IOS per-VLAN tables. A port with more than four MACs is flagged as a likely uplink.')])
    note('Next switch down','When the answer is an uplink, run SNMP again against the switch on the other end of that port.',100);end()


OUTLINE = [
    ('01 / Overview', [pg_built_for_the_network_edge, pg_one_toolkit_twenty_six_tools]),
    ('02 / Installation', [pg_prepare_the_pi_and_display, pg_install_calibrate_and_verify, pg_install_from_github, pg_choose_python_or_native, pg_choose_ethernet_driver_support, pg_update_pinetmon, pg_install_on_a_pocketterm35]),
    ('03 / Using PiNetMon', [pg_navigate_link_and_tests, pg_navigate_cloud_and_discover, pg_connect_and_configure, pg_use_the_common_controls, pg_read_every_result, pg_open_complete_result_details, pg_choose_the_view_for_the_question, pg_choose_the_viewing_layout, pg_touch_orientation_and_idle_mode, pg_startup_reboot_and_shutdown, pg_pocketterm35_keyboard_and_d_pad, pg_pocketterm35_battery_and_power]),
    ('04 / Link tools', [pg_run_a_repeatable_outlet_test, pg_interpret_autotest_evidence, pg_test_a_chosen_wi_fi_network, pg_take_the_reports_with_you, pg_build_autotest_profiles_on_a_laptop, pg_import_a_profile_from_usb, pg_identify_the_switch_connection, pg_identify_the_connected_port, pg_test_the_pi_4_copper_pairs, pg_inspect_cable_test_evidence, pg_inspect_dhcp_offers, pg_look_for_address_conflicts, pg_check_connectivity_step_by_step]),
    ('05 / Tests tools', [pg_test_reachability_and_routing, pg_enlarge_the_ping_history, pg_query_and_compare_dns, pg_measure_throughput, pg_check_packet_size_limits, pg_test_firewall_rules_with_port_spoof]),
    ('06 / Cloud tools', [pg_check_microsoft_365_and_teams, pg_find_out_what_nat_the_site_is_behind, pg_check_time_sources, pg_check_meraki_cloud_connectivity, pg_find_proxies_portals_and_inspection, pg_test_outbound_firewall_rules]),
    ('07 / Discover tools', [pg_discover_devices_on_a_subnet, pg_find_listening_services, pg_capture_packets_to_usb, pg_keep_and_reopen_captures, pg_survey_and_connect_to_wi_fi, pg_compare_wi_fi_channels, pg_map_wi_fi_coverage, pg_read_the_heat_map, pg_discover_bluetooth_devices, pg_find_a_device_switch_port]),
    ('08 / Device tools', [pg_wake_a_sleeping_device, pg_choose_the_interface_and_ip, pg_manage_the_system, pg_make_a_pinetmon_usb_drive, pg_share_files_over_smb]),
    ('09 / Reference', [pg_raw_evidence_1_of_6, pg_raw_evidence_2_of_6, pg_raw_evidence_3_of_6, pg_raw_evidence_4_of_6, pg_raw_evidence_5_of_6, pg_raw_evidence_6_of_6, pg_troubleshooting_and_provenance]),
]

SECTION_ROW, ENTRY_ROW, CONTENTS_FLOOR = 23, 14.5, 66


def contents(numbers):
    """Contents pages: each menu tab or part, then its pages, with clickable page numbers.
    Sections are never split across contents pages."""
    global SECTION
    SECTION = 'Contents'
    sections = []
    for section, title, number in numbers:
        if not sections or sections[-1][0] != section:
            sections.append((section, number, []))
        sections[-1][2].append((title, number))
    pages, y = [[]], 660
    for section in sections:
        height = SECTION_ROW + ENTRY_ROW * len(section[2])
        if y - height < CONTENTS_FLOOR and pages[-1]:
            pages.append([]); y = 672
        pages[-1].append(section); y -= height
    for n, chunk in enumerate(pages):
        page('Contents', 'Contents' if n == 0 else 'Contents (continued)',
             'Grouped by menu tab, then by tool. Select a line to jump to it; the PDF bookmarks follow the same order.'
             if n == 0 else '')
        y = 660 if n == 0 else 672
        for section, first, entries in chunk:
            y -= 6
            number_label, name = section.split(' / ')
            label(number_label + '  ' + name.upper(), 42, y, TEAL, 9.5)
            c.setStrokeColor(LINE); c.line(42, y - 4, W - 42, y - 4)
            if first:
                c.linkRect('', f'page{first}', (42, y - 4, W - 42, y + 10), relative=0, thickness=0)
            y -= SECTION_ROW - 6
            for text, number in entries:
                c.setFont('Body', 10); c.setFillColor(INK); c.drawString(54, y, text)
                dots_from, dots_to = 54 + pdfmetrics.stringWidth(text, 'Body', 10) + 6, W - 42 - 22
                if dots_to > dots_from:
                    c.setFillColor(LINE); c.drawString(dots_from, y, '.' * int((dots_to - dots_from) / 2.8))
                c.setFillColor(INK); c.setFont('Bold', 10); c.drawRightString(W - 42, y, f'{number:02d}')
                if number:
                    c.linkRect('', f'page{number}', (54, y - 3, W - 42, y + 10), relative=0, thickness=0)
                y -= ENTRY_ROW
        end()
    return len(pages)


def build(target, numbers):
    """One pass. numbers = the contents entries from the previous pass ([] the first time)."""
    global c, page_no, page_context, SECTION, TOC
    c = canvas.Canvas(target, pagesize=(W, H))
    c.setTitle('PiNetMon | Installation and User Guide')
    c.setAuthor('PiNetMon')
    c.setSubject('Requirements, features, installation and touchscreen operation for Raspberry Pi 3 and 4, and the Waveshare PocketTerm35')
    page_no, page_context, TOC = 0, None, []
    pg_cover()
    c.bookmarkPage('contents'); c.addOutlineEntry('Contents', 'contents', 0)
    contents(numbers or [(s, '-', 0) for s, pages in OUTLINE for _ in pages])   # same rows, so same page count
    for section, pages in OUTLINE:
        SECTION = section
        for draw in pages:
            draw()
    c.save()
    return list(TOC)


# Two passes: the first finds every page number, the second prints them on the contents page.
import io
first = build(io.BytesIO(), [])
probe = build(io.BytesIO(), first)
assert [n for *_, n in probe] == [n for *_, n in first], 'contents changed the page count'
final = build(str(OUT), first)

print(OUT)
print(f'{page_no} pages created')
