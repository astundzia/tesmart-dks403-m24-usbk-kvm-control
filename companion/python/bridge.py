# SPDX-License-Identifier: MIT
"""One Companion instance, one controller. stdin/stdout use UTF-8 JSON lines."""

import argparse
import json
import math
from pathlib import Path
import re
import sys
import time


def load_controller():
    if sys.version_info < (3, 9):
        raise RuntimeError("The KVM module requires Python 3.9 or newer")
    # The module archive ships both Python files together. During development
    # load the same standalone source used by the checkout's own command line.
    folder = Path(__file__).resolve().parent
    if not (folder / "standalone.py").is_file() and len(folder.parents) >= 2:
        folder = folder.parents[1] / "src" / "kvmcontrol"
    if not (folder / "standalone.py").is_file():
        raise RuntimeError("The KVM module is missing its standalone.py controller")
    sys.path.insert(0, str(folder))
    import standalone
    return standalone


kvm = load_controller()
_COM_NAME = re.compile(r"^COM([1-9][0-9]*)$", re.IGNORECASE | re.ASCII)


def publish(message):
    try:
        print(json.dumps(message, separators=(",", ":"), allow_nan=False), flush=True)
    except BrokenPipeError:
        # Parent IPC pipe closed; terminate immediately so a broken pipe is never
        # mistaken for a serial OSError and retried against hardware.
        raise SystemExit(0)


class BridgeController(kvm.Controller):
    def _identify(self, target, query, deadline):
        previous = self.target
        routing = super()._identify(target, query, deadline)
        # Publish a newly verified identity before issuing any control write.
        # JS can restore it if this worker dies while a command is in flight.
        if self.target != previous:
            publish({"target": self.target._asdict()})
        return routing


def _port_sort_key(name):
    match = _COM_NAME.match(name)
    if match:
        return (0, int(match.group(1)), name)
    return (1, 0, name)


def available_ports(deadline):
    # These APIs read OS metadata only. Opening a serial device is reserved
    # for an actual status request, query, or control action.
    candidates = {port.device: port for port in kvm.auto_candidates(deadline=deadline)}
    all_ports = {port.device: port for port in kvm.list_ports()}
    all_ports.update(candidates)
    return [{"device": name, "description": all_ports[name].description, "automatic": name in candidates}
            for name in sorted(all_ports, key=_port_sort_key)]


def _validate_target(target):
    if target is None:
        return None
    if not isinstance(target, dict):
        raise ValueError("Invalid saved target")
    allowed = {"device", "description", "identity"}
    if not set(target).issubset(allowed):
        raise ValueError("Unexpected keys in saved target")
    device = target.get("device")
    description = target.get("description", "n/a")
    identity = target.get("identity", None)
    if not isinstance(device, str) or not device or "\0" in device or len(device) > 4096:
        raise ValueError("Invalid target device")
    if not isinstance(description, str) or "\0" in description or len(description) > 4096:
        raise ValueError("Invalid target description")
    if identity is not None and (not isinstance(identity, str) or "\0" in identity or len(identity) > 4096):
        raise ValueError("Invalid target identity")
    return kvm.PortInfo(device=device, description=description, identity=identity)


def dispatch(controller, method, args):
    if not isinstance(args, dict):
        raise ValueError("Bridge arguments must be a JSON object")
    if method == "ports":
        return available_ports(time.monotonic() + controller.budget)
    if method == "status":
        original_budget = controller.budget
        original_retries = controller.retries
        try:
            if "deadline" in args:
                dl = args["deadline"]
                if isinstance(dl, bool) or not isinstance(dl, (int, float)) or not math.isfinite(dl) or not 0 < dl <= 86400:
                    raise ValueError("Invalid status deadline")
                controller.budget = dl
            if "retries" in args:
                rt = args["retries"]
                if isinstance(rt, bool) or not isinstance(rt, int) or not 0 <= rt <= 100:
                    raise ValueError("Invalid status retries")
                controller.retries = rt
            state = controller.run("status")
        finally:
            controller.budget = original_budget
            controller.retries = original_retries
        match = re.fullmatch(r"routing: A=PC([1-4]) B=PC([1-4]) C=PC([1-4])\nfocus: PC([1-4])", state)
        if not match:
            raise ValueError("Unexpected status returned by the controller")
        a, b, c, focus = map(int, match.groups())
        return {"routing": {"A": a, "B": b, "C": c}, "focus": focus}
    if method == "query":
        topic = args.get("topic")
        if not isinstance(topic, str) or topic not in kvm.QUERY_OPCODES:
            raise ValueError("Unknown KVM query")
        text = controller.run("query", value=topic)
        if ": " not in text:
            raise ValueError("Unexpected query response from controller")
        return {"topic": topic, "value": text.split(": ", 1)[1]}
    if method == "set":
        command, value = args.get("command"), args.get("value")
        output = args.get("output", "")
        if not isinstance(command, str) or command not in kvm.CONTROL_CHOICES:
            raise ValueError("Unknown KVM action")
        if not isinstance(value, str) or value not in kvm.CONTROL_CHOICES[command]:
            raise ValueError(f"Unknown value for {command}")
        if not isinstance(output, str):
            raise ValueError("Output must be a string")
        if (command == "route" and output not in kvm.OUTPUTS) or (command != "route" and output != ""):
            raise ValueError("Expected A, B or C for a route and no output for other actions")
        return {"verified": controller.run(command, value=value, output=output)}
    raise ValueError("Unknown bridge method")


def run(config):
    if not isinstance(config, dict):
        raise ValueError("Bridge configuration must be a JSON object")
    port = config.get("port")
    if not isinstance(port, str) or not port.strip() or "\0" in port or len(port) > 4096:
        raise ValueError("Invalid serial port")
    for key in ("timeout", "deadline"):
        seconds = config.get(key)
        if isinstance(seconds, bool) or not isinstance(seconds, (int, float)) or not math.isfinite(seconds) or not 0 < seconds <= 86400:
            raise ValueError(f"Invalid {key}")
    retries = config.get("retries")
    if isinstance(retries, bool) or not isinstance(retries, int) or not 0 <= retries <= 100:
        raise ValueError("Invalid retries")
    saved_target = _validate_target(config.get("target"))
    controller = BridgeController(argparse.Namespace(
        port=port, timeout=config["timeout"], deadline=config["deadline"], retries=retries,
    ))
    if saved_target is not None:
        controller.target = saved_target

    for line in sys.stdin:
        if not line.strip():
            continue
        try:
            request = json.loads(line)
        except json.JSONDecodeError as exc:
            publish({"id": None, "code": "invalid", "error": f"Invalid JSON request: {exc}"})
            continue
        if not isinstance(request, dict) or "id" not in request:
            publish({"id": None, "code": "invalid", "error": "Invalid bridge request envelope"})
            continue
        request_id = request["id"]
        try:
            result = dispatch(controller, request.get("method"), request.get("args"))
        except kvm.AmbiguousKVM as exc:
            publish({"id": request_id, "code": "ambiguous", "error": str(exc) or type(exc).__name__})
        except OSError as exc:
            publish({"id": request_id, "code": "offline", "error": str(exc) or type(exc).__name__})
        except (ValueError, TypeError, KeyError) as exc:
            publish({"id": request_id, "code": "invalid", "error": str(exc) or type(exc).__name__})
        except Exception as exc:
            publish({"id": request_id, "code": "bridge", "error": str(exc) or type(exc).__name__})
        else:
            publish({"id": request_id, "result": result})


if __name__ == "__main__":
    if len(sys.argv) < 2:
        raise SystemExit("Missing bridge configuration JSON argument")
    run(json.loads(sys.argv[1]))
