# Release history

## Design iteration — pending final approval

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
