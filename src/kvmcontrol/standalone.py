#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Command-line control for the TESmart DKS403-M24-USBK."""

# Reading this file for the first time? Follow "route B 3" through these functions.
#   main() reads the command and asks Controller.run() to find the KVM.
#   control_frame() builds the six bytes that select PC 3 for monitor B.
#   _SettingChange.apply() sends those bytes, then asks the KVM which PC B uses.
# The USB and operating-system details are in the last two sections.

import argparse
import array
from contextlib import contextmanager, suppress
import ctypes as ct
import errno
from functools import partial
import glob
import math
import os
import re
import select
import sys
import time
from typing import NamedTuple, Optional, Sequence

if os.name == "posix":
    import fcntl
    import termios

__version__ = "0.3.0"


def main(argv: Optional[Sequence[str]] = None) -> int:
    """Run the user's command. Exit codes are 0 for success, 1 for an I/O or value error."""
    args = _parse_arguments(argv)
    try:
        if args.command == "ports":
            ports = list_ports()
            for port in ports:
                print(port.device)
            if not ports:
                print("No serial ports found. Plug the converter into the control computer and try again.")
            return 0

        if args.dry_run:
            _print_preview(args.command, args.value, args.output)
            return 0

        controller = Controller(args)
        if args.command == "watch":
            watch(controller, args.interval)
        else:
            # For 'route B 3', the output is 'B' and the value is the string '3'.
            result = controller.run(args.command, value=args.value, output=args.output)
            print(result)
        return 0
    except KeyboardInterrupt:
        # This is also how the user ends a continuous 'watch' in the terminal.
        return 130
    except (OSError, ValueError) as exc:
        print(f"tesmart-kvm: {exc}", file=sys.stderr)
    return 1


# Running and verifying commands

class AmbiguousKVM(ValueError):
    """Several candidates have answered the KVM identification query."""


class Controller:
    """Keep the selected adapter's identity through reconnects within this process."""

    def __init__(self, args):
        raw_port = args.port
        if raw_port is not None:
            raw_port = str(raw_port).strip()
            if "\0" in raw_port:
                raise ValueError("Serial port name cannot contain NUL bytes.")
            if not raw_port or raw_port.lower() == "auto":
                raw_port = None
        self.port = raw_port
        self.target = None
        self.timeout = args.timeout
        self.budget = args.deadline
        self.retries = args.retries

    def run(self, command, value=None, output=""):
        """Find the KVM, run one command, and recover within a single time budget."""
        deadline = time.monotonic() + self.budget
        change = None
        if command not in ("status", "query"):
            # Create this only once so a reconnect remembers a possible earlier write.
            change = _SettingChange(command, value, output)

        failed_attempts = 0
        reconnect_delay = 0.15
        last_error = "Connection deadline expired"
        device = self.port or "USB serial adapters"

        while time.monotonic() < deadline:
            device_ready = False
            completed = None
            try:
                target = self._choose(deadline)
                device = target.device
                # Keep the port locked from identification through readback.
                # Leaving this block also closes it before the next retry.
                with serial_session(device, deadline=deadline) as exchange:
                    def query(topic):
                        return _query(exchange, topic, self.timeout)

                    routing = None
                    if not self.port or change is not None:
                        self._verify_adapter_identity(target, deadline)
                        device_ready = True
                        routing = self._identify(target, query, deadline)
                    else:
                        device_ready = True
                    if change is None:
                        completed = _read_settings(query, command, value, routing)
                    else:
                        # Bound each settle pass so retries and --retries 0 do not spin
                        # all the way onto the global deadline.
                        settle_seconds = min(1 + failed_attempts, 4)
                        state = change.apply(exchange, query, routing, deadline, settle_seconds)
                        action = " ".join(word for word in (command, output, value) if word)
                        completed = f"Verified {action} ({state})"
            except OSError as exc:
                if completed is not None:
                    # A close_port() error after readback already confirmed the result
                    # must not discard the verified outcome or replay the command.
                    return completed
                last_error = str(exc) or type(exc).__name__
                # Waiting for USB counts against the time limit. Only a failure
                # on an opened, identity-verified port uses one of the command attempts.
                if device_ready:
                    failed_attempts += 1
                    if failed_attempts > self.retries:
                        break
                remaining = deadline - time.monotonic()
                if remaining > 0:
                    time.sleep(min(reconnect_delay, remaining))
                reconnect_delay = min(1.0, reconnect_delay * 2)
            else:
                return completed

        if time.monotonic() >= deadline:
            limit = f"{self.budget:g} s deadline expired"
        else:
            unit = "attempt" if failed_attempts == 1 else "attempts"
            limit = f"{failed_attempts} command {unit} exhausted"
        detail = f"{device} ({limit}): {last_error}"
        if change is not None and change.write_attempted:
            detail = f"Command delivery or final state is unconfirmed. {detail}"
            if change.is_next:
                detail += ". The advance was attempted only once"
        raise OSError(detail)

    def _choose(self, deadline):
        """Find the port to open. A port name supplied by the user always wins."""
        if self.port:
            return PortInfo(self.port)
        candidates = auto_candidates(deadline=deadline)
        if self.target is not None:
            # A USB adapter can get a different port name after a replug. Match
            # its serial identity when available, otherwise stick to its old path.
            if self.target.identity:
                candidates = [p for p in candidates if p.identity == self.target.identity]
            else:
                candidates = [p for p in candidates if p.device == self.target.device]
            if not candidates:
                raise OSError(f"Waiting for the previously detected KVM adapter ({self.target.device})")
        if not candidates:
            raise OSError("No USB serial adapter found. Check USB or select a serial device with --port")
        if len(candidates) == 1:
            # Its routing reply will be checked on the handle used for the command.
            return candidates[0]

        # Sharing the same FTDI chip does not mean two devices are both KVMs.
        # Use only a read-only routing query while deciding which one to use.
        matches = []
        inaccessible = []
        last_error = None
        for candidate in candidates:
            if time.monotonic() >= deadline:
                raise TimeoutError("Discovery deadline reached before checking all candidates. Select one with --port")
            try:
                with serial_session(candidate.device, deadline=deadline) as exchange:
                    _query(exchange, "routing", self.timeout)
                    # A cleanup error cannot undo a valid KVM identification.
                    matches.append(candidate)
            except OSError as exc:
                last_error = exc
                busy_on_posix = exc.errno in (errno.EBUSY, errno.EACCES, errno.EPERM)
                busy_on_windows = getattr(exc, "winerror", 0) in (5, 32)
                if busy_on_posix or busy_on_windows:
                    inaccessible.append(candidate.device)
        if len(matches) > 1:
            devices = ", ".join(p.device for p in matches)
            raise AmbiguousKVM(f"Multiple KVMs answered ({devices}). Select one with --port")
        if time.monotonic() >= deadline:
            raise TimeoutError("Discovery deadline reached before checking all candidates. Select one with --port")
        if inaccessible:
            raise OSError(f"Cannot identify every candidate while {', '.join(inaccessible)} is busy or inaccessible. "
                          "Select the intended KVM with --port")
        if not matches:
            raise OSError(f"No USB serial candidate returned valid KVM routing. Last probe: {last_error}")
        return matches[0]

    def _verify_adapter_identity(self, target, deadline):
        """Confirm the locked port still belongs to the same USB adapter before probing."""
        if not self.port and target.identity:
            found_same_adapter = False
            for adapter in auto_candidates(deadline=deadline):
                if adapter.device == target.device and adapter.identity == target.identity:
                    found_same_adapter = True
                    break
            if not found_same_adapter:
                raise OSError("USB adapter identity changed while opening the port")

    def _identify(self, target, query, deadline):
        """Check the device on the open port and remember it for reconnects."""
        routing = query("routing")
        # If the first scan had no unique identity, retain its port pin. A
        # duplicate serial can appear unique simply because its twin was unplugged.
        if self.target is None or self.target.identity is not None:
            self.target = target
        return routing


class _SettingChange:
    """Remember one requested change across disconnects and retries."""

    def __init__(self, command, value, output):
        self.command = command
        self.frame = control_frame(command, value, output)
        self.is_next = value == "next"
        self.previous_pc = None
        self.was_mixed = False
        self.write_attempted = False

    def apply(self, exchange, query, routing, deadline, settle_seconds):
        """Send the change if needed. Return the setting observed on the KVM."""
        already_tried_next = self.is_next and self.write_attempted
        if self.write_attempted:
            # The KVM might have switched before the cable came loose. Read first.
            matched, state = _check_setting(
                query, self.command, self.frame, self.previous_pc, routing, was_mixed=self.was_mixed
            )
            if matched:
                return state

        # "route B 3" can be sent twice. A second "next" could skip a computer.
        if not already_tried_next:
            if self.is_next:
                topic = "audio" if self.command == "audio" else "focus"
                self.previous_pc = query(topic)[0]
                if self.command == "switch":
                    routes = _routing_map(routing if routing is not None else query("routing"))
                    self.was_mixed = any(pc != self.previous_pc for pc in routes.values())
            try:
                exchange(self.frame)
            except DeliveryUncertain:
                self.write_attempted = True
                raise
            self.write_attempted = True

        # Setters have no acknowledgement. A monitor can briefly report its old
        # source, so allow it to settle before deciding whether to retry.
        until = deadline
        if settle_seconds is not None:
            until = min(deadline, time.monotonic() + settle_seconds)
        # Leave a brief margin before the overall deadline so a final mismatch
        # reports the observed KVM state instead of a write-deadline timeout.
        if until >= deadline:
            until = max(time.monotonic(), deadline - 0.05)
        if already_tried_next:
            # We already read the current state above; wait briefly before re-polling.
            remaining = until - time.monotonic()
            if remaining <= 0:
                raise OSError(f"Requested state not observed. KVM reports {state}")
            time.sleep(min(0.15, remaining))
        while True:
            matched, state = _check_setting(
                query, self.command, self.frame, self.previous_pc, was_mixed=self.was_mixed
            )
            if matched:
                return state
            remaining = until - time.monotonic()
            if remaining <= 0:
                raise OSError(f"Requested state not observed. KVM reports {state}")
            time.sleep(min(0.15, remaining))


def _check_setting(query, command, frame, previous, routing=None, *, was_mixed=False):
    """Return (matches_request, readable_state) after asking the KVM what it did."""
    requested_value = frame[4]
    is_next = frame[3] == 0xFF
    if command in ("route", "switch"):
        # On reconnect we already read the routing table to identify the KVM.
        if routing is None:
            routing = query("routing")
        routes = _routing_map(routing)
        description = _decode_payload("routing", routing)
        if command == "route":
            output_id = frame[3]
            return routes[output_id] == requested_value, description

        # A full switch moves the keyboard/mouse AND all monitors to the same PC.
        focus = query("focus")
        current_value = focus[0]
        description = f"{description} focus={_decode_payload('focus', focus)}"
        if any(pc != current_value for pc in routes.values()):
            return False, description
    else:
        state = query(command)
        description = _decode_payload(command, state)
        if command in ("lighting", "fan"):
            # These two replies contain [number of modes, selected mode].
            current_value = state[1]
        else:
            current_value = state[0]

    if is_next:
        if previous is None:
            raise ValueError("A 'next' verification requires the previous PC state.")
        if command == "switch" and was_mixed:
            return True, description
        # "next" names no destination. Compare the PC before and after the command.
        return current_value != previous, description
    if previous is not None:
        return current_value != previous, description
    return current_value == requested_value, description


def _query(exchange, topic, timeout):
    """Ask the KVM about one setting and return the data bytes from its reply."""
    raw = exchange(query_frame(topic), timeout)
    if not raw:
        raise TimeoutError(f"No reply to {topic} before the read deadline")
    try:
        return reply_payload(topic, raw)
    except ValueError as exc:
        # A damaged response is a communication failure. The controller can retry it.
        raise OSError(str(exc)) from exc


def _read_settings(query, command, requested_topic, routing):
    """Format either one query or the two lines printed by 'status'."""
    topics = ("routing", "focus") if command == "status" else (requested_topic,)
    lines = []
    for topic in topics:
        if topic == "routing" and routing is not None:
            data = routing
        else:
            data = query(topic)
        lines.append(f"{topic}: {_decode_payload(topic, data)}")
    return "\n".join(lines)


def watch(controller, interval):
    """Poll until Ctrl-C. Print changes and show the state again after a reconnect."""
    last_state = None
    last_error = None
    while True:
        try:
            state = controller.run("status")
        except (OSError, AmbiguousKVM) as exc:
            error_text = str(exc) or type(exc).__name__
            if error_text != last_error:
                print(f"Waiting for KVM: {error_text}", file=sys.stderr, flush=True)
            last_error = error_text
        else:
            if last_error is not None:
                print("KVM reconnected.", file=sys.stderr, flush=True)
            if state != last_state or last_error is not None:
                print(state, flush=True)
            last_state = state
            last_error = None
        time.sleep(interval)


# Command-line arguments and offline previews

DESCRIPTIONS = {
    "switch": "Switch all outputs to a PC, or cycle to the next PC.",
    "route": "Select the video source for one display output.",
    "focus": "Move keyboard and mouse focus in mixed-display mode.",
    "audio": "Choose an audio source with audio follow turned off.",
    "audio-follow": "Set whether audio follows the selected PC.",
    "buzzer": "Set the buzzer volume.",
    "lighting": "Set the ambient lighting effect.",
    "compatibility": "Set keyboard and mouse compatibility mode.",
    "network": "Set which PCs have access to the built-in network switch.",
    "mouse-switch": "Set middle-mouse-button switching.",
    "fan": "Set the fan mode.",
    "scan": "Turn automatic scanning on or off.",
}


def reply_timeout(value: str) -> float:
    seconds = float(value)
    if not math.isfinite(seconds) or not 0 < seconds <= 86400:
        raise argparse.ArgumentTypeError("use a positive finite duration of at most 86400 seconds")
    return seconds


def _parse_arguments(argv):
    """Turn a command such as 'route B 3' into named fields on args."""
    parser = argparse.ArgumentParser(description=__doc__)
    # Every command can use the same dispatch code. Commands without a
    # display or a value keep these defaults (for example, 'status').
    parser.set_defaults(output="", value=None)
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    parser.add_argument("--port", default=None,
                        help="pin a serial device (default: KVM_PORT or automatic detection); 'auto' forces discovery")
    parser.add_argument("--dry-run", action="store_true", help="print command bytes without opening a port")
    parser.add_argument("--timeout", type=reply_timeout, default=0.5, metavar="SECONDS",
                        help="reply window for each query (default: 0.5 seconds)")
    parser.add_argument("--deadline", type=reply_timeout, default=8.0, metavar="SECONDS",
                        help="total time for discovery, reconnects, and command verification (default: 8 seconds)")
    parser.add_argument("--retries", type=int, default=2, metavar="COUNT",
                        help="extra command attempts within the deadline (default: 2)")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("ports", help="List serial ports on this computer.")
    commands.add_parser("status", help="Read display routing and keyboard/mouse focus.")
    monitor = commands.add_parser("watch", help="Report status changes and reconnect until interrupted.")
    monitor.add_argument("--interval", type=reply_timeout, default=2.0, metavar="SECONDS",
                         help="seconds between status polls (default: 2)")
    query = commands.add_parser("query", help="Read one setting from the KVM.")
    query.add_argument("topic", choices=QUERY_OPCODES)
    # Settings share one grammar: a command and its value. 'route' also
    # takes an output letter first, as in 'route B 3'.
    for name, description in DESCRIPTIONS.items():
        command = commands.add_parser(name, help=description, description=description)
        if name == "route":
            command.add_argument("output", choices=("A", "B", "C"), type=str.upper)
        command.add_argument("value", choices=CONTROL_CHOICES[name])
    args = parser.parse_args(argv)

    if args.port is not None:
        cleaned = args.port.strip()
        if not cleaned or "\0" in cleaned:
            parser.error("--port must be a non-empty device path or 'auto'")
        args.port = "auto" if cleaned.lower() == "auto" else cleaned
    else:
        env_port = (os.getenv("KVM_PORT") or "").strip()
        if "\0" in env_port:
            parser.error("KVM_PORT cannot contain NUL bytes")
        args.port = "auto" if (not env_port or env_port.lower() == "auto") else env_port

    if args.command == "query":
        args.value = args.topic  # For "query audio", the value passed to run() is "audio".
    if args.retries < 0:
        parser.error("--retries must be zero or greater")
    return args


def _print_preview(command, value, output):
    """Show the bytes for a command. No serial port is opened for a preview."""
    if command in ("status", "query", "watch"):
        topics = (value,) if command == "query" else ("routing", "focus")
        for topic in topics:
            frame = query_frame(topic)
            print(f"{topic} TX {frame.hex(' ').upper()}")
    else:
        frame = control_frame(command, value, output)
        print(f"TX {frame.hex(' ').upper()}")


# Binary protocol from TESmart's DKS403-M24 command workbook, Sheet1.
# For example, `route B 3` sends these six bytes (shown in hexadecimal):
#     AA BB       03                02          02           6C
#     header      video command     output B    PC3 index    checksum
# The KVM numbers its outputs from 1 and its PCs from 0.
HEADER = b"\xaa\xbb"
OUTPUTS = ("A", "B", "C")
PCS = ("1", "2", "3", "4")
ON_OFF = ("off", "on")
_NETWORK_MASKS = {
    "all": 0x0F,
    "off": 0x00,
    "except-1": 0x0E,
    "except-2": 0x0D,
    "except-3": 0x0B,
    "except-4": 0x07,
}

# The CLI accepts these values. For most commands, a value's position in the
# tuple is the byte sent on the wire. Network masks and "next" are encoded below.
CONTROL_CHOICES = {
    "switch": PCS + ("next",),
    "route": PCS,
    "focus": PCS + ("next",),
    "audio": PCS + ("next",),
    "audio-follow": ON_OFF,
    "buzzer": ("off", "low", "medium", "high"),
    "lighting": ("off", "basic", "flowing", "breathing"),
    "compatibility": ON_OFF,
    "network": tuple(_NETWORK_MASKS),
    "mouse-switch": ON_OFF,
    "fan": ("off", "auto", "low", "high"),
    "scan": ON_OFF,
}

_CONTROL_OPCODES = {
    "switch": 0x03,
    "route": 0x03,
    "focus": 0x07,
    "audio": 0x0D,
    "audio-follow": 0x0C,
    "buzzer": 0x04,
    "lighting": 0x05,
    "compatibility": 0x08,
    "network": 0x09,
    "mouse-switch": 0x0A,
    "fan": 0x0B,
    "scan": 0x0F,
}
QUERY_OPCODES = {
    "topology": 0x81,
    "focus": 0x82,
    "routing": 0x83,
    "buzzer": 0x84,
    "lighting": 0x85,
    "mixed": 0x87,
    "compatibility": 0x88,
    "network": 0x89,
    "mouse-switch": 0x8A,
    "fan": 0x8B,
    "audio-follow": 0x8C,
    "audio": 0x8D,
    "scan": 0x8F,
}


def _frame(opcode: int, selector: int, value: int) -> bytes:
    """Build the six bytes sent to the KVM, including its checksum."""
    body = HEADER + bytes((opcode, selector, value))
    checksum = sum(body) % 256  # Keep the low byte of the sum, including AA and BB.
    return body + bytes([checksum])


def control_frame(command: str, value: str, output: str = "") -> bytes:
    """Encode one setting or switch. The KVM sends no reply to these commands."""
    if command not in CONTROL_CHOICES:
        raise ValueError(f"Unknown control command {command!r}.")
    choices = CONTROL_CHOICES[command]
    if value not in choices:
        raise ValueError(f"{command} value must be one of {', '.join(choices)}.")

    selector = 0x00
    if command == "route":
        if output not in OUTPUTS:
            raise ValueError("Route output must be A, B or C.")
        selector = OUTPUTS.index(output) + 1  # A=1, B=2, C=3
    elif output:
        raise ValueError("Only route accepts an output.")
    elif command == "lighting":
        selector = 0x02  # Ambient-light effect selector in the command sheet.

    if value == "next":
        selector = 0xFF
        setting = 0x00
    elif command == "network":
        setting = _NETWORK_MASKS[value]  # One bit per PC, starting at bit 0 for PC1.
    else:
        setting = choices.index(value)  # PC1 is index 0, PC2 is index 1, and so on.
    return _frame(_CONTROL_OPCODES[command], selector, setting)


def query_frame(topic: str) -> bytes:
    """Encode a request for one setting. Each query has its own opcode."""
    if topic not in QUERY_OPCODES:
        raise ValueError(f"Unknown query {topic!r}.")
    # TESmart specifies FF in the value field for every query except topology.
    value = 0xFF
    if topic == "topology":
        value = 0x00
    return _frame(QUERY_OPCODES[topic], 0x00, value)


def _check_pc_index(index: int) -> None:
    if index >= len(PCS):
        raise ValueError(f"Invalid PC index in reply: {index}.")


def _pc_label(index: int) -> str:
    _check_pc_index(index)
    return "PC" + PCS[index]


def _routing_map(payload: bytes) -> dict[int, int]:
    """Map each output ID (1–3) to its selected PC index (0–3)."""
    # The reply contains three (output, PC) pairs. Identify each output by
    # its ID so that a KVM can return them in any order.
    error = "Routing reply must contain each of outputs A, B and C once."
    if len(payload) != 2 * len(OUTPUTS):
        raise ValueError(error)
    routes = {}
    for position in range(0, len(payload), 2):
        output_id = payload[position]
        pc_index = payload[position + 1]
        if not 1 <= output_id <= len(OUTPUTS) or output_id in routes:
            raise ValueError(error)
        _check_pc_index(pc_index)
        routes[output_id] = pc_index
    return routes


def _decode_payload(topic: str, payload: bytes) -> str:
    if topic == "routing":
        routes = _routing_map(payload)
        labels = []
        for output_id, output_name in enumerate(OUTPUTS, start=1):
            labels.append(f"{output_name}={_pc_label(routes[output_id])}")
        return " ".join(labels)

    if topic in ("focus", "audio"):
        return _pc_label(payload[0])

    if topic == "mixed":
        # Live DKS403-M24-USBK firmware returns 3 bytes for 0x87; the workbook's
        # 4-display example uses 4 bytes ([focus, A, B, C]). Support both without
        # silently truncating fields.
        if len(payload) == 3:
            return "raw=" + payload.hex(" ").upper()
        if len(payload) != 1 + len(OUTPUTS):
            raise ValueError(f"Invalid mixed reply payload length {len(payload)}.")
        focus_index = payload[0]
        routes = []
        for output_name, pc_index in zip(OUTPUTS, payload[1:]):
            routes.append(f"{output_name}={_pc_label(pc_index)}")
        return f"focus={_pc_label(focus_index)} " + " ".join(routes)

    if topic == "network":
        mask, focus_index = payload
        if mask > 0x0F:
            raise ValueError(f"Invalid four-PC network mask: 0x{mask:02X}.")
        return f"mask=0x{mask:02X} focus={_pc_label(focus_index)}"

    if topic == "topology":
        # TESmart illustrates topology for two-PC models only. Show the raw byte.
        return f"0x{payload[0]:02X}"

    choices = CONTROL_CHOICES[topic]
    if topic in ("lighting", "fan"):
        # These replies include the number of modes the firmware supports.
        mode_count, mode_index = payload
        if mode_index >= mode_count:
            raise ValueError(f"Invalid {topic} mode index {mode_index} for {mode_count} modes.")
        if mode_index >= len(choices):
            return f"mode {mode_index + 1} of {mode_count}"
        return choices[mode_index]

    value = payload[0]
    if value >= len(choices):
        raise ValueError(f"Invalid {topic} value in reply: {value}.")
    return choices[value]


# A reply starts with AA BB, the query opcode and a payload-length byte.
# One checksum byte follows the payload. Most settings return a single byte.
_REPLY_HEADER_SIZE = 4
_MULTI_BYTE_PAYLOAD_SIZES = {"routing": (6,), "lighting": (2,), "mixed": (3, 4), "network": (2,), "fan": (2,)}
_MAX_REPLY_SIZE = _REPLY_HEADER_SIZE + max(max(sizes) for sizes in _MULTI_BYTE_PAYLOAD_SIZES.values()) + 1


def _decode_candidate(topic: str, reply: bytes) -> tuple[str, bytes]:
    if len(reply) < _REPLY_HEADER_SIZE:
        raise ValueError(f"Incomplete {topic} reply header.")
    payload_size = reply[3]
    expected_sizes = _MULTI_BYTE_PAYLOAD_SIZES.get(topic, (1,))
    if payload_size not in expected_sizes:
        expected_label = " or ".join(str(size) for size in expected_sizes)
        raise ValueError(f"Invalid {topic} reply payload length {payload_size}, expected {expected_label}.")

    checksum_position = _REPLY_HEADER_SIZE + payload_size
    if len(reply) <= checksum_position:
        raise ValueError(f"Incomplete {topic} reply.")
    expected_checksum = sum(reply[:checksum_position]) % 256
    if reply[checksum_position] != expected_checksum:
        raise ValueError(f"Invalid {topic} reply checksum.")

    payload = bytes(reply[_REPLY_HEADER_SIZE:checksum_position])
    return _decode_payload(topic, payload), payload


def _find_reply(topic: str, data: bytes) -> tuple[str, bytes]:
    """Find the first valid response to this query in the received serial bytes."""
    request = query_frame(topic)
    prefix = request[:3]  # A response begins with the same header and opcode.
    error = f"No {topic} reply with opcode 0x{prefix[2]:02X} received."
    search_from = 0
    while True:
        start = data.find(prefix, search_from)
        if start == -1:
            raise ValueError(error)
        # A damaged reply can claim the wrong length. Resume one byte later so
        # the next good header is still visible, including after a local echo.
        search_from = start + 1
        if data.startswith(request, start):
            continue

        candidate = data[start:start + _MAX_REPLY_SIZE]
        try:
            return _decode_candidate(topic, candidate)
        except ValueError as exc:
            error = str(exc)


def decode_reply(topic: str, data: bytes) -> str:
    """Return the first valid reply as a setting the CLI can display."""
    description, _ = _find_reply(topic, data)
    return description


def reply_payload(topic: str, data: bytes) -> bytes:
    """Return the first valid reply's data bytes for an exact readback comparison."""
    _, payload = _find_reply(topic, data)
    return payload


# Native serial exchanges
# Both serial drivers use the same exchange loop. A frame is one complete KVM
# message. A session keeps the port open through a command and its readback.
# Deadlines use a monotonic clock so a change to the system time cannot extend a wait.
class DeliveryUncertain(OSError):
    """A control write was attempted, so repeating it may change the KVM again."""


_QUERY_TOPICS = {query_frame(topic): topic for topic in QUERY_OPCODES}
_REPLY_BUFFER_SIZE = 256  # The longest documented reply uses 11 bytes.
_MAX_READ_WAIT = 0.25 if os.name == "nt" else 3600.0  # Keep Windows Ctrl-C responsive.


def _window_end(duration, deadline):
    """Limit this step's timeout to the time left for the entire operation."""
    end = time.monotonic() + duration
    if deadline is not None:
        end = min(end, deadline)
    return end


def _write_remaining(end):
    remaining = end - time.monotonic()
    if remaining <= 0:
        raise TimeoutError("Timed out writing to the serial port")
    return remaining


def _session_remaining(deadline):
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise TimeoutError("Serial session deadline expired")
    return remaining


def _collect_reply(frame, read_chunk, deadline):
    """Reassemble bytes from the driver until a complete reply arrives or time runs out."""
    topic = _QUERY_TOPICS.get(frame)
    received = bytearray()
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        # USB can deliver one reply across several reads, or an echo and a reply together.
        try:
            chunk = read_chunk(min(remaining, _MAX_READ_WAIT))
        except BlockingIOError:
            continue
        if not chunk:
            if remaining > _MAX_READ_WAIT:
                continue  # This OS wait expired while the caller still has time.
            break

        received.extend(chunk)
        if topic is None:
            # A caller can also send raw bytes. Only the caller knows their reply format.
            if len(received) >= _REPLY_BUFFER_SIZE:
                return bytes(received[:_REPLY_BUFFER_SIZE])
            continue

        try:
            decode_reply(topic, received)
        except ValueError:
            # A partial reply at the end may become valid when the next bytes arrive.
            # Keep that tail even if the serial device is continuously sending noise.
            if len(received) > _REPLY_BUFFER_SIZE:
                received = received[-_REPLY_BUFFER_SIZE:]
        else:
            break
    return bytes(received)


def _validate_frame(frame, reply_timeout):
    if isinstance(frame, (str, int)):
        raise TypeError("A bytes-like frame is required.")
    try:
        data = bytes(memoryview(frame))
    except TypeError as exc:
        raise TypeError("A bytes-like frame is required.") from exc
    if not data:
        raise ValueError("A nonempty frame is required.")
    if not math.isfinite(reply_timeout) or reply_timeout < 0:
        raise ValueError("The reply timeout must be finite and nonnegative.")
    return data


@contextmanager
def _session(port, deadline, open_port):
    """Open a driver once and provide an exchange function to the caller's with block."""
    if not isinstance(port, str) or not port.strip() or "\0" in port:
        raise ValueError("A serial port is required.")
    if deadline is not None:
        if not math.isfinite(deadline):
            raise ValueError("The serial deadline must be finite.")
        _session_remaining(deadline)
    close_port, clear_input, write_frame, read_chunk = open_port(port)
    session_attempted_control = False

    def exchange(frame, reply_timeout=0.0):
        frame = _validate_frame(frame, reply_timeout)
        write_deadline = _window_end(1.0, deadline)
        _write_remaining(write_deadline)
        clear_input()  # Discard buffered bytes belonging to a previous request.

        is_control = (len(frame) == 6 and frame.startswith(HEADER)
                      and frame[2] in _CONTROL_OPCODES.values())
        this_control_attempted = False

        def mark_write_started(started=True):
            # The driver calls this immediately before asking the OS to write. From
            # that point on, even an error can mean the KVM received a 'next' command.
            nonlocal this_control_attempted, session_attempted_control
            if is_control:
                this_control_attempted = started
                if started:
                    session_attempted_control = True

        try:
            write_frame(frame, write_deadline, mark_write_started)
            if reply_timeout:
                read_deadline = _window_end(reply_timeout, deadline)
                return _collect_reply(frame, read_chunk, read_deadline)
            return b""
        except Exception as exc:
            if this_control_attempted:
                raise DeliveryUncertain(str(exc)) from exc
            raise

    def _finish_close(discard_output):
        try:
            close_port(discard_output)
        except TypeError:
            close_port()

    try:
        yield exchange
    except BaseException:
        # Report the original failure, even if disconnecting also causes close to fail.
        with suppress(Exception):
            _finish_close(True)
        raise
    else:
        try:
            _finish_close(False)
        except Exception as exc:
            if session_attempted_control:
                raise DeliveryUncertain(str(exc)) from exc
            raise


def serial_session(port: str, *, deadline: Optional[float] = None):
    """Hold an exclusive serial handle across exchanges under one optional deadline."""
    if os.name == "nt":
        return _session(port, deadline, _open_windows)
    return _session(port, deadline, _open_posix)


def send_frame(port: str, frame: bytes, reply_timeout: float = 0.0,
               *, deadline: Optional[float] = None) -> bytes:
    """Write one binary frame and optionally collect its reply under a shared deadline."""
    _validate_frame(frame, reply_timeout)
    with serial_session(port, deadline=deadline) as exchange:
        return exchange(frame, reply_timeout)


# macOS and Linux serial ports

def _posix_port_names() -> list[str]:
    """List serial device names without opening them."""
    if sys.platform == "darwin":
        return sorted(glob.glob("/dev/cu.*"))

    # A USB adapter can be passed into a container without its host sysfs entry.
    ports = set(glob.glob("/dev/ttyUSB*") + glob.glob("/dev/ttyACM*"))
    for device in glob.glob("/sys/class/tty/*/device"):
        name = os.path.basename(os.path.dirname(device))
        path = os.path.join("/dev", name)
        if os.path.exists(path):
            ports.add(path)
    return sorted(ports)


def _configure_tty(fd: int) -> None:
    """Configure an open serial port for binary data at 9600 baud, 8N1."""
    # termios exposes the terminal settings as a list with fixed positions.
    settings = termios.tcgetattr(fd)
    settings[0] = 0  # Preserve input bytes and disable software flow control.
    settings[1] = 0  # Send output bytes exactly as supplied.
    # Eight data bits, receiver enabled, modem signals ignored. Leaving the other
    # control flags clear selects one stop bit, no parity and no hardware flow control.
    settings[2] = termios.CS8 | termios.CREAD | termios.CLOCAL
    settings[3] = 0  # Disable keyboard-style echo and line editing.
    settings[4] = termios.B9600  # Receive speed
    settings[5] = termios.B9600  # Transmit speed
    settings[6][termios.VMIN] = 1  # One available byte is enough for a read.
    settings[6][termios.VTIME] = 0  # The readiness wait handles read timeouts.
    termios.tcsetattr(fd, termios.TCSANOW, settings)


def _tty_ready(fd, event, timeout):
    # poll() can watch any open descriptor, including numbers beyond select()'s
    # usual 1024 limit. It takes milliseconds; round up for sub-millisecond waits.
    poller = select.poll()
    poller.register(fd, event)
    ready = poller.poll(math.ceil(timeout * 1000))
    if not ready:
        return False
    _, revents = ready[0]
    if revents & (select.POLLERR | select.POLLNVAL):
        raise OSError("Serial port disconnected or invalid")
    if event == select.POLLOUT and (revents & select.POLLHUP):
        raise OSError("Serial port disconnected before write")
    if event == select.POLLIN and (revents & select.POLLHUP):
        return True
    return bool(revents & event)


def _write_frame(fd, frame, deadline, mark_write_started):
    pending = memoryview(frame)
    wrote_any = False
    while pending:
        remaining = _write_remaining(deadline)
        if not _tty_ready(fd, select.POLLOUT, remaining):
            raise TimeoutError("Timed out writing to the serial port")
        _write_remaining(deadline)
        try:
            mark_write_started()
            count = os.write(fd, pending)
        except BlockingIOError:
            if not wrote_any:
                try:
                    mark_write_started(False)
                except TypeError:
                    pass
            continue
        if count == 0:
            raise OSError("Serial port closed during write")
        wrote_any = True
        pending = pending[count:]  # The OS may accept only part of the frame.

    # The driver can still have bytes waiting for transmission. TIOCOUTQ puts
    # that byte count into queued[0] so we can wait with the same deadline.
    queued = array.array("i", [0])
    while True:
        try:
            fcntl.ioctl(fd, termios.TIOCOUTQ, queued, True)
        except OSError as exc:
            if exc.errno in (errno.ENOTTY, errno.EINVAL, errno.EOPNOTSUPP):
                return
            raise
        if not queued[0]:
            return
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError("Timed out draining the serial output queue")
        time.sleep(min(remaining, 0.002))


def _read_posix_chunk(fd, timeout):
    if not _tty_ready(fd, select.POLLIN, timeout):
        return b""
    chunk = os.read(fd, _REPLY_BUFFER_SIZE)
    if not chunk:
        raise OSError("Serial port disconnected while reading")
    return chunk


def _clear_tty(fd):
    try:
        termios.tcflush(fd, termios.TCIFLUSH)
    except termios.error as exc:
        raise OSError(*exc.args) from exc


def _open_posix(port):
    # A file descriptor (fd) identifies the open device. Nonblocking mode lets
    # poll() handle the deadline instead of getting stuck in a read or write.
    fd = os.open(port, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
    exclusive = False

    def close(discard_output=False):
        try:
            if discard_output:
                # Avoid Linux tty_wait_until_sent() blocking close() past --deadline.
                with suppress(OSError, termios.error):
                    termios.tcflush(fd, termios.TCOFLUSH)
            if exclusive:
                fcntl.ioctl(fd, termios.TIOCNXCL)
        finally:
            os.close(fd)

    try:
        try:
            # flock coordinates our callers. TIOCEXCL asks the driver to reject
            # new opens from other applications while we have the port.
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise OSError(errno.EBUSY, "Serial port is in use", port) from exc
        fcntl.ioctl(fd, termios.TIOCEXCL)
        exclusive = True
        try:
            _configure_tty(fd)
        except termios.error as exc:
            raise OSError(*exc.args, port) from exc
    except BaseException:
        with suppress(OSError):
            close()
        raise
    # Bind this file descriptor to the three functions used by the exchange loop.
    clear_input = partial(_clear_tty, fd)
    write_frame = partial(_write_frame, fd)
    read_chunk = partial(_read_posix_chunk, fd)
    return close, clear_input, write_frame, read_chunk


def _posix_exchange(port: str, frame: bytes, reply_timeout: float = 0.0,
                    *, deadline: Optional[float] = None) -> bytes:
    with _session(port, deadline, _open_posix) as exchange:
        return exchange(frame, reply_timeout)


# Windows COM ports

_COM_NAME = re.compile(r"COM[1-9][0-9]*", re.IGNORECASE | re.ASCII)
_DWORD = ct.c_uint32
_HANDLE = ct.c_void_p
_INVALID_HANDLE = _HANDLE(-1).value
_MAX_DWORD = 0xFFFFFFFF


class _DCB(ct.Structure):
    """Windows' device control block. ctypes fields mirror its C memory layout."""

    _fields_ = [
        ("length", _DWORD),
        ("baud_rate", _DWORD),
        ("flags", _DWORD),
        ("reserved", ct.c_uint16),
        ("xon_limit", ct.c_uint16),
        ("xoff_limit", ct.c_uint16),
        ("byte_size", ct.c_uint8),
        ("parity", ct.c_uint8),
        ("stop_bits", ct.c_uint8),
        ("xon_char", ct.c_char),
        ("xoff_char", ct.c_char),
        ("error_char", ct.c_char),
        ("eof_char", ct.c_char),
        ("event_char", ct.c_char),
        ("reserved1", ct.c_uint16),
    ]


class _CommTimeouts(ct.Structure):
    """Read and write timeouts in the field order required by the Windows driver."""

    _fields_ = [
        ("read_interval", _DWORD),
        ("read_multiplier", _DWORD),
        ("read_constant", _DWORD),
        ("write_multiplier", _DWORD),
        ("write_constant", _DWORD),
    ]


class _DeviceInfo(ct.Structure):
    """Mirrors SP_DEVINFO_DATA for Windows SetupAPI enumeration (hoisted to avoid ctypes pointer cache leaks)."""

    _fields_ = [
        ("size", _DWORD),
        ("guid", ct.c_ubyte * 16),
        ("instance", _DWORD),
        ("reserved", ct.c_size_t),
    ]


_WIN_DLL_CACHE: dict[str, object] = {}


def _check(success):
    if not success:
        raise ct.WinError(ct.get_last_error())


def _kernel32():
    """Tell ctypes which arguments and return types the native serial functions use."""
    cached = _WIN_DLL_CACHE.get("kernel32")
    if cached is not None:
        return cached
    api = ct.WinDLL("kernel32", use_last_error=True)
    api.CreateFileW.argtypes = [ct.c_wchar_p, _DWORD, _DWORD, ct.c_void_p, _DWORD, _DWORD, _HANDLE]
    api.CreateFileW.restype = _HANDLE
    state_arguments = [_HANDLE, ct.POINTER(_DCB)]
    api.GetCommState.argtypes = state_arguments
    api.SetCommState.argtypes = state_arguments
    api.SetCommTimeouts.argtypes = [_HANDLE, ct.POINTER(_CommTimeouts)]
    api.PurgeComm.argtypes = [_HANDLE, _DWORD]
    transfer_arguments = [
        _HANDLE, ct.c_void_p, _DWORD, ct.POINTER(_DWORD), ct.c_void_p,
    ]
    api.ReadFile.argtypes = transfer_arguments
    api.WriteFile.argtypes = transfer_arguments
    api.CloseHandle.argtypes = [_HANDLE]
    # The remaining functions all return Win32 BOOL (the default ctypes c_int).
    _WIN_DLL_CACHE["kernel32"] = api
    return api


def _windows_port_names() -> list[str]:
    """List numbered COM ports without opening them."""
    import winreg

    try:
        key = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DEVICEMAP\SERIALCOMM")
    except FileNotFoundError:
        return []

    names = set()
    with key:
        index = 0
        while True:
            try:
                _, value, kind = winreg.EnumValue(key, index)
            except OSError as exc:
                if exc.winerror == 259:  # ERROR_NO_MORE_ITEMS
                    break
                raise
            if kind == winreg.REG_SZ and _COM_NAME.fullmatch(value):
                names.add(value.upper())
            index += 1
    return sorted(names, key=lambda name: int(name[3:]))


def _open_windows(port):
    port = port.removeprefix("\\\\.\\")
    if not _COM_NAME.fullmatch(port):
        raise ValueError("Use a Windows serial port name such as COM3 or COM12.")
    api = _kernel32()
    # Windows treats a COM port as a file. The device path also works for COM10 and up.
    handle = api.CreateFileW(
        rf"\\.\{port.upper()}",
        0xC0000000,  # GENERIC_READ | GENERIC_WRITE
        0,           # Sharing disabled for exclusive access
        None,        # Default security attributes
        3,           # OPEN_EXISTING
        0,           # Synchronous I/O
        None,        # No template file
    )
    if handle == _INVALID_HANDLE:
        raise ct.WinError(ct.get_last_error())

    def close(discard_output=False):
        if discard_output:
            with suppress(OSError):
                api.PurgeComm(handle, 0x0001 | 0x0004)  # PURGE_TXABORT | PURGE_TXCLEAR
        _check(api.CloseHandle(handle))

    try:
        state = _DCB()
        state.length = ct.sizeof(state)
        # byref gives Windows the address of the structure to fill with current settings.
        _check(api.GetCommState(handle, ct.byref(state)))
        state.baud_rate = 9600
        state.flags = 1  # fBinary enables binary data. All flow-control flags stay clear.
        state.byte_size = 8
        state.parity = 0     # NOPARITY
        state.stop_bits = 0  # ONESTOPBIT
        # SetCommState requires distinct XON and XOFF characters even with
        # software flow control disabled. These bytes still pass through as data.
        state.xon_char = b"\x11"
        state.xoff_char = b"\x13"
        _check(api.SetCommState(handle, ct.byref(state)))

    except BaseException:
        with suppress(Exception):
            close()
        raise

    def clear_input():
        _check(api.PurgeComm(handle, 0x0008))  # PURGE_RXCLEAR

    def write(frame, deadline, mark_write_started):
        if len(frame) > _MAX_DWORD:
            raise ValueError("The serial frame must fit in a Win32 write.")
        offset = 0
        while offset < len(frame):
            # Windows takes whole milliseconds. Rounding up avoids zero, which
            # would turn off the write timeout entirely.
            milliseconds_left = math.ceil(_write_remaining(deadline) * 1000)
            timeouts = _CommTimeouts(write_constant=milliseconds_left)
            _check(api.SetCommTimeouts(handle, ct.byref(timeouts)))
            _write_remaining(deadline)
            transferred = _DWORD()
            pending = frame[offset:]
            mark_write_started()
            _check(api.WriteFile(handle, pending, len(pending), ct.byref(transferred), None))
            if not transferred.value:
                if offset == 0:
                    try:
                        mark_write_started(False)
                    except TypeError:
                        pass
                raise TimeoutError(f"Incomplete serial write on {port}.")
            offset += transferred.value

    def read_chunk(timeout):
        # This Windows timeout combination returns all bytes already available.
        # When the queue is empty, it waits up to read_constant for the first byte.
        timeouts = _CommTimeouts(
            read_interval=_MAX_DWORD,
            read_multiplier=_MAX_DWORD,
            read_constant=math.ceil(timeout * 1000),
            write_multiplier=0,
            write_constant=1000,
        )
        _check(api.SetCommTimeouts(handle, ct.byref(timeouts)))
        reply = ct.create_string_buffer(_REPLY_BUFFER_SIZE)
        transferred = _DWORD()
        _check(api.ReadFile(handle, reply, len(reply), ct.byref(transferred), None))
        return reply.raw[:transferred.value]

    return close, clear_input, write, read_chunk


def _windows_exchange(port: str, frame: bytes, reply_timeout: float = 0.0,
                      *, deadline: Optional[float] = None) -> bytes:
    with _session(port, deadline, _open_windows) as exchange:
        return exchange(frame, reply_timeout)


# USB adapter discovery

class PortInfo(NamedTuple):
    """A serial port and, when available, the identity of its USB adapter.

    Open `device` to communicate (for example, /dev/ttyUSB0 or COM3). The OS
    can reassign that name after a replug. A unique `identity` lets us find
    the same adapter under its new name. The KVM itself is checked by querying it.
    """

    device: str
    description: str = "n/a"
    identity: Optional[str] = None


def list_ports() -> list[PortInfo]:
    """List every serial port for the user, including ports outside auto-detection."""
    if os.name == "nt":
        names = _windows_port_names()
    else:
        names = _posix_port_names()
    return [PortInfo(name) for name in names]


def _linux_candidates(names: list[str], sys_tty: str = "/sys/class/tty") -> list[PortInfo]:
    """Match /dev names to USB adapter records under Linux's /sys/class/tty."""
    from pathlib import Path

    def read_attribute(path):
        try:
            return path.read_text(errors="replace").strip()
        except OSError:
            return ""

    ports = {}
    for name in names:
        try:
            device = os.path.realpath(name)
        except OSError:
            continue
        tty = os.path.basename(device)
        if device in ports or tty.startswith(("rfcomm", "ttyprintk")):
            continue
        # Drivers with unusual tty names can still be recognized by a USB parent.
        try:
            node = (Path(sys_tty) / tty / "device").resolve()
        except OSError:
            continue
        common_usb_name = re.fullmatch(r"tty(?:USB|ACM)\d+", tty) is not None
        if not common_usb_name and not any(re.fullmatch(r"usb\d+", part) for part in node.parts):
            continue

        # The serial port, interface, and USB device are separate directories.
        # Record the closest interface and port so multi-port adapters stay distinct.
        vendor_id = ""
        interface = ""
        port_number = ""
        for parent in (node, *node.parents):
            if not interface:
                interface = read_attribute(parent / "bInterfaceNumber")
            if not port_number:
                port_number = read_attribute(parent / "port_number")
            vendor_id = read_attribute(parent / "idVendor")
            if vendor_id or re.fullmatch(r"usb\d+", parent.name):
                break
        if vendor_id == "0403":  # FTDI, the chip vendor for the SH-U09C5.
            product_id = read_attribute(parent / "idProduct")
            serial = read_attribute(parent / "serial")
            identity = None
            if serial and product_id:
                identity = f"usb:{vendor_id}:{product_id}:{serial}:{interface}:{port_number}"
            description = read_attribute(parent / "product") or "FTDI USB serial adapter"
            ports[device] = PortInfo(device, description, identity)
        elif not vendor_id and common_usb_name:
            # A container can expose /dev/ttyUSB0 without its USB metadata.
            ports[device] = PortInfo(device, "USB serial adapter")
    return list(ports.values())


def _macos_candidates(names: list[str], deadline: Optional[float] = None) -> list[PortInfo]:
    """Find serial callout paths and their USB parents in the macOS I/O Registry."""
    import plistlib
    import subprocess

    from xml.parsers.expat import ExpatError

    callouts = {os.path.realpath(path) for path in names}
    builtin = re.compile(r"bluetooth|[._-]debug(?:[._-]|$)", re.I)
    allowed = {path for path in callouts if not builtin.search(os.path.basename(path))}
    if not allowed:
        return []

    # Driver names cover common adapters even if ioreg is unavailable.
    fallback = re.compile(r"cu\.(?:usbserial|usbmodem|ftdi|ftserial)", re.I)
    ports = {}
    for path in allowed:
        if fallback.match(os.path.basename(path)):
            ports[path] = PortInfo(path, "USB serial adapter")

    timeout = 2.0
    if deadline is not None:
        timeout = min(timeout, deadline - time.monotonic())
    if timeout <= 0:
        raise TimeoutError("Serial port discovery timed out.")
    try:
        result = subprocess.run(
            ["/usr/sbin/ioreg", "-a", "-r", "-c", "IOUSBHostDevice"],
            capture_output=True, check=True, timeout=timeout,
        )
        roots = plistlib.loads(result.stdout)
    except (OSError, ValueError, ExpatError, plistlib.InvalidFileException, subprocess.SubprocessError):
        if deadline is not None and time.monotonic() >= deadline:
            raise TimeoutError("Serial port discovery timed out.") from None
        return list(ports.values())

    # ioreg nests each serial port below a USB device and, often, an interface.
    # Carry those parent records down to the node containing the /dev/cu.* path.
    def visit(node, usb_device, interface):
        if "bDeviceClass" in node:
            usb_device = node
            interface = ""
        if "bInterfaceNumber" in node:
            interface = str(node["bInterfaceNumber"])
        port = node.get("IOCalloutDevice")
        if port in allowed and usb_device is not None:
            vendor = usb_device.get("idVendor")
            if vendor == 0x0403:
                description = usb_device.get("USB Product Name") or "FTDI USB serial adapter"
                serial = usb_device.get("USB Serial Number")
                product = usb_device.get("idProduct")
                identity = None
                if serial and product is not None:
                    identity = f"usb:0403:{product:04x}:{serial}:{interface}"
                ports[port] = PortInfo(port, description, identity)
            elif vendor is not None:
                ports.pop(port, None)  # Positive identification overrides a generic device name.
        for child in node.get("IORegistryEntryChildren", ()):
            visit(child, usb_device, interface)

    for root in roots:
        visit(root, None, "")
    return list(ports.values())


def _windows_candidates() -> list[PortInfo]:
    """Ask Windows SetupAPI which ports are present, then look up their COM names."""
    import uuid
    import winreg

    # Windows uses this GUID (GUID_DEVCLASS_PORTS) for the Ports device class.
    ports_class = uuid.UUID("4d36e978-e325-11ce-bfc1-08002be10318")
    guid = (ct.c_ubyte * 16).from_buffer_copy(ports_class.bytes_le)
    api = ct.WinDLL("setupapi", use_last_error=True)
    api.SetupDiGetClassDevsW.argtypes = [ct.c_void_p, ct.c_wchar_p, _HANDLE, _DWORD]
    api.SetupDiGetClassDevsW.restype = _HANDLE
    api.SetupDiEnumDeviceInfo.argtypes = [_HANDLE, _DWORD, ct.POINTER(_DeviceInfo)]
    api.SetupDiGetDeviceInstanceIdW.argtypes = [
        _HANDLE, ct.POINTER(_DeviceInfo), ct.POINTER(ct.c_wchar), _DWORD, ct.POINTER(_DWORD),
    ]
    api.SetupDiOpenDevRegKey.argtypes = [_HANDLE, ct.POINTER(_DeviceInfo), _DWORD, _DWORD, _DWORD, _DWORD]
    api.SetupDiOpenDevRegKey.restype = _HANDLE
    api.SetupDiDestroyDeviceInfoList.argtypes = [_HANDLE]

    present_devices = 2  # DIGCF_PRESENT excludes unplugged devices.
    devices = api.SetupDiGetClassDevsW(ct.byref(guid), None, None, present_devices)
    if devices == _INVALID_HANDLE:
        raise ct.WinError(ct.get_last_error())
    ports = {}
    try:
        info = _DeviceInfo(size=ct.sizeof(_DeviceInfo))
        index = 0
        while api.SetupDiEnumDeviceInfo(devices, index, ct.byref(info)):
            index += 1
            instance = ct.create_unicode_buffer(201)  # MAX_DEVICE_ID_LEN is 200.
            if not api.SetupDiGetDeviceInstanceIdW(devices, ct.byref(info), instance, len(instance), None):
                continue  # A USB adapter can be unplugged during enumeration.
            # An instance ID consists of a bus, a device ID, and an instance suffix.
            # FTDI adapters can appear under Windows' USB bus or FTDI's own driver.
            instance_id = instance.value.upper()
            parts = instance_id.split("\\")
            if len(parts) != 3:
                continue
            bus, device_id, suffix = parts
            is_ftdi_usb = bus == "USB" and device_id.startswith("VID_0403&")
            if bus != "FTDIBUS" and not is_ftdi_usb:
                continue

            # Open the global device registry key (DICS_FLAG_GLOBAL, DIREG_DEV).
            # Its PortName value is the current COM assignment, such as COM12.
            key = api.SetupDiOpenDevRegKey(devices, ct.byref(info), 1, 0, 1, winreg.KEY_QUERY_VALUE)
            if key == _INVALID_HANDLE:
                continue
            try:
                name, kind = winreg.QueryValueEx(key, "PortName")
            except OSError:
                continue
            finally:
                winreg.CloseKey(key)
            if kind != winreg.REG_SZ or not _COM_NAME.fullmatch(name):
                continue
            identity = None
            # FTDIBUS puts the serial number after VID_...+PID_...+ in the device ID.
            # The USB bus uses the suffix. Values like 6&123456&0&1 identify a
            # socket location and may change when the adapter is moved.
            if bus == "FTDIBUS":
                if re.fullmatch(r"VID_[0-9A-F]{4}\+PID_[0-9A-F]{4}\+[^&+]+", device_id):
                    identity = "pnp:" + instance_id
            elif "&" not in suffix:
                identity = "pnp:" + instance_id
            com_port = name.upper()
            ports[com_port] = PortInfo(com_port, "FTDI USB serial adapter", identity)
        if ct.get_last_error() != 259:  # ERROR_NO_MORE_ITEMS
            raise ct.WinError(ct.get_last_error())
    finally:
        api.SetupDiDestroyDeviceInfoList(devices)
    return list(ports.values())


def auto_candidates(deadline: Optional[float] = None) -> list[PortInfo]:
    """List USB serial endpoints eligible for a KVM query without opening them."""
    from collections import Counter

    if deadline is not None and time.monotonic() >= deadline:
        raise TimeoutError("Serial port discovery timed out.")
    if os.name == "nt":
        candidates = _windows_candidates()
    elif sys.platform == "darwin":
        candidates = _macos_candidates(_posix_port_names(), deadline)
    else:
        candidates = _linux_candidates(_posix_port_names())

    if deadline is not None and time.monotonic() >= deadline:
        raise TimeoutError("Serial port discovery timed out.")

    # Keep adapters with duplicated serial numbers in the list. Clearing the
    # ambiguous identity tells the controller to reconnect by port name instead.
    counts = Counter(port.identity for port in candidates)
    ports = []
    for port in candidates:
        if port.identity and counts[port.identity] > 1:
            port = port._replace(identity=None)
        ports.append(port)
    def sort_key(port):
        if _COM_NAME.fullmatch(port.device):
            return (0, int(port.device[3:]), port.device)
        return (1, 0, port.device)

    return sorted(ports, key=sort_key)


# Python has now read all the definitions above. Start the CLI when run as a script.
if __name__ == "__main__":
    sys.exit(main())
