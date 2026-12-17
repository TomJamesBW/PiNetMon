# PiNetMon

**A touchscreen network diagnostics toolkit for Raspberry Pi.**

PiNetMon turns a Raspberry Pi and a 3.5-inch touchscreen into a portable field tool for
switch-port identification, connectivity checks, scans, packet capture, wireless surveys
and experimental copper-cable diagnostics. It starts at boot, runs without a desktop,
and draws directly to the LCD framebuffer.

**Version 2.0.85** · **Raspberry Pi 3 minimum** · **Raspberry Pi 4 recommended** ·
**[Waveshare PocketTerm35 build](#waveshare-pocketterm35)**

[Installation](#installation) · [User guide](#navigation-and-controls) ·
[PDF guide](PiNetMon-Installation-and-User-Guide.pdf) ·
[Screen gallery](docs/SCREENSHOTS.md) · [Release history](CHANGELOG.md)

![PiNetMon Link tab in landscape, using the orange Link category](docs/screenshots/01-menu.png)

> **Cable Test is experimental and uses only the Raspberry Pi 4 internal Ethernet port.**
> It does not work through USB Ethernet adapters or the Pi 3 Ethernet port. Hardware
> measurements still need validation against known cables.

All screenshots contain **simulated names, addresses, measurements and faults**. They
show the interface and available modes, rather than evidence of hardware accuracy.

## Contents

- [Hardware and requirements](#hardware-and-requirements)
- [Tools at a glance](#tools-at-a-glance)
- [Installation](#installation)
- [Python or native app](#python-or-native-app)
- [Waveshare PocketTerm35](#waveshare-pocketterm35)
- [Navigation and controls](#navigation-and-controls)
- [Menu tabs](#menu-tabs)
- [AutoTest and portable reports](#autotest-and-portable-reports)
- [Port Spoof](#port-spoof)
- [Cable Test](#cable-test)
- [Cloud tools: 365 / Teams, NAT / STUN, NTP](#cloud-tools)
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
| **Handheld option** | **Waveshare PocketTerm35** with a Raspberry Pi 4B: 640 × 480 IPS touchscreen, built-in keyboard and D-pad, battery. Installed with `--device pocketterm35`; see [Waveshare PocketTerm35](#waveshare-pocketterm35). |
| **Operating system** | Raspberry Pi OS Lite, Bookworm or Trixie, 32- or 64-bit. No desktop is required. |
| **Installation essentials** | MicroSD card, suitable Pi power supply, Ethernet cable and a computer for flashing/transferring files. Internet access is needed to install dependencies. |
| **Optional adapters** | USB Ethernet, Wi-Fi and Bluetooth for additional interfaces or radio capabilities. USB Ethernet does not enable Cable Test. |
| **Packet capture** | USB storage with a supported filesystem. A switch mirror/SPAN port is needed to observe other devices' traffic. |
| **LAN throughput testing** | An iperf3 server on a wired PC/NAS, or another machine running an iperf3 client against the Pi. |

New installations use **480 × 320 landscape**, compact controls and paged results.
Saved portrait layouts and explicit rotation angles are preserved. Changing orientation
in Settings restarts the app and keeps the touch calibration.

The visible product is **PiNetMon**. Backend names remain `netmon`, including the command,
service, Python package, `/opt/netmon` installation and `/etc/netmon` configuration.

## Tools at a glance

| Tab | Tool | Purpose |
|---|---|---|
| Link · orange | [AutoTest](#autotest-and-portable-reports) | Adapter-specific checks, saved profiles and offline JSON/HTML reports. |
| Link | [Port Info](#port-info) | Switch, port, advertised and observed tagged VLANs, PoE and link details; [Blink](#blink-port) locates the activity LED. |
| Link | [Cable Test](#cable-test) | Experimental four-pair Broadcom diagnostics and reflection-distance estimates on the Pi 4 internal port. |
| Link | [DHCP Test](#dhcp-test) | Inspect offers, compare servers and optionally complete DORA. |
| Link | [Duplicate IP](#duplicate-ip) | Observe ARP responders for possible local IPv4 conflicts. |
| Link | [Connectivity](#connectivity) | Check gateway, DNS, TCP 443 and HTTPS in stages. |
| Tests · green | [Ping](#ping) | Latency, packet loss and RTT history. |
| Tests | [Traceroute](#traceroute) | ICMP, UDP or TCP path tracing. |
| Tests | [DNS Lookup](#dns-lookup) | Query record types, compare resolvers and inspect DNS-over-HTTPS evidence. |
| Tests | [Speed Test](#speed-test) | Internet throughput and LAN iperf3 client/server modes. |
| Tests | [MTU / Path MTU](#mtu-and-path-mtu) | IPv4 no-fragment probes up to the local interface MTU. |
| Tests | [Port Spoof](#port-spoof) | Open and shut TCP ports on this unit to test VLAN, switch and firewall rules from the other side. |
| Cloud · violet | [365 / Teams](#365--teams) | Microsoft 365 reachability, TLS inspection detection and Teams media UDP 3478-3481. |
| Cloud | [NAT / STUN](#nat--stun) | NAT behaviour (friendly or symmetric), UDP egress and TCP/UDP public IP comparison. |
| Cloud | [NTP Check](#ntp-check) | Gateway, configured and public time servers compared; this Pi's clock offset. |
| Cloud | [Meraki Cloud](#meraki-cloud) | Dashboard DNS/TLS, backup cloud ports TCP 80/443/7734/7752, NTP and the NAT type AutoVPN will see. |
| Cloud | [Proxy / Captive](#proxy--captive) | Captive portals, proxies, WPAD and TLS inspection between the port and the internet. |
| Cloud | [Egress Ports](#egress-ports) | Which outbound TCP ports the firewall allows, rejects, drops or intercepts. |
| Discover · blue | [Network Scan](#network-scan) | Device discovery, names, vendors and service hints. |
| Discover | [Port Scan](#port-scan) | TCP services, banners and TLS certificate details. |
| Discover | [Capture](#packet-capture) | Capture to USB and inspect saved traffic. |
| Discover | [Wi-Fi](#wi-fi) | Survey, channel analysis, connection management, link statistics and the [Wi-Fi heat map](#wi-fi-heat-map). |
| Discover | [Bluetooth](#bluetooth) | BLE/classic discovery, beacon decoding, signal history, a distance radar and Find mode. |
| Discover | [SNMP](#snmp) | Switch name, model, uptime and interfaces over SNMP v1/v2c, and which port a MAC or IP is on. |
| Device · brown | [Wake-on-LAN](#wake-on-lan) | Send magic packets and optionally wait for the host to answer. |
| Device | [Interfaces](#interfaces-and-ip-settings) | Select adapters and configure DHCP or static addressing. |
| Device | [Settings](#settings-and-system-info) | Display, calibration, preferences, system information and power. |
| Device | [Update](#updating) | Check for and install a new PiNetMon release from the touchscreen. |
| Device | [Make USB ready](#make-usb-ready) | Erase a USB drive and set it up with the readers, Profile Creator and folders. |
| Device | [Host SMB](#host-smb) | Share the USB drive's Share folder with laptops over SMB 2 or SMB 3. |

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
the orientation without needing to recalibrate touch (see [Rotate screen](#rotate-screen)). Both orientations support every menu tab.
The `--piscreen` option retains the panel's native overlay; the app handles orientation.

There are two ways to get PiNetMon onto the Pi: download it **straight from GitHub** over
SSH, or **copy a project folder** from your computer.

#### Install from GitHub

From an SSH session on the Pi (the repository is public, so no GitHub login is needed):

```bash
cd ~
curl -fsSLO https://raw.githubusercontent.com/TomJamesBW/PiNetMon/main/dist/PiNetMon-latest.tar.gz
curl -fsSLO https://raw.githubusercontent.com/TomJamesBW/PiNetMon/main/dist/PiNetMon-latest.tar.gz.sha256
sha256sum -c PiNetMon-latest.tar.gz.sha256
tar -xzf PiNetMon-latest.tar.gz
cd PiNetMon-*/
sudo ./install.sh            # or: sudo ./install.sh --piscreen
```

The installer asks three questions, each a numbered list where Enter keeps the current
choice, then shows a summary to confirm:

1. **Hardware** — Touch screen (3.5" SPI LCD) or [PocketTerm35](#waveshare-pocketterm35).
2. **App** — [Python or Native](#python-or-native-app).
3. **Ethernet drivers** — [Standard or Extended](#standard-and-extended-ethernet-drivers).

This is the same tested release package that [`netmon-update`](#updating) installs, and
`sha256sum -c` confirms the download is intact before anything runs. `curl` is already
on Raspberry Pi OS Lite.

To follow the latest development code on `main` instead of the release, clone the
repository (Raspberry Pi OS Lite needs `git` installing first):

```bash
sudo apt-get install -y git
git clone https://github.com/TomJamesBW/PiNetMon.git
cd PiNetMon
sudo ./install.sh
```

Installer options, for either method:

| Option | When to use it |
|---|---|
| `--piscreen` | The 3.5-inch SPI screen still needs its display overlay adding to `config.txt`. |
| `--device standard` / `--device pocketterm35` | Touch-screen Pi, or a [Waveshare PocketTerm35](#waveshare-pocketterm35) (Pi 4B), without being asked. |
| `--app python` / `--app native` | Choose the [Python or native app](#python-or-native-app) without being asked. |
| `--drivers standard` / `--drivers extended` | Choose the [Ethernet driver profile](#standard-and-extended-ethernet-drivers) without being asked. |
| `--yes` | Ask nothing: keep the choices from the last install (touch screen, Python, Standard on a new unit). |

Anything given as an option isn't asked. Without a terminal (scripts, `netmon-update`) nothing
is asked and the previous choices are kept.

For example: `sudo ./install.sh --device pocketterm35 --app native --drivers standard`. Reboot when the
installer has changed `config.txt` (screen or PocketTerm35 setup). After that, the unit
updates itself from GitHub with `sudo netmon-update` or **Device → Update**.

#### Copy a project folder

Copy the complete project folder to the Pi, then run the installer from that folder.
The example below calls the folder `netmon`; adjust that name and replace `<user>` / `<pi-ip>` with your login and Pi address. The folder name does not change app branding or services.

```bash
scp -r netmon <user>@<pi-ip>:
ssh <user>@<pi-ip>
cd netmon
sudo ./install.sh            # or: sudo ./install.sh --piscreen
```

This installs the dependencies (the network tools `iperf3 dnsutils traceroute lldpd ethtool iw
bluez tcpdump iputils-arping curl ...`, plus `python3-pygame python3-numpy python3-evdev
python3-dbus` for the Python app or `libcairo2 libfreetype6` for the native one), copies the
chosen app to `/opt/netmon`, and enables the `netmon` systemd service so it starts on every boot.
A project folder copied from a git checkout has no native build in it; the installer downloads
one from the GitHub Release when Native is chosen (or uses `native/dist/` after `native/publish.sh`).

On first start you'll see **5 crosshairs**: tap each one precisely (a stylus helps). That
calibration handles swapped or inverted touch axes automatically.

### Python or native app

PiNetMon comes in two builds with the same tools, screens, settings and files:

| | Python | Native |
|---|---|---|
| What it is | The original app (Python + pygame) | A compiled C# / .NET 8 app, no Python or .NET needed on the Pi |
| Drawing | pygame | Cairo: anti-aliased shapes and text, vector icons |
| Install size | Python packages from apt | One ~35 MB download for the Pi's CPU (32- or 64-bit Raspberry Pi OS) |
| Status | Established, used in the field | New in 2.0.0; still being proven on hardware |

Only one is installed at a time. `/etc/netmon/app` records which; `/usr/local/bin/netmon`
starts it for the `netmon`, `netmon-splash` and `netmon-console` services. Configuration,
calibration, reports and surveys in `/etc/netmon` are shared, so switching keeps everything:

```bash
sudo netmon-update --app native      # or --app python
```

The native build is published per CPU as an asset of each
[GitHub Release](https://github.com/TomJamesBW/PiNetMon/releases) (`pinetmon-linux-arm64.tar.gz`
for 64-bit Raspberry Pi OS, `pinetmon-linux-arm.tar.gz` for 32-bit). The installer downloads the
build from the release that matches its own version, then tries the mirror
(`https://thevarietyshow.co.uk/PiNetMon/native/`). It checks the `.sha256` published beside each
build, refuses archives with paths outside the build folder, and only installs a build of its own
version: if the release is not published yet, nothing is changed and the update can be repeated
later.
`PINETMON_NATIVE_BASE="<url> [<url> …]"` replaces these locations. The native app needs
ARMv7 or newer (Pi 2 and later; not Pi Zero/Pi 1).

On a unit running the native build, `pinetmon --selftest` checks the command runner,
Traceroute, Speed Test Stop and the Update screen (the check finishes and Install runs).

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

### Updating

On the unit, open **Device → Update**. It checks GitHub straight away and shows the
installed and latest versions. If there's a newer release, tap **Install update** (tap again
within 3 seconds to confirm). The log follows the install, the screensaver stays off, and
PiNetMon restarts on the new version when it's done; reopening Update shows how the last
install finished. When the unit is already up to date the button offers **Reinstall**.
The install runs as its own systemd unit (`pinetmon-update`), so it carries on even though the
app restarts part way through. Its output is kept in `/var/log/pinetmon-update.log`.

> **Units on 2.0.0:** the native Update screen in 2.0.0 cannot finish its check (fixed in
> 2.0.1). Update those units once from a shell with `sudo netmon-update`; after that,
> **Device → Update** works as described.

From a shell, update over the network with:

```bash
sudo netmon-update
```

(or `sudo ./update.sh` from a copy of the project). It downloads `PiNetMon-latest.tar.gz` from the
[`dist/` folder on GitHub](https://github.com/TomJamesBW/PiNetMon/tree/main/dist) (falling back
to the mirror at `https://thevarietyshow.co.uk/PiNetMon/` if GitHub can't be reached), checks it,
unpacks it to a temporary folder and runs that package's `install.sh`. A unit running the native
app gets its new build from that release's GitHub Release assets. Settings in `/etc/netmon` and your Standard/Extended Ethernet
driver choice are kept. If the installed app already matches the package, nothing is changed;
add `--force` to reinstall anyway, `--drivers standard|extended` to change the driver choice,
`--device standard|pocketterm35` to change the device build, `--app python|native` to switch app, or `--url <https://…tar.gz>` to
install a specific package. `--check` finds, downloads and verifies the package and reports
its version without installing anything. The device build and app chosen at install time are
kept automatically.

The updater uses `PiNetMon-latest.tar.gz` when it exists, otherwise the highest-versioned
`PiNetMon*.tar.gz` linked from the folder's listing. When a `<package>.sha256` file is published
beside the package, the download must match it. It only downloads over HTTPS and refuses
archives with paths outside the package folder.

To publish an update:

1. Set the release number in `VERSION` and `python/netmon/__init__.py`, and add a `CHANGELOG.md`
   entry (it becomes the release notes).
2. Run `./tools/make_package.sh` on your computer. It first runs the lint checks
   (`ruff check python`, which needs [ruff](https://docs.astral.sh/ruff/): `pip3 install ruff`),
   then writes `dist/PiNetMon-latest.tar.gz`, `dist/PiNetMon-<version>.tar.gz` and a `.sha256` for
   each, and builds the native app into `dist/native/` (this needs the .NET 8 SDK; `--python-only`
   skips it and keeps the last native build). Packages built on a Mac leave out macOS file
   attributes (such as `com.apple.provenance`), and the installer and updater ignore them in
   older packages.
3. Commit `dist/PiNetMon-latest.tar.gz` and its `.sha256`, and push to `main`. Units pick the
   release up from GitHub straight away (GitHub caches files for up to 5 minutes).
4. Run `./tools/make_package.sh --publish`. It creates the GitHub Release `v<version>` at the
   pushed commit with the versioned package, both native builds and their `.sha256` files,
   using the GitHub CLI (`gh auth login` once). Native installs and updates download from it.

Only `PiNetMon-latest.tar.gz` is kept in the repository; the versioned packages and native
builds are Release assets and are ignored by git, so the repository does not grow by tens of
megabytes per release. Releases from 2.0.5 onwards are on the
[Releases page](https://github.com/TomJamesBW/PiNetMon/releases). Uploading the same files to the
mirror (native builds in its `native/` folder) keeps the fallback current.
`PINETMON_UPDATE_BASE=<https://…folder>` points the updater at a single location of your own
instead.

## Waveshare PocketTerm35

![PocketTerm35 build: main menu with D-pad focus](docs/screenshots/45-dpad-focus.png)

`--device pocketterm35` installs a build of PiNetMon for the
[Waveshare PocketTerm35](https://www.waveshare.com/pocketterm35.htm) handheld with a
**Raspberry Pi 4B** inside. Every tool works the same; the differences are the screen,
the controls and power.

| | Standard build | PocketTerm35 build |
|---|---|---|
| **Screen** | 3.5-inch SPI panel, 480 × 320 | 3.5-inch IPS panel over HDMI, **640 × 480** |
| **Drawing** | Native size | Every font and spacing drawn natively at 4∕3 scale: sharper text, the same physical size, more room for results |
| **Touch** | Resistive; 5-point calibration; hold 6 s to recalibrate | Capacitive (Goodix GT911); no calibration needed |
| **Rotation** | Settings → Rotate screen | Fixed landscape; Rotate screen is not offered |
| **Input** | Touch and the on-screen keyboard | Touch, the built-in keyboard and the D-pad |
| **Power** | Unplug after "Safe to unplug" | Double-press the power button after "Safe to switch off" |
| **Battery** | — | "Low power" warning; charge level on the unit's LEDs |
| **Supported Pi** | Pi 3 or later | **Pi 4B only** |

### Install on a PocketTerm35

1. Flash **Raspberry Pi OS Lite** (Bookworm or Trixie) as for any Pi, then copy the
   project folder across and run:

   ```bash
   sudo ./install.sh --device pocketterm35
   sudo reboot
   ```

2. The installer copies Waveshare's touch overlay (`waveshare-35dpi-4b.dtbo`, included in
   `devices/pocketterm35/`) into the boot partition and adds a managed block to
   `config.txt`:

   ```
   # >>> PiNetMon PocketTerm35 (managed by install.sh)
   [all]
   dtparam=i2c_arm=on
   dtoverlay=waveshare-35dpi-4b
   dtoverlay=dwc2,dr_mode=host
   # <<< PiNetMon PocketTerm35
   ```

   `dwc2,dr_mode=host` switches the Pi 4's USB-C port to host mode, which the built-in
   keyboard uses. The original `config.txt` is saved once as `config.txt.netmon.bak`.
   Running the installer again replaces the block rather than adding a second one, and
   `--device standard` removes it.
3. The choice is recorded in `/etc/netmon/device`. Re-running `install.sh` without
   `--device`, and `netmon-update`, keep it.

`--piscreen` cannot be combined with `--device pocketterm35`. The installer stops on a
Pi other than a Pi 4B.

### Keyboard and D-pad

The keyboard and gaming buttons are read directly, so they work on every screen without a
desktop. The stock PocketTerm35 keyboard firmware sends A, B, X, Y, L and R as ordinary
letters, so they act as buttons only when no text box is open.

| Control | Action |
|---|---|
| **D-pad** / arrow keys | Move the white focus ring between buttons, tiles, list rows and result cards |
| **Start**, **A**, **X**, Enter, Space | Press the focused control |
| **Select**, **B**, **Y**, Esc, Backspace | Back (closes a full-text popup first) |
| **L** / **R**, PgUp / PgDn | Scroll the list or log, or turn result pages |
| Any key | Wakes the screensaver |

The first D-pad press only shows where the focus is; the next one moves it. Touching the
screen hides the ring again. Lists scroll to keep the focused row in view, and pressing
down past the last card on a page moves on to the next page.

**Typing.** Tapping or pressing a field opens a large text box instead of the on-screen
keyboard. Type on the keyboard; **Start** or **Enter** saves, **Select** or **Esc**
cancels, **Backspace** deletes and **Del** clears. Shift and Caps Lock work as normal.
Passwords are hidden as you type.

The brightness (Fn + − / =), volume (Fn + E / R / W) and screen-off (Fn + C) shortcuts are
handled by the keyboard itself and keep working as usual.

![Text entry with the built-in keyboard](docs/screenshots/27-keyboard.png)

### Battery and power

The PocketTerm35's battery board has no charge gauge the Pi can read; the **four LEDs**
beside the screen show the charge level. PiNetMon watches the Pi's own **under-voltage**
flag instead: when the battery is nearly flat it can no longer hold the 5 V supply, and an
amber **⚡ Low power** marker appears in the header of every screen. It stays for 20
seconds after the last low reading so it does not flicker. A weak USB-C charger raises the
same warning.

![Low power marker](docs/screenshots/46-low-power.png)

Settings shows a **Battery** tile in place of Calibrate touch and Rotate screen. It reads
*OK · see the battery LEDs*, *low - charge the battery*, or *OK · was low earlier*. Tap it
for System info, which repeats the reading.

To switch off, use Settings → **Shut down**, wait for **Safe to switch off**, then
**double-press the power button**. A short press turns the unit back on.

![Safe to switch off](docs/screenshots/00-shutdown-pocketterm35.png)

### PocketTerm35 troubleshooting

- **Blank screen after install:** check that the HDMI ribbon is seated and that
  `sudo netmon --info` lists a 640 × 480 framebuffer (normally `/dev/fb0`). If the panel
  comes up in another mode, PiNetMon still draws at that size, scaled to fit; forcing the
  mode with `video=HDMI-A-1:640x480@60` in `/boot/firmware/cmdline.txt` fixes it.
- **No touch:** `sudo netmon --info` should show a Goodix touch device. If it does not,
  check that the `config.txt` block is present and that nothing else uses GPIO 2, 3 or 4.
  If touch works but lands in the wrong place, stop the service and run
  `sudo netmon --calibrate` once.
- **No keyboard:** `sudo netmon --info` lists the keyboard (`My Custom Pico Keyboard`).
  If it is missing, check the `dtoverlay=dwc2,dr_mode=host` line and reboot.
- **No battery reading:** expected; see [Battery and power](#battery-and-power).

---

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
- **Hold anywhere for 6 seconds** to recalibrate the touchscreen (standard build).
- **PocketTerm35:** the D-pad and keyboard work everywhere; see [Keyboard and D-pad](#keyboard-and-d-pad).

---

## Menu tabs

Twenty-six tools are grouped into five fixed pages. Tap **Link** (orange),
**Tests** (green), **Cloud** (violet), **Discover** (blue) or **Device** (brown) in the side
rail (top row in portrait, where Discover may be shortened to *Scan*). Link, Tests, Discover
and Device follow the T568B pair colours; Cloud is violet because Ethernet only has four
pairs. Each tab's colour carries through to its tools' header marker and main action button.
Every tab fits on one screen. Tap a tool tile to open it; Back returns to the same tab.

![Tests tab](docs/screenshots/01b-menu-tests.png)
![Cloud tab](docs/screenshots/01e-menu-cloud.png)
![Discover tab](docs/screenshots/01c-menu-discover.png)
![Device tab](docs/screenshots/01d-menu-device.png)

---

## AutoTest and portable reports

Open **Link → AutoTest**. AutoTest runs bounded IPv4 checks on one adapter. Quick and
Office profiles inspect the current connection. Selecting **Wi-Fi connection** explicitly
switches the selected Wi-Fi adapter to the requested SSID for testing, then attempts and
checks restoration of the previous connection. AutoTest does not run cable tests or change VLANs.

![AutoTest setup](docs/screenshots/41-autotest-setup.png)

1. Enter the **Site** and **Outlet / location**. Site is required; outlet is optional.
   Technician and short job notes are optional. Settings' device name is included.
2. Choose **Test adapter**. Auto resolves the currently selected normal interface when you
   start; that specific adapter is retained for the whole run.
3. Choose **Test profile**:
   - **Quick connection:** link, current addressing, gateway ICMP, DNS, TCP service and HTTPS.
   - **Office network:** Quick plus passive switch/VLAN discovery, DHCP DISCOVER,
     short gateway stability testing and NIC counter changes.
   - **Wi-Fi connection:** selected SSID visibility, authentication/association and time
     to connect, then Quick checks, association details, stability and counter changes.
4. Tap **Profile** to edit a copy of a built-in profile. Choose checks and expectations:
   minimum link speed, IPv4 subnet, gateway, DNS override, expected VLAN, DNS/service
   hostname, optional internal DNS name, TCP port, discovery window (3–65 s) and ping count.
   Built-in profiles remain available; named custom profiles persist in configuration.
   To build a profile on a laptop instead, use [AutoTest-ProfileCreator.html](#autotest-profile-creator)
   and choose **Test profile → Import from USB…**.
5. Choose **Reports / storage**: on device or a detected USB partition, then **Run AutoTest**.
   Labels, profile and destination remain selected for the next outlet.

### Wi-Fi SSID and password testing

Choosing the Wi-Fi profile opens its editor. Select **Wi-Fi SSID** to scan and choose a
network, or enter a hidden SSID manually. Choose the Wi-Fi adapter when more than one is
available. Select the security mode and enter the masked **Wi-Fi password (RAM only)**.
Wi-Fi connection can also be enabled as a check in a custom profile; it always runs first.

![Wi-Fi profile and session password](docs/screenshots/44-autotest-wifi.png)

SSID and security mode are saved with the profile. The password stays in memory for the
current PiNetMon session and must be entered again after an app restart. It is excluded
from configuration, saved network profiles, JSON, embedded HTML and RAW output. Cancelling
the profile editor discards newly entered credentials.

The test supports **Open**, **WPA2/WPA3 Personal** and **WPA3 Personal** through a
NetworkManager-managed adapter; actual security support depends on the radio/firmware.
Enterprise/802.1X, WEP and OWE connection testing are not implemented here. Existing
passive Wi-Fi link checks remain available without a connection test.

Reports separate SSID visibility/freshness, association/authentication, connection time
and IPv4 configuration. BSSID, signal, channel and safe state/reason codes are included.
An authentication failure is not labelled proof of a wrong password: RF, AP policy and
unsupported security can cause similar failures. If the requested SSID never becomes ready
or is lost, later connectivity probes are skipped instead of testing a prior network.

The temporary connection is removed after testing. Restoration failures produce a
**Wi-Fi recovery** warning; an intervening manual connection change is preserved.
NetworkManager's volatile/client-bound connection API prevents the temporary profile
from being saved to disk. No existing network profile is edited.

![AutoTest results](docs/screenshots/42-autotest-results.png)
![Custom AutoTest profile](docs/screenshots/43-autotest-profile.png)

**Cards / RAW** retain the same test and page positions. Tap cards for complete details,
expected values and available evidence. Stop or Back cancels remaining probes; a partial
report is still saved and explicitly marked **Cancelled**. Unknown/skipped checks cannot
produce an all-pass result by themselves.

**Overall result:** any Fail makes the run **Fail**; otherwise any Warning makes it **Warning**.
If everything else passed, Unknown checks (a gateway that ignores ping, a switch that
advertises nothing) no longer turn the run Unknown: it is **Pass (with Unknown)**, so you can
see at a glance that nothing failed but something could not be confirmed. Only a run with
no passing check at all is **Unknown**. The report reader shows reports saved by earlier
versions the same way.
After a completed test, **Next outlet** keeps the site/profile/storage and prompts for a
new outlet, clearing outlet-specific notes.

**VLANs are separate observations:** **Advertised VLAN** shows LLDP/CDP native/PVID information.
**Tagged VLANs observed** shows IDs from passive 802.1Q traffic, including QinQ tags and
Linux capture metadata when the NIC strips a tag. Tagged traffic does not require CDP.
No tags observed during the window is inconclusive, and a tagged ID does not prove the
port permits the Pi to transmit on that VLAN. Port Info also has a tagged-VLAN card.

**Check VLAN using** (in Profile) chooses how the expected VLAN is judged. **Switch
advertisement** (the default) compares it with the LLDP/CDP native/PVID. **Tagged traffic**
suits switches such as UniFi that tag VLANs without advertising them: the expected VLAN
passes when 802.1Q frames for it are seen, and VLAN 1 also passes on untagged (native)
traffic. A missing advertisement is then shown as skipped rather than unknown. An expected
VLAN that is not seen is a warning, because an access port carries its VLAN untagged and a
quiet VLAN may send nothing during the window.

DNS uses the selected source address **and** Linux device binding; TCP and HTTPS are also
bound to the selected adapter. Gateway checks never fall back to another adapter's route.
HTTP error statuses still establish an HTTPS response; they do not prove application
health. ICMP silence, missing advertisements and unsupported counters remain inconclusive.
The clock sync flag is audited locally; this does not itself test an NTP server.

### Saving and recovering reports

Finished runs automatically save versioned JSON plus **reportreader.html**. UTC start/end
times, the Pi timezone, independent elapsed duration and clock-synchronisation state are
recorded automatically. Unsynchronised/unknown clocks are labelled **Time unverified**.

Local reports are stored beneath **/var/lib/netmon/report-library/**, falling back to
**~/.local/share/netmon/report-library/** when the system location is not writable.
A 100 MB limit stops new local saves rather than deleting old records. Use **Reports /
storage → Browse saved reports**, open a record, then **Save / copy report** to copy it to USB.

If saving fails, choose **Save / copy report** to retry locally or to another USB drive.
**Technician / notes → Last AutoTest** also reopens the last retained result. Unsaved results
in memory do not survive a power cut. A reader-refresh failure leaves the saved JSON intact.
Saves use temporary files, fsync and atomic replacement.

### Read the USB stick on another computer

~~~text
USB root/
  reportreader.html
  PiNetMon/
    reports/
      <UTC-time>_<site>_<outlet>_<unique-id>.json
~~~

PiNetMon automatically installs/refreshes the reader when a supported USB partition is
inserted, and refreshes it after each report export. The reader embeds the stick's current
reports, so **double-click reportreader.html** to browse them without internet, browser
file-access changes, dependencies or a local server.

It supports site/outlet/device search, status filtering, diagnostic evidence, JSON
import/download, and **Print / Save PDF** through the laptop browser. **Open JSON files**
or **Open reports folder** loads reports added manually after the embedded snapshot.
No reports are uploaded. JSON records are editable evidence, not signed certificates.

The embedded snapshot is capped at 500 reports / 25 MB, with a visible notice at the limit.
Original JSON files remain untouched; more can be imported in batches. Invalid,
unsupported or oversized (>2 MB) files are reported rather than silently displayed.

Use **AutoTest → Eject** before removing the stick. It waits for report operations and
suppresses automatic remounts until the drive is removed. Packet capture mount/eject
operations share the same storage lock; the watcher leaves a capture-owned drive alone.
Automatic installation can be disabled with **usb_report_reader: false** in configuration.
The laptop must support the filesystem; FAT32/exFAT are usual portable choices.

[Open the sample reader](docs/report-examples/reportreader.html). Its four reports are
clearly labelled **simulated examples**, not physical test results.

To refresh a reader manually in an existing directory:

~~~bash
cd /opt/netmon && python3 -m netmon.reports /path/to/mounted/USB   # Python app installed
~~~

### AutoTest Profile Creator

**AutoTest-ProfileCreator.html** builds AutoTest profiles in any browser, offline, with
drop-downs and tick boxes instead of the touchscreen keyboard. [Make USB ready](#make-usb-ready)
puts it at the root of the drive.

![AutoTest Profile Creator in a browser](docs/screenshots/58-profile-creator.png)

1. Double-click **AutoTest-ProfileCreator.html** on the USB drive. Choose **Start from**
   (Quick, Office, Wi-Fi or empty), name the profile and tick the checks. Sections light up
   when a ticked check uses them; the summary shows what still needs fixing.
2. **Save to PiNetMon USB…** (Chrome, Edge): pick the USB drive and the file is written to
   `PiNetMon/profiles/`. Other browsers download the file; copy it to `PiNetMon/profiles/`.
3. On the unit: **AutoTest → Test profile → Import from USB…**, then tap the profile. It is
   copied into the on-device library and selected, so the drive can be removed.

![Import a profile from USB](docs/screenshots/54-autotest-import.png)

Each profile has an ID. **Open a profile…** in the creator edits an existing file and keeps
its ID, so importing it again updates the copy on the unit rather than adding a second one.
Wi-Fi passwords are never stored in profile files; the unit asks when the test starts.

~~~text
PiNetMon/profiles/<name>_custom-<id>.json
  {"schema": "pinetmon.autotest_profile", "schema_version": 1, "profile": {...}}
~~~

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
- **View:** cycles through the current **Cards** screen, **RAW** command output, then
  **Chart**. The ping job continues while you switch views; page positions are retained.
- **Chart** fills the space beneath the header with **loss %**, **average response time**
  and **last response time** in milliseconds, plus a large RTT history graph. Connected
  points show replies; red vertical lines mark no reply. It shows the latest 200 results,
  while the summary covers the whole test. Start/Stop and the view switch remain available.
  Average response time measures latency, not network throughput.

![Ping full-screen chart](docs/screenshots/04b-ping-chart.png)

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
- **Public IP / ISP:** the card shows the public address your traffic leaves from and the
  provider that owns it, with its AS number (for example `Example Broadband Ltd (AS64500)`). The
  log adds the approximate town and country. Cloudflare looks these up from its speed-test
  metadata service; Ookla reports them itself. Useful for confirming which line or failover
  circuit a site is really using.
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

## Port Spoof

![Port Spoof](docs/screenshots/59-port-spoof.png)

Makes this unit look like a server, so you can check what a VLAN ACL, switch or firewall lets
through. Open ports here, then scan this unit from the other side of the rule: another
PiNetMon's [Port Scan](#port-scan), `nmap`, or `Test-NetConnection <ip> -Port 443` on Windows.

- **Tap a port** to toggle it. **Open** means PiNetMon listens on that TCP port on every
  address, IPv4 and IPv6. **Shut** means nothing listens, so this unit refuses the connection.
- **Common ports** are listed: FTP, SSH, Telnet, SMTP, DNS, HTTP, POP3, MS RPC, NetBIOS, IMAP,
  LDAP, HTTPS, SMB, MS SQL, MySQL, RDP, SIP, VNC, 8080, 8443 and 9100.
- **+ Add ports** opens any other ports, as a list or ranges (`8000,9000-9005`). They appear
  at the top marked *added* and are kept for next time. **Clear added** shuts and removes them.
  Up to 64 added ports; up to 256 open at once.
- **Shut all** closes every port opened here.
- The top line shows how many ports are open and the address to scan. Each open port counts
  the connections it received, with the last source address. A hit proves the traffic got
  through the path and reached this unit.
- **IN USE** means another service on this unit already listens on that port (SSH, or
  445 while Host SMB is on). It is open whatever you choose here and cannot be shut from this
  screen.

**Reading the scan from the other side:**

| This unit | Scanner reports | Meaning |
|---|---|---|
| Open | open | The rule allows the port. |
| Open | filtered (no reply) | Something in the path drops it. |
| Open | closed (refused) | A firewall in the path rejects it with a reset, or you scanned the wrong address. |
| Shut | closed (refused) | The path is open; nothing is listening. |
| Shut | filtered (no reply) | Something in the path drops it before it reaches this unit. |

Each connection receives the one-line banner `<device name> port spoof tcp/<port>`, which
PiNetMon's Port Scan shows under the port, so you can tell the answer came from this unit and
not from another device using the address. The connection then closes.

Ports stay open when you leave the screen, so you can carry on testing. They close when you
shut them, when PiNetMon restarts, or when the unit restarts or shuts down. Port Spoof is TCP
only. Anyone who can reach this unit can connect to an open port; nothing else is served.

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

### Capture Reader (capturereader.html)

![Capture Reader: packet list and decode](docs/screenshots/capture-reader.png)

Like the AutoTest and heat map readers, each drive with captures on it gets an offline
**capturereader.html** at its root. Double-click it on any computer; no software or internet
connection is needed and nothing is uploaded.

```
capturereader.html                                      the reader
netmon-captures/capture-<date>-<time>-<iface>-<id>.pcap  the recording
netmon-captures/<same name>.pcap.summary.json            its summary, written by PiNetMon
```

- **Summary** for every capture is built in: the same packets, duration, throughput,
  warnings, protocols, talkers, conversations, services, DNS names, ICMP and layer 2 figures
  as the results screen on the unit, plus the interface and filter used.
- **Open the .pcap** (button, or drag it onto the window) to read it in the browser. You then
  get the **Packets** tab: a Wireshark-style list (number, time, source, destination,
  protocol, length, info) coloured by type, with a decode of each packet (Ethernet, VLAN,
  ARP, IPv4/IPv6, TCP/UDP, ICMP, DNS/mDNS/LLMNR, DHCP, HTTP, TLS with the server name, NTP,
  LLDP, CDP and STP) and a hex view that highlights the bytes of the field under the pointer.
- **Filter** the list with words like `dns`, `host 10.0.0.5`, `tcp port 443`, `vlan 20`,
  `syn or rst`, `not arp`, or any text in the Info column. **Filter help** lists them all.
  Click a row in the summary (a talker, conversation, service or DNS name) to jump straight
  to those packets. **Export CSV** saves the filtered list.
- The reader opens files of any size from PiNetMon or tcpdump (classic `.pcap`); the packet list
  holds the first 250,000 packets and the summary counts them all. Save pcapng files from
  Wireshark as "Wireshark/tcpdump - pcap" first.

The summary is written when the capture's results finish analysing on the unit, and the reader is
refreshed whenever the drive is plugged in. Captures copied on from elsewhere are listed
without a summary: open the file in the reader, or tap it under **Files** on the unit. From a
shell, `python3 -m netmon.tools.capreader <drive> --analyse` summarises every capture on a
mounted drive.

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
- **Buttons:** ↻ Scan, Channels, **Heat map** (see [Wi-Fi heat map](#wi-fi-heat-map)), Hidden…
  (join a network that doesn't broadcast its name), Disconnect. Portrait shows them on two rows.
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

### Wi-Fi heat map

![Wi-Fi heat map viewer with a floor plan](docs/screenshots/51-heatmap-viewer.png)

Walk the site, take a reading at each spot, then open **heatmap.html** on any computer to
see the coverage over your floor plan. The unit can't tell where it is, so the position
comes from you, in one of two ways:

- **Grid on the unit:** enter rows × columns (up to 12 × 16) before starting. Tap the cell
  you're standing in, or let PiNetMon move on to the next cell in walk order after each
  reading. Recording a cell again replaces its reading.
- **Numbered points:** leave the grid off. Readings are numbered 1, 2, 3… and heatmap.html
  lays them on the grid in your walk order. If you took one in the wrong place, drag it.

**On the unit:** Wi-Fi → **Heat map**.

![Heat map setup](docs/screenshots/48-heatmap-setup.png)

| Setting | Meaning |
|---|---|
| **Survey name** | Shown in the viewer and used in the file name. |
| **Grid on the unit** | `rows x columns`, for example `4x6`; blank for numbered points. |
| **Walk order** | **Snake** (row A left to right, row B right to left…) or **Row by row**. Sets which cell comes next on the unit and the starting order in the viewer. |
| **Scans per point** | 1, 2, 3 or 5 full scans averaged per point (about 4 s each). Three is a good balance. |
| **Wi-Fi adapter** | Which radio scans, shown with its type and MAC. Readings depend on the adapter and its antenna, so use the same one for surveys you compare. If the driver reports that the radio cannot scan some 5 GHz access point channels (36–165) that the regulatory country permits, setup and the survey screen say which, for example *wlan0 cannot scan 5 GHz ch 149–165 (country GB)*: APs on those channels will be missed, so use an adapter that supports them. Channels the country does not permit, such as UNII-4 (169–177) in the UK, are not warned about. The Pi's onboard radio is a known exception: its driver lists 149–165, but its firmware does not scan them, so PiNetMon warns about those channels for it. Use a USB adapter for surveys that include UNII-3. |
| **Save to** | A USB drive (recommended: you get heatmap.html) or the unit. |

![Grid survey in progress](docs/screenshots/49-heatmap-survey-grid.png)

Stand at the highlighted cell, hold the unit still and press **● Record**. Every network
heard is scanned the chosen number of times and averaged. Recorded cells are coloured by
signal (green −67 dBm or better, amber to −75, red below) for the network chosen with
**Show:**, which starts on the network the unit is connected to. **Undo last** removes the
latest reading. **Save & export** writes the survey; save again after adding more points
and the same file is updated. The survey in progress is also kept on the unit, so if the
app restarts, setup offers **Resume**.

![Numbered-point survey](docs/screenshots/50-heatmap-survey-points.png)

Without a grid, readings are listed newest first; tap one for every network heard there.

**On the USB drive** PiNetMon writes:

```
heatmap.html                          offline viewer with every survey on the drive built in
PiNetMon/surveys/<time>_<name>_<id>.json
```

Open **heatmap.html** in any browser; nothing is uploaded. Then:

1. Pick the survey on the left.
2. Set **grid rows and columns** and the **area width and depth in metres**. A survey
   made with a grid starts with that grid; numbered points start on a near-square grid.
3. Choose **Walk order** and **First point** (which corner you started in) to place
   numbered points. Drag any point to the cell where it was taken; the two points swap.
   **Reset moved points** undoes the drags.
4. **Floor plan image** adds a PNG or JPG underneath. Stretch it to the area: set the
   width in metres and the depth follows the image's proportions.
5. Choose what to map: **any network** (the strongest signal at each point), one
   **network name** (its strongest access point), one **access point** with every SSID and
   radio it broadcasts, or a single **BSSID**, optionally limited to one **band**.
   Access points group the per-SSID BSSIDs that Meraki and similar APs derive from their own
   MAC (first octet changes per SSID; Meraki's 5 GHz radio also changes the third octet,
   `e5` → `f5`). They are listed as `xx:c3:e5:e1:df:40`, which matches the AP's MAC in the
   dashboard apart from the first octet.
6. **Raw data** lists every point; click a row for every network heard there, with the
   average, minimum and maximum signal and how many of the scans heard it.

The page shows which adapter scanned: interface, type, MAC, driver and regulatory
country. When the adapter could not scan some 5 GHz channels, a warning names them; access
points on those channels are not in the survey at all. Surveys made before 1.2.8 show the
interface only.

**Save PDF report** downloads an A4 PDF: the survey details (including the scanning
adapter and any channel warning) and summary figures, the heat
map with its floor plan and legend, the raw data table, and every access point heard at
each point. It follows the network and band chosen on the page. It is made in the browser, so no print dialog or internet connection is
needed. **Save heat map PNG** downloads just the picture with a title and legend; **Save raw
data CSV** downloads one row per point per access point. Layout choices are remembered in that
browser. The colours run from −90 dBm (red) to −30 dBm (green); −67 dBm is the usual
target for voice and video, −72 dBm for data.

The heat between points is estimated (inverse-distance weighting) and fades out away from
any reading, so take readings where people actually work, and more of them near walls and
doors. An example survey and floor plan are in `docs/heatmap-example/`: open its
`heatmap.html`, then load `example-floor-plan.png`.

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

### Radar

Tap **Radar** (beside the adapter chip) for a radar view of the same scan.

- **Distance from the centre** is the estimated range on a log scale: rings at 1, 3 and 10 m,
  30 m+ at the edge. It uses an 8-second median of the signal, and the device's advertised
  power where it gives one (otherwise a typical BLE figure of −59 dBm at 1 m). Walls, bodies
  and phone cases all shift it, so read it as near / middling / far.
- **The angle means nothing.** One radio measures strength, not direction. Each device keeps a
  fixed position around the ring (from its address) so it doesn't jump about between refreshes.
- **Shapes:** amber diamond = tracker, blue square = beacon, circle = anything else; hollow =
  not heard for 30 s.
- **Buttons:** ■ Stop/▶ Scan, **Show** (shared with the list view) and **Labels** on/off. The
  side list shows devices nearest first; tap a row or a blip for its details.

### Find a device

On any device's detail screen, tap **Find this device** to search for it by signal strength,
getting "warmer" or "colder" as you move.

- While this screen is open, the scanner checks that one device **five times a second**
  instead of once, so the meter reacts quickly.
- **The pulse** shows the live reading, averaged over 2 seconds, and pulses faster as the
  signal gets stronger (from 1.6 s per pulse far away to 0.3 s right beside it). There's no
  sound, because the Pi runs with audio switched off.
- **Warmer / Colder** compares the last 2 seconds with the 6 seconds before them. It needs a
  change of 3 dB or more; anything smaller shows as Steady. An arrow shape shows the
  direction, so it doesn't rely on colour alone.
- **The Far–Near meter** has a white tick at the **peak** reading. Use **Reset peak** when you
  start a new search. The graph shows the last 60 seconds, with the peak as a dashed line.
- **Tips:** move slowly and give it a couple of seconds after each step. Your body blocks
  2.4 GHz signals, so turn round on the spot to find the strongest heading. With a directional
  antenna on a USB dongle, turn the unit round and watch for the peak.

---

## SNMP

![SNMP results](docs/screenshots/63-snmp.png)
<details>
<summary>Show RAW evidence</summary>

![SNMP RAW evidence](docs/screenshots/63-snmp-raw.png)

</details>

Open **Discover → SNMP** to read a switch, router, printer or server over **SNMP v1 or v2c**
(read-only: only GET requests are sent; v3 is not supported). Enter the device's address
(blank uses the gateway) and tap **Community** to set the read community (default `public`,
masked on screen).

- **System**: name, vendor (from the sysObjectID), description, uptime, location and contact.
- **Interfaces**: how many are up, with every interface's name, state, speed and description
  in RAW.
- **Find**: which port a device is on. Blank looks for this Pi's own MAC, so you can find the
  port you're plugged into; or enter a MAC (any format) or an IP address (resolved from this
  Pi's ARP table, then the device's). PiNetMon reads the VLAN-aware Q-BRIDGE table, then the
  standard BRIDGE-MIB, then on Cisco IOS the per-VLAN tables (`community@vlan`). A port that
  carries more than four MACs is flagged as a likely uplink: query the next switch down.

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

## Make USB ready

![Make USB ready](docs/screenshots/55-make-usb-ready.png)

**Device → Make USB ready** turns any USB drive into a PiNetMon drive. Tap the drive, then
**Make USB ready** and tap again within four seconds to confirm. **Everything on the drive is
erased.** The drive the Pi is running from is never listed.

The drive gets one partition, formatted **exFAT** (FAT32 if the exFAT tools are missing) so
Windows, macOS and the Pi can all read and write it, and captures can exceed 4 GB. It is
labelled **PiNetMonUSB**: exFAT and FAT32 labels are limited to 11 characters, so
"PiNetMon-USB" cannot be used. Drives over 2 TB get a GPT partition table.

~~~text
USB root/
  reportreader.html              AutoTest report reader
  heatmap.html                   Wi-Fi survey heat map viewer
  capturereader.html             packet capture reader
  AutoTest-ProfileCreator.html   build AutoTest profiles in a browser
  README.txt                     what goes where
  PiNetMon/reports/              AutoTest reports
  PiNetMon/surveys/              Wi-Fi surveys
  PiNetMon/profiles/             AutoTest profiles to import
  netmon-captures/               packet captures
  Share/                         shared over the network by Host SMB
~~~

When it finishes the drive is unmounted and safe to remove. The readers refresh themselves
whenever the drive is plugged back in. A drive that Host SMB is sharing cannot be erased.

## Host SMB

**Device → Host SMB** shares the **Share** folder of a drive prepared with
[Make USB ready](#make-usb-ready), so a laptop can copy files to and from it over the network:
configs, firmware, photos of a comms cabinet, or captures and reports you have moved there.

| Off: set up | On: sharing |
|---|---|
| ![Host SMB setup](docs/screenshots/56-host-smb-setup.png) | ![Host SMB sharing](docs/screenshots/57-host-smb-on.png) |

1. Plug in the drive. Only drives labelled **PiNetMonUSB** are offered; tap the USB field to
   choose between several. **Rescan** after plugging one in.
2. Set the **User** (1–32 letters, digits, `.`, `-` or `_`) and **Password** (8–64 characters).
   The username is remembered; the password is kept in memory only and asked for again
   after a restart.
3. Choose the minimum protocol: **SMB 2.0 or newer** (default; works with Windows 8 and
   later, macOS and Linux) or **SMB 3.0 or newer** (encrypted when the client supports it).
   SMB1 is never offered.
4. **Turn on sharing.** The screen lists each address, for example:
   - Windows: `\\192.168.10.37\Share` in File Explorer
   - macOS: Finder → Go → Connect to Server → `smb://192.168.10.37/Share`

The share stays on while you use other tools and if the PiNetMon app restarts. It ends when
you tap **Turn off sharing** or the unit reboots or shuts down. Turning it off stops the
server, flushes and unmounts the drive (safe to remove) and deletes the runtime password
database. Eject on other screens is refused while the drive is shared.

**Security.** Anyone on the same network who has the username and password can read and
change files in Share; nothing outside Share is published and guest access is never allowed.
PiNetMon runs its own Samba server (`smbd`) as the temporary unit `pinetmon-smb`, with its
configuration under `/run/netmon/smb` (cleared at boot). Logins map to the locked
`pinetmon-smb` system account. The installer turns off the always-on Samba services
(`smbd`, `nmbd`) so they cannot hold port 445; re-enable them yourself only if you do not
use Host SMB. NetBIOS browsing is off, so connect by address rather than looking for the
unit under Network.

## Settings and System info

![Settings](docs/screenshots/25-settings.png)

Each tile shows its current value underneath:

- **Device name** opens the on-screen keyboard. The saved name appears beneath PiNetMon
  on the next boot or app restart. Clear it and tap OK to restore the default tagline.
  Names can contain spaces (up to 80 characters); long names shrink or show an ellipsis.
- **Interface** opens the interface picker.
- **Wi-Fi country** sets the regulatory country.
- **Bluetooth adapter:** Auto, onboard or USB.
- **Screensaver:** 5/10/30 minutes or off.
- **iperf3 server** for the LAN speed test.
- **Calibrate touch** and **Rotate screen** (standard build). The PocketTerm35 build shows
  **Battery** instead.
- **System info**.
- **Restart app**.
- **Console** drops to a Linux login on the panel so you can use `bash` locally; type `exit`
  to come back to PiNetMon (see [Console (bash) on the panel](#console-bash-on-the-panel)).
  Shown on the PocketTerm35, and on the standard build while a USB keyboard is plugged in.
- **Reboot** and **Shut down** are red and need a second tap within 3 s to confirm. Always
  shut down here before pulling the power, to protect the SD card.

![System info](docs/screenshots/26-system-info.png)

- **Hardware and OS:** model, OS, kernel, uptime.
- **CPU temperature**, shown amber above 70 °C.
- **Power:** `OK`, or **under-voltage / throttling warnings**. Under-voltage means a weak
  power supply or cable, which causes flaky behaviour.
- **Usage:** memory and disk.
- **Every interface and Bluetooth adapter**, with state.
- **PiNetMon's own details:** device build, display, touch device, keyboard (PocketTerm35)
  and any missing tools.

---

## On-screen keyboard

![On-screen keyboard](docs/screenshots/27-keyboard.png)

Standard build only; the PocketTerm35 uses its built-in keyboard (see
[Keyboard and D-pad](#keyboard-and-d-pad)). Opens whenever you tap a field. The number row and the `.` `-` `:` `/` characters are always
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

After 5 minutes without a touch (adjustable in Settings), a ball bounces around the screen,
changing colour at each wall. The footer shows the time, interface and IP. **Touch
anywhere to wake.** That touch is swallowed, so it never presses a button underneath.
Captures, scans and speed tests keep running in the background.

---

## Portrait layout

Landscape is the default for new installs. Saved portrait and explicit rotations are
preserved.

### Rotate screen

Device → Settings → **Rotate screen** shows an arrow at each edge. Hold the unit the way you
want to use it and tap the arrow that points **up**. The panel asks you to confirm, showing
the result (for example **Portrait · 270°**). Tap **Rotate**, and the app saves the new
angle and restarts with that edge at the top. Tapping the arrow that's already at the top
changes nothing, and **Cancel** or **Back** leaves things as they were.

Touch calibration is turned with the picture, so taps still land in the right place after the
restart and you don't need to recalibrate. If touch ever does feel off, hold the screen for
6 seconds to recalibrate.

The 320 × 480 layout retains the same four menu tabs and uses a vertical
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

![SPI boot screen](docs/screenshots/00-boot-pocketterm35.png)

Set **Device → Settings → Device name** to label your unit on the boot graphic:

![Boot screen with a device name](docs/screenshots/00-boot-named-pocketterm35.png)
![Pi Restarting](docs/screenshots/00-restarting-pocketterm35.png)
![Shutdown in progress](docs/screenshots/00-stopping-pocketterm35.png)
![Safe power removal preview](docs/screenshots/00-shutdown-pocketterm35.png)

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

Enter a hostname to check the gateway, IPv4 DNS, TCP 443 and HTTPS. The last card shows
the **public IP and ISP** the link reaches the internet through (on the second page of cards).
It's for information only: if the lookup fails, the card says "Lookup unavailable" and the
other results still stand. A blocked gateway ping does not stop later stages. HTTPS verifies certificates and uses the resolved IP.
Even an HTTP error confirms an HTTPS response, not a healthy application. The results
shown here are simulated. All three tools support Graphical/RAW, Start/Stop and Back.

## Cloud tools

The **Cloud** tab checks the services a site depends on beyond its own network. All six use
the same Start/Stop, Cards/Raw and paging as the other diagnostics, send only short UDP/TCP
probes from the selected interface, and change nothing on the Pi. The target field is
optional in each: leave it blank for the defaults.

### 365 / Teams

![365 / Teams results](docs/screenshots/51-365-teams.png)
<details>
<summary>Show RAW evidence</summary>

![365 / Teams results RAW evidence](docs/screenshots/51-365-teams-raw.png)

</details>

Checks DNS, TCP connect time and TLS to **Entra sign-in** (login.microsoftonline.com),
**Exchange Online**, **Teams**, the **Microsoft 365 portal** and **Microsoft Graph**. Enter
your tenant name (`contoso`, `contoso.onmicrosoft.com` or a SharePoint URL all work) to add
**SharePoint** and **OneDrive**.

- **TLS inspection:** if a certificate isn't trusted, PiNetMon reads who signed it. A firewall
  that re-signs Microsoft traffic (Fortinet, Palo Alto, Zscaler…) is named on the card, and a
  verdict recommends bypassing inspection for Microsoft 365, as Microsoft advises. A trusted
  certificate from a non-Microsoft issuer is flagged the same way.
- **Latency:** over 100 ms to a service is flagged; that usually means a distant internet
  breakout, a proxy or a VPN hairpin.
- **Teams media:** sends STUN and TURN probes to the Teams transport relay
  (`worldaz.tr.teams.microsoft.com`) on **UDP 3478** (control), **3479** (audio), **3480**
  (video) and **3481** (screen sharing), then checks **TCP 443** to the relay. Any reply proves
  the UDP path. No reply on any port means Teams will fall back to TCP, which hurts call
  quality; allow outbound UDP 3478-3481 to 13.107.64.0/18, 52.112.0.0/14 and 52.122.0.0/15.
  A single port without a reply is shown amber rather than red, as the relay may simply not
  answer that probe.

Verdict cards come first; the per-service evidence follows. The screenshots use simulated
results.

### NAT / STUN

![NAT / STUN results](docs/screenshots/52-nat-stun.png)
<details>
<summary>Show RAW evidence</summary>

![NAT / STUN results RAW evidence](docs/screenshots/52-nat-stun-raw.png)

</details>

Sends STUN requests from **one UDP socket** to Google's and Cloudflare's STUN servers (or
your own `host[:port]`) and compares the public address and port each one sees:

| Result | Meaning |
|---|---|
| **Endpoint-independent (friendly)** | Same public address and port for every destination. UDP hole-punching works: Meraki AutoVPN, Teams direct media. |
| **Symmetric (unfriendly)** | The public port changes per destination. Meraki AutoVPN reports "Unfriendly" NAT and peers must relay. Fix with a 1:1/static NAT or a fixed source-port rule on the upstream device. |
| **Public address changes** | Different servers saw different public IPs: a load-balanced WAN or a carrier NAT pool. |
| **No STUN replies** | Outbound UDP is blocked or filtered. |
| **None** | The interface itself has a public address. |

It also flags **carrier-grade NAT** (a 100.64/10 address on the link) and compares the UDP
public address with the one seen over **HTTPS**; a difference means TCP and UDP leave by
different routes or WANs.

### NTP Check

![NTP Check results](docs/screenshots/53-ntp-check.png)
<details>
<summary>Show RAW evidence</summary>

![NTP Check results RAW evidence](docs/screenshots/53-ntp-check-raw.png)

</details>

Queries the **gateway**, the servers **this Pi** is configured to use (chrony or
systemd-timesyncd), any server you enter (a domain controller, say) and public NTP
(**time.cloudflare.com**, **pool.ntp.org**, **time.windows.com**, **time.google.com**) on
UDP 123.

- **This Pi's clock** is compared with the consensus of the servers that answered. More than
  5 minutes out is red, because Kerberos (Active Directory sign-in) fails beyond that.
- Each server is shown as **Agrees** or by how far it is from the others, with its
  stratum, reference and network delay. A server that disagrees by over a second is red.
- **Not synchronised** (stratum 16 or the leap "alarm" flag) and **kiss-o'-death** replies
  (RATE/DENY) are reported. A gateway that doesn't answer is amber, as many routers don't
  serve time; if no public server answers, outbound UDP 123 is flagged as blocked.

### Meraki Cloud

![Meraki Cloud results](docs/screenshots/60-meraki-cloud.png)
<details>
<summary>Show RAW evidence</summary>

![Meraki Cloud RAW evidence](docs/screenshots/60-meraki-cloud-raw.png)

</details>

Checks what a Meraki AP, switch or MX plugged into this port needs from the internet:

- **DNS and TLS** to `dashboard.meraki.com` and `api.meraki.com`, noting whether the
  dashboard resolves into Meraki's published ranges and flagging TLS inspection.
- **Backup cloud ports** TCP 443, 80, 7734 and 7752. *Open* passes, *Refused* is amber (the
  host or a rejecting firewall reset it), *No answer* is red (dropped). Leave the target blank
  to test against the dashboard, or enter a cloud address from the dashboard's
  **Help → Firewall info** page for an exact test.
- **NTP** to `pool.ntp.org` on UDP 123, which Meraki devices require.
- **AutoVPN NAT**: the same STUN test as NAT / STUN. *Unfriendly* means the public port changes
  per destination, which is what Meraki reports as "NAT unfriendly".

UDP 7351, the main device-to-cloud tunnel, can't be confirmed from a non-Meraki device. If a
Meraki device's status page says it is "using the backup cloud connection", 7351 is blocked.
Verdict cards (ports, AutoVPN, inspection) lead the results.

### Proxy / Captive

![Proxy / Captive results](docs/screenshots/61-proxy-captive.png)
<details>
<summary>Show RAW evidence</summary>

![Proxy / Captive RAW evidence](docs/screenshots/61-proxy-captive-raw.png)

</details>

Finds anything sitting between this port and the internet:

- **Captive portal**: fetches the Google and Microsoft connectivity-check URLs without
  following redirects. A redirect or a different page means a sign-in portal is in the way.
- **Proxy headers** (Via, X-Cache, Squid, Zscaler, Blue Coat, FortiGate…) added to responses.
- **HTTP vs HTTPS egress**: compares the public address Cloudflare sees for plain HTTP and for
  HTTPS. Different addresses mean web traffic goes through a proxy.
- **WPAD**: looks up `wpad` in the DNS search domain and lists any `PROXY` entries in
  `wpad.dat`.
- **TLS inspection**: checks who signed the certificates of Google, Microsoft, Cloudflare,
  GitHub and Wikipedia (plus a site you enter). A certificate this Pi doesn't trust, or one
  from a CA that isn't a public one (a firewall's own CA that IT has deployed), is flagged.

### Egress Ports

![Egress Ports results](docs/screenshots/62-egress-ports.png)
<details>
<summary>Show RAW evidence</summary>

![Egress Ports RAW evidence](docs/screenshots/62-egress-ports-raw.png)

</details>

Tries outbound TCP connections to **portquiz.net**, which answers on every port, so a port
that fails was blocked on the way. Sixteen at a time, up to 128 ports:

- Blank: 25 common ports (FTP, SSH, Telnet, SMTP, DNS, HTTP/S, mail, SMB, OpenVPN, SQL, PPTP,
  RDP, SIP, XMPP, Meraki 7734, 8080, 8443, MQTT).
- `22,443,8000-8010`: your own list or ranges.
- `vpn.example.com 443,1194` or `server:4443`: test your own server instead.

Each port is **open**, **blocked: reset** (the firewall rejects), **blocked: no answer** (it
drops) or **intercepted**: something connected but the reply wasn't portquiz's, so a proxy,
IPS or the ISP answered (port 25 is often caught this way). TCP only.

## Cable Test

![Cable pair results - simulated](docs/screenshots/33-cable-test.png)
<details>
<summary>Show RAW evidence</summary>

![Cable RAW evidence - simulated](docs/screenshots/33b-cable-raw.png)

</details>

Open **Link → Cable Test**. It identifies the Pi 4 onboard `bcmgenet` port even if another
adapter is selected for normal tests. Pi 3 and USB Ethernet adapters are excluded.
Select the NVP preset (Cat5e 69%, Cat6 72%, Cat6A 76%) and tap Test cable. The link is
interrupted temporarily; Stop or Back cancels and attempts recovery. Unplug the far end
for a measurement: a live switch or device there disturbs it.

The result says what was found rather than listing four pair codes:

| Result | Meaning |
|---|---|
| **All 4 pairs reach the far end · cable ≈ 2.5 m** | All pairs open at about the same distance: a good cable with nothing connected at the far end. |
| **Break at ≈ _n_ m** on a pair | That pair stops noticeably short of the others. |
| **Short** / **Cross-short** | Names the pair (and the pair it is shorted to) with the distance. |
| All pairs terminated | A device is connected at the far end; unplug it to measure length. |

If the link was up before the test, it warns that a connected device can disturb the
reading. An invalid reading is retried up to three times; if it still cannot measure, the
result says why (for example "unplug the cable from the switch"). Distances are estimates
to a reflection, not certification or a complete wire map. Unknown and timed-out data stay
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
sudo netmon --console-restore
```

Start PiNetMon again with `sudo systemctl start netmon` (its dependencies restore graphics
ownership). For a quick local shell you don't need SSH: see the next section. Uninstall stops the owners and restores only the console bindings they changed.
After copying this update, rerun `sudo ./install.sh`; a reboot verifies the complete boot path.

### Console (bash) on the panel

**Settings → Console** swaps PiNetMon for the normal tty1 login on the panel, so you can
work in `bash` with the PocketTerm35's keyboard or a USB keyboard, then come back:

1. Tap **Console**. PiNetMon closes and a login prompt appears on the panel.
2. Log in with the Pi's user name and password.
3. Type `exit` (or `logout`, or Ctrl-D). PiNetMon starts again on its own.

If nobody logs in within 2 minutes, PiNetMon comes back by itself, so a stray tap can't
leave the unit stuck at a prompt. While you're in the console, `sudo netmon --info` and
other commands that need the screen free will work, and `sudo systemctl start netmon` also
ends the session and returns to the app.

This is `netmon-shell.service`, started on demand (it isn't enabled at boot). It conflicts
with `netmon` and `netmon-console`, so starting it stops both, gives the panel back to the
text console (`netmon --console-open` maps tty1 onto the panel's framebuffer rather than
HDMI) and runs `agetty` on tty1. When the session ends it starts `netmon` again, except
while the Pi is shutting down. You can also start it over SSH:
`sudo systemctl start netmon-shell`.

The console uses the panel's native orientation, so on a 3.5" SPI panel held in portrait
the text may appear rotated.

### Unexpected power loss

PiNetMon's normal installation is **not protected against sudden power removal**.
Configuration saves use unique temporary files, flush their contents before atomic
replacement, and flush the containing directory afterwards. This reduces interrupted-write
risk but cannot guarantee survival of a power cut. Recent settings, active captures and
OS writes can still be lost or corrupted if power disappears. The shutdown graphic
cannot protect against a power cut; use **Settings → Shut down** and wait for safe removal.

A UPS with automatic orderly shutdown reduces this risk while retaining saved settings
and captures. Raspberry Pi OS also supports a read-only root filesystem with a RAM
overlay, but PiNetMon does not enable it: changes in the overlay, including settings
and local captures, would be lost at reboot unless stored separately. See Raspberry Pi's
[filesystem resilience guidance](https://pip-assets.raspberrypi.com/categories/685-app-notes-guides-whitepapers/documents/RP-003610-WP-3-Making%20a%20more%20resilient%20file%20system.pdf).

## Configuration

`/etc/netmon/config.json` (created on first save). Edit, then `sudo systemctl restart netmon`.

| Key | Default | Meaning |
|---|---|---|
| autotest_site, autotest_outlet | Empty | Remembered site and outlet labels |
| autotest_technician, autotest_notes | Empty | Optional job details |
| autotest_interface | auto | Adapter resolved and frozen when AutoTest starts |
| autotest_profile, autotest_profiles | quick, [] | Selected profile and editable custom copies |
| autotest_storage | {"kind":"local"} | Local report library or selected USB partition |
| usb_report_reader | true | Refresh offline reader on supported USB insertion |
| `smb_user`, `smb_min_protocol` | Empty, `SMB2_02` | Host SMB username and minimum protocol (`SMB2_02` or `SMB3_00`); the password is never stored |
| `device_name` | Empty | Optional name beneath PiNetMon on the boot graphic; blank restores the tagline |
| `interface` | `auto` | `auto` (any wired port with link) or a name: `eth0`, `eth1`, `enx…`, `wlan0` |
| `wifi_country` | `GB` | Regulatory country applied when enabling the Wi-Fi radio |
| `framebuffer` | `auto` | e.g. `/dev/fb1` if auto-detect picks the wrong one |
| `fb_vsync` | `true` | Draw in step with the panel's refresh to stop tearing. Used on HDMI/DPI panels (PocketTerm35); SPI panels don't support it and it switches itself off. Settings → System info shows `vsync` or `no vsync` on the Display line |
| `rotation` | `"landscape"` | Auto landscape or portrait, or an explicit 0/90/180/270 (set by Settings → Rotate screen) |
| `touch_device` | `auto` | e.g. `/dev/input/event0` |
| `calibration` | `null` | Set by the calibration screen; delete to recalibrate |
| `cable_nvp` | `69` | Cable-test NVP preset; the UI offers Cat5e 69%, Cat6 72% and Cat6A 76% |
| `mtu_target` | `1.1.1.1` | IPv4 MTU destination; accepts a hostname, IPv4 address or `gateway` |
| `duplicate_target` | Empty | Blank checks the selected interface IPv4; custom targets must be local |
| `connectivity_target` | `example.com` | Hostname for the staged IPv4 connectivity check |
| `m365_tenant` | – | Microsoft 365 tenant name for the SharePoint/OneDrive checks |
| `nat_target` | – | Your own STUN server `host[:port]` (blank = Google and Cloudflare) |
| `ntp_target` | – | An extra NTP server to check alongside the defaults |
| `ping_presets` | gateway, 1.1.1.1, 8.8.8.8, google.com | Ping quick buttons |
| `dns_extra_servers` | 1.1.1.1, 8.8.8.8, 9.9.9.9 | Servers for DNS lookups / compare |
| `iperf_server`, `iperf_port`, `iperf_duration` | –, 5201, 10 | LAN speed test |
| `speed_engine`, `speed_duration` | auto, 10 | Internet speed test |
| `port_listen_seconds` | 65 | Port Info capture window |
| `netscan_target` | `auto` | Network Scan target: `auto` (own subnet), a CIDR or a range |
| `portscan_target`, `portscan_custom` | gateway, – | Last Port Scan host and custom port list |
| `portspoof_custom` | – | Ports added on Port Spoof (e.g. `8000,9000-9005`); which ports are open is not saved |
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
| Touch inaccurate | Hold the screen for 6 s, or Settings → *Calibrate touch*. On a PocketTerm35, see [PocketTerm35 troubleshooting](#pocketterm35-troubleshooting). |
| Shutdown takes minutes; `journalctl -b -1` shows `lightdm.service: State 'stop-sigterm' timed out` | The unit runs Raspberry Pi OS **with desktop**. Re-run `sudo ./install.sh` (2.0.8 or later), which boots it to the console, or run `sudo systemctl set-default multi-user.target && sudo systemctl disable lightdm`. |
| PocketTerm35 keyboard or D-pad does nothing | `sudo netmon --info` should list `My Custom Pico Keyboard`; see [PocketTerm35 troubleshooting](#pocketterm35-troubleshooting). |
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

Run a development window with pygame and NumPy installed, from the `python/` folder. The mouse
acts as touch input:

```bash
cd python
python3 -m netmon --window --scale 2
python3 -m netmon --window --size 320x480 --scale 2
```

The first command previews the default 480 × 320 landscape layout; the second previews
portrait. Hardware diagnostics still require the supported Linux/Pi devices.

### Source layout

The repository root holds what both apps share: `README.md`, `CHANGELOG.md`, `VERSION`,
`install.sh`, `update.sh`, `uninstall.sh`, the three `.service` files, `devices/` (PocketTerm35
overlay), `tools/netmon-shutdown` (final shutdown frame), `tools/make_package.sh`, `docs/` and
`dist/` (only `PiNetMon-latest.tar.gz`, which `netmon-update` downloads; everything else a
release produces is a GitHub Release asset). Each app has its own folder:

| Folder | Contents |
|---|---|
| `python/netmon/` | The Python app. `python/netmon/assets/` (offline readers, Profile Creator, Barlow fonts) is shared with the native build. |
| `python/tests/`, `python/tools/` | Python tests, and the screenshot/guide/example generators. |
| `native/` | The C# / .NET 8 app (`native/src/`), `native/publish.sh` (Pi builds), `native/trial.sh` and native screenshots in `native/docs/` (`./pinetmon --screenshots native/docs`). |

The release package keeps the earlier flat layout (`netmon/` beside `install.sh`), so units
with an older `netmon-update` can still install it.

Python source, under `python/`:

| Location | Purpose |
|---|---|
| `netmon/display.py`, `netmon/touch.py` | Framebuffer output, rotation, evdev input and affine calibration. |
| `netmon/device.py`, `netmon/keys.py`, `netmon/focus.py`, `netmon/supply.py` | Hardware profiles (`standard`, `pocketterm35`), keyboard input, D-pad focus navigation and the under-voltage watch. |
| `devices/pocketterm35/` | Waveshare's PocketTerm35 touch overlay, copied by `install.sh --device pocketterm35`. |
| `netmon/tools/heatmap.py`, `netmon/screens/heatmap.py`, `netmon/assets/heatmap.html` | Wi-Fi heat map survey, its screens and the offline viewer. |
| `netmon/widgets.py`, `netmon/theme.py`, `netmon/icons.py` | Touch controls, paging, colours and native line icons. |
| `netmon/screens/` | Tool screens, tabbed navigation, result cards and detail views. |
| `netmon/tools/` | Discovery, scans, capture, wireless tools, field diagnostics and Broadcom cable testing. |
| `netmon/popup.py`, `netmon/console.py`, `netmon/splash.py` | Full-text overlays, framebuffer ownership and lifecycle graphics. |
| `netmon/netutil.py`, `netmon/config.py` | Jobs, interface selection and configuration defaults. |
| `tests/` | Offline parsing, UI, recovery and mocked hardware checks, plus explicitly gated live-network tests. |
| `tools/make_screenshots.py`, `tools/build_guide.py` | Synthetic screenshot generation and PDF authoring. |

Run the full offline suite from the `python/` folder:

```bash
cd python
python3 -m unittest discover -s tests
```

Standalone assertion scripts run in isolated subprocesses during discovery, retaining
their checks without leaking mocks or consuming unittest's command-line arguments.
The two lab-only screen tests report a skip. Live lab checks require both
`NETMON_LIVE_TESTS=1` and the prepared Linux `vtest0` lab. The PCAP parser's Linux cooked-v2
checks use generated fixtures; `python3 tests/test_pcap_analyze.py --live` explicitly adds
a real loopback capture on Linux as root. USB live testing requires an explicitly supplied
test block device; normal discovery never supplies one.

Examples of individual offline checks:

```bash
python3 -m unittest discover -s tests -p 'test_cable_mdio.py'
python3 -m unittest discover -s tests -p 'test_result_card_layout.py'
python3 -m unittest discover -s tests -p 'test_ui_pages.py'
python3 tests/test_resultviews.py
```

Some tests require additional development packages. Live IP-configuration tests change
routes and are gated for a throwaway network namespace; do not run them on the Pi's
management interface.

### Lint checks

Unused code is rejected before it reaches a release:

- **Python:** `ruff check python` (rules in `python/ruff.toml`: unused imports and variables,
  redefinitions, undefined names). `tools/make_package.sh` runs it first and stops on any finding.
- **Native:** every `dotnet build` and `dotnet publish` fails on an unused `using`, private member,
  parameter or assigned value (rules in `native/.editorconfig`, enforced by
  `EnforceCodeStyleInBuild` in the project file). `dotnet format style native --diagnostics IDE0005`
  removes unused `using` directives.
- **Shell scripts:** `shellcheck -S warning install.sh update.sh uninstall.sh tools/make_package.sh native/*.sh tools/netmon-shutdown`
  is clean; keep it that way.

### Regenerate screenshots and the PDF

Screenshot generation uses pygame, NumPy and Scapy with synthetic fixtures. PDF generation
also needs ReportLab and Pillow. It does not run physical network measurements.

```bash
python3 python/tools/make_screenshots.py docs/screenshots --size 640x480
python3 python/tools/make_heatmap_example.py docs/heatmap-example
python3 python/tools/make_report_examples.py docs/report-examples
python3 python/tools/build_guide.py
```

Each run writes its own layout only, and skips a RAW image that would repeat the normal view
or another RAW image. The portrait boot and power screens and the portrait menu are therefore
in `docs/screenshots/portrait/`, not beside the landscape set.

`--size 640x480` renders the PocketTerm35 build. To try that build in a desktop window,
with the arrow keys as the D-pad, F5 as Start and F6 as Select:

```bash
python3 -m netmon --window --device pocketterm35
```

The builder reads `docs/screenshots` and writes
`output/pdf/PiNetMon-Installation-and-User-Guide.pdf` by default. Pass an output path as its
first argument to write elsewhere. The checked-in guide at the project root is linked above.
The edition and date on the cover come from `VERSION` and the latest `CHANGELOG.md` entry.
The builder uses macOS Arial/Andale fonts, falling back to Liberation Sans and DejaVu Sans
Mono on Linux. Interface text uses the bundled Barlow Semi Condensed fonts in `netmon/assets/fonts`. RAW
evidence and fallback symbols use DejaVu; if DejaVu fonts are absent, set `NETMON_FONT_DIR` to the
directory containing the four DejaVu Sans/Mono regular and bold TTF files for consistent screenshots.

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
