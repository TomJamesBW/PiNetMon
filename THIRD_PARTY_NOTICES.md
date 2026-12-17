# Third-party notices

The Broadcom cable diagnostic backend was informed by the MDIO/ECD approach in
[JackTrace](https://github.com/R-j-walker/jacktrace), commit
`a2d4cddc60c1e7fb832ed6a63650f327e2aad6c3`, `app/tdr.py`.
It uses separate result validation and recovery handling.

MIT License

Copyright (c) 2026 Rob Walker

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.


## Barlow Semi Condensed

The interface font in `netmon/assets/fonts` is Barlow Semi Condensed,
Copyright 2017 The Barlow Project Authors (https://github.com/jpt/barlow),
licensed under the SIL Open Font License, Version 1.1. The full licence text is in
`netmon/assets/fonts/OFL.txt`.


## Waveshare PocketTerm35 touch overlay

`devices/pocketterm35/overlays/waveshare-35dpi-4b.dtbo` is built from
`waveshare-35dpi-4b.dts`, which is based on Waveshare's device-tree overlay for the
PocketTerm35 touch panel (Goodix GT911 on I2C1) from Waveshare's `3.5HDMI_E_DTBO` package.
PiNetMon's version adds a second controller entry at I2C address 0x5d; the rest is as
Waveshare publishes it. It is redistributed with permission; Waveshare also
publishes it in their open-source repository. Copyright Waveshare Electronics.
