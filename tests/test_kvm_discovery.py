"""Verify USB UART candidate enumeration without requiring adapters or drivers."""

from pathlib import Path
import os
import plistlib
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch

from kvmcontrol import standalone as kvm


class DiscoveryTests(unittest.TestCase):
    def macos_candidates(self, names, deadline=None):
        # These are already canonical macOS paths from a simulated registry. A
        # Windows host running the same fixture would prepend its drive letter.
        with patch.object(kvm.os.path, "realpath", new=lambda path: path):
            return kvm._macos_candidates(names, deadline)

    @unittest.skipUnless(os.name == "posix", "uses POSIX sysfs symlinks")
    def test_linux_finds_interfaces_and_deduplicates_by_device(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            usb = root / "usb3" / "3-2"
            usb.mkdir(parents=True)
            for attr, value in [("serial", "FT123"), ("idVendor", "0403"), ("idProduct", "6010")]:
                (usb / attr).write_text(value)
            names = []
            for index in (0, 1):
                tty = f"ttyUSB{index}"
                interface = usb / f"3-2:1.{index}"
                port = interface / tty
                port.mkdir(parents=True)
                (port / "port_number").write_text("0")
                (interface / "bInterfaceNumber").write_text(f"0{index}")
                alias = root / "sys" / tty
                alias.mkdir(parents=True)
                (alias / "device").symlink_to(port)
                names.append(str(root / tty))
            link = root / "by-id-name"
            link.symlink_to(names[0])
            names += [str(link), str(root / "ttyS0"), str(root / "ttyACM5")]
            found = kvm._linux_candidates(names, str(root / "sys"))
            self.assertEqual([Path(item.device).name for item in found], ["ttyUSB0", "ttyUSB1", "ttyACM5"])
            self.assertEqual(found[0].identity, "usb:0403:6010:FT123:00:0")
            self.assertEqual(found[1].identity, "usb:0403:6010:FT123:01:0")
            self.assertIsNone(found[2].identity)
            (usb / "idVendor").write_text("10c4")
            self.assertEqual(kvm._linux_candidates(names, str(root / "sys")), [found[2]])

    def test_macos_attaches_usb_ancestry_even_for_custom_driver_names(self):
        ports = ["/dev/cu.VendorName", "/dev/cu.Bluetooth-Incoming-Port", "/dev/cu.debug-console"]
        roots = [{"bDeviceClass": 0, "idVendor": 0x403, "idProduct": 0x6001,
                  "USB Serial Number": "FTAB", "USB Product Name": "FT232",
                  "IORegistryEntryChildren": [{"bInterfaceNumber": 0, "IORegistryEntryChildren":
                                               [{"IOCalloutDevice": p} for p in ports]}]}]
        unrelated = "/dev/cu.usbserial-unrelated"
        roots.append({"bDeviceClass": 0, "idVendor": 0x10C4, "idProduct": 0xEA60,
                      "IORegistryEntryChildren": [{"IOCalloutDevice": unrelated}]})
        ports.append(unrelated)
        with patch("subprocess.run", return_value=subprocess.CompletedProcess([], 0, plistlib.dumps(roots))):
            self.assertEqual(self.macos_candidates(ports), [kvm.PortInfo(ports[0], "FT232", "usb:0403:6001:FTAB:0")])

    def test_macos_uses_recognized_driver_name_if_registry_unavailable(self):
        names = ["/dev/cu.usbserial-A1", "/dev/cu.usbmodem12", "/dev/cu.other-console", "/dev/cu.SLAB_USBtoUART"]
        with patch("subprocess.run", side_effect=OSError("unavailable")):
            found = self.macos_candidates(names)
        self.assertEqual({p.device for p in found}, set(names[:2]))
        self.assertTrue(all(p.identity is None for p in found))

    def test_macos_bounds_registry_query_and_skips_known_builtin_devices(self):
        with patch("subprocess.run") as run, patch.object(kvm.time, "monotonic", return_value=100.0):
            self.assertEqual(self.macos_candidates(["/dev/cu.debug-console"], 100.1), [])
            run.assert_not_called()
            run.return_value = subprocess.CompletedProcess([], 0, plistlib.dumps([]))
            self.macos_candidates(["/dev/cu.customUSB"], 100.125)
            self.assertEqual(run.call_args.kwargs["timeout"], 0.125)
        with patch.object(kvm.time, "monotonic", return_value=101.0):
            with self.assertRaises(TimeoutError):
                kvm.auto_candidates(deadline=100.125)

    def test_collision_preserves_distinct_candidates(self):
        ports = [kvm.PortInfo(p, "FTDI", "cloned") for p in ["/dev/cu.usbserial-A", "/dev/cu.usbserial-B"]]
        with patch.object(os, "name", "posix"), patch.object(sys, "platform", "darwin"), \
             patch.object(kvm, "_posix_port_names", return_value=[]), \
             patch.object(kvm, "_macos_candidates", return_value=ports):
            self.assertEqual(kvm.auto_candidates(), [kvm.PortInfo(p.device, "FTDI") for p in ports])

    def test_windows_uses_only_present_usb_ports_and_ignores_local_instance_ids(self):
        instances = [r"FTDIBUS\VID_0403+PID_6001+FT123\0000", r"BTHENUM\SERIAL\0001",
                     r"ACPI\PNP0501\0", r"USB\VID_0403&PID_6001\5&3A7&0&1",
                     r"USB\VID_1234&PID_4567\XY123"]
        names = ["COM12", "COM6", "COM1", "COM31", "COM45"]
        api, registry = MagicMock(), MagicMock()
        registry.REG_SZ = 1
        api.SetupDiGetClassDevsW.return_value = 0x123456789
        def enumerate_device(handle, index, info):
            info._obj.instance = index
            return index < len(instances)
        def read_instance(handle, info, buffer, size, required):
            buffer.value = instances[info._obj.instance]
            return True
        api.SetupDiEnumDeviceInfo.side_effect = enumerate_device
        api.SetupDiGetDeviceInstanceIdW.side_effect = read_instance
        api.SetupDiOpenDevRegKey.side_effect = lambda handle, info, *unused: info._obj.instance + 1
        registry.QueryValueEx.side_effect = lambda key, value: (names[key - 1], 1)
        with patch.dict(sys.modules, winreg=registry), patch.object(kvm.ct, "WinDLL", return_value=api, create=True), \
             patch.object(kvm.ct, "get_last_error", return_value=259, create=True):
            found = kvm._windows_candidates()
        self.assertEqual([p.device for p in found], ["COM12", "COM31"])
        self.assertEqual(found[0].identity, "pnp:" + instances[0])
        self.assertIsNone(found[1].identity)
        self.assertEqual(api.SetupDiGetClassDevsW.call_args.args[-1], 2)
        api.SetupDiDestroyDeviceInfoList.assert_called_once_with(0x123456789)


if __name__ == "__main__":
    unittest.main()
