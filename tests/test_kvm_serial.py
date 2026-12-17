"""Exercise the real command-line controller against a simulated serial device."""

import os
from pathlib import Path
import select
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from kvmcontrol import standalone as kvmcontrol

from . import PROJECT_ROOT


CLI = PROJECT_ROOT / "src" / "kvmcontrol" / "standalone.py"


@unittest.skipUnless(os.name == "posix", "requires a POSIX pseudo-terminal")
class SerialCLITests(unittest.TestCase):
    def setUp(self):
        # Exercise the documented installation: just one script on the control computer.
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.script = Path(directory.name) / CLI.name
        shutil.copyfile(CLI, self.script)
        self.master, slave = os.openpty()
        self.addCleanup(os.close, self.master)
        self.addCleanup(os.close, slave)
        self.port = os.ttyname(slave)

    def run_cli(self, args, exchanges):
        command = [sys.executable, "-I", "-S", str(self.script), "--port", self.port, *args]
        with subprocess.Popen(command, cwd=self.script.parent, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, text=True) as child:
            try:
                for request_hex, reply_hex in exchanges:
                    expected = bytes.fromhex(request_hex)
                    received = bytearray()
                    deadline = time.monotonic() + 3
                    while len(received) < len(expected):
                        remaining = max(deadline - time.monotonic(), 0)
                        if not select.select([self.master], [], [], remaining)[0]:
                            if child.poll() is not None:
                                self.fail(f"Controller exited before sending {request_hex}: {child.communicate()[1]}")
                            self.fail(f"Timed out waiting for {request_hex}, received {received.hex()}")
                        received.extend(os.read(self.master, len(expected) - len(received)))
                    self.assertEqual(received, expected)
                    if reply_hex:
                        # A USB serial driver can deliver even a short reply in pieces.
                        reply = bytes.fromhex(reply_hex)
                        os.write(self.master, reply[:2])
                        time.sleep(0.02)
                        os.write(self.master, reply[2:])

                stdout, stderr = child.communicate(timeout=3)
                self.assertFalse(select.select([self.master], [], [], 0)[0], "Unexpected extra serial output")
                return child.returncode, stdout, stderr
            finally:
                child.kill()

    def test_status_exchanges_both_queries(self):
        code, output, error = self.run_cli(["--timeout", "1", "status"], [
            ("AA BB 83 00 FF E7", "AA BB 83 06 01 00 02 01 03 00 F5"),
            ("AA BB 82 00 FF E6", "AA BB 82 01 01 E9"),
        ])
        self.assertEqual(code, 0, error)
        self.assertIn("A=PC1 B=PC2 C=PC1", output)
        self.assertIn("focus: PC2", output)

    def test_route_sends_six_bytes_then_verifies_despite_silent_setter(self):
        code, _, error = self.run_cli(["route", "B", "3"], [
            ("AA BB 83 00 FF E7", "AA BB 83 06 01 00 02 01 03 00 F5"),
            ("AA BB 03 02 02 6C", ""),
            ("AA BB 83 00 FF E7", "AA BB 83 06 01 00 02 02 03 00 F6"),
        ])
        self.assertEqual(code, 0, error)

    def test_query_times_out_when_device_is_silent(self):
        code, _, error = self.run_cli(["--retries", "0", "--timeout", "0.1", "query", "focus"], [("AA BB 82 00 FF E6", "")])
        self.assertNotEqual(code, 0)
        self.assertIn("No reply", error)
        self.assertIn("focus", error)

    def test_cli_rejects_empty_port_and_non_finite_timeout(self):
        for bad_args in (["--port", "", "status"], ["--timeout", "nan", "status"], ["--deadline", "inf", "status"]):
            with self.subTest(args=bad_args):
                proc = subprocess.run(
                    [sys.executable, "-I", "-S", str(self.script), *bad_args],
                    capture_output=True, text=True, timeout=5,
                )
                self.assertEqual(proc.returncode, 2)
        with self.assertRaises(TypeError):
            kvmcontrol._validate_frame(6, 0.5)
        with self.assertRaises(TypeError):
            kvmcontrol._validate_frame("AA BB", 0.5)


class WindowsSerialTests(unittest.TestCase):
    def test_binary_exchange_uses_exclusive_9600_8n1(self):
        """Check the fields passed to the Windows driver even on POSIX test hosts."""
        import ctypes

        request = bytes.fromhex("AA BB 82 00 FF E6")
        reply = bytes.fromhex("AA BB 82 01 01 E9")
        handle = 0x12345678

        def apply_state(_, pointer):
            dcb = ctypes.cast(pointer, ctypes.POINTER(kvmcontrol._DCB)).contents
            self.assertEqual(dcb.length, 28)
            self.assertEqual((dcb.baud_rate, dcb.byte_size, dcb.parity, dcb.stop_bits), (9600, 8, 0, 0))
            self.assertEqual(dcb.flags, 1)  # Binary, all flow-control flags clear.
            self.assertEqual((dcb.xon_char, dcb.xoff_char), (b"\x11", b"\x13"))
            return 1

        writes = bytearray()
        # Echo, a checksum failure and a semantically invalid frame may all
        # precede the wanted reply. A valid frame may also span two driver reads.
        chunks = iter([request + reply[:-1] + b"\x00", bytes.fromhex("AA BB 82 01 04 EC"),
                       reply[:2], reply[2:]])
        timeouts = []

        def set_timeouts(_, pointer):
            value = ctypes.cast(pointer, ctypes.POINTER(kvmcontrol._CommTimeouts)).contents
            timeouts.append((value.read_interval, value.read_multiplier, value.read_constant,
                             value.write_constant))
            return 1

        def write(_, data, size, count, overlapped):
            n = min(size, 2)
            writes.extend(data[:n])
            ctypes.cast(count, ctypes.POINTER(ctypes.c_uint32))[0] = n
            return 1

        def read(_, buffer, size, count, overlapped):
            chunk = next(chunks)  # Any ReadFile after the valid reply is an error.
            ctypes.memmove(buffer, chunk, len(chunk))
            ctypes.cast(count, ctypes.POINTER(ctypes.c_uint32))[0] = len(chunk)
            return 1

        with patch.object(kvmcontrol, "_kernel32") as kernel:
            api = kernel.return_value
            api.CreateFileW.return_value = handle
            api.SetCommState.side_effect = apply_state
            api.ReadFile.side_effect = read
            api.WriteFile.side_effect = write
            api.SetCommTimeouts.side_effect = set_timeouts
            data = kvmcontrol._windows_exchange("com12", request, 10, deadline=time.monotonic() + 0.5)
            self.assertEqual(writes, request)
            self.assertEqual(kvmcontrol.reply_payload("focus", data), b"\x01")
            for interval, multiplier, read_ms, write_ms in timeouts:
                if read_ms:
                    self.assertEqual((interval, multiplier), (0xFFFFFFFF, 0xFFFFFFFF))
                    self.assertLessEqual(read_ms, 500)
                else:
                    self.assertTrue(0 < write_ms <= 500)
            api.CreateFileW.assert_called_once_with(r"\\.\COM12", 0xC0000000, 0, None, 3, 0, None)
            api.CloseHandle.assert_called_once_with(handle)

    def test_error_before_and_after_write_attempt(self):
        frame = kvmcontrol.control_frame("switch", "next")
        for operation in ("SetCommState", "SetCommTimeouts", "WriteFile", "CloseHandle"):
            with self.subTest(operation=operation), patch.object(kvmcontrol, "_kernel32") as kernel:
                api = kernel.return_value
                api.CreateFileW.return_value = 123

                def write(_, data, size, count, overlapped):
                    count._obj.value = size
                    return 1

                api.WriteFile.side_effect = write
                getattr(api, operation).side_effect = OSError(operation)
                # A cleanup failure must not hide the primary setup or write error.
                api.CloseHandle.side_effect = OSError("CloseHandle")
                with self.assertRaises(OSError) as failure:
                    kvmcontrol._windows_exchange("COM3", frame)
                self.assertEqual(str(failure.exception), operation)
                self.assertEqual(isinstance(failure.exception, kvmcontrol.DeliveryUncertain),
                                 operation in ("WriteFile", "CloseHandle"))
                api.CloseHandle.assert_called_once()

@unittest.skipUnless(os.name == "nt", "requires the native Windows serial APIs")
class NativeWindowsTests(unittest.TestCase):
    def test_windows_populates_the_driver_settings_structure(self):
        """Have kernel32 fill the real DCB in memory, without opening any COM port."""
        import ctypes

        api = kvmcontrol._kernel32()
        api.BuildCommDCBW.argtypes = [ctypes.c_wchar_p, ctypes.POINTER(kvmcontrol._DCB)]
        settings = kvmcontrol._DCB(length=ctypes.sizeof(kvmcontrol._DCB))
        # Use a distinct line format so bad field offsets cannot all look correct.
        kvmcontrol._check(api.BuildCommDCBW("baud=19200 parity=e data=7 stop=2", ctypes.byref(settings)))
        self.assertEqual(settings.baud_rate, 19200)
        self.assertEqual(settings.byte_size, 7)
        self.assertEqual(settings.parity, 2)      # EVENPARITY
        self.assertEqual(settings.stop_bits, 2)  # TWOSTOPBITS
        self.assertEqual(ctypes.sizeof(kvmcontrol._CommTimeouts), 5 * ctypes.sizeof(ctypes.c_uint32))

    def test_native_enumeration_without_opening_ports(self):
        """No serial adapters are required. Both Windows APIs may return an empty list."""
        with patch.object(kvmcontrol, "_open_windows", side_effect=AssertionError("Opened a COM port")):
            listed = kvmcontrol.list_ports()
            candidates = kvmcontrol.auto_candidates()
        for ports in (listed, candidates):
            names = [port.device for port in ports]
            self.assertEqual(len(names), len(set(names)))
            for name in names:
                self.assertRegex(name, r"^COM[1-9][0-9]*$")


if __name__ == "__main__":
    unittest.main()
