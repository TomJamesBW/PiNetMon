# Release history

## 2.0.88 — 17 December 2026

- **New: Cloud → Meraki Cloud.** Checks what a Meraki AP, switch or MX on this port needs: DNS
  and TLS to the dashboard and API (TLS inspection is flagged), the backup cloud ports TCP 443,
  80, 7734 and 7752 (open, refused or dropped), NTP to pool.ntp.org, and the NAT type AutoVPN
  will see (friendly or unfriendly, from STUN). Leave the target blank to test against the
  dashboard, or enter a cloud address from the dashboard's Help → Firewall info. Verdict cards
  lead. Both the Python and native apps.
- **New: Cloud → Proxy / Captive.** Finds captive-portal redirects (Google and Microsoft
  connectivity checks), proxy headers, HTTP leaving by a different public address from HTTPS,
  WPAD in DNS, and TLS inspection: certificates for five well-known sites (plus one you enter)
  must come from a public CA, so a firewall's own CA is named even when it is trusted. Both apps.
- **New: Cloud → Egress Ports.** Outbound TCP to portquiz.net (which answers on every port),
  16 at a time: 25 common ports by default, your own list or ranges, or a host and ports for
  your own server. Each port is open, rejected, dropped or intercepted (something other than the
  test server answered). Both apps.
- **New: Discover → SNMP.** SNMP v1/v2c, read-only, with no extra packages: name, vendor,
  description, uptime, location and interfaces, then which switch port this Pi (or a MAC or IP
  you enter) is on, with its VLAN and port description. Reads the Q-BRIDGE and BRIDGE-MIB
  tables, and Cisco IOS per-VLAN tables with community@vlan; a port with more than four MACs is
  flagged as a likely uplink. The community is masked on screen. Both apps.
- **Screenshots redone at the PocketTerm35 specification.** Every screenshot in the README,
  screen guide and PDF is now rendered at 640 × 480 with 1.33× (4∕3) type and spacing, replacing
  the separate landscape, portrait and PocketTerm35 sets. The native screenshots in
  `native/docs/` follow the same specification.
- **Updated guide.** The PDF adds pages for the four new tools and uses the new screenshots.

## 2.0.87 — 17 December 2026

- **Ping chart columns no longer jiggle.** The native app narrowed every bar as replies came in.
  Bars now have a fixed width: the chart shows the last 10 replies, new ones arrive on the right
  and older ones scroll off the left. The height scale and spike colouring use the last minute
  of replies and the scale rounds up in 1/2/5 steps, so bars don't jump as samples scroll off.
  Native app.
- **5 GHz channel chart is laid out properly.** The axis was built from whichever channels had
  APs, so spacing changed between scans and labels crowded together. It is now a fixed grid
  (36–64, 100–144, 149–165, plus 169–177 when in use) with the unused 68–96 range shown as a
  short break. Channel labels never overlap (channels with APs are labelled first), and 40, 80
  and 160 MHz APs are drawn over their bonded block instead of centred on the primary channel.
  Native app.

## 2.0.86 — 17 December 2026

- **New: Settings → Console.** Get to `bash` on the unit itself and back again. The tile
  closes PiNetMon and shows the normal Linux login on the panel; log in, work, then type
  `exit` and PiNetMon starts again. If nobody logs in within 2 minutes it returns by itself.
  The console appears on the panel even when HDMI is also present (tty1 is mapped to the
  panel's framebuffer). Shown on the PocketTerm35, and on the standard build while a USB
  keyboard is plugged in. Runs as the new on-demand `netmon-shell.service`; also available
  over SSH with `sudo systemctl start netmon-shell`. Both the Python and native apps.
- **Keyboard detection works under a 64-bit kernel with 32-bit Raspberry Pi OS.** The native
  app read the kernel's key bitmaps with the app's word size, so a keyboard could be missed
  on a 32-bit OS running the 64-bit kernel (the default on a Pi 4).

## 2.0.85 — 17 December 2026

- **New: Tests → Port Spoof.** Toggle TCP ports open or shut on the unit, then scan it from
  another PiNetMon (Port Scan), `nmap` or `Test-NetConnection` to see what a VLAN ACL, switch
  or firewall lets through. Twenty-one common ports are listed (SSH, HTTP, HTTPS, SMB, RDP,
  SQL, VNC, printing and more), and **+ Add ports** opens others as lists or ranges
  (`8000,9000-9005`), kept in the new `portspoof_custom` setting. Open ports listen on every
  address (IPv4 and IPv6), answer with a one-line banner naming the unit, and count each
  connection with its source address, so a hit proves the traffic arrived. Shut ports are
  refused. Ports another service already uses (SSH, Host SMB) are shown as *in use*. Ports stay
  open after leaving the screen and close when shut, when PiNetMon restarts or at shutdown.
  Both the Python and native apps.
- **Screenshots and PDF guide refreshed.** Every Python screenshot (landscape, portrait and
  PocketTerm35) and the native screenshot set were regenerated with the current version and
  screens, including Port Spoof; the PDF guide is rebuilt as edition 2.0.85 (it was 2.0.3).

## 2.0.8 — 17 December 2026

- **Shutdown no longer takes minutes on Raspberry Pi OS with desktop.** On a unit flashed with
  the desktop image, lightdm ignored the stop request and systemd waited until its timeout
  (over four minutes on a PocketTerm35) before killing it; everything else stopped in a second.
  PiNetMon is meant to own the screen, so the installer now switches a desktop image to boot
  to the console (`multi-user.target`) and disables the display manager. `uninstall.sh` turns
  the desktop back on. Raspberry Pi OS Lite is unaffected.

## 2.0.7 — 17 December 2026

- **"Safe to switch off" appears on Raspberry Pi OS Trixie.** Trixie keeps its zram swap
  (`/dev/zram0`) active to the very end of shutdown. The final shutdown hook treated any
  active swap as storage still in use and left the "Shutting down" screen up, which the
  PocketTerm35's HDMI panel keeps showing after the Pi has halted. zram is compressed RAM
  with nothing to lose at power-off, so it no longer blocks the "safe" screen; swap files
  and swap partitions still do.

## 2.0.6 — 17 December 2026

- **PocketTerm35 touch works on every unit.** Waveshare's touch overlay declares the Goodix
  GT911 at I2C address 0x14 only, but the chip picks 0x14 or 0x5d at power-up and the board
  gives the Pi no reset line to force it. Units that came up at 0x5d had no touch
  (`Goodix-TS 1-0014: I2C communication failure: -5`). The packaged overlay is now built
  from source (`devices/pocketterm35/overlays/waveshare-35dpi-4b.dts`) and declares both
  addresses; the installer copies the new file and asks for a reboot. `config.txt` is
  unchanged.
- **Docs.** The PocketTerm35 README explains how to check touch and that the battery
  charger has no data link to the Pi.

## 2.0.5 — 6 December 2026

- **Native builds move to GitHub Releases.** The installer downloads the native app from the
  [GitHub Release](https://github.com/TomJamesBW/PiNetMon/releases) that matches its version,
  then the mirror, and installs only a build of its own version (an update made before the
  release is published changes nothing and can be repeated). The repository keeps only `dist/PiNetMon-latest.tar.gz`
  (what `netmon-update` downloads); versioned packages and native builds are Release assets. Old
  release files were removed from the git history, which shrinks a fresh clone from about 360 MB
  to about 40 MB. Existing units are unaffected: their next update runs the new installer.
- **Safer package checks.** The installer and updater reject archives with paths outside the
  package folder by listing them with `tar` and searching with `grep -q`. With `pipefail`, a
  match in a long listing could stop `grep` early, kill `tar` with SIGPIPE and turn the match
  into "no match", so the check was skipped. The listing is now read without a pipe.
- **DHCP Test closes its sockets** on every path, including errors and early stops, so the relay
  socket no longer holds UDP port 67 after a failed test.
- **Code review clean-up.** Unused functions, constants, attributes, parameters and imports were
  removed from both apps; the SMB share and USB preparation tools use the common command runner
  (a timed-out step now says "timed out after N s"). `trial.sh` stops if it cannot change to its
  own folder.
- **Lint checks.** `tools/make_package.sh` runs `ruff check python` before building, and the native
  build fails on unused code. `make_package.sh --publish` creates the GitHub Release.
- **Documentation.** Duplicate screenshots were removed (each generator run writes only its own
  layout and skips RAW images that repeat another image); the heat map and report examples were
  regenerated with the current viewer. Three tests no longer fail on macOS because of the
  `/var` → `/private/var` temporary-folder link.

## 2.0.4 — 5 December 2026

- **Cable Test gives the network back.** The test drops the link for several seconds, long
  enough for NetworkManager to remove the IP address; the Pi then took minutes to settle.
  With a device connected at the far end the test now measures once (retries only added more
  link drops), waits for the link to return, and if no address comes back within 8 s asks
  NetworkManager (or dhcpcd) to reconnect. The footer shows **Link restored · <address>** or
  says what is still missing. The restored PHY registers are also read back and checked.
  Python and native apps.
- **Port scan: wide custom ranges.** A range such as 1-2000000000 is clamped to 1–65535 before
  it is expanded, instead of freezing the screen while it built two billion entries.
- **Native fixes from a code review.** An oversized subnet prefix or iperf3 port is rejected
  cleanly instead of raising an unexpected error; shell commands that leave a background child
  holding their output no longer wait forever after they finish; a failed USB report write
  is reported as itself rather than hidden behind the unmount message.

## 2.0.3 — 5 December 2026

- **Cable Test says what it found.** All four pairs open at about the same distance now reads
  **All 4 pairs reach the far end · cable ≈ 2.5 m** (a good cable with nothing at the far end)
  instead of four red "Open" results. A pair that stops noticeably short of the others is
  reported as a **break at that distance**; shorts and cross-shorts name the pair and distance;
  all pairs terminated means a device is connected (unplug it to measure length). Python and
  native apps.
- **Cable Test with a switch connected.** A live device at the far end disturbs the
  measurement. The test now warns when the link was up beforehand, retries an invalid reading
  up to three times, and says why when it still cannot measure ("unplug the cable from the
  switch") instead of four "Not measured" cards.
- **Native screensaver and screen updates on the SPI panel.** In landscape the native app
  rewrote the whole panel every frame (changed rows become columns once the frame is turned
  to the panel), so the screensaver ran at 2–3 fps. It now compares and writes in panel rows,
  like the Python app: about 30 of 480 rows per screensaver frame.

## 2.0.2 — 5 December 2026

- **No more "com.apple.provenance" messages.** Packages built on a Mac carried macOS file
  attributes, and the Pi's tar printed a warning for every file when installing or updating.
  The packaging scripts now leave them out, and the installer and updater ignore them in
  older packages.
- **Update screen.** The check result now says to install with Device → Update (or
  `sudo netmon-update`) rather than only the command. On 2.0.0 the native Update screen could
  not finish its check (the command runner fault fixed in 2.0.1), so units on 2.0.0 need one
  update from a shell: `sudo netmon-update`.
- `pinetmon --selftest` also checks the Update screen: the check finishes and Install runs.

## 2.0.1 — 5 December 2026

Native app fixes from the first run on hardware:

- **Commands no longer time out.** The native command runner never noticed that a command had
  finished, so every tool that runs one (365 / Teams, NAT / STUN, NTP, Connectivity, MTU,
  Traceroute, Ookla and iperf3 speed tests, Update) waited out its time limit and reported
  "Command timed out". Fixed; commands now report back as soon as they end.
- **Traceroute Stop / Start.** Traceroute now returns to Start when it finishes, and Stop works.
- **Speed Test Stop.** Stop now ends the built-in speed test immediately in any phase (latency,
  download or upload) instead of waiting for the test to finish, and a stopped test shows as
  stopped rather than failed.
- **Installer.** A first install no longer prints "No such file or directory" for the
  device/app choice files that don't exist yet.
- `pinetmon --selftest` checks the command runner, Traceroute and Speed Test Stop on a unit.

## 2.0.0 — 5 December 2026

- **Native app.** A compiled C# / .NET 8 build of PiNetMon with every tool and screen, drawn
  with Cairo (anti-aliased shapes and text, vector icons). It needs no Python or .NET on the Pi.
  Configuration, calibration, reports and surveys are shared with the Python app. New and not
  yet proven on hardware: the Python app stays the default.
- **Installer questions.** `install.sh` asks three numbered questions — hardware (touch screen
  or PocketTerm35), app (Python or Native) and Ethernet drivers (Standard or Extended) — with
  Enter keeping the current choice, then confirms. `--device`, `--app` and `--drivers` answer
  them up front; `--yes` keeps the previous choices. Unattended runs never ask.
- **Switching app.** `sudo netmon-update --app native` (or `--app python`). `/etc/netmon/app`
  records the choice; `/usr/local/bin/netmon` starts the chosen app for all three services.
  Units installed before 2.0.0 stay on Python.
- **Native downloads.** The native build is published per CPU in `dist/native/` and downloaded
  by the installer only when Native is chosen, with a `.sha256` check and the mirror as fallback.
- **Repository layout.** The Python app, tests and generators moved to `python/`; the native
  app is in `native/`. Install, update and uninstall scripts, services, docs and releases stay in
  the root. The release package keeps the earlier layout so older `netmon-update` copies can
  install it. One release number for both apps in `VERSION`.

## 1.2.8b — 3 December 2026

- **Blocked-channel warning fixed.** It now lists only 5 GHz access point channels (36–165)
  that the regulatory country permits and the adapter cannot scan, whether the driver marks
  them disabled or does not offer them at all. Channels the country does not permit,
  such as UNII-4 (169–177) in the UK, no longer trigger it. The survey JSON keeps the
  result in `adapter.unscannable`. heatmap.html applies the same limit to 1.2.8 surveys.
- **Pi onboard radio and UNII-3.** The onboard Broadcom radio (brcmfmac) lists 5 GHz
  channels 149–165 as available, but a scan of just those channels returns nothing:
  its firmware uses its own regulatory table (`country 99` in `iw reg get`), not the
  country set in Linux. Checked on a Pi 4 in GB under a Meraki AP on UNII-3. The channel
  list cannot show this, so PiNetMon now warns about 149–165 for this radio wherever the
  country permits them (`adapter.unscannable_reason: "firmware"`). Use a USB adapter to survey
  UNII-3.
- **Regulatory country.** The survey records the country set in Linux (`country`), and
  the radio's own table separately when it differs (`radio_country`, for example `99`).
  heatmap.html shows both.

## 1.2.8 — 3 December 2026

- **Wi-Fi heat map: scanning adapter recorded.** Each survey's JSON now stores the adapter
  that scanned: interface, MAC, type (onboard/USB), driver, USB product, regulatory
  country and, per band, which channels it can and cannot scan. heatmap.html and its PDF
  show this under the title, and the CSV adds `scan_iface` and `scan_mac` columns.
- **Blocked-channel warning.** If the adapter cannot scan some 5 GHz channels in the
  current country, heat map setup, the survey screen, heatmap.html and the PDF say which ones.
  The Pi 4's onboard radio with country GB, for example, cannot scan UNII-3 (149–165), so
  an AP on those channels was missing from the survey without any warning.
- **Access point grouping in heatmap.html.** **Show** has a new *Access point* group that
  combines every SSID and radio of one physical AP (Meraki-style per-SSID BSSIDs), so an
  AP heard on only one band stands out. Point details and the CSV (`ap_group`) show
  the AP each BSSID belongs to.

## 1.2.7 — 3 December 2026

- **Device → Host SMB.** Shares the **Share** folder of a USB drive prepared with Make USB
  ready over SMB, so a laptop can copy files to and from it (Windows `\\<unit IP>\Share`,
  macOS `smb://<unit IP>/Share`). Set a username and password (8–64 characters, kept in
  memory only) and choose the minimum protocol: **SMB 2.0 or newer** (default) or
  **SMB 3.0 or newer** (encrypted when the client supports it). The share stays on until it
  is turned off on the Device page or the unit restarts or shuts down; turning it off
  unmounts the drive so it is safe to remove. PiNetMon runs its own smbd with its
  configuration and password database under /run; guest access is never allowed.
- **Make USB ready** now also creates the **Share** folder, and its README.txt explains it.
- **AutoTest results:** a run where every check passed apart from Unknown ones (for example
  a gateway that ignores ping, or a switch that advertises nothing) is now
  **Pass (with Unknown)** rather than Unknown, on the unit and in reportreader.html.
  Older reports read the same way in the reader.
- Installer adds `samba`, turns off the always-on Samba services (they would hold port 445)
  and creates the locked `pinetmon-smb` account that share logins map to.

## 1.2.6 — 3 December 2026

- **AutoTest Profile Creator.** New offline page, **AutoTest-ProfileCreator.html**: build an
  AutoTest profile in any browser with drop-downs and tick boxes, then save it to
  `PiNetMon/profiles` on the USB drive (Chrome and Edge write straight to the drive; other
  browsers download the file). Open an existing profile to edit it.
- **AutoTest → Test profile → Import from USB…** copies a profile from any USB drive into the
  on-device library and selects it. Re-importing a profile with the same ID updates it.
- **Device → Make USB ready.** Erases a USB drive, formats it exFAT (FAT32 fallback) labelled
  **PiNetMonUSB** (labels are limited to 11 characters), and adds the report, heat map and
  capture readers, the Profile Creator, a README and the PiNetMon/reports, surveys, profiles
  and netmon-captures folders. Two-tap confirm; the Pi's own drive is never offered.
- Installer adds `exfatprogs` and `dosfstools`.
- **AutoTest: DNS, TCP and HTTPS no longer show "IPv4 address and DNS resolver required" when
  the adapter has a manual config with more than one DNS server.** NetworkManager reports
  several servers on one line ("primary | secondary") and AutoTest read that as a single,
  invalid address. It now uses the first valid server, as it already did with DHCP.

## 1.2.5 — 2 December 2026

- **New Cloud tab** (violet), between Tests and Discover, with three tools:
  - **365 / Teams:** DNS, TCP and TLS to Entra sign-in, Exchange Online, Teams, the 365 portal
    and Graph, plus SharePoint/OneDrive for your tenant. Names the firewall when TLS is
    inspected, flags slow paths, and tests Teams media to the transport relay on UDP
    3478-3481 and TCP 443. Verdicts lead the result cards.
  - **NAT / STUN:** compares the public address and port seen by several STUN servers from
    one socket: friendly, symmetric ("Unfriendly" in Meraki terms), changing public address,
    or UDP blocked. Flags carrier-grade NAT and TCP/UDP leaving by different WANs.
  - **NTP Check:** gateway, this Pi's servers, an optional server of your own and public NTP,
    each compared with the consensus; this Pi's clock offset with the Kerberos 5-minute
    limit; unsynchronised and kiss-o'-death replies.
- **Wake-on-LAN moves to the Device tab**, now "Connect & configure".
- In portrait, the five tabs share the top row; Discover shortens to *Scan* if it doesn't fit.

## 1.2.4 — 2 December 2026

- **Capture Reader.** USB drives with packet captures now get an offline
  **capturereader.html** at the root, like the AutoTest and heat map readers. Every capture's
  summary (the same figures as the results screen) is built in, and opening the `.pcap` in
  the reader adds a Wireshark-style packet list with per-packet decode (Ethernet, VLAN, ARP,
  IPv4/6, TCP/UDP, ICMP, DNS, DHCP, HTTP, TLS server name, NTP, LLDP, CDP, STP), a hex view,
  filters such as `host 10.0.0.5` or `tcp port 443`, click-through from the summary and CSV
  export. Nothing is uploaded.
- When a capture's results finish analysing, PiNetMon saves `<capture>.pcap.summary.json`
  beside it and refreshes the reader. The reader is also refreshed whenever a drive holding
  captures is plugged in. `python3 -m netmon.tools.capreader <drive> --analyse` summarises
  captures copied on from elsewhere.

## 1.2.3 — 2 December 2026

- **Update from the touchscreen.** New **Device → Update** tile: checks for a new release,
  shows the installed and available versions and installs it with a tap (tap twice to
  confirm), with no SSH needed. The install runs as a separate systemd unit so it survives
  the app restarting, the screensaver stays off while it runs, and the output is kept in
  `/var/log/pinetmon-update.log`. When already up to date the button offers Reinstall.
- **Screensaver back to the bouncing ball.** The RJ45 cable design changed most of the
  screen every frame, which SPI panels can't redraw fast enough, so it moved in jerks.
  The ball only changes a small strip of rows per frame and stays smooth.

## 1.2.2 — 1 December 2026

- **Updates now come from GitHub.** `netmon-update` downloads the release from the `dist/`
  folder of the public repository, so publishing is just a commit and push. The
  thevarietyshow.co.uk folder is still tried if GitHub can't be reached, and
  `PINETMON_UPDATE_BASE` still points the updater at a single location of your own.
- **`netmon-update --check`** finds, downloads and verifies the latest package and reports
  its version without installing anything (no sudo needed).
- If the checksum doesn't match just after a release was pushed, the updater explains that
  GitHub can serve an older copy for up to 5 minutes.

## 1.2.1 — 1 December 2026

- **Smoother screensaver.** Animated screens now run on a steady frame clock (30 fps)
  instead of waiting out the 50 ms input poll between frames, which held the screensaver
  to an uneven ~13–15 fps. The cable keeps its length at any frame rate.
- **No more tearing on HDMI/DPI panels (PocketTerm35).** Frames are written just after
  the panel's vertical blank, so it never shows half of one frame and half of the next.
  SPI panels don't support this and are unaffected. New `fb_vsync` setting to turn it off.
- **Faster frame output.** Pixel conversion to the panel's format is done by SDL in C rather
  than numpy (2–3× faster), and only the changed row ranges are copied.
- **Ping chart:** bars now sit on a whole-pixel pitch. The gaps between bars used to vary
  between 1 and 2 px, which showed as stray dark vertical lines that moved as the
  chart scrolled.

## 1.2 — 30 November 2026

- New install option **`--device pocketterm35`** builds PiNetMon for the Waveshare
  PocketTerm35 handheld (Raspberry Pi 4B only). The standard build is unchanged.
  - **640 × 480 panel:** every font, spacing and touch target is drawn natively at 4∕3
    scale: sharper text at the same physical size, with more room for results (DNS
    Compare, for example, shows three rows of cards instead of two).
  - **Keyboard and D-pad:** a white focus ring moves between buttons, tiles, list rows
    and result cards. Start, A or X presses; Select, B or Y goes back; L and R scroll
    or turn result pages; any key wakes the screensaver. Lists keep the focused row in
    view.
  - **Typing:** fields open a large text box for the built-in keyboard instead of the
    on-screen keyboard. Start or Enter saves and Select or Esc cancels.
  - **Capacitive touch:** no calibration on first start and no 6-second hold. Settings
    hides Calibrate touch, and `sudo netmon --calibrate` remains as a repair tool.
  - **No rotation:** fixed landscape; Settings hides Rotate screen.
  - **Battery:** the unit has no charge gauge the Pi can read, so an amber ⚡ Low power
    marker appears in the header while the Pi reports under-voltage (held for 20 seconds
    to avoid flicker). Settings gains a Battery tile and System info a Battery line.
  - **Power off:** the final screen reads "Safe to switch off" and asks for a
    double-press of the power button.
  - **Installer:** copies Waveshare's touch overlay (included in `devices/pocketterm35`)
    and manages a marked block in `config.txt` (I2C, touch overlay, USB host mode for the
    keyboard). It is safe to re-run; `--device standard` removes the block. The choice is
    stored in `/etc/netmon/device` and kept by re-installs and `netmon-update`
    (`netmon-update --device …` switches builds).
- New **Wi-Fi heat map** (Wi-Fi → Heat map). Walk the site and record a reading at each
  spot: every network heard is scanned 1, 2, 3 or 5 times and averaged per access point.
  Positions come from an optional grid chosen on the unit (tap the cell, or follow the
  snake / row-by-row walk order), or from numbered points placed afterwards. Recorded
  cells are coloured by signal on the unit; Undo last, re-record a cell, and Resume after
  a restart are supported. Saving to USB writes the survey JSON to `PiNetMon/surveys/`
  and an offline **heatmap.html** at the drive root.
  - **heatmap.html:** set grid rows and columns and the area in metres, add a PNG or JPG
    floor plan underneath, choose walk order and starting corner, drag points to correct
    them, and map any network, one network name, one access point or one band. Includes
    a raw data table with per-point detail, and export as a **PDF report** (summary, heat
    map with floor plan and legend, raw data and every access point per point), a PNG or a
    CSV. Everything stays in the browser.
  - Drives that already hold surveys get a refreshed heatmap.html when inserted, as the
    AutoTest report reader does.
  - An example survey and floor plan are in `docs/heatmap-example/`.
- The Wi-Fi screen's buttons wrap onto two rows in portrait.
- `sudo netmon --info` reports the device build and, on the PocketTerm35, the keyboard.
- `python3 -m netmon --window --device pocketterm35` previews the build on a desktop, with
  the arrow keys as the D-pad, F5 as Start and F6 as Select.

## 1.1 — 30 November 2026

- **Rotate screen** now shows four arrows: hold the unit the way you want it and tap the arrow
  pointing up, confirm, and the app restarts with that edge at the top. Previously each tap
  stepped a blind 90° and restarted. Touch calibration is now turned with the picture instead
  of being cleared, so there is no recalibration after rotating.

- Speed Test and Connectivity show the **public IP and ISP** (provider name and AS number)
  the link reaches the internet through, as a result card and in the log/RAW view. The
  Cloudflare engine looks this up from Cloudflare's speed-test metadata (falling back to the
  IP alone if that is unavailable); Ookla's own report is used for the Ookla engine.
  Connectivity adds it as a final, informational step that never fails the test.

- Bluetooth gains a **Radar** view (Radar chip beside the adapter chip). Devices are plotted by
  estimated distance on a log scale (0.3 m centre, rings at 1, 3 and 10 m, 30 m+ at the edge),
  using an 8-second median of RSSI to steady the jitter. A single radio cannot measure
  direction, so each device keeps a fixed angle derived from its address; the screen says so.
  Trackers are diamonds, beacons squares, everything else circles; stale devices are hollow.
  Tap a blip or a row in the nearest-first list to open its details. The Show filter is shared
  with the list view, and Labels can be turned off on a busy scan.

- Bluetooth **Find mode** (**Find this device** on a device's detail screen): a large live
  reading with a pulse that speeds up as the signal strengthens, Warmer/Colder/Steady against
  the previous few seconds, a Far–Near meter with a resettable peak, and a 60-second graph.
  While it is open the scanner checks the target device five times a second instead of once.

- New `update.sh` (installed as `netmon-update`): downloads the latest package from
  thevarietyshow.co.uk/PiNetMon over HTTPS, verifies a published .sha256 when present,
  unpacks it and runs its `install.sh`, keeping settings and the Ethernet driver choice.
  `tools/make_package.sh` builds the package and checksums to upload.

- Ping's Chart view is now a bar chart: one bar per reply, newest on the right, lost replies
  as full-height red bars and latency spikes (over twice the median) in amber.

- AutoTest profiles gain **Check VLAN using**: switch advertisement (LLDP/CDP, default) or
  tagged traffic for switches such as UniFi that tag without advertising. In tagged mode the
  expected VLAN passes on matching 802.1Q tags, VLAN 1 also passes on untagged native traffic,
  and a missing advertisement is reported as skipped instead of unknown.

- Visual redesign. Interface text now uses bundled Barlow Semi Condensed (SIL OFL), sized for
  legibility on the 3.5-inch panel (13 px minimum); RAW evidence stays in DejaVu Sans Mono.
- New graphite palette with flat surfaces. Category colours follow the T568B pairs (Link orange,
  Tests green, Discover blue, Device brown) and appear as a striped "wire" marker in each
  header and as the fill of each screen's main action.
- Buttons, cards and fields drop their outlines. Result cards show a tick, cross or warning
  shape beside pass/fail/warning results, so status no longer relies on colour alone.
  Shouted card labels are shown in sentence case.
- Cards/Raw (and Ping's Cards/Raw/Chart) switches are drawn as segmented controls; tapping
  still steps through the views exactly as before.
- Main menu uses a side rail of category tabs in landscape and larger two-column tool tiles.
- Redrew every tool icon on a 24-unit grid. Inline symbols (▶ ■ ↻ ⏏ ⚡ ✓ ✗ and others) are drawn
  natively, so they no longer depend on font coverage or show as empty boxes.
- New boot, restart, shutting-down and safe-to-unplug screens; the boot screen still shows
  the Settings device name. New screensaver: an RJ45 plug trailing its cable around a
  dimmed clock.
- No functional changes; all existing tests pass.

- Added profile-selectable Wi-Fi SSID visibility/authentication/connection timing tests using temporary NetworkManager D-Bus connections. Passwords are masked and session-only, excluded from profiles/reports/RAW, and credential-bearing backend errors are withheld. Failed/lost target connections skip later probes; previous connection recovery is checked and reported.

- Added Link → AutoTest with site/outlet/technician details, explicit adapter selection, Quick/Office/Wi-Fi profiles, editable saved expectations, cancellation, Cards/RAW evidence and automatic JSON reports.
- Added a bundled offline report reader, embedded snapshots, JSON import/download and browser printing. Supported USB insertion and report exports refresh reportreader.html. Added local report browsing/copying and coordinated report/capture mount/eject operations.
- Added tagged-VLAN observations to AutoTest and Port Info separately from advertised native/PVID information. QinQ inner/outer IDs and Linux-stripped tag metadata are deduplicated per frame.

- Fixed duplicate/late ping reply accounting, repaired late-reply history markers and handled ICMP sequence rollover.
- Prevented same-second captures overwriting each other; capture files are created exclusively. Both tcpdump processes are cleaned up after write/startup failures, and pre-cancelled captures do not launch tools.
- Strengthened config saves with unique temporary files, file/directory fsync and relative-path support; sudden power removal still carries storage risk.
- Made standalone regression scripts discoverable through isolated subprocesses; live lab tests are explicitly skipped when unavailable. Added portable Linux cooked-v2 packet fixtures and updated the legacy menu assertion.

- Added a third Ping view after Cards and RAW: an expanded chart with packet loss, average/last RTT, live status and Start/Stop controls, retaining the current job and RAW page.

- Added Settings → Device name, saved in configuration and shown beneath PiNetMon on both boot paths; blank restores the original tagline.
- Documented the limits of sudden-power-loss protection and the persistence tradeoff of a RAM overlay.

- Renamed the main documentation to README.md and expanded it into an illustrated GitHub installation and user guide with relative screenshot links.

- Fixed DHCP stage badges overlapping the conversation caption; stages now use a two-row layout and captions only render when there is room.

- Replaced the scrolling menu with four fixed tabs and native line-icon tiles.
- Refreshed colours, typography and compact controls; new installs use auto landscape.
- Added paged result cards and RAW output, full-card detail pages, and full-text overflow popups.
- Restored cable diagnostics using experimental Pi 4 onboard Broadcom MDIO/ECD access,
  with strict PHY checks, invalid-result rejection, cancellation and link-state recovery.
- Preserved existing saved orientations. Refreshed both screenshot orientations and rebuilt the complete guide for the current tabs, popups, paging and cable diagnostics.

## 1.0 — 27 November 2026

- Added early framebuffer-console ownership protection so boot/status text cannot normally overwrite lifecycle graphics; preserved frames through app restarts and shutdown, with maintenance/uninstall restoration.

- Added IPv4 MTU/path-MTU, Duplicate IP and Connectivity tools with Graphical/RAW views, cancellation and bounded probes.
- Added installer dependencies for ARP probing and HTTPS checks.
- Removed Cable Tester and cable fault-distance measurements because the supported adapters do not expose the required diagnostics.


- Rebuilt the guide with portrait-only screenshots and recommended portrait for most tools.

- Made new installations portrait by default, adapting to native framebuffer orientation while preserving explicit saved angles.
- Added SPI boot, restart, shutdown-in-progress and late safe-power-removal graphics.
- Added Standard/Extended Ethernet driver installation profiles, interactive selection and unattended flags; corrected LAN75xx to `smsc75xx`.

- Added Graphical/RAW views throughout Port Info, DHCP, scans, DNS, Ping, Speed Test, Wi-Fi and capture, preserving live jobs and scroll positions.
- Updated visible app branding to PiNetMon; backend identifiers remain unchanged.
- Rebuilt the illustrated guide and synthetic screenshots, including RAW examples.
- Replaced the main menu grid with a draggable vertical list of coloured tool buttons and descriptions.
- Added Port Info → Blink: cancellable, timed traffic pulses to help locate the switch activity LED.
- Added bright outlines to enabled buttons throughout the app, including the main menu.
- Corrected System Info to show Cloudflare as built in and Ookla as optional.
- Centralised the release version, displayed it in the menu/System Info, and added `netmon --version`.

For a release, update `netmon/__init__.py` and add an entry here. Use 1.1, 1.2, etc.
for compatible updates, 1.0.1 etc. for patch releases, and 2.0 for incompatible changes.
