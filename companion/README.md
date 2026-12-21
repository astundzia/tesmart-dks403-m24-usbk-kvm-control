# TESmart DKS403-M24-USBK for Bitfocus Companion

Use a Stream Deck / Companion button to choose which computer uses your three monitors, keyboard, and mouse. Each computer can have its own button, and built-in feedback lights up when the KVM reports that all displays and keyboard/mouse are on that computer.

## Install in Companion

The computer running Companion needs **Python 3.9 or newer** and the wired 3.3 V USB serial adapter. The archives include the module, its JavaScript dependencies, and the zero-dependency Python serial controller. [Illustrated wiring guide](../docs/WIRING.md)

1. Download one of the files below from [GitHub Releases](https://github.com/astundzia/tesmart-dks403-m24-usbk-kvm-control/releases/latest) (or from `companion/releases/` using **Download raw file** on GitHub) and leave it compressed. On macOS Safari, ensure *Open "safe" files after downloading* is disabled so `.tar.gz` isn't auto-extracted.
2. Open the Companion admin UI (`http://127.0.0.1:8000/modules` locally, or `http://<companion-host>:8000/modules` on a headless server) and select the import button for your file.
3. Search **Modules** for **DKS403-M24-USBK**. The installed version should read **0.3.0**. [Bitfocus module import guide](https://companion.free/user-guide/v5.1/config/modules/)

| Download | Button in Companion 5.1.3 |
| --- | --- |
| [Offline bundle (.tar.gz)](releases/tesmart-dks403-m24-usbk-0.3.0-offline-bundle.tar.gz) | **Import offline module bundle** |
| [Single-module package (.tgz)](releases/tesmart-dks403-m24-usbk-0.3.0.tgz) | **Import module package** |

If you already use an older release of this connection, open it under **Connections** after importing and change **Module Version** to **0.3.0**.

## Connect the KVM and add a button

1. Open **Connections**, search for **TESmart DKS403-M24-USBK**, and add the connection.
2. Leave **USB serial port on the Companion computer** on **Automatically find the TESmart KVM** (which probes FTDI `VID 0x0403` adapters such as the SH-U09C5), save, and wait for **OK**. For non-FTDI 3.3 V adapters (CP2102, CH340) or multiple KVMs, select or enter the port explicitly (e.g., `COM7`, `/dev/ttyUSB0`, or `/dev/cu.usbserial-…`).
3. Open **Buttons → Presets** and select the KVM connection. Under **Switch all displays**, drag **Switch everything to PC 2** onto a button (or use **Keyboard and mouse focus** / **Display A–C** presets for mixed-display setups).

## State, live verification, and reconnects

The module polls routing and focus over **9600 baud 8N1**, updates Companion variables, and highlights presets using the state reported by the KVM. On-demand **Read a KVM setting** actions refresh individual topic variables; an unsupported optional query logs a warning without knocking a healthy KVM connection offline.

Verified live on **Linux** with **Bitfocus Companion 5.1.3** and an **Elgato Stream Deck XL** switching a physical **TESmart DKS403-M24-USBK**, as well as simulated virtual-serial testing on macOS. On tested DKS403-M24-USBK firmware, `routing`, `focus`, `audio`, `buzzer`, `compatibility`, `network`, `mouse-switch`, `scan`, `topology` (`0x43`), and `mixed` (3-byte raw reply) all respond; `lighting`, `fan`, and `audio-follow` return no reply.

Unplugging the adapter takes the connection offline, clears its feedback, and backs off polling (up to 15 s) so the serial port is not held busy while offline. In automatic mode the controller follows a verified adapter to a new port name when the OS supplies a unique USB identity. A manually selected port stays pinned to its name. A disconnect discards queued switch commands, the module ignores switch presses while offline, and it never replays a **Next PC** press after uncertain delivery.

## Troubleshooting

- **Python cannot start.** Check `python3 --version` on Linux/macOS or `py -3 --version` on Windows on the Companion host. For a custom installation, enter its full executable path (`python`, `python3`, or `py`) under **Python executable**. Note that the module requires Companion's `child-process` permission to run its bundled Python serial helper.
- **Linux permissions / headless `companion.service`.** First confirm `./tesmart-kvm.py status` (or `tesmart-kvm status` if installed) works from a shell. On headless Linux, Companion usually runs as a dedicated service account (check `systemctl show -p User companion`):
  - Add the service user to the serial group (`sudo usermod -aG dialout companion` on Debian/Ubuntu/Fedora, or `uucp` on Arch), or install a udev rule granting `GROUP="companion", MODE="0660"` and `ENV{ID_MM_DEVICE_IGNORE}="1"` for `SUBSYSTEM=="tty", ATTRS{idVendor}=="0403", ATTRS{idProduct}=="6001"`.
  - If `companion.service` is hardened with `DevicePolicy=closed`, add a systemd drop-in with `DeviceAllow=char-ttyUSB rw`, reload systemd, and restart `companion.service`.
- **Missing port or no reply.** Serial port discovery updates while offline (every ~10 s); reopen settings after waiting briefly or type the port path directly. Close other serial terminals or CLI watchers, and verify rear jack 9, the 3V3 jumper on the right-hand 4×2 header, removed TXD–RXD test cap, crossover, and common ground. In containers, expose the USB serial device and provide Python 3.9+ inside the container.
- **Import option unavailable.** Use the Companion admin UI. The offline bundle belongs in **Import offline module bundle**; the `.tgz` belongs in **Import module package**.

## Build from source

From this repository's `companion/` directory, use Node.js 22.8 or newer in the 22.x series and npm:

```sh
npm ci
npm test
npm run build
```

The build writes both archives to `releases/`, copies the controller from [standalone.py](../src/kvmcontrol/standalone.py), and bundles license notices in `THIRD-PARTY-NOTICES.txt`. Run `npm run build -- --check` to verify that the release archives match the current source. [In-app module help](companion/HELP.md)
