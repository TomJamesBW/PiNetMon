# PiNetMon screen guide

[Full installation and user guide](../README.md) · [PDF guide](../PiNetMon-Installation-and-User-Guide.pdf)

A tour of PiNetMon on a 3.5" screen. Every screenshot is rendered at the Waveshare
PocketTerm35 specification: **640 × 480** with fonts and spacing drawn at **1.33× (4∕3)
scale**. The 480 × 320 touchscreen and portrait layouts show the same screens with
proportionally smaller type; every tool, RAW view and page works the same way. Raspberry Pi 3 is the minimum; Raspberry Pi 4 is recommended. Cable Test is
experimental and uses only the Pi 4 internal Ethernet port, not USB adapters.

All names, addresses, measurements and cable faults shown are **simulated sample data**.
Screenshots demonstrate the UI and do not certify physical hardware accuracy.

## Device name

Open **Device → Settings → Device name** to enter a name for the unit. It appears
beneath PiNetMon on the next boot or app restart. Clear the entry and tap OK to
restore the original tagline.

![Named boot screen](screenshots/00-boot-named-pocketterm35.png)

## AutoTest

**Link → AutoTest** provides site/outlet entry, adapter selection, saved test profiles and
automatic JSON reports. The USB reader opens those reports offline on another computer.
Advertised native/PVID and observed tagged VLANs are separate results.

![AutoTest setup](screenshots/41-autotest-setup.png)
![AutoTest results](screenshots/42-autotest-results.png)
![Profile editor](screenshots/43-autotest-profile.png)
![Wi-Fi SSID and session password](screenshots/44-autotest-wifi.png)

[Sample offline report reader](report-examples/reportreader.html) ·
[Full AutoTest instructions](../README.md#autotest-and-portable-reports)

## Common controls

Ping also offers a third **Chart** view after Cards and RAW. It shows loss, average/last
response time and an expanded history, while retaining the running ping and Stop control.

![Ping full-screen chart](screenshots/04b-ping-chart.png)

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

## 1. Main menu

![Main menu](screenshots/01-menu.png)

Twenty-three tools are grouped into five fixed pages. Tap **Link** (orange), **Tests**
(green), **Cloud** (violet), **Discover** (blue) or **Device** (brown). Every tab fits on
one screen. Tap a tool tile to open it; Back returns to the same tab.

![Tests tab](screenshots/01b-menu-tests.png)
![Cloud tab](screenshots/01e-menu-cloud.png)
![Discover tab](screenshots/01c-menu-discover.png)
![Device tab](screenshots/01d-menu-device.png)

---

## 2. Port Info: what is this cable plugged into?

![Port Info: listening](screenshots/02-port-info.png)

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
- **Blink** opens a timed traffic pulse to help identify the switch activity LED (see Blink Port below).

![Port Info: VLAN and spanning-tree detail](screenshots/03-port-info-detail.png)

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

## 3. Ping

![Ping](screenshots/04-ping.png)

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

## 4. Traceroute

![Traceroute](screenshots/05-traceroute.png)

Shows every router (hop) between the Pi and the target.

- **Proto** chip: **ICMP** (default, gets through most firewalls), **UDP** or **TCP**.
- **Names** chip: resolve each hop's hostname (slower) or show IPs only.
- Hops are coloured by latency: **green** under 30 ms, white under 120 ms, **amber** above.
  `* * *` (red) means that router didn't reply. That's normal for some routers, as long as
  later hops still answer.

---

## 5. DNS Lookup

![DNS Lookup](screenshots/06-dns.png)

- **Type** chip: A, AAAA, MX, TXT, NS, CNAME, SOA, SRV, PTR, ANY. Typing an IP address
  automatically does a reverse (PTR) lookup.
- **Server** chip: the Pi's normal DNS, 1.1.1.1, 8.8.8.8, 9.9.9.9, the gateway,
  **DoH (HTTPS)**, or **Compare all**.
- **View** chip: switch between answer/comparison cards and retained dig output or DoH JSON.
  Switching views does not rerun the query.
- **Result:** status (`NOERROR` green; `NXDOMAIN` and failures amber), the server that answered,
  query time, then each record. For MX: priority + mail server (lower = preferred). The dim
  line under each record shows its name and TTL.

![DNS Lookup: Compare all with interception detected](screenshots/07-dns-compare.png)

**Compare all** asks every server the same question and times each one. The last row is
**public DNS fetched over HTTPS** (DoH), which can't be intercepted, and it's used as the
reference:

- `✗ … NOERROR (empty)` = the server says the name exists but returned no records.
- When servers **disagree with public DNS**, PiNetMon works out why:
  - **DNS interception** (shown here): a test query to an address where no DNS server can
    exist got an answer, so something on the network (firewall or DNS filter) is answering
    *all* DNS traffic itself. Picking "1.1.1.1" still reaches the local DNS.
  - **Split-horizon:** no interception, but the server has its own internal copy of the zone,
    typically Active Directory DNS using the same name as the public domain.

---

## 6. Speed Test

![Speed Test: Internet](screenshots/08-speed-internet.png)

- **Mode tabs:** **Internet**, **LAN iperf3**, **Be server**.
- **Internet:** the built-in Cloudflare test (no account needed), or the Ookla CLI if it's
  installed; tap the **Engine** field to switch.
- **Tiles:** **PING** (with jitter `±`), **DOWNLOAD** and **UPLOAD** in Mbps.
- **Notes underneath:** the link speed and the practical maximum for *this* hardware. A Pi 3B's
  100 Mb/s port tops out at about 94 Mbps, so 93.6 here means the connection is running at full
  line rate. A gigabit USB adapter on a Pi 3B shows `≈300 Mbps: limited by its USB 2.0
  connection`, and on a Pi 4 a USB 3 adapter left in a black USB 2 port gets an amber tip to
  move it to a blue port. Also shows the test server and public IP.

![Speed Test: LAN iperf3](screenshots/09-speed-lan.png)

- **LAN iperf3:** tests against an iperf3 server you specify (run `iperf3 -s` on a wired PC or
  NAS). Download runs first, then upload.
- The tile currently being tested is **highlighted** and shows the live speed (93.8 Mbps
  uploading here). The progress bar sits under the tiles.
- **Be server:** the Pi listens and another machine runs `iperf3 -c <Pi's IP>`.

---

## 7. Network Scan

![Network Scan](screenshots/10-network-scan.png)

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

![Network Scan: host detail](screenshots/11-network-scan-host.png)

Tap a host for its detail: every name source, Windows **workgroup**, MAC and vendor, response
time, what it "looks like", and which quick-check ports are open. The buttons jump straight to
**Port scan**, **Ping**, **Trace** or **Wake** (Wake-on-LAN) for that device.

---

## 8. Port Scan

![Port Scan](screenshots/12-port-scan.png)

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

### Port Spoof (Tests tab)

![Port Spoof](screenshots/59-port-spoof.png)

The other half of a firewall test: tap ports to open or shut them on this unit, then scan it
from the other side of the rule with Port Scan. Each open port counts its connections and
the last source address, and answers with a banner naming this unit. **IN USE** ports belong
to another service on the unit. Ports stay open until shut, a restart or shutdown.

---

## 9. DHCP Test

![DHCP Test: rogue server found](screenshots/13-dhcp-test.png)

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

## 10. Packet Capture

![Packet Capture: recording to USB](screenshots/14-packet-capture.png)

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

![Packet Capture: results](screenshots/15-packet-capture-results.png)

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

![Packet Capture: files on the USB drive](screenshots/15b-packet-capture-files.png)

**Files** lists the captures on the drive, newest first, with size and time. Tap one to open
its results again. Leaving the Capture screen ejects the drive if PiNetMon mounted it.

---

## 11. Wake-on-LAN

![Wake-on-LAN](screenshots/16-wake-on-lan.png)

Wake-on-LAN is on the **Device** tab.

- **MAC field:** any format works (`aa:bb:…`, `aa-bb-…`, `aabb.ccdd.eeff`).
- **Chips:** interface; destination (the subnet broadcast, `255.255.255.255`, or a custom
  address such as another VLAN's broadcast); UDP port 9 or 7.
- **Then ping** (optional): give the machine's IP and PiNetMon pings it until it answers,
  reporting how long it took to wake (`answered after 23s`).
- **Recent machines** are listed for one-tap reuse.
- The log shows the three ways the wake signal was sent: subnet broadcast, global broadcast
  and a raw Ethernet WoL frame.

---

## 12. Wi-Fi

![Wi-Fi: networks](screenshots/17-wifi.png)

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

![Wi-Fi: network detail](screenshots/18-wifi-network.png)

Tap a network to see **every access point** broadcasting it: MAC, vendor, signal, channel,
band and width, **Wi-Fi generation**, **client count** and **channel utilisation** (where the AP reports them). For the
connected network you also get live link stats: average signal, TX rate, **retries and
failures** (high numbers mean interference or weak signal), connected time, TX power and
regulatory country. The top lines also show your adapter's capability and warn if a network
is 6 GHz-only and the adapter can't reach it. Buttons: Connect/Disconnect, Forget, **Use for tests** (point every tool
at Wi-Fi).

![Wi-Fi: channel analyser](screenshots/19-wifi-channels.png)

The classic Wi-Fi analyser view. Each access point is drawn as a curve over the channels it
occupies, as high as its signal; wider curves are 40 MHz networks. The `×n` under each
channel is how many APs use it. On 2.4 GHz, aim for channels **1, 6 or 11**, whichever is
least crowded. The band chip cycles **2.4 GHz → 5 GHz → 6 GHz**.

![Wi-Fi: channel analyser, 6 GHz](screenshots/19b-wifi-channels-6ghz.png)

The 6 GHz view (Wi-Fi 6E/7). Networks here are usually 160 or 320 MHz wide and always use
WPA3. The Pi 3B's own radio is Wi-Fi 4 and 2.4 GHz only, so 5 GHz needs a dual-band USB
adapter and 6 GHz needs a **Wi-Fi 6E (or 7) USB adapter**. If the adapter can't do a band,
the chart says so; if 6 GHz shows as blocked, set the Wi-Fi country in Settings.

---

## 13. Bluetooth

![Bluetooth: devices](screenshots/20-bluetooth.png)

- **Buttons:** ■ Stop/▶ Scan, **Show** filter (All / Beacons / Trackers / BLE / Classic /
  Named), **Sort** (Signal / Name / Newest / Address), **Clear**.
- **Summary:** scan time and counts of devices, beacons and trackers. The **adapter** chip
  (right) switches between the onboard radio and a USB dongle.
- **Each row:** name (or `(no name)`), coloured tags, address, vendor or device type, a rough
  distance for beacons, and when it was last heard. Signal is shown on the right.
- **Tags:** beacons in **blue** (`iBeacon`, `Eddystone-URL/UID`, `AltBeacon`); **trackers in
  amber** (`Apple Find My`, `Tile tracker`, `Samsung SmartTag`); others grey (e.g.
  `Windows device`).

![Bluetooth: Eddystone beacon detail](screenshots/21-bluetooth-beacon.png)

A beacon's detail screen. The top card shows live signal, rough distance and the **RSSI
history** graph. The list below decodes the beacon: here an Eddystone-UID namespace and
instance, its calibrated power, and its telemetry (**battery voltage, temperature, adverts
sent**).

![Bluetooth: phone detail](screenshots/22-bluetooth-device.png)

A phone discovered over classic Bluetooth. The RSSI graph is useful for walking towards a
device to find it. Below: address type, vendor, device class (Phone) and the **services** it
offers (file transfer, audio, hands-free…).

---

## 13b. SNMP

![SNMP results](screenshots/63-snmp.png)
![SNMP RAW evidence](screenshots/63-snmp-raw.png)

Open **Discover → SNMP**. Enter a switch address (blank = gateway) and the read community, then
Start. It reports the name, vendor, model, uptime and interfaces, then finds which port this Pi
(or a MAC or IP you enter under **Find**) is plugged into, with its VLAN and port description.

## 14. Interfaces

![Interfaces](screenshots/23-interfaces.png)

Chooses which network port every tool uses:

- **Auto** (default, starred): any wired port with link, the onboard port first, then a USB
  adapter. The row shows which port Auto is using right now.
- One row per adapter with its type (**Onboard Ethernet**, **USB Ethernet** with the chipset
  name, **Onboard Wi-Fi**, **USB Wi-Fi**), state, speed and IP. Wi-Fi adapters also show their
  generation (here the onboard radio is **Wi-Fi 4** and the USB adapter **Wi-Fi 6E**). A red
  icon means no link.
- **IP settings…** (static IP), **↻ Renew DHCP**, **Wi-Fi…**.

![Interfaces: IP settings](screenshots/24-ip-settings.png)

- **Port** chip (cycles through the Ethernet ports), then **DHCP** or **Static**.
- **Static fields:** Address, Subnet (`255.255.255.0` or `/24`), Gateway (pre-filled as the
  first address), DNS (space-separated). Mistakes are explained before anything changes,
  e.g. "gateway is not inside 10.20.30.0/24".
- **Keep** chip: **until reboot** (for a quick test on someone else's network) or
  **permanently**.
- **After Apply:** confirms the address is on the port and **pings the gateway**. The Pi's
  normal DHCP setup is never edited; switching back to DHCP removes the static settings.

---

## 15. Settings and System info

![Settings](screenshots/25-settings.png)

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

![System info](screenshots/26-system-info.png)

- **Hardware and OS:** model, OS, kernel, uptime.
- **CPU temperature**, shown amber above 70 °C.
- **Power:** `OK`, or **under-voltage / throttling warnings**. Under-voltage means a weak
  power supply or cable, which causes flaky behaviour.
- **Usage:** memory and disk.
- **Every interface and Bluetooth adapter**, with state.
- **PiNetMon's own details:** display, touch device, and any missing tools.

---

## 16. On-screen keyboard

![On-screen keyboard](screenshots/27-keyboard.png)

Opens whenever you tap a field. The number row and the `.` `-` `:` `/` characters are always
on the main layer, so IPs, hostnames and MAC addresses need no layer switching.

- **⇧** for capitals, **#+=** for symbols, **space**.
- **Clr** clears the field and **⌫** deletes one character.
- **OK** accepts and **Cancel** goes back unchanged.

![On-screen keyboard: symbols](screenshots/28-keyboard-symbols.png)

The **#+=** layer has every symbol a Wi-Fi password or capture filter might need. Tap **abc**
to go back.

---

## 17. Touch calibration

![Touch calibration](screenshots/29-calibration.png)

Shown on first start, or from Settings, or by holding the screen for 6 s. Tap each of the
five crosshairs precisely; a stylus helps. The calibration corrects swapped, mirrored or
rotated touch axes automatically. If the taps disagree too much, it asks you to try again.

---

## 18. Screensaver

![Screensaver](screenshots/30-screensaver.png)

After 5 minutes without a touch (adjustable in Settings), a ball bounces around a black
screen, changing colour at each wall. The footer shows the time, interface and IP. **Touch
anywhere to wake.** That touch is swallowed, so it never presses a button underneath.
Captures, scans and speed tests keep running in the background.

---

## 19. Portrait layout

Landscape is the default for new installs. Saved portrait and explicit rotations are
preserved. Device → Settings → Rotate screen changes the orientation and prompts for
recalibration. The 320 × 480 layout retains the same five menu tabs and uses a vertical
stack of result cards, with page controls and full-text popups.

## 20. Blink Port

![Blink Port](screenshots/34-blink-port.png)

Open **Port Info → Blink**, then start a 10-second traffic pulse to identify the connected
switch's activity LED. Requires Ethernet link, IPv4 and a gateway on that interface.
Background traffic or LED settings may hide the pattern. This does not command the switch's
locate LED. Tap Stop or Back to stop the traffic.


## 21. Graphical and RAW views

Use **View: Graphical / View: RAW** to change presentation while keeping the current test,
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

RAW means the evidence available from that tool; decoded fields are labelled and are not
claimed to be original on-wire hex bytes. For saved captures, RAW runs a local file decoder,
not a new network capture.

![DHCP RAW](screenshots/13-dhcp-test-raw.png)
![DNS RAW](screenshots/06-dns-raw.png)
![Network Scan RAW](screenshots/10-network-scan-raw.png)
![Saved capture RAW](screenshots/15-packet-capture-results-raw.png)


## 22. Boot and power screens

![SPI boot screen](screenshots/00-boot-pocketterm35.png)
![Pi Restarting](screenshots/00-restarting-pocketterm35.png)
![Shutdown in progress](screenshots/00-stopping-pocketterm35.png)
![Safe power removal preview](screenshots/00-shutdown-pocketterm35.png)

These are **previews** of the lifecycle graphics. The boot screen starts when the Linux SPI
framebuffer is ready, not during the earlier firmware stage. Restart/shutdown screens are
shown when requested from Settings. The safe-removal graphic is reserved for the final
systemd shutdown hook after storage/swap checks; it is not shown when shutdown is requested.

The console guard reserves framebuffer graphics from early userspace through shutdown,
including when drivers register late. Local HDMI text consoles are hidden too; SSH and
serial remain available. See the README for console restoration during maintenance.

The LCD must remain powered to retain the final screen. If persistent storage remains
writable, or swap is still active, the hook leaves the waiting screen instead.


## 23. MTU / Path MTU

![MTU result](screenshots/35-mtu.png)
![MTU RAW evidence](screenshots/35-mtu-raw.png)

Enter a hostname, IPv4 address or `gateway`. Packet sizes include IPv4 and ICMP headers.
The search stops at the local MTU; a timeout is inconclusive rather than proof of a limit.
No MTU settings change. These screenshots contain simulated results.

## 24. Duplicate IP

![Duplicate IP result](screenshots/36-duplicate-ip.png)
![Duplicate IP RAW evidence](screenshots/36-duplicate-ip-raw.png)

Blank target checks the Pi IPv4 on the selected adapter. Other targets must be local
subnet host addresses. A foreign responder for the Pi address, or multiple MACs for
another target, suggests a conflict. Proxy ARP can resemble a conflict; silence does not
prove an address is free. The sample conflict is simulated.

## 25. Connectivity

![Connectivity results](screenshots/37-connectivity.png)
![Connectivity RAW evidence](screenshots/37-connectivity-raw.png)

Enter a hostname to check the gateway, IPv4 DNS, TCP 443 and HTTPS. A blocked gateway
ping does not stop later stages. HTTPS verifies certificates and uses the resolved IP.
Even an HTTP error confirms an HTTPS response, not a healthy application. The results
shown here are simulated. All three tools support Graphical/RAW, Start/Stop and Back.


## 25b. Cloud: 365 / Teams, NAT / STUN, NTP Check, Meraki Cloud, Proxy / Captive and Egress Ports

The **Cloud** tab checks services beyond the site's own network. The target field is optional
in all three. Results here are simulated.

![365 / Teams results](screenshots/51-365-teams.png)
![365 / Teams RAW evidence](screenshots/51-365-teams-raw.png)

**365 / Teams** tests DNS, TCP and TLS to Entra sign-in, Exchange Online, Teams, the 365
portal and Graph, plus SharePoint and OneDrive when a tenant name is entered. It names the
firewall when TLS is inspected, flags paths over 100 ms, and tests Teams media to the transport
relay on UDP 3478-3481 and TCP 443. Verdicts come first.

![NAT / STUN results](screenshots/52-nat-stun.png)
![NAT / STUN RAW evidence](screenshots/52-nat-stun-raw.png)

**NAT / STUN** compares the public address and port that several STUN servers see from one
UDP socket: friendly, symmetric ("Unfriendly" in Meraki terms), a changing public address, or
UDP blocked. It also compares the UDP and HTTPS public addresses.

![NTP Check results](screenshots/53-ntp-check.png)
![NTP Check RAW evidence](screenshots/53-ntp-check-raw.png)

**NTP Check** queries the gateway, this Pi's servers, an optional server of your own and
public NTP, and compares each with the others. Here a domain controller is 94 seconds out.
This Pi's clock is shown against the consensus; over 5 minutes is red because Kerberos sign-in
fails beyond that.

![Meraki Cloud results](screenshots/60-meraki-cloud.png)
![Meraki Cloud RAW evidence](screenshots/60-meraki-cloud-raw.png)

**Meraki Cloud** checks dashboard DNS and TLS, the backup cloud ports TCP 80/443/7734/7752, NTP
to pool.ntp.org and the NAT type AutoVPN will see. Here 7734 and 7752 are dropped and the NAT is
symmetric, so both verdicts lead.

![Proxy / Captive results](screenshots/61-proxy-captive.png)
![Proxy / Captive RAW evidence](screenshots/61-proxy-captive-raw.png)

**Proxy / Captive** looks for captive-portal redirects, proxy headers, HTTP leaving by a
different public address, WPAD and TLS inspection. Here a firewall re-signs HTTPS and a Squid
proxy handles plain HTTP.

![Egress Ports results](screenshots/62-egress-ports.png)
![Egress Ports RAW evidence](screenshots/62-egress-ports-raw.png)

**Egress Ports** tries outbound TCP to portquiz.net (which answers on every port) and reports
each port as open, rejected, dropped or intercepted.

## 26. Cable Test - Pi 4 onboard Ethernet only

![Cable pair results - simulated](screenshots/33-cable-test.png)
![Cable RAW evidence - simulated](screenshots/33b-cable-raw.png)

Open **Link → Cable Test**. It identifies the Pi 4 onboard `bcmgenet` port even if another
adapter is selected for normal tests. Pi 3 and USB Ethernet adapters are excluded.
Select the NVP preset (Cat5e 69%, Cat6 72%, Cat6A 76%) and tap Test cable. The link is
interrupted temporarily; Stop or Back cancels and attempts recovery. For cleaner
reflections, unplug the far end. Distances are estimates to an open/short reflection,
not certification or a complete wire map. Unknown, invalid and timed-out data stay
inconclusive. All cable results pictured are simulated; hardware validation is pending.

## 27. Paged results, full text and complete details

![Next result page](screenshots/38-result-page.png)
![Full-text popup](screenshots/39-full-text-popup.png)
![Complete result-card details](screenshots/40-result-detail.png)

Previous / Next jumps between cards or RAW pages. Tap a card for retained details.
Tap clipped text for a popup containing its complete value; Close preserves the job and
page. Edit, Open item or Details accesses the original control action. Tests keep running
behind these views.

## 28. Additional input and device modes

![Keyboard symbols](screenshots/28-keyboard-symbols.png)
![Bluetooth device detail](screenshots/22-bluetooth-device.png)

Use the symbol key layer for punctuation and filters, then OK to apply or Back to cancel.
Bluetooth detail shows advertised data and signal history; any distance is a rough
radio-based estimate and is separate from copper cable diagnostics.

## Wi-Fi heat map

Wi-Fi → **Heat map**: set up a survey, record a reading at each spot (by grid cell or in
walk order), then save to USB. heatmap.html on the drive shows the coverage over a floor
plan, with the raw readings below.

![Heat map setup](screenshots/48-heatmap-setup.png)
![Grid survey in progress](screenshots/49-heatmap-survey-grid.png)
![Numbered points](screenshots/50-heatmap-survey-points.png)
![heatmap.html with a floor plan](screenshots/51-heatmap-viewer.png)

## Waveshare PocketTerm35 build

The `--device pocketterm35` build on its 640 × 480 panel. Fonts and spacing are drawn
natively at 4∕3 scale, so pages hold more (DNS Compare shows three rows of cards). The full
set is in `screenshots/`; regenerate it with
`python3 tools/make_screenshots.py docs/screenshots/pocketterm35 --size 640x480`.

![D-pad focus on the main menu](screenshots/45-dpad-focus.png)
![Port Info](screenshots/02-port-info.png)
![DNS Compare](screenshots/07-dns-compare.png)
![Ping chart](screenshots/04b-ping-chart.png)
![Heat map survey](screenshots/49-heatmap-survey-grid.png)
![Text entry with the built-in keyboard](screenshots/27-keyboard.png)
![Low power marker](screenshots/46-low-power.png)
![Settings with the Battery tile](screenshots/47-settings-low-power.png)
![Safe to switch off](screenshots/00-shutdown-pocketterm35.png)

The D-pad moves the white focus ring. Start, A or X presses; Select, B or Y goes back; L
and R scroll or turn pages. Settings shows a Battery tile in place of Calibrate touch and
Rotate screen. The amber marker appears while the Pi reports under-voltage.
