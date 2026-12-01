# Waveshare PocketTerm35 support files

`overlays/waveshare-35dpi-4b.dtbo` — Waveshare's touch overlay for the Raspberry Pi 4B
(Goodix GT911, I2C address 0x14, 640 × 480, interrupt on GPIO 4). Unchanged from
Waveshare's `3.5HDMI_E_DTBO` package.

`sudo ./install.sh --device pocketterm35` copies it to the boot partition's `overlays`
folder and adds this managed block to `config.txt`:

```
# >>> PiNetMon PocketTerm35 (managed by install.sh)
[all]
dtparam=i2c_arm=on
dtoverlay=waveshare-35dpi-4b
dtoverlay=dwc2,dr_mode=host
# <<< PiNetMon PocketTerm35
```

`dwc2,dr_mode=host` puts the Pi 4's USB-C port into host mode; the built-in keyboard
is connected to it. Running the installer again replaces the block rather than adding a
second copy; installing with `--device standard` removes it.
