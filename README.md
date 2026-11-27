# PiNetMon

**A touchscreen network diagnostics toolkit for Raspberry Pi.**

PiNetMon turns a Raspberry Pi and a 3.5-inch touchscreen into a portable field tool for
switch-port identification, connectivity checks, scans, packet capture, wireless surveys
and experimental copper-cable diagnostics. It starts at boot, runs without a desktop,
and draws directly to the LCD framebuffer.

**Version 1.0** · **Raspberry Pi 3 minimum** · **Raspberry Pi 4 recommended**

[Installation](#installation) · [User guide](#navigation-and-controls) ·
[PDF guide](PiNetMon-Installation-and-User-Guide.pdf) ·
[Screen gallery](docs/SCREENSHOTS.md) · [Release history](CHANGELOG.md)

![PiNetMon Link tab in landscape, using the pastel magenta theme](docs/screenshots/01-menu.png)

> **Cable Test is experimental and uses only the Raspberry Pi 4 internal Ethernet port.**
> It does not work through USB Ethernet adapters or the Pi 3 Ethernet port. Hardware
> measurements still need validation against known cables.

All screenshots contain **simulated names, addresses, measurements and faults**. They
show the interface and available modes, rather than evidence of hardware accuracy.

## Contents

- [Hardware and requirements](#hardware-and-requirements)
- [Tools at a glance](#tools-at-a-glance)
- [Installation](#installation)
- [Navigation and controls](#navigation-and-controls)
- [Menu tabs](#menu-tabs)
- [Cable Test](#cable-test)
- [Graphical and RAW views](#graphical-and-raw-views)
- [Paged results and full text](#paged-results-and-full-text)
- [Portrait layout](#portrait-layout)
- [Boot and power screens](#boot-and-power-screens)
- [Console ownership and maintenance](#console-ownership-and-maintenance)
- [Configuration](#configuration)
- [Troubleshooting](#troubleshooting)
- [Development and documentation](#development-and-documentation)
- [Third-party acknowledgements](#third-party-acknowledgements)

## Hardware and requirements

| Component | Requirement |
|---|---|
| **Minimum platform** | Raspberry Pi 3. Expect hardware-dependent features, including Cable Test, to be unavailable. |
| **Recommended platform** | Raspberry Pi 4. Cable Test is restricted to its internal Broadcom Ethernet port. |
| **Display and touch** | A supported 3.5-inch SPI touchscreen, such as Waveshare 3.5 (A) / ILI9486 with XPT2046 touch; 320 × 480 native pixels. Other controllers need their matching driver/overlay. |
| **Operating system** | Raspberry Pi OS Lite, Bookworm or Trixie, 32- or 64-bit. No desktop is required. |
| **Installation essentials** | MicroSD card, suitable Pi power supply, Ethernet cable and a computer for flashing/transferring files. Internet access is needed to install dependencies. |
| **Optional adapters** | USB Ethernet, Wi-Fi and Bluetooth for additional interfaces or radio capabilities. USB Ethernet does not enable Cable Test. |
| **Packet capture** | USB storage with a supported filesystem. A switch mirror/SPAN port is needed to observe other devices' traffic. |
| **LAN throughput testing** | An iperf3 server on a wired PC/NAS, or another machine running an iperf3 client against the Pi. |

New installations use **480 × 320 landscape**, compact controls and paged results.
Saved portrait layouts and explicit rotation angles are preserved. Changing orientation
in Settings restarts the app and prompts for touch calibration.

The visible product is **PiNetMon**. Backend names remain `netmon`, including the command,
service, Python package, `/opt/netmon` installation and `/etc/netmon` configuration.

## Tools at a glance

| Tab | Tool | Purpose |
|---|---|---|
| Link · pastel magenta | [Port Info](#port-info) | Switch, port, VLAN, PoE and link details; [Blink](#blink-port) helps locate the activity LED. |
| Link | [Cable Test](#cable-test) | Experimental four-pair Broadcom diagnostics and reflection-distance estimates on the Pi 4 internal port. |
| Link | [DHCP Test](#dhcp-test) | Inspect offers, compare servers and optionally complete DORA. |
| Link | [Duplicate IP](#duplicate-ip) | Observe ARP responders for possible local IPv4 conflicts. |
| Link | [Connectivity](#connectivity) | Check gateway, DNS, TCP 443 and HTTPS in stages. |
| Tests · pastel orange | [Ping](#ping) | Latency, packet loss and RTT history. |
| Tests | [Traceroute](#traceroute) | ICMP, UDP or TCP path tracing. |
| Tests | [DNS Lookup](#dns-lookup) | Query record types, compare resolvers and inspect DNS-over-HTTPS evidence. |
| Tests | [Speed Test](#speed-test) | Internet throughput and LAN iperf3 client/server modes. |
| Tests | [MTU / Path MTU](#mtu-and-path-mtu) | IPv4 no-fragment probes up to the local interface MTU. |
| Discover · pastel cyan | [Network Scan](#network-scan) | Device discovery, names, vendors and service hints. |
| Discover | [Port Scan](#port-scan) | TCP services, banners and TLS certificate details. |
| Discover | [Capture](#packet-capture) | Capture to USB and inspect saved traffic. |
| Discover | [Wake-on-LAN](#wake-on-lan) | Send magic packets and optionally wait for the host to answer. |
| Discover | [Wi-Fi](#wi-fi) | Survey, channel analysis, connection management and link statistics. |
| Discover | [Bluetooth](#bluetooth) | BLE/classic discovery, beacon decoding and signal history. |
| Device · pastel green | [Interfaces](#interfaces-and-ip-settings) | Select adapters and configure DHCP or static addressing. |
| Device | [Settings](#settings-and-system-info) | Display, calibration, preferences, system information and power. |

## Installation

### Prepare the operating system and touchscreen

**Minimum: Raspberry Pi 3. Recommended: Raspberry Pi 4.** Hardware-dependent features,
including Cable Test, are unavailable on the Pi 3. Experimental Cable Test requires the
Pi 4 internal (onboard) Ethernet port; USB Ethernet adapters cannot use this backend.

1. Flash **Raspberry Pi OS Lite** (Bookworm or Trixie, 32- or 64-bit) with Raspberry Pi Imager.
   Set hostname, user and SSH in the Imager settings.
2. Get the LCD working as a framebuffer. Most 3.5" 320×480 resistive cases use an
   **ILI9486 display + XPT2046 touch** (sold as "Waveshare 3.5 (A)", "MPI3501", "LCD35"), which
   works with the kernel's built-in `piscreen` overlay. Either run the installer with
   `--piscreen`, or add this to `/boot/firmware/config.txt` yourself and reboot:

   ```
   dtparam=spi=on
   dtoverlay=piscreen,speed=16000000,rotate=0
   ```

   If your case uses a different controller, use the overlay its vendor supplies, but **don't
   run the vendor's `LCD-show` script**: it installs a desktop and changes things PiNetMon doesn't need.
   Check with `ls /dev/fb*` — the LCD normally appears as `/dev/fb1` (or `/dev/fb0` if HDMI is off).

### Install the application

New installs default to **landscape (480 × 320)** with compact controls and paged results.
`rotation: "landscape"` chooses the right quarter turn from the native panel dimensions.
Saved portrait or explicit-angle choices are preserved. Settings → Rotate screen changes
the orientation and asks you to recalibrate touch. Both orientations support every menu tab.
The `--piscreen` option retains the panel's native overlay; the app handles orientation.

Copy the complete project folder to the Pi, then run the installer from that folder.
The example below calls the folder `netmon`; adjust that name and replace `<user>` / `<pi-ip>` with your login and Pi address. The folder name does not change app branding or services.

```bash
scp -r netmon <user>@<pi-ip>:
ssh <user>@<pi-ip>
cd netmon
sudo ./install.sh            # or: sudo ./install.sh --piscreen
```

This installs the dependencies (`python3-pygame python3-numpy python3-evdev iperf3 dnsutils
traceroute lldpd ethtool iw bluez python3-dbus tcpdump iputils-arping curl ca-certificates ieee-data ...`), copies the app to `/opt/netmon`, and enables the
`netmon` systemd service so it starts on every boot.

On first start you'll see **5 crosshairs**: tap each one precisely (a stylus helps). That
calibration handles swapped or inverted touch axes automatically.

### Standard and Extended Ethernet drivers

The installer asks for **Standard** (normal OS Ethernet support) or **Extended** Ethernet
support. Enter 1 or 2; Enter chooses Standard. For unattended installs choose explicitly:

```bash
sudo ./install.sh --piscreen --drivers standard
sudo ./install.sh --piscreen --drivers extended
```

Without a terminal and without `--drivers`, Standard is selected and reported. Extended
installs available distribution firmware and an exact running-kernel extra-modules package
where one exists, loads the modules listed below, and persists successfully loaded modules in
`/etc/modules-load.d/netmon-ethernet.conf`. Missing modules are reported; the installer does
not replace active NIC drivers or download vendor/DKMS code. A kernel/package upgrade and
reboot may be needed for support absent from the running kernel.

| Chipset family | Typical speed | Linux module / mode |
|---|---|---|
| ASIX AX88772/A/B; AX88178 | 10/100; 1 GbE | `asix` |
| ASIX AX88179 / AX88178A | 1 GbE | `ax88179_178a` |
| ASIX AX88179A/B | 1 GbE | Revision/kernel dependent; `ax88179_178a` or CDC mode where supported |
| Realtek RTL8152 / RTL8153 / RTL8156/B/BG | 10/100; 1 GbE; 2.5 GbE | `r8152`; `firmware-realtek` where available |
| Aquantia/Marvell AQC111U | 5 GbE | `aqc111` |
| Microchip/SMSC LAN75xx | 1 GbE | `smsc75xx` |
| Microchip LAN78xx | 1 GbE | `lan78xx` |
| Microchip/SMSC LAN95xx | 10/100 | `smsc95xx` |
| CDC Ethernet / NCM / MBIM | Varies | `cdc_ether` / `cdc_ncm` / `cdc_mbim` |

LAN75xx uses `smsc75xx`, while LAN78xx uses `lan78xx`; see the
[Linux USB network driver definitions](https://github.com/torvalds/linux/blob/master/drivers/net/usb/Kconfig).
CDC MBIM is normally a modem transport; this installs driver support, not cellular service.
Driver coverage does not imply full line rate on the Pi's USB bus.
Choosing Standard later removes only PiNetMon's managed preload list and does not unload
working interfaces. Normal kernel hotplug detection remains available in either profile.

## Navigation and controls

Every screen shares the same layout:

- **Header (top bar):** **‹ Back** on the left, the screen title in the middle, and the
  **network status** on the right, e.g. `A:eth0 192.168.10.37`:
  - `A:` means the interface is chosen automatically (Auto mode).
  - `eth0` is the selected network-test interface; Cable Test targets the Pi 4 onboard port separately.
  - Link speed and duplex are available in Port Info and Interfaces.
  - Then the Pi's IP address.
  - The dot is **green** with an IP, **amber** with link but no IP, and **red** with no link.
  - **Tap the status** on any screen to jump to the interface picker.
- **Field buttons** (dark boxes, e.g. a target host) open the on-screen keyboard.
- **Chips** (outlined buttons, e.g. `Type MX ▸`) cycle through options each time you tap them.
- Enabled controls have bright outlines; coloured main-menu buttons use a brighter shade of
  their own colour. Disabled controls keep a subdued outline.
- **Teal primary button** (▶ Start / Scan / Query) starts the tool. It turns into a red
  **■ Stop** while the tool is running.
- **Result cards and RAW:** use Previous / Next to jump between pages without continuous redraws. Native device lists and some plain logs still support dragging.
- **Clipped text:** tap a label/value ending in an ellipsis to open its full text. Close preserves the test and page; Edit/Open/Details accesses the original action.
- **Hold anywhere for 6 seconds** to recalibrate the touchscreen.

---

## Menu tabs

Eighteen tools are grouped into four fixed pages. Tap **Link** (pastel magenta),
**Tests** (pastel orange), **Discover** (pastel cyan) or **Device** (pastel green).
Every tab fits on one screen. Tap a tool tile to open it; Back returns to the same tab.

![Tests tab](docs/screenshots/01b-menu-tests.png)
![Discover tab](docs/screenshots/01c-menu-discover.png)
![Device tab](docs/screenshots/01d-menu-device.png)

---

## Port Info

![Port Info: listening](docs/screenshots/02-port-info.png)

Opens straight away and listens passively to what the switch sends down the cable.

- **Status line:** `Listening 23/65s`, plus ticks for the protocols already heard: **LLDP**
  (standard), **CDP** (Cisco) and **STP** (spanning tree). Switches usually announce every
  30–60 s, hence the 65 s default; the **65s** chip changes it (35/125/300 s).
- **Result cards**, the answer at a glance:
  - **Switch:** name and management IP (`ACCESS-SW01 (192.168.1.2)`).
  - **Port:** switch port and its description (`Gi1/0/24 (Floor 2 - Desk 14)`).
  - **VLAN:** data VLAN and name (`10 DATA`), plus the **voice VLAN** (`Voice 20`).
  - **Link:** the Pi's speed/duplex, what the switch reports (`switch 100/Full`), and the
    **PoE** budget the switch allocated (`PoE 15.4 W`).
- **Pages and RAW:** page through every received field, grouped by source (LLDP, CDP…). Tap a card for its full details; tap clipped text for the full-text popup.
- **↻ Rescan** starts listening again.
- **Blink** opens a timed traffic pulse to help identify the switch activity LED (see [Blink Port](#blink-port)).

![Port Info: VLAN and spanning-tree detail](docs/screenshots/03-port-info-detail.png)

Later result pages and RAW evidence include:

- **VLANs observed on wire:** any 802.1Q-tagged frames seen. If tagged VLANs appear, the port
  is a **trunk** rather than an access port. Also shows frame counts and how many devices
  (MACs) were seen.
- **Spanning tree:** protocol (STP/RSTP/PVST+), VLAN, **root bridge**, path cost and this
  port's role. On Cisco PVST+ this reveals the VLAN even when LLDP and CDP are switched off.
- Further sections cover **Link** (speed, duplex, auto-negotiation, what the switch
  advertises), **Counters** (errors, CRC errors, link flaps), **IP**, the full **DHCP** lease
  and **Internet**/public IP.
- If seen, also **DTP** (port is negotiating a trunk: a security concern), **LACP**,
  **VTP** and **802.1X**.

---

## Ping

![Ping](docs/screenshots/04-ping.png)

- **Target field:** tap to type a host or IP. The chips below are quick presets: **GW** (the
  default gateway), `1.1.1.1`, `8.8.8.8` and `google.com`. **Count** cycles between continuous
  (∞) and 5, 20 or 100 pings.
- **Stats panel:** sent/received and **loss %** (green 0 %, amber under 5 %, red above), plus
  last / average / min / max round-trip time.
- **Graph:** one bar per reply, height = latency. **Red bars are lost packets**, so bursts of
  loss stand out immediately.
- **View:** Graphical shows packet/loss and latency cards alongside the RTT graph. RAW shows
  the original ping output. The ping job continues while you switch views.

---

## Traceroute

![Traceroute](docs/screenshots/05-traceroute.png)

Shows every router (hop) between the Pi and the target.

- **Proto** chip: **ICMP** (default, gets through most firewalls), **UDP** or **TCP**.
- **Names** chip: resolve each hop's hostname (slower) or show IPs only.
- Hops are coloured by latency: **green** under 30 ms, white under 120 ms, **amber** above.
  `* * *` (red) means that router didn't reply. That's normal for some routers, as long as
  later hops still answer.

---

## DNS Lookup

![DNS Lookup](docs/screenshots/06-dns.png)

- **Type** chip: A, AAAA, MX, TXT, NS, CNAME, SOA, SRV, PTR, ANY. Typing an IP address
  automatically does a reverse (PTR) lookup.
- **Server** chip: the Pi's normal DNS, 1.1.1.1, 8.8.8.8, 9.9.9.9, the gateway,
  **DoH (HTTPS)**, or **Compare all**.
- **View** chip: switch between answer/comparison cards and retained dig output or DoH JSON.
  Switching views does not rerun the query.
- **Result:** status (`NOERROR` green; `NXDOMAIN` and failures amber), the server that answered,
  query time, then each record. For MX: priority + mail server (lower = preferred). The dim
  line under each record shows its name and TTL.

![DNS Lookup: Compare all with interception detected](docs/screenshots/07-dns-compare.png)

**Compare all** asks every server the same question and times each one. The last row is
**public DNS fetched over HTTPS** (DoH), used as a comparison reference that avoids ordinary port-53 redirection:

- `✗ … NOERROR (empty)` = the server says the name exists but returned no records.
- When servers **disagree with public DNS**, PiNetMon reports possible explanations:
  - **DNS interception** (shown here): a query to a reserved test address unexpectedly received a DNS answer. This suggests a firewall or DNS filter may be redirecting port-53 traffic; selecting a public DNS IP may still reach that interceptor.
  - **Split-horizon:** no interception, but the server has its own internal copy of the zone,
    typically Active Directory DNS using the same name as the public domain.

---

## Speed Test

![Speed Test: Internet](docs/screenshots/08-speed-internet.png)

- **Mode tabs:** **Internet**, **LAN iperf3**, **Be server**.
- **Internet:** the built-in Cloudflare test (no account needed), or the Ookla CLI if it's
  installed; tap the **Engine** field to switch.
- **Result cards:** latency/jitter, download, upload and test status. The active phase updates its live value. Landscape uses a compact two-column layout; portrait retains the taller layout.
- **Hardware limits:** a Pi 3B onboard port can approach 94 Mbps, while a gigabit path can approach 940 Mbps. USB 2.0 can constrain faster adapters. These are approximate practical limits, not guaranteed test results.
- Cloudflare is built in. The optional [Ookla CLI](https://www.speedtest.net/apps/cli) is detected when installed; its absence is not a missing required dependency.

![Speed Test: LAN iperf3](docs/screenshots/09-speed-lan.png)

- **LAN iperf3:** run `iperf3 -s` on a wired PC/NAS, then enter its address in the tool. Download runs first, then upload. A custom `host:port` is accepted.
- **Be server:** the Pi listens and another machine runs `iperf3 -c <pi-ip>`.
- Use the View control to read retained engine measurements or iperf3 output without repeating the test.

---

## Network Scan

![Network Scan](docs/screenshots/10-network-scan.png)

Finds every device on the subnet.

- **Target:** `Auto` = the subnet of the interface in use. Tap it to enter a CIDR
  (`10.0.0.0/24`) or a range (`10.0.0.10-50`).
- **Chips:** **My subnet** (back to Auto), **Sort** (IP / Name / Vendor / Newest) and
  **Ports on/off** (a quick check of a dozen telltale ports per host).
- **Summary:** `Done · ARP · 192.168.10.0/24 · 8 hosts · 9s`. ARP finds devices even when
  they block ping. Routed ranges fall back to a ping sweep.
- **Each row:**
  - Line 1: IP and name (from DNS, NetBIOS or mDNS).
  - Line 2: hint tags, MAC address, vendor, and the open quick-check ports.
  - Tags include `gateway` (also outlined in blue), `Windows/RDP`, `DNS server`, `printer`,
    `NAS`, `PC`, `this Pi` and `random MAC` (phones/laptops hiding their real address).

![Network Scan: host detail](docs/screenshots/11-network-scan-host.png)

Tap a host for its detail: every name source, Windows **workgroup**, MAC and vendor, response
time, what it "looks like", and which quick-check ports are open. The buttons jump straight to
**Port scan**, **Ping**, **Trace** or **Wake** (Wake-on-LAN) for that device.

---

## Port Scan

![Port Scan](docs/screenshots/12-port-scan.png)

- **Ports** chip: Common (about 100 well-known ports), 1–1024, All (1–65535) or Custom
  (e.g. `22,80,8000-8100`).
- **Timeout** chip: raise it for slow or remote links. **Banners** on/off. **GW** is a
  gateway shortcut.
- **Results:** each open port with its service name, followed by what the service says about
  itself:
  - **SSH** shows its version (`OpenSSH_9.2p1 Debian…`).
  - **Web servers** show the HTTP status and server software (`301 Moved Permanently · nginx`).
  - **TLS ports** show the certificate: TLS version, **CN**, issuer, **expiry with days left**,
    and SANs. Expired certificates are shown in red.
- At the end, counts of **closed** ports (the host actively refused) versus **filtered**
  (no reply at all). Mostly filtered = a firewall silently dropping traffic.

---

## DHCP Test

![DHCP Test: multiple responding servers](docs/screenshots/13-dhcp-test.png)

- **Interface** chip and **Server** field: leave the server blank to **broadcast** like a new
  device would; enter an IP to test one specific server (the Pi acts as a DHCP relay, which
  also works across subnets).
- **MAC** chip: **random** (default, leaves the Pi's own lease alone) or **this Pi** (to test
  a reservation).
- **Mode** chip: **Discover only** (no address taken) or **Full DORA** (leases an address,
  shows the ACK/NAK, then releases it).
- **Each OFFER** lists the offered IP, server, subnet mask, router, DNS, domain, lease and
  renewal times, NTP, and boot/TFTP options (66/67/150), plus option 43 or WPAD if present.
- **Conversation:** the Graphical view tracks DISCOVER, OFFER, REQUEST and ACK/NAK; steps
  that were not run remain grey. RAW retains full decoded replies and options.
- **Rogue check:** multiple servers are highlighted for investigation; intended redundancy
  is possible. The detailed output lists each responding server. Here a
  stray `192.168.10.254` offering `192.168.0.x` addresses is typically a home router plugged
  in by mistake.

---

## Packet Capture

![Packet Capture: recording to USB](docs/screenshots/14-packet-capture.png)

Captures are written **straight to a USB drive**, never to the SD card.

- **Interface** chip (any adapter, or `any`) and **Filter** field: blank captures everything;
  otherwise use capture syntax such as `port 53`, `host 10.0.0.5` or `not port 22`. The
  filter is checked before the capture starts.
- **USB** chip: the drive to record to, with its format and free space. Tap it to pick another
  drive if more than one is plugged in. **⏏ Eject** makes it safe to remove.
- **● Record to USB / ■ Stop** and **Files** (captures already on the drive).
- **Live line:** a blinking red dot, then packets, size, duration, packets per second and the
  space left on the drive.
- **Decoded view:** one line per packet, coloured by type: ARP amber, DNS green, ICMP blue,
  switch protocols (STP/LLDP) in a brighter blue.
- **Mirror-port tip:** a switch only sends a port its own traffic plus broadcasts. To see
  other devices, set a mirror/SPAN session on the switch with the Pi's port as the
  destination.
- **Limits:** each file stops at the size set in Settings (1 GB by default). FAT32 sticks
  can't hold files over 4 GB, so the cap is clamped there. The capture also stops cleanly if
  the drive fills up or is pulled out.

![Packet Capture: results](docs/screenshots/15-packet-capture-results.png)

When you press **■ Stop**, the file is flushed to the drive and the **results** open
automatically:

- **Header:** file name, where it is on the drive, interface and filter, then packets, size,
  duration, average throughput and packets per second.
- **Warnings** (when they apply): heavy broadcast traffic, lots of TCP resets, possible SYN
  floods, malformed packets.
- **Protocols** with bar charts, **Top talkers** (bytes sent + received), **Top
  conversations**, **Services** (by well-known port), **DNS names** queried, **ICMP** types,
  and **Layer 2** (VLAN tags seen, broadcast/multicast share, ARP requests, busiest MACs).
- Use Next for more result cards. The `.pcap` also opens in Wireshark on a PC.

![Packet Capture: files on the USB drive](docs/screenshots/15b-packet-capture-files.png)

**Files** lists the captures on the drive, newest first, with size and time. Tap one to open
its results again. Leaving the Capture screen ejects the drive if PiNetMon mounted it.

---

## Wake-on-LAN

![Wake-on-LAN](docs/screenshots/16-wake-on-lan.png)

- **MAC field:** any format works (`aa:bb:…`, `aa-bb-…`, `aabb.ccdd.eeff`).
- **Chips:** interface; destination (the subnet broadcast, `255.255.255.255`, or a custom
  address such as another VLAN's broadcast); UDP port 9 or 7.
- **Then ping** (optional): give the machine's IP and PiNetMon pings it until it answers,
  reporting how long it took to wake (`answered after 23s`).
- **Recent machines** are listed for one-tap reuse.
- The log shows the three ways the wake signal was sent: subnet broadcast, global broadcast
  and a raw Ethernet WoL frame.

---

## Wi-Fi

![Wi-Fi: networks](docs/screenshots/17-wifi.png)

- **Status card:** the connected network, signal bars and dBm, channel/band, **Wi-Fi
  generation** of the link (Wi-Fi 4/5/6/6E/7), link rate and IP. When not connected it shows
  what the adapter can do, e.g. `Adapter: Wi-Fi 6E · 2.4/5/6 GHz`.
  If the radio is blocked it shows an **Enable** button instead, which sets the Wi-Fi country
  and unblocks the radio.
- **Buttons:** ↻ Scan, Channels, Hidden… (join a network that doesn't broadcast its name),
  Disconnect.
- **Network list:** one row per network name, strongest first; the connected network is
  outlined in green. Each row shows security (WPA2/WPA3, WPA2-Ent, Open), channels, bands,
  the newest Wi-Fi generation any of its APs offers, and how many access points carry it.

![Wi-Fi: network detail](docs/screenshots/18-wifi-network.png)

Tap a network to see **every access point** broadcasting it: MAC, vendor, signal, channel,
band and width, **Wi-Fi generation**, **client count** and **channel utilisation** (where the AP reports them). For the
connected network you also get live link stats: average signal, TX rate, **retries and
failures** (high numbers mean interference or weak signal), connected time, TX power and
regulatory country. The top lines also show your adapter's capability and warn if a network
is 6 GHz-only and the adapter can't reach it. Buttons: Connect/Disconnect, Forget, **Use for tests** selects Wi-Fi for network tests; Cable Test still uses the Pi 4 internal Ethernet port.

![Wi-Fi: channel analyser](docs/screenshots/19-wifi-channels.png)

The classic Wi-Fi analyser view. Each access point is drawn as a curve over the channels it
occupies, as high as its signal; wider curves are 40 MHz networks. The `×n` under each
channel is how many APs use it. On 2.4 GHz, aim for channels **1, 6 or 11**, whichever is
least crowded. The band chip cycles **2.4 GHz → 5 GHz → 6 GHz**.

![Wi-Fi: channel analyser, 6 GHz](docs/screenshots/19b-wifi-channels-6ghz.png)

The 6 GHz view (Wi-Fi 6E/7). Networks here are usually 160 or 320 MHz wide and always use
WPA3. The Pi 3B's own radio is Wi-Fi 4 and 2.4 GHz only, so 5 GHz needs a dual-band USB
adapter and 6 GHz needs a **Wi-Fi 6E (or 7) USB adapter**. If the adapter can't do a band,
the chart says so; if 6 GHz shows as blocked, set the Wi-Fi country in Settings.

---

## Bluetooth

![Bluetooth: devices](docs/screenshots/20-bluetooth.png)

- **Buttons:** ■ Stop/▶ Scan, **Show** filter (All / Beacons / Trackers / BLE / Classic /
  Named), **Sort** (Signal / Name / Newest / Address), **Clear**.
- **Summary:** scan time and counts of devices, beacons and trackers. The **adapter** chip
  (right) switches between the onboard radio and a USB dongle.
- **Each row:** name (or `(no name)`), coloured tags, address, vendor or device type, a rough
  distance for beacons, and when it was last heard. Signal is shown on the right.
- **Tags:** beacons in **blue** (`iBeacon`, `Eddystone-URL/UID`, `AltBeacon`); **trackers in
  amber** (`Apple Find My`, `Tile tracker`, `Samsung SmartTag`); others grey (e.g.
  `Windows device`).

![Bluetooth: Eddystone beacon detail](docs/screenshots/21-bluetooth-beacon.png)

A beacon's detail screen. The top card shows live signal, rough distance and the **RSSI
history** graph. The list below decodes the beacon: here an Eddystone-UID namespace and
instance, its calibrated power, and its telemetry (**battery voltage, temperature, adverts
sent**).

![Bluetooth: phone detail](docs/screenshots/22-bluetooth-device.png)

A phone discovered over classic Bluetooth. The RSSI graph is useful for walking towards a
device to find it. Below: address type, vendor, device class (Phone) and the **services** it
offers (file transfer, audio, hands-free…).

---

## Interfaces and IP settings

![Interfaces](docs/screenshots/23-interfaces.png)

Selects the adapter for network tests. Cable Test separately locates the Pi 4 onboard Ethernet port:

- **Auto** (default, starred): any wired port with link, the onboard port first, then a USB
  adapter. The row shows which port Auto is using right now.
- One row per adapter with its type (**Onboard Ethernet**, **USB Ethernet** with the chipset
  name, **Onboard Wi-Fi**, **USB Wi-Fi**), state, speed and IP. Wi-Fi adapters also show their
  reported generation and supported bands where available. A red icon means no link.
- **IP settings…** (static IP), **↻ Renew DHCP**, **Wi-Fi…**.

![Interfaces: IP settings](docs/screenshots/24-ip-settings.png)

- **Port** chip (cycles through the Ethernet ports), then **DHCP** or **Static**.
- **Static fields:** Address, Subnet (`255.255.255.0` or `/24`), Gateway (pre-filled as the
  first address), DNS (space-separated). Mistakes are explained before anything changes,
  e.g. "gateway is not inside 10.20.30.0/24".
- **Keep** chip: **until reboot** (for a quick test on someone else's network) or
  **permanently**.
- **After Apply:** confirms the address is on the port and **pings the gateway**. The Pi's
  normal DHCP setup is never edited; switching back to DHCP removes the static settings.

---

## Settings and System info

![Settings](docs/screenshots/25-settings.png)

Each tile shows its current value underneath:

- **Interface** opens the interface picker.
- **Wi-Fi country** sets the regulatory country.
- **Bluetooth adapter:** Auto, onboard or USB.
- **Screensaver:** 5/10/30 minutes or off.
- **iperf3 server** for the LAN speed test.
- **Calibrate touch** and **Rotate screen**.
- **System info**.
- **Restart app**.
- **Reboot** and **Shut down** are red and need a second tap within 3 s to confirm. Always
  shut down here before pulling the power, to protect the SD card.

![System info](docs/screenshots/26-system-info.png)

- **Hardware and OS:** model, OS, kernel, uptime.
- **CPU temperature**, shown amber above 70 °C.
- **Power:** `OK`, or **under-voltage / throttling warnings**. Under-voltage means a weak
  power supply or cable, which causes flaky behaviour.
- **Usage:** memory and disk.
- **Every interface and Bluetooth adapter**, with state.
- **PiNetMon's own details:** display, touch device, and any missing tools.

---

## On-screen keyboard

![On-screen keyboard](docs/screenshots/27-keyboard.png)

Opens whenever you tap a field. The number row and the `.` `-` `:` `/` characters are always
on the main layer, so IPs, hostnames and MAC addresses need no layer switching.

- **⇧** for capitals, **#+=** for symbols, **space**.
- **Clr** clears the field and **⌫** deletes one character.
- **OK** accepts and **Cancel** goes back unchanged.

![On-screen keyboard: symbols](docs/screenshots/28-keyboard-symbols.png)

The **#+=** layer has every symbol a Wi-Fi password or capture filter might need. Tap **abc**
to go back.

---

## Touch calibration

![Touch calibration](docs/screenshots/29-calibration.png)

Shown on first start, or from Settings, or by holding the screen for 6 s. Tap each of the
five crosshairs precisely; a stylus helps. The calibration corrects swapped, mirrored or
rotated touch axes automatically. If the taps disagree too much, it asks you to try again.

---

## Screensaver

![Screensaver](docs/screenshots/30-screensaver.png)

After 5 minutes without a touch (adjustable in Settings), a ball bounces around a black
screen, changing colour at each wall. The footer shows the time, interface and IP. **Touch
anywhere to wake.** That touch is swallowed, so it never presses a button underneath.
Captures, scans and speed tests keep running in the background.

---

## Portrait layout

![Portrait: main menu](docs/screenshots/31-portrait-menu.png) ![Portrait: Port Info](docs/screenshots/32-portrait-port-info.png)

Landscape is the default for new installs. Saved portrait and explicit rotations are
preserved. Device → Settings → Rotate screen changes the orientation and prompts for
recalibration. The 320 × 480 layout retains the same four menu tabs and uses a vertical
stack of result cards, with page controls and full-text popups.

## Blink Port

![Blink Port](docs/screenshots/34-blink-port.png)

Open **Port Info → Blink**, then start a 10-second traffic pulse to identify the connected
switch's activity LED. Requires Ethernet link, IPv4 and a gateway on that interface.
Background traffic or LED settings may hide the pattern. This does not command the switch's
locate LED. Tap Stop or Back to stop the traffic.


## Graphical and RAW views

Use the result-view bar or **View: Cards / View: RAW** to change presentation while keeping the current test,
results and each view's page/list position. New measurements continue to arrive in both views.
Cards and RAW evidence use page buttons; native device lists retain dragging. Missing measurements remain unknown.

| Section | Graphical | RAW evidence |
|---|---|---|
| Port Info | Pi/switch connection, VLAN and PoE cards | Decoded discovery fields and adapter details |
| DHCP | DORA timeline, responding-server and option cards | Response log and decoded DHCP replies; option bytes in hex |
| Network Scan | Device role badges, names, vendors and service hints | Decoded discovery data for all discovered hosts |
| Port Scan | Open services, progress totals and TLS certificate cards | TCP scan fields, banners and certificate details |
| DNS | Resolver/answer cards; differences from DoH highlighted | Retained dig output or DoH JSON plus diagnostic messages |
| Ping | RTT graph, packet/loss and latency cards | Original ping command output |
| Speed Test | Live metric tiles and result cards | Engine measurements, Ookla JSON or iperf3 output as available |
| Wi-Fi | Existing network cards, signal bars and Channels analyser | Decoded survey/link/capabilities and captured scan/link command output |
| Live capture | Packet/file counters and indicative protocol samples | Bounded live decoded packet listing; full packets remain in PCAP |
| MTU / Path MTU | Verified packet-size cards | No-fragment ping commands and replies |
| Duplicate IP | Responders and possible-conflict cards | Broadcast ARP probes and replies |
| Connectivity | Gateway, DNS, TCP and HTTPS stages | Commands, replies and TLS/request errors |
| Saved capture | Protocol bars, talkers, conversations, services and DNS | Decoded first 1,000 packets; complete PCAP retained for Wireshark |
| Cable Test | Four pair boxes and estimated reflection distances | PHY identity, ECD registers, measured pair data and recovery messages |

RAW means the evidence available from that tool; decoded fields are labelled and are not
claimed to be original on-wire hex bytes. For saved captures, RAW runs a local file decoder,
not a new network capture.

<details>
<summary>Show RAW evidence</summary>

![DHCP RAW](docs/screenshots/13-dhcp-test-raw.png)

</details>

<details>
<summary>Show RAW evidence</summary>

![DNS RAW](docs/screenshots/06-dns-raw.png)

</details>

<details>
<summary>Show RAW evidence</summary>

![Network Scan RAW](docs/screenshots/10-network-scan-raw.png)

</details>

<details>
<summary>Show RAW evidence</summary>

![Saved capture RAW](docs/screenshots/15-packet-capture-results-raw.png)

</details>

## Boot and power screens

![SPI boot screen](docs/screenshots/00-boot-portrait.png)
![Pi Restarting](docs/screenshots/00-restarting-portrait.png)
![Shutdown in progress](docs/screenshots/00-stopping-portrait.png)
![Safe power removal preview](docs/screenshots/00-shutdown-portrait.png)

These are **previews** of the lifecycle graphics. The boot screen starts when the Linux SPI
framebuffer is ready, not during the earlier firmware stage. Restart/shutdown screens are
shown when requested from Settings. The safe-removal graphic is reserved for the final
systemd shutdown hook after storage/swap checks; it is not shown when shutdown is requested.

The console guard reserves framebuffer graphics from early userspace through shutdown,
including when drivers register late. Local HDMI text consoles are hidden too; SSH and
serial remain available. See the README for console restoration during maintenance.

The LCD must remain powered to retain the final screen. If persistent storage remains
writable, or swap is still active, the hook leaves the waiting screen instead.


## MTU and Path MTU

![MTU result](docs/screenshots/35-mtu.png)
<details>
<summary>Show RAW evidence</summary>

![MTU RAW evidence](docs/screenshots/35-mtu-raw.png)

</details>

Enter a hostname, IPv4 address or `gateway`. Packet sizes include IPv4 and ICMP headers.
The search stops at the local MTU; a timeout is inconclusive rather than proof of a limit.
No MTU settings change. These screenshots contain simulated results.

## Duplicate IP

![Duplicate IP result](docs/screenshots/36-duplicate-ip.png)
<details>
<summary>Show RAW evidence</summary>

![Duplicate IP RAW evidence](docs/screenshots/36-duplicate-ip-raw.png)

</details>

Blank target checks the Pi IPv4 on the selected adapter. Other targets must be local
subnet host addresses. A foreign responder for the Pi address, or multiple MACs for
another target, suggests a conflict. Proxy ARP can resemble a conflict; silence does not
prove an address is free. The sample conflict is simulated.

## Connectivity

![Connectivity results](docs/screenshots/37-connectivity.png)
<details>
<summary>Show RAW evidence</summary>

![Connectivity RAW evidence](docs/screenshots/37-connectivity-raw.png)

</details>

Enter a hostname to check the gateway, IPv4 DNS, TCP 443 and HTTPS. A blocked gateway
ping does not stop later stages. HTTPS verifies certificates and uses the resolved IP.
Even an HTTP error confirms an HTTPS response, not a healthy application. The results
shown here are simulated. All three tools support Graphical/RAW, Start/Stop and Back.


## Cable Test

![Cable pair results - simulated](docs/screenshots/33-cable-test.png)
<details>
<summary>Show RAW evidence</summary>

![Cable RAW evidence - simulated](docs/screenshots/33b-cable-raw.png)

</details>

Open **Link → Cable Test**. It identifies the Pi 4 onboard `bcmgenet` port even if another
adapter is selected for normal tests. Pi 3 and USB Ethernet adapters are excluded.
Select the NVP preset (Cat5e 69%, Cat6 72%, Cat6A 76%) and tap Test cable. The link is
interrupted temporarily; Stop or Back cancels and attempts recovery. For cleaner
reflections, unplug the far end. Distances are estimates to an open/short reflection,
not certification or a complete wire map. Unknown, invalid and timed-out data stay
inconclusive. All cable results pictured are simulated; hardware validation is pending.

## Paged results and full text

![Next result page](docs/screenshots/38-result-page.png)
![Full-text popup](docs/screenshots/39-full-text-popup.png)
![Complete result-card details](docs/screenshots/40-result-detail.png)

Previous / Next jumps between cards or RAW pages. Tap a card for retained details.
Tap clipped text for a popup containing its complete value; Close preserves the job and
page. Edit, Open item or Details accesses the original control action. Tests keep running
behind these views.


## Service and network notes

- Use active scanning on networks and devices you own or manage.
- The service runs as root for raw network access, hardware diagnostics and system controls.
- `lldpd` also advertises the Pi's hostname and OS to the connected switch. To stop those
  advertisements, use `sudo systemctl disable --now lldpd`; Port Info retains its own capture.
- Port Info enables promiscuous mode while it listens.
- Most network tools follow the selected interface. Cable Test is the explicit exception:
  it locates the Pi 4 internal Ethernet port separately.

## Console ownership and maintenance

`netmon-console.service` starts before the splash and detaches the Linux framebuffer text
console (`fbcon`) so boot/status messages and login prompts cannot normally paint over
PiNetMon. It watches for late driver registration and detaches fbcon again if needed;
the app invalidates its pixel cache and repaints after a rebind. Framebuffer devices stay
active. This reserves **all framebuffer text consoles**, including HDMI, for graphics;
SSH and serial consoles remain available, with logs in `journalctl`. It is intended for
Raspberry Pi OS Lite running as a dedicated appliance, not alongside a desktop session.
The guard leaves fbcon detached when it stops, preserving shutdown/reboot graphics.
App restarts and rotation also retain the last frame rather than restoring the console.
Driver removal, display power loss or a kernel failure can still interrupt the picture.

To restore local text-console output for maintenance, run over SSH:

```bash
sudo systemctl stop netmon netmon-splash netmon-console
cd /opt/netmon
sudo python3 -m netmon.console --restore
```

Start PiNetMon again with `sudo systemctl start netmon` (its dependencies restore graphics
ownership). Uninstall stops the owners and restores only the console bindings they changed.
After copying this update, rerun `sudo ./install.sh`; a reboot verifies the complete boot path.

## Configuration

`/etc/netmon/config.json` (created on first save). Edit, then `sudo systemctl restart netmon`.

| Key | Default | Meaning |
|---|---|---|
| `interface` | `auto` | `auto` (any wired port with link) or a name: `eth0`, `eth1`, `enx…`, `wlan0` |
| `wifi_country` | `GB` | Regulatory country applied when enabling the Wi-Fi radio |
| `framebuffer` | `auto` | e.g. `/dev/fb1` if auto-detect picks the wrong one |
| `rotation` | `"landscape"` | Auto landscape or portrait; explicit 0/90/180/270 remain supported (Settings → Rotate) |
| `touch_device` | `auto` | e.g. `/dev/input/event0` |
| `calibration` | `null` | Set by the calibration screen; delete to recalibrate |
| `cable_nvp` | `69` | Cable-test NVP preset; the UI offers Cat5e 69%, Cat6 72% and Cat6A 76% |
| `mtu_target` | `1.1.1.1` | IPv4 MTU destination; accepts a hostname, IPv4 address or `gateway` |
| `duplicate_target` | Empty | Blank checks the selected interface IPv4; custom targets must be local |
| `connectivity_target` | `example.com` | Hostname for the staged IPv4 connectivity check |
| `ping_presets` | gateway, 1.1.1.1, 8.8.8.8, google.com | Ping quick buttons |
| `dns_extra_servers` | 1.1.1.1, 8.8.8.8, 9.9.9.9 | Servers for DNS lookups / compare |
| `iperf_server`, `iperf_port`, `iperf_duration` | –, 5201, 10 | LAN speed test |
| `speed_engine`, `speed_duration` | auto, 10 | Internet speed test |
| `port_listen_seconds` | 65 | Port Info capture window |
| `netscan_target` | `auto` | Network Scan target: `auto` (own subnet), a CIDR or a range |
| `portscan_target`, `portscan_custom` | gateway, – | Last Port Scan host and custom port list |
| `ip_static` | `{}` | Last static IP settings used, per Ethernet port |
| `dhcp_server` | – | DHCP Test server (blank = broadcast) |
| `capture_filter`, `capture_max_mb` | –, 1024 | Last capture filter; per-file size cap in MB (FAT32 is capped at 4 GB) |
| `capture_drive` | – | Last USB drive used for captures (by label) |
| `wol_targets` | `[]` | Recently woken machines |
| `screensaver_minutes` | 5 | Idle minutes before the screensaver (0 = off) |
| `bt_adapter` | `auto` | `auto` (USB dongle if present, else onboard) or an adapter MAC address |

## Troubleshooting

| Problem | Fix |
|---|---|
| Blank screen | `sudo netmon --info` lists framebuffers and the touch device. Set `framebuffer` in the config if the wrong one is picked. `journalctl -u netmon -f` shows errors. |
| Image sideways / upside down | Settings → *Rotate screen* (restarts the app and asks you to recalibrate), or change `rotate=` on the overlay. |
| Touch inaccurate | Hold the screen for 6 s, or Settings → *Calibrate touch*. |
| Wi-Fi scan fails / "Radio is off" | Wi-Fi screen → **Enable** (sets country + unblocks). Check `rfkill list` and `iw reg get`. |
| Bluetooth "unavailable" | `systemctl status bluetooth` and `bluetoothctl list` should list your adapters (`hci0`, `hci1`…). A dongle that's missing usually needs firmware: check `dmesg \| grep -i bluetooth`. On Raspberry Pi OS the onboard radio also needs `hciuart` (package `pi-bluetooth`). Check `rfkill list`. |
| USB adapter not listed | `ip link` should show it. If not, check `dmesg` for the driver. The list refreshes every 2 s. |
| Capture says no USB drive | `lsblk -o NAME,TRAN,FSTYPE,LABEL` should show it with `TRAN usb` and a filesystem. Unformatted or BitLocker sticks can't be used. |
| DHCP Test gets no offer | Check the VLAN has a DHCP server or relay (`ip helper-address`), and whether DHCP snooping is blocking the port. Try with the server IP to test the server directly. |
| Port Info shows no switch | The switch may have LLDP/CDP disabled. VLAN can still come from STP (PVST+) or tagged frames. Check *Tagged VLANs* and *Spanning tree*. |
| Boot text or login prompt draws over the UI | Rerun `sudo ./install.sh` to install `netmon-console.service`. Check `systemctl status netmon-console` and `journalctl -u netmon-console`. Framebuffer text-console detachment requires root. |
| Cable Test unavailable | It requires a Raspberry Pi 4 Model B onboard `bcmgenet` interface and supported BCM54213PE PHY. Pi 3 and USB adapters cannot use this backend. |
| Cable Test inconclusive | Unplug the far end and retry. Busy, invalid or timed-out PHY data does not establish cable condition. Review RAW, including any recovery error. |


<details>
<summary>ASIX chipset identity and Linux driver bindings</summary>

An ASIX chipset can legitimately use `cdc_ncm`: AX88179A/B support native Linux CDC-NCM
mode. USB ID `0b95:1790` is shared by several revisions, so inspect `bcdDevice` and the
USB interface class before selecting a driver. The `ax88179_178a` driver shipped in the
checked Pi 6.18 source matches vendor-specific interfaces; it is not an interchangeable
driver for a device currently exposing a Communications/CDC Data interface. Loading a
module in the installer does not rebind an already active interface.

ASIX also publishes the native `ax_usb_nic` driver. Keep chipset identity and driver binding separate.

Sources: [ASIX AX88179A](https://www.asix.com.tw/en/product/USBEthernet/Super-Speed_USB_Ethernet/AX88179A),
[ASIX native driver](https://github.com/ASIXElectronics/asix-usb-nic-linux-driver),
[Pi ASIX driver](https://github.com/raspberrypi/linux/blob/rpi-6.18.y/drivers/net/usb/ax88179_178a.c).

</details>

<details>
<summary>Broadcom cable-test implementation and recovery notes</summary>

**Link → Cable Test** uses the Pi 4 onboard `bcmgenet` interface even when another adapter
is selected for normal network tests. The displayed interface identifies the actual target.
It verifies the exact Broadcom PHY ID (`0x600d84a2`) before diagnostic register writes;
other PHYs and USB adapters are rejected. It uses the direct MDIO/ECD method researched
in JackTrace, with its MIT attribution in `THIRD_PARTY_NOTICES.md`.

Start a test only when a brief Ethernet interruption is acceptable. The interface is
brought administratively up if necessary and restored afterward. Original advertisements,
PHY mode and Broadcom access mode are restored on success, cancellation or failure;
recovery errors are shown explicitly. No full PHY reset is issued. If the sleeping PHY
or attached switch prevents a valid result, the tool reports inconclusive rather than
claiming a successful measurement. Tests are serialized within the app.

For cleaner reflections, unplug the far end. OK does not imply a measured total length
or a full pin-by-pin wire map. Open/short distances are approximate and depend on cable
NVP: Cat5e 69%, Cat6 72%, Cat6A 76%. Unknown, busy, invalid and timed-out results remain
unknown. A live gigabit link is never substituted for measured TDR results. This backend
has offline register-level tests but still needs validation against known cables on the Pi.

</details>


## Development and documentation

Run a development window with pygame and NumPy installed. The mouse acts as touch input:

```bash
python3 -m netmon --window --scale 2
python3 -m netmon --window --size 320x480 --scale 2
```

The first command previews the default 480 × 320 landscape layout; the second previews
portrait. Hardware diagnostics still require the supported Linux/Pi devices.

### Source layout

| Location | Purpose |
|---|---|
| `netmon/display.py`, `netmon/touch.py` | Framebuffer output, rotation, evdev input and affine calibration. |
| `netmon/widgets.py`, `netmon/theme.py`, `netmon/icons.py` | Touch controls, paging, colours and native line icons. |
| `netmon/screens/` | Tool screens, tabbed navigation, result cards and detail views. |
| `netmon/tools/` | Discovery, scans, capture, wireless tools, field diagnostics and Broadcom cable testing. |
| `netmon/popup.py`, `netmon/console.py`, `netmon/splash.py` | Full-text overlays, framebuffer ownership and lifecycle graphics. |
| `netmon/netutil.py`, `netmon/config.py` | Jobs, interface selection and configuration defaults. |
| `tests/` | Offline parsing, UI, recovery and mocked hardware checks, plus explicitly gated live-network tests. |
| `tools/make_screenshots.py`, `tools/build_guide.py` | Synthetic screenshot generation and PDF authoring. |

Examples of offline checks, run from the project root:

```bash
python3 -m unittest discover -s tests -p 'test_cable_mdio.py'
python3 -m unittest discover -s tests -p 'test_result_card_layout.py'
python3 -m unittest discover -s tests -p 'test_ui_pages.py'
python3 tests/test_resultviews.py
```

Some tests require additional development packages. Live IP-configuration tests change
routes and are gated for a throwaway network namespace; do not run them on the Pi's
management interface.

### Regenerate screenshots and the PDF

Screenshot generation uses pygame, NumPy and Scapy with synthetic fixtures. PDF generation
also needs ReportLab and Pillow. It does not run physical network measurements.

```bash
python3 tools/make_screenshots.py docs/screenshots --size 480x320
python3 tools/make_screenshots.py docs/screenshots/portrait --size 320x480
python3 tools/build_guide.py
```

The builder reads `docs/screenshots` and writes
`output/pdf/PiNetMon-Installation-and-User-Guide.pdf` by default. Pass an output path as its
first argument to write elsewhere. The checked-in guide at the project root is linked above.
The current PDF builder uses macOS Arial/Andale font paths; adjust its font mapping when
building on another OS. If DejaVu fonts are absent, set `NETMON_FONT_DIR` to the directory
containing the four DejaVu Sans/Mono regular and bold TTF files for consistent screenshots.

A small local design preview can be generated with:

```bash
python3 tools/preview_design.py
```

### Remove PiNetMon

From the supplied project folder:

```bash
sudo ./uninstall.sh
```

The uninstall script removes PiNetMon and its services and restores the console bindings
it changed. Configuration in `/etc/netmon` and installed system packages are retained.

## Third-party acknowledgements

The experimental Broadcom cable-test backend was informed by the MDIO/ECD method in
[JackTrace](https://github.com/R-j-walker/jacktrace). Its MIT copyright notice and license
are included in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

See [CHANGELOG.md](CHANGELOG.md) for the release history and
[docs/SCREENSHOTS.md](docs/SCREENSHOTS.md) for the standalone screen tour.
