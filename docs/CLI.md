# Using the TESmart controller

Run `./tesmart-kvm.py` from the project directory on macOS or Linux. In Windows PowerShell, use `py -3 tesmart-kvm.py` with the same arguments. Once installed, the command on all three platforms is `tesmart-kvm`. [Switch all three displays to one PC](../README.md#usage-examples)

## Installation

Python 3.9 or newer is the only runtime requirement. A checkout with `tesmart-kvm.py` and `src/` is ready to run. To install the command for your account, run `make install` from the project root. If you are using Windows without GNU Make, run `py -3 tools/install.py install`. Replace `install` with `uninstall` to remove the installed copy.

If a different program already owns the command name, choose another `PREFIX`. When repairing an installation, the installer saves a changed regular file next to the command as a `.bak` copy and prints its path. Move a replacement symlink aside before reinstalling.

On macOS and Linux, the default command is `~/.local/bin/tesmart-kvm`. If your shell can’t find it, run the following in that shell.

```sh
export PATH="$HOME/.local/bin:$PATH"
```

On Windows, the installer writes `tesmart-kvm.cmd` under `%LOCALAPPDATA%\tesmart-kvm\bin`. To add that directory to the current PowerShell session, run the following.

```powershell
$env:Path = "$env:LOCALAPPDATA\tesmart-kvm\bin;$env:Path"
```

To make the setting persistent, add the export to your shell profile or add the directory to your Windows user `Path`. For a custom destination, supply the same prefix to both commands, e.g. `make install PREFIX="$HOME/tools"` and `make uninstall PREFIX="$HOME/tools"`.

For a Python package install, create a virtual environment in the project directory (`python3 -m venv .venv`, or `py -3 -m venv .venv` on Windows). Activate it and run `python -m pip install .`. Both `tesmart-kvm status` and `python -m kvmcontrol status` use the installed package. For an editable checkout, use `python -m pip install -e .` with a current pip.

You can also copy [standalone.py](../src/kvmcontrol/standalone.py) to a computer with Python and run `python3 standalone.py status` or `py -3 standalone.py status`. The installed package can also build a frame from Python without opening a port.

```python
from kvmcontrol import control_frame

frame = control_frame("route", "3", output="B")
print(frame.hex(" ").upper())  # AA BB 03 02 02 6C
```

## Usage examples

### Put a different PC on each display

This layout uses PC 1’s A video cable, PC 2’s B cable and PC 3’s C cable. Start on PC 1, change just displays B and C, then give PC 2 the keyboard and mouse.

```sh
./tesmart-kvm.py switch 1
./tesmart-kvm.py route B 2
./tesmart-kvm.py route C 3
./tesmart-kvm.py focus 2
./tesmart-kvm.py status
```

The final `status` reports the three video sources and the keyboard/mouse focus.

```text
routing: A=PC1 B=PC2 C=PC3
focus: PC2
```

To keep the layout and control PC 3, run `./tesmart-kvm.py focus 3`. To return all three displays and keyboard/mouse focus to PC 1, run `./tesmart-kvm.py switch 1`.

### Listen to PC 4 while working on another PC

Select a separate source for the KVM's L/R audio output and read back the selection (on firmware supporting independent audio follow, you can first run `./tesmart-kvm.py audio-follow off` and later `./tesmart-kvm.py audio-follow on`, though see the hardware note below regarding query `0x8C`).

```sh
./tesmart-kvm.py audio 4
./tesmart-kvm.py query audio
```

```text
audio: PC4
```

## Commands

Append one of these examples to `./tesmart-kvm.py`, `py -3 tesmart-kvm.py` or the installed `tesmart-kvm` command.

| Example | Effect and other choices |
| --- | --- |
| `ports` | List serial devices without opening them. |
| `status` | Read the three video routes and the keyboard/mouse focus. |
| `watch --interval 5` | Print changes and resume after a disconnect. The default interval is 2 seconds. Stop with Ctrl-C. |
| `switch 2` | Select one PC (1–4) for all screens and the keyboard/mouse. Use `next` to advance one PC. Audio and USB follow the KVM’s lock/follow settings. |
| `route B 3` | Select a PC (1–4) for one display (A, B or C). |
| `focus 2` | Move the keyboard and mouse to PC 2 in mixed-display mode. Accepts 1–4 or `next`. |
| `audio-follow off` | Allow a separate audio source (`on`/`off`). *Note: query `0x8C` returned no reply on tested DKS403-M24-USBK firmware, so verified readback times out.* |
| `audio 4` | Select PC 1–4 or `next` for the L/R output. |
| `buzzer low` | Choose `off`, `low`, `medium` or `high` for the buzzer. |
| `lighting basic` | Choose `off`, `basic`, `flowing` or `breathing` for ambient lights. *Note: query `0x85` returned no reply on tested DKS403-M24-USBK firmware.* |
| `compatibility on` | Turn keyboard/mouse compatibility mode `on` or `off`. |
| `mouse-switch on` | Turn middle-mouse-button switching `on` or `off`. |
| `scan off` | Turn automatic input scanning `on` or `off`. |
| `fan auto` | Choose `off`, `auto`, `low` or `high` for the fan. *Note: query `0x8B` returned no reply on tested DKS403-M24-USBK firmware.* |
| `network except-2` | Give PCs 1, 3 and 4 access to the built-in network switch. Accepts `all`, `off` or `except-1` through `except-4`. TESmart’s examples put USB focus on the PC being disabled. |
| `query routing` | Read one setting, such as `routing`, `focus`, `audio`, or `topology`. Run `./tesmart-kvm.py query --help` for all topics. |

## Port selection and retries

By default, the controller looks for FTDI serial adapters and identifies the KVM by asking for its three display routes. If two KVMs answer, it lists their ports. Use `--port` before the command to select one. On Linux and macOS, recognizable USB serial names are also candidates when vendor data is unavailable.

```sh
./tesmart-kvm.py --port /dev/ttyUSB0 status
./tesmart-kvm.py --port /dev/cu.usbserial-FT123456 status
```

In PowerShell, use a COM name such as `py -3 tesmart-kvm.py --port COM7 status`. These are sample names. Use the name reported by `ports` on your computer. The `KVM_PORT` environment variable sets the default port, and `--port auto` restores discovery for one invocation.

| Global option | Default | Applies to |
| --- | --- | --- |
| `--port` | `KVM_PORT` or `auto` | Pin a serial device (e.g., `/dev/ttyUSB0`, `/dev/cu.usbserial-…`, `COM7`) or force FTDI auto-detection with `auto`. |
| `--dry-run` | off | Print the binary request frame in hex without opening a serial port. |
| `--timeout` | 0.5 s | One reply. The read ends as soon as the complete frame arrives. |
| `--retries` | 2 | Extra command attempts once connected. |
| `--deadline` | 8 s | One operation, including discovery, reconnection, sending and checking the resulting state. Each watch poll gets its own deadline. |
| `--version` | — | Print the `tesmart-kvm` version and exit. |

For example, `./tesmart-kvm.py --deadline 20 --timeout 1 --retries 3 status` allows up to 20 seconds total. An automatically selected adapter can follow a changed COM or device name after reconnection if its USB identity is available. A manually selected port stays pinned to its name.

For a setting change, the controller verifies the result by reading it back. If communication fails after sending an absolute setting, it checks the state before repeating the write. Relative commands such as `switch next` can’t safely be repeated after uncertain delivery. In that case the controller retries the readback and reports an error if it cannot confirm the advance. Read `status` or `query audio` before issuing another `next`.

## Protocol and tests

The rear jack uses 9600 baud, eight data bits, no parity, one stop bit and no flow control. Frames are binary. The final byte is the sum of the preceding bytes modulo 256. The command definitions come from TESmart support’s **Command Code DKS403-M24.xlsx**, Sheet1, rows 3–55 for changes and 57–69 for queries. Tested live on a physical DKS403-M24-USBK: `topology` (`0x43`), `routing`, `focus`, `buzzer`, `compatibility`, `network`, `mouse-switch`, `audio`, and `scan` all respond cleanly; `mixed` (`0x87`) returns a 3-byte payload (formatted as `raw=XX XX XX`, while 4-display `[focus, A, B, C]` payloads also decode); `lighting`, `fan`, and `audio-follow` returned no reply on tested hardware. For this three-display model, `status` reads routing and focus separately.

To follow a write in [standalone.py](../src/kvmcontrol/standalone.py), start at `main()` and then `Controller.run()`. For `route B 3`, `control_frame()` builds the six bytes, `_SettingChange.apply()` sends the request and `_check_setting()` verifies display B’s selection. `serial_session()` handles the operating system’s serial port.

Run `make test` or `python3 -B -S -m unittest discover -s tests -t . -v` from the project root. On Windows, use `py -3` for the interpreter. The suite covers the vendor’s 53 control frames and 13 queries, tests reconnects and timeouts with a simulated KVM, and exercises virtual serial ports on Linux and macOS. Windows-specific tests exercise the native serial APIs.
