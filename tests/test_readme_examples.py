"""Run the README and CLI reference examples against a simulated KVM."""

from contextlib import contextmanager, redirect_stderr, redirect_stdout
from io import StringIO
import os
import re
import shlex
import subprocess
import sys
import unittest
from unittest.mock import patch

from kvmcontrol import standalone as kvmcontrol

from . import PROJECT_ROOT


class ExampleKVM:
    def __init__(self):
        # Start with PC 4 on every screen so each routing recipe must establish its own layout.
        self.routes = [3, 3, 3]
        self.focus = 3
        self.audio = 0
        self.audio_follows = True

    @contextmanager
    def session(self, port, *, deadline):
        yield self.exchange

    def exchange(self, frame, timeout=0):
        opcode, selector, value = frame[2:5]
        if opcode == 0x03:
            if selector:
                self.routes[selector - 1] = value
            else:
                self.routes = [value] * 3
                self.focus = value
                if self.audio_follows:
                    self.audio = value
        elif opcode == 0x07:
            self.focus = value
        elif opcode == 0x0C:
            self.audio_follows = bool(value)
        elif opcode == 0x0D:
            self.audio = value
        else:
            payloads = {
                0x82: [self.focus],
                0x83: [1, self.routes[0], 2, self.routes[1], 3, self.routes[2]],
                0x8C: [int(self.audio_follows)],
                0x8D: [self.audio],
            }
            payload = payloads[opcode]
            reply = bytes([0xAA, 0xBB, opcode, len(payload), *payload])
            return reply + bytes([sum(reply) & 0xFF])
        return b""  # TESmart setters do not acknowledge writes.


class CheckoutEntryTests(unittest.TestCase):
    def test_tesmart_kvm_py_help_dry_run_and_argument_errors(self):
        launcher = [sys.executable, "tesmart-kvm.py"] if os.name == "nt" else ["./tesmart-kvm.py"]
        env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", KVM_PORT="unused-checkout-test-port")

        def run(*args):
            return subprocess.run([*launcher, *args], cwd=PROJECT_ROOT, env=env, capture_output=True,
                                  encoding="utf-8", errors="replace", timeout=5)

        preview = run("--dry-run", "route", "B", "3")
        self.assertEqual(preview.returncode, 0, preview.stderr)
        self.assertEqual(preview.stdout.strip(), "TX AA BB 03 02 02 6C")
        help_page = run("--help")
        self.assertEqual(help_page.returncode, 0, help_page.stderr)
        self.assertIn("--dry-run", help_page.stdout)
        invalid = run("--dry-run", "route", "B", "9")
        self.assertEqual(invalid.returncode, 2, invalid.stderr)


class ReadmeExamplesTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.examples = {}
        for filename in ("README.md", "docs/CLI.md"):
            document = (PROJECT_ROOT / filename).read_text(encoding="utf-8")
            section = document.split("\n## Usage examples\n", 1)[1].split("\n## ", 1)[0]
            # Keep each shell block together with its printed output in the following prose.
            parts = re.split(r"```(?:sh|powershell)\n(.*?)\n```", section, flags=re.S)
            cls.examples[filename] = section, list(zip(parts[1::2], parts[2::2]))

    def run_example(self, line, *, dry_run=False):
        words = shlex.split(line)
        if words[0] in ("./tesmart-kvm.py", "tesmart-kvm"):
            args = words[1:]
        else:
            if words[:2] == ["py", "-3"]:
                words = words[2:]
            else:
                self.assertIn(words[0], ("python", "python3"), line)
                words = words[1:]
            self.assertEqual(words[0], "tesmart-kvm.py", line)
            args = words[1:]
        if dry_run and "--dry-run" not in args:
            args.insert(0, "--dry-run")
        out, err = StringIO(), StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            self.assertEqual(kvmcontrol.main(args), 0, f"{line}\n{err.getvalue()}")
        return out.getvalue().strip()

    def test_all_usage_commands_parse_without_opening_hardware(self):
        # A bare launcher mentioned in prose is not a complete command.
        launcher = r"(?:\./tesmart-kvm\.py|tesmart-kvm|(?:python3?|py -3) tesmart-kvm\.py)"
        with patch.object(kvmcontrol, "list_ports", return_value=[]), \
             patch.object(kvmcontrol, "serial_session", side_effect=AssertionError("Dry run opened a port")):
            for filename, (section, recipes) in self.examples.items():
                lines = {line for script, _ in recipes for line in script.splitlines() if line.strip()}
                lines.update(re.findall(rf"`({launcher} [^`\n]+)`", section))
                self.assertTrue(lines, f"Missing usage commands in {filename}")
                for line in sorted(lines):
                    with self.subTest(document=filename, line=line):
                        self.run_example(line, dry_run=True)

    def test_recipes_produce_the_documented_readbacks(self):
        required = {
            "README.md": {"routing: A=PC2 B=PC2 C=PC2\nfocus: PC2"},
            "docs/CLI.md": {"routing: A=PC1 B=PC2 C=PC3\nfocus: PC2", "audio: PC4"},
        }
        with patch.dict("os.environ", {"KVM_PORT": "auto"}), \
             patch.object(kvmcontrol, "auto_candidates", return_value=[kvmcontrol.PortInfo("simulator")]), \
             patch.object(kvmcontrol, "watch", side_effect=AssertionError("Readback example must terminate")):
            for filename, (_, recipes) in self.examples.items():
                checked = set()
                for script, prose in recipes:
                    readbacks = re.findall(r"```text\n(.*?)\n```|`(audio: [^`\n]+)`", prose, re.S)
                    if not readbacks:
                        continue
                    with self.subTest(document=filename, script=script):
                        device = ExampleKVM()
                        with patch.object(kvmcontrol, "serial_session", device.session):
                            outputs = [self.run_example(line) for line in script.splitlines() if line.strip()]
                        for block, inline in readbacks:
                            expected = block or inline
                            self.assertEqual(outputs[-1], expected)
                            checked.add(expected)
                self.assertFalse(required[filename] - checked, f"Missing a verified recipe in {filename}")
