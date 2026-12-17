# PiNetMon — native app

The compiled C# / .NET 8 build of PiNetMon. Same tools, screens, settings and files as the
Python app in `../python`; chosen at install time (`sudo ./install.sh` → **Native**, or
`--app native`). See the main [README](../README.md#python-or-native-app).

| Cloud tab | Ping |
|---|---|
| ![](docs/03-menu-3.png) | ![](docs/06-ping.png) |

Screenshots use the PocketTerm35 specification (640 × 480 at 1.33× scale) and are in `docs/`
(`pinetmon --screenshots docs` regenerates them). The 480 × 320 and portrait layouts show the
same screens with smaller type.

## Build

Needs the .NET 8 SDK (macOS: `brew install --cask dotnet-sdk@8`). There are no NuGet
dependencies: drawing is Cairo + FreeType through P/Invoke, and D-Bus (BlueZ, NetworkManager)
uses the small client in `src/Native/DBus.cs`.

```bash
./publish.sh     # native/dist/pinetmon-linux-arm64 and pinetmon-linux-arm (+ .tar.gz)
```

`../tools/make_package.sh` runs this and copies the tarballs to `../dist/native/`;
`../tools/make_package.sh --publish` uploads them to the GitHub Release, where the installer
downloads them. The offline readers, Profile Creator and Barlow fonts are linked
from `../python/netmon/assets`, so both apps ship the same files. The version comes from
`../VERSION`.

Unused code fails the build: `.editorconfig` raises the unused `using`, member, parameter and
assignment rules (IDE0005, IDE0051, IDE0052, IDE0059, IDE0060) to errors, and the project file
sets `EnforceCodeStyleInBuild`.

## Command line

```
pinetmon [--device standard|pocketterm35] [--config PATH] [--calibrate]
pinetmon --info                 framebuffers, touch, keyboards, D-Bus and Bluetooth
pinetmon --selftest             command runner, Traceroute and Speed Test Stop checks
pinetmon --splash [--wait N]    boot screen (netmon-splash.service)
pinetmon --console-watch        keep the text console off the panel (netmon-console.service)
pinetmon --console-restore      give the panel back to the text console
pinetmon --screenshots DIR      render every screen to PNGs, no hardware needed
```

On an installed unit these run through `/usr/local/bin/netmon`.

`trial.sh` tries a native build on a unit that has the Python app installed: it pauses the
Python service, runs the native app, and restarts Python when you leave.

## Known gaps

- Not yet run on real hardware; the framebuffer, touch, keyboard, MDIO and raw-socket paths
  need their first run on a Pi and a PocketTerm35.
- No desktop window mode (the Python `--window`); use `--screenshots` off-device.
