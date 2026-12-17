# Waveshare PocketTerm35 support files

`overlays/waveshare-35dpi-4b.dtbo` — touch overlay for the Raspberry Pi 4B (Goodix GT911
on I2C1, 640 × 480, interrupt on GPIO 4), built from `overlays/waveshare-35dpi-4b.dts`.

It is based on Waveshare's overlay from the `3.5HDMI_E_DTBO` package, which declares the
controller at address 0x14 only. The GT911 chooses 0x14 or 0x5d at power-up and the board
has no reset line the Pi can use to force one, so on some units the chip answers at 0x5d
and touch never starts (`dmesg` shows `Goodix-TS 1-0014: I2C communication failure: -5`
and `i2cdetect -y 1` shows `5d`). PiNetMon's version declares both addresses: the one that
answers binds (`UU` in `i2cdetect`), and the other logs a harmless `-5` probe error once at
boot. The file name is kept so `config.txt` stays the same.

To rebuild after editing the source:

```bash
dtc -@ -I dts -O dtb -o overlays/waveshare-35dpi-4b.dtbo overlays/waveshare-35dpi-4b.dts
```

### Checking touch

```bash
dmesg | grep -i goodix     # one controller should report "ID 911"
sudo i2cdetect -y 1        # UU at 14 or 5d
```

### Battery and charging

The PocketTerm35 charges its battery on its own circuit, which has no data link to the Pi:
there is no fuel gauge on I2C and nothing under `/sys/class/power_supply/`. Charge level is
shown only on the unit's LEDs; the Pi sees just supply voltage (`vcgencmd get_throttled`).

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
