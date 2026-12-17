# TESmart DKS403-M24-USBK

This connection controls a four-PC, three-monitor TESmart KVM over its rear 3.3 V TTL UART jack (**9600 baud, 8N1**). Plug a 3.3 V USB-to-TTL adapter into the computer **running Companion**. That computer needs Python 3.9 or newer. The module includes the controller and uses only Python's standard library.

## Configure the connection

1. **Disconnect USB and unplug the KVM's 12 V power supply** before wiring or moving the 3.5 mm plug. **Use 3.3 V TTL only** — 5 V TTL or RS-232 can damage the KVM. On a DSD TECH SH-U09C5 (chip-side up, USB pointing right), set the voltage jumper to **3V3** on the **right-hand 4×2 voltage-selector header** (ignoring the adjacent 3×2 auxiliary header) and remove any black TXD/RXD loopback jumper on the edge pins. On the TRRS plug, leave the live 3.3 V **tip** and converter **VCC** open (insulate unused ribbon wires), and wire ring 1 to converter RXD, ring 2 to TXD, and the sleeve to GND. Identify each screw terminal by continuity with the loose plug.
2. Fully seat the plug in the rear **UART / IR receiver** jack (item 9 — not the front audio jack). Power the KVM on and plug the adapter into the Companion computer.
3. Leave **USB serial port on the Companion computer** on automatic (which probes FTDI `VID 0x0403` adapters such as the SH-U09C5), or select/type a port name (such as `COM7`, `/dev/ttyUSB0`, or `/dev/cu.usbserial-…`) for non-FTDI 3.3 V adapters or multiple KVMs. Reopen settings after plugging in a new adapter if the port list hasn't refreshed yet.
4. Leave **Python executable** blank to use the system Python (`python3` / `py`). If Python cannot start, enter the full path to a local Python 3.9+ executable (`python`, `python3`, or `py`) and save. Companion uses its own OS account's device permissions (on Linux, grant the `companion` user access to `/dev/ttyUSB*` via `dialout`/`uucp` or udev, and add `DeviceAllow=char-ttyUSB rw` if `companion.service` sets `DevicePolicy=closed`).
5. Wait for the connection to show **OK**. The module polls display routing and keyboard/mouse focus every two seconds while online, and backs off automatically while offline.

## Put the KVM on a button

Open **Buttons → Presets**, find this connection, and drag a **Switch all displays**, **Keyboard and mouse focus**, or **Display A–C** preset onto a button. For a custom button, add **Route one display** or **Switch all displays and keyboard/mouse**. Built-in feedbacks highlight buttons from live KVM readback.

Additional actions and **Read a KVM setting** queries are included from TESmart's command workbook (`audio`, `buzzer`, `compatibility`, `network`, `mouse-switch`, `scan`, `topology`, `mixed`, plus `lighting`, `fan`, and `audio-follow`). Note that `lighting`, `fan`, and `audio-follow` returned no reply on tested DKS403-M24-USBK hardware; failing optional queries log a warning without taking a healthy connection offline.

If USB drops, the connection clears its feedback and polls with backoff until reconnected. Presses while offline are discarded, and a relative **Next PC** action is sent at most once per press even if its reply is lost.
