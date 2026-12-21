# TESmart DKS403-M24-USBK KVM Control

Control a four-PC, three-display **TESmart DKS403-M24-USBK** KVM switch over its rear 3.5 mm **3.3 V TTL UART** jack (`9600 8N1`).

This repository includes:

- **Zero-dependency Python CLI** (`tesmart-kvm` / `./tesmart-kvm.py` / standalone single file) for macOS, Linux, and Windows (Python 3.9+), plus standalone binaries on [GitHub Releases](https://github.com/astundzia/tesmart-dks403-m24-usbk-kvm-control/releases/latest)
- **Bitfocus Companion / Stream Deck module** (tested live on Linux with Companion 5.1.3 and a Stream Deck XL)
- **3.3 V USB-to-UART wiring guide** with multimeter checks ([docs/WIRING.md](docs/WIRING.md))
- **3D-printable sliding-lock adapter enclosure** with STL, Bambu `.3mf`, and Fusion source ([enclosure/README.md](enclosure/README.md))

![CAD render of the USB-to-UART adapter case, with the 3.5 mm plug on the left and a USB extension connected on the right.](enclosure/assembled-usb-extension.png)

## Quick start

- **Using a Stream Deck / Bitfocus Companion?** You don't need to clone this repo — wire the adapter below, then jump to [Install the Bitfocus Companion module](#install-the-bitfocus-companion-module).
- **Using the command line?** Grab a prebuilt standalone binary for Linux, macOS, or Windows (`x86_64` / `arm64`) from [GitHub Releases](https://github.com/astundzia/tesmart-dks403-m24-usbk-kvm-control/releases/latest), or run directly from a checkout with Python 3.9+ (standard library only):

```sh
git clone https://github.com/astundzia/tesmart-dks403-m24-usbk-kvm-control.git
cd tesmart-dks403-m24-usbk-kvm-control
```

**macOS or Linux**

```sh
./tesmart-kvm.py --dry-run switch 2
```

**Windows PowerShell**

```powershell
py -3 tesmart-kvm.py --dry-run switch 2
```

This previews a switch to PC 2 (`TX AA BB 03 00 01 69`) without opening a serial port. Once the adapter is wired and connected, run `./tesmart-kvm.py status` (Windows: `py -3 tesmart-kvm.py status`) to verify two-way communication with the KVM.

## What to buy

| Quantity | Part | What to look for |
| --- | --- | --- |
| 1 | DSD TECH **SH-U09C5** USB-to-TTL UART converter | Selectable-voltage FTDI (`VID 0x0403`) adapter used by the enclosure and automatic port detection. Comes with a jumper ribbon. [USB converter on Amazon](https://www.amazon.com/dp/B07WX2DSVB) |
| 1 | **3.5 mm male TRRS** screw-terminal plug | Four metal contacts and three insulating rings. Choose **5 Pack/Male** (you need one). [TRRS plugs on Amazon](https://www.amazon.com/dp/B07V4W6RGY) |
| 1 | **USB-A male-to-female data extension cable** | Long enough to reach the controlling computer. For a USB-C-only computer, add a USB-C to USB-A data adapter or hub. |

Other 3.3 V TTL USB-UART adapters (such as CP2102 or CH340) also work by selecting the serial port explicitly with `--port` or `KVM_PORT`.

![Parts from the two kits: one screw-terminal plug, the clear USB-to-UART converter and its jumper ribbon. The extension cable is purchased separately.](docs/kvm-kit-contents.jpg)

For assembly, gather a small screwdriver, wire cutters/strippers, insulating tape, and a multimeter with continuity mode. Three conductors from the included ribbon are enough.

## Wire the adapter

> [!CAUTION]
> - **Disconnect USB and unplug the KVM's 12 V power supply** before wiring or inserting/removing the 3.5 mm TRRS plug (inserting a TRRS plug momentarily bridges adjacent contacts).
> - **Use 3.3 V TTL only.** A 5 V TTL or RS-232 adapter can damage the KVM.
> - **Leave the TRRS tip (live 3.3 V from the KVM) and converter VCC disconnected**, and insulate any unused ribbon conductors.
> - **Use the rear UART / IR receiver jack (item 9)** after removing any IR extension — not the front 3.5 mm audio jack.

![USB-to-UART wiring for the TESmart KVM. Converter RXD goes to ring 1, TXD to ring 2 and GND to the sleeve. The tip stays open.](docs/kvm-uart-wiring.svg)

1. With USB and KVM power disconnected, hold the clear SH-U09C5 **chip-side up with the USB plug pointing right**. Inside the rectangular opening, look at the **right-hand 4×2 voltage-selector header** (ignoring the adjacent 3×2 auxiliary header to its left) and fit the voltage jumper over **3V3**. Remove any black factory test cap bridging **TXD** and **RXD** on the projecting 6-pin edge header.
2. With the 3.5 mm plug loose, use a multimeter in continuity mode to match each screw terminal to its metal contact, counting from the free tip ([Plug contact diagram](docs/trrs-contacts.svg)). Wire **RXD to ring 1** (KVM TX), **TXD to ring 2** (KVM RX), and **GND to the sleeve**. Leave the **tip** and converter **VCC** open. Screw order varies by breakout.
3. With both ends still disconnected, verify continuity from each converter-end socket to its intended plug contact and check that no contacts are shorted together. Then fully seat the plug in the KVM's **rear UART / IR receiver jack** (item 9). [Step-by-step wiring guide with meter checks](docs/WIRING.md) · [TESmart rear-panel diagram, page 14](https://support.tesmart.com/hc/en-us/article_attachments/53712293775897#page=14)
4. Reconnect the KVM's power supply and plug the USB extension into the computer running Python or Companion (not a KVM-switched USB port). Run `status` before issuing switch commands.

![Top-down wiring illustration showing the TRRS breakout, three UART leads, and the SH-U09C5 inside the open enclosure.](enclosure/assembled-wiring-top.png)

## Usage examples

Use the PC number printed above the KVM inputs where you plugged in each computer. For example, if your work computer is on **PC 2**, these commands switch all displays and keyboard/mouse to it and confirm the selection:

```sh
./tesmart-kvm.py switch 2
./tesmart-kvm.py status
```

After the switch, `status` reports:

```text
routing: A=PC2 B=PC2 C=PC2
focus: PC2
```

To return to **PC 1**, run `./tesmart-kvm.py switch 1`. To follow live changes, run `./tesmart-kvm.py watch --interval 5`. [Full CLI reference](docs/CLI.md)

### Verified hardware behavior (`9600 8N1`)

Tested live on Linux against a physical **TESmart DKS403-M24-USBK** over 3.3 V TTL UART at **9600 baud, 8N1**:

- **Verified working**: `switch`, `route`, `focus`, `audio`, `buzzer`, `compatibility`, `network`, `mouse-switch`, `scan`, `status`, `watch`, and queries for `topology` (`0x43`), `routing`, `focus`, `audio`, `buzzer`, `compatibility`, `network`, `mouse-switch`, `scan`, and `mixed` (3-byte raw reply on this firmware).
- **No firmware reply on tested hardware**: `lighting`, `fan`, and `audio-follow` queries do not answer on the DKS403-M24-USBK (those commands come from TESmart's shared command workbook for models with RGB lighting/fans). Because setters verify via readback, they time out on units whose firmware omits those queries.

## Install tesmart-kvm

- **Standalone binary (no Python needed)**: Download the archive for your OS and architecture (`linux-x86_64`, `linux-arm64`, `macos-x86_64`, `macos-arm64`, `windows-x86_64`, `windows-arm64`) from [GitHub Releases](https://github.com/astundzia/tesmart-dks403-m24-usbk-kvm-control/releases/latest).
- **From a checkout (Python 3.9+)**: Run `make install` (or `python3 tools/install.py install`; Windows: `py -3 tools/install.py install`) to install `tesmart-kvm` into your account's bin directory (`~/.local/bin/tesmart-kvm` on macOS/Linux, `%LOCALAPPDATA%\tesmart-kvm\bin` on Windows). Use `make uninstall` (or `tools/install.py uninstall`) to remove it.
- **Single-file Python script or wheel**: Copy [src/kvmcontrol/standalone.py](src/kvmcontrol/standalone.py) directly (also published as `tesmart-kvm-…-standalone.py` on Releases), or install the `.whl` from Releases via `pip install`. [Installation paths and Python package setup](docs/CLI.md#installation)

## Install the Bitfocus Companion module

1. Download **`tesmart-dks403-m24-usbk-0.3.0-offline-bundle.tar.gz`** (or the single-module **`.tgz`**) from [GitHub Releases](https://github.com/astundzia/tesmart-dks403-m24-usbk-kvm-control/releases/latest) (fallback in repo: [offline bundle](companion/releases/tesmart-dks403-m24-usbk-0.3.0-offline-bundle.tar.gz) · [single-module `.tgz`](companion/releases/tesmart-dks403-m24-usbk-0.3.0.tgz)). Keep the archive compressed (on macOS Safari, disable *Open "safe" files after downloading* or use another browser so `.tar.gz` isn't auto-extracted). The Companion host needs Python 3.9+ and the wired USB adapter.
2. In Bitfocus Companion (tested on **5.1.3**), open the admin UI (`http://127.0.0.1:8000` locally, or `http://<companion-host>:8000` on a headless server). Choose **Modules → Import offline module bundle** for the `.tar.gz` (or **Import module package** for the `.tgz`), search for **DKS403-M24-USBK**, and confirm version **0.3.0**.
3. Open **Connections**, add **TESmart DKS403-M24-USBK**, leave **USB serial port on the Companion computer** on **Automatically find the TESmart KVM** (or pick your port explicitly for non-FTDI adapters), and click **Save**. Once status shows **OK**, open **Buttons → Presets**, choose the TESmart connection, and drag **Switch all displays → Switch everything to PC 2** onto a button. [Companion setup, Linux udev/systemd permissions, and troubleshooting](companion/README.md)

## Enclosure and print files

The two-piece sliding-lock enclosure (`105.3 × 34.8 × 20.0 mm`) prints without supports in ABS or PLA (~70 min / 21 g). Print the **Base** floor down and the **Lid** lettered face down, at 100% in millimeters. To close, seat the lid shoes in the USB-side slots, slide 6 mm toward the TRRS chevrons, and press flush; to open, pinch the side grips, lift ~1.15 mm, and slide 6 mm toward USB. [Lid motion diagram](enclosure/lid-lock.svg) · [Illustrated assembly guide & CAD tolerances](enclosure/README.md)

Download the zipped enclosure bundle from [GitHub Releases](https://github.com/astundzia/tesmart-dks403-m24-usbk-kvm-control/releases/latest) or grab individual files below (click **Download raw file** on GitHub):

| What to print | Files |
| --- | --- |
| Complete case | [Base STL](enclosure/base.stl) · [Lid STL](enclosure/lid.stl) · [Bambu Lab H2D plate (ABS `.3mf` — reslice for PLA/other printers)](enclosure/h2d-case.3mf) |
| Short fit test (TRRS plug & front lock) | [Test base STL](enclosure/test-base.stl) · [Test lid STL](enclosure/test-lid.stl) · [Bambu Lab H2D test plate (ABS `.3mf`)](enclosure/h2d-fit-test.3mf) |
| Check your USB extension boot before printing | [Connector fit gauge STL](enclosure/fit-gauge.stl) |

## Troubleshooting

| Symptom | First check |
| --- | --- |
| No adapter found or non-FTDI converter | Run `./tesmart-kvm.py ports` (Windows: `py -3 tesmart-kvm.py ports`). Automatic detection probes FTDI (`VID 0x0403`) adapters; for CP2102/CH340 or multiple KVMs, pass `--port` (e.g., `/dev/ttyUSB0`, `/dev/cu.usbserial-…`, `COM7`) or set `KVM_PORT`. |
| Port busy or `Permission denied` | Close other serial apps or `watch` sessions using the adapter. On Linux, check `ls -l /dev/ttyUSB0` and add your user (and the `companion` service user if headless) to `dialout` (Debian/Ubuntu/Fedora) or `uucp` (Arch), e.g., `sudo usermod -aG dialout "$USER"` (log out/in or restart Companion), or add an FTDI `0403:6001` udev rule. If `companion.service` uses `DevicePolicy=closed`, add `DeviceAllow=char-ttyUSB rw` in a systemd drop-in. |
| Port opens, but `status` or `switch` times out | Both `status` and `switch` require two-way readback at **9600 8N1** before sending commands. Confirm the plug is fully seated in rear jack 9, the jumper is on **3V3** of the right-hand 4×2 header, the factory **TXD–RXD loopback jumper is removed**, and continuity matches RXD ↔ ring 1, TXD ↔ ring 2, GND ↔ sleeve. Note that `lighting`, `fan`, and `audio-follow` do not reply on tested DKS403-M24-USBK firmware. |
| A monitor stays blank after switching | Check that monitor's DisplayPort/video cable on the selected computer. |

## Tests and license

Run `make test` (or `python3 -B -S -m unittest discover -s tests -t . -v`; Windows: `py -3 -B -S -m unittest discover -s tests -t . -v`) for the Python regression suite, and `npm test` inside `companion/` for the Companion module tests. Both the CLI and the Bitfocus Companion 5.1.3 module (with a Stream Deck XL) have been verified live on Linux against a physical TESmart DKS403-M24-USBK at `9600 8N1`, alongside automated CI on Linux, macOS, and Windows. [Test workflow](.github/workflows/test.yml) · [Companion tests](companion/test/)

Original code, instructions, drawings, and case designs are released under the **MIT License**. The Bitfocus Companion module downloads include `THIRD-PARTY-NOTICES.txt` covering bundled MIT/0BSD JavaScript dependencies (including `@companion-module/base`). TESmart support supplied the pin assignments and command workbook used here. [License](LICENSE)
