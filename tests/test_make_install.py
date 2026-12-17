"""Exercise the installed CLI without writing to the user's actual installation."""

import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from . import PROJECT_ROOT


class MakeInstallTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        for name in ("gmake", "make", "mingw32-make"):
            executable = shutil.which(name)
            if executable:
                version = subprocess.run([executable, "--version"], capture_output=True, timeout=10)
                if b"GNU Make" in version.stdout:
                    cls.make = executable
                    return
        raise unittest.SkipTest("installation tests require GNU make")

    def run_command(self, args, cwd, env=None, *, expected_code=0):
        result = subprocess.run(args, cwd=cwd, env=env, capture_output=True,
                                encoding="utf-8", errors="replace", timeout=30)
        self.assertEqual(result.returncode, expected_code, f"{args}\n{result.stdout}\n{result.stderr}")
        return result.stdout

    def check_installed_command(self, directory, env):
        # Look up the command by its installed name, as a user would at a prompt.
        shells = ["cmd", "PowerShell"] if os.name == "nt" else ["POSIX"]
        for shell in shells:
            with self.subTest(shell=shell):
                cases = [
                    (["--help"], 0),
                    (["--dry-run", "route", "B", "3"], 0),
                    (["--dry-run", "route", "B", "9"], 2),  # Forward the CLI error code.
                ]
                for arguments, expected_code in cases:
                    command = ["kvmcontrol", *arguments]
                    if shell == "cmd":
                        command = [os.environ.get("COMSPEC", "cmd.exe"), "/d", "/c", *command]
                    elif shell == "PowerShell":
                        powershell = shutil.which("powershell.exe") or shutil.which("pwsh.exe")
                        if not powershell:
                            self.skipTest("PowerShell is unavailable")
                        # The command and options here are fixed test literals.
                        expression = " ".join(command) + "; exit $LASTEXITCODE"
                        command = [powershell, "-NoProfile", "-NonInteractive", "-Command", expression]
                    output = self.run_command(command, directory, env, expected_code=expected_code)
                    if expected_code:
                        continue
                    if arguments == ["--help"]:
                        self.assertIn("route", output)
                        self.assertIn("--port", output)
                    else:
                        self.assertEqual(output.strip(), "TX AA BB 03 02 02 6C")

    def test_install_reinstall_and_uninstall(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary).resolve()
            prefix = directory / "prefix with spaces"
            bin_dir = prefix / "bin"
            entry = bin_dir / ("kvmcontrol.cmd" if os.name == "nt" else "kvmcontrol")
            # Only the make invocations run in the checkout. The installed CLI
            # must work with an unrelated working directory and a normal PATH.
            make = [self.make, f"PREFIX={prefix}"]
            self.run_command([*make, "install"], PROJECT_ROOT)
            self.assertTrue(entry.is_file(), f"Missing installed command at {entry}")
            if os.name != "nt":
                self.assertTrue(os.access(entry, os.X_OK), f"{entry} must be executable")

            env = os.environ.copy()
            env["PATH"] = str(bin_dir) + os.pathsep + env.get("PATH", "")
            env["PYTHONDONTWRITEBYTECODE"] = "1"
            self.check_installed_command(directory, env)

            installed = {path: path.read_bytes() for path in prefix.rglob("*") if path.is_file()}
            if os.name == "nt":
                self.assertGreaterEqual(len(installed), 2, "Windows also needs the controller implementation")
            unrelated = bin_dir / "keep this file.txt"
            unrelated.write_bytes(b"another program owns this")
            receipt = bin_dir / ".tesmart-kvmcontrol-install"
            self.assertIn(receipt, installed)
            commands = set(installed) - {receipt}
            for path in commands:
                # Replace the directory entry so a symlink or hard link can never modify the checkout.
                path.unlink()
                path.write_bytes(b"damaged install")
            output = self.run_command([*make, "install"], PROJECT_ROOT)
            backups = set(bin_dir.glob("*.bak"))
            self.assertEqual(len(backups), len(commands))
            for backup in backups:
                self.assertIn(str(backup), output)
                self.assertEqual(backup.read_bytes(), b"damaged install")
            for path, original in installed.items():
                self.assertEqual(path.read_bytes(), original, f"Reinstall did not restore {path}")
            self.check_installed_command(directory, env)

            for _ in range(2):
                self.run_command([*make, "uninstall"], PROJECT_ROOT)
                remaining_files = {path for path in prefix.rglob("*") if path.is_file()}
                self.assertEqual(remaining_files, backups | {unrelated})
                self.assertEqual(unrelated.read_bytes(), b"another program owns this")


class InstallerOwnershipTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.prefix = Path(temporary.name).resolve() / "prefix"
        self.bin_dir = self.prefix / "bin"
        self.bin_dir.mkdir(parents=True)
        self.script = self.bin_dir / ("kvmcontrol.py" if os.name == "nt" else "kvmcontrol")
        self.command = self.bin_dir / "kvmcontrol.cmd" if os.name == "nt" else self.script
        self.receipt = self.bin_dir / ".tesmart-kvmcontrol-install"

    def helper(self, action, expected=0):
        result = subprocess.run([sys.executable, str(PROJECT_ROOT / "tools/install.py"), action],
                                env=dict(os.environ, PREFIX=str(self.prefix)), capture_output=True,
                                encoding="utf-8", errors="replace", timeout=10)
        self.assertEqual(result.returncode, expected, result.stdout + result.stderr)
        return result.stdout + result.stderr

    def test_foreign_command_and_corrupt_receipt_are_preserved(self):
        self.command.write_bytes(b"my unrelated command")
        for action in ("install", "uninstall"):
            self.helper(action, expected=1)
            self.assertEqual(set(self.bin_dir.iterdir()), {self.command})
            self.assertEqual(self.command.read_bytes(), b"my unrelated command")

        self.command.unlink()
        self.helper("install")
        original = self.script.read_bytes()
        self.receipt.write_bytes(b"another program's metadata")
        for action in ("install", "uninstall"):
            self.helper(action, expected=1)
            self.assertEqual(self.script.read_bytes(), original)
            self.assertEqual(self.receipt.read_bytes(), b"another program's metadata")

    def test_replaced_script_cannot_be_uninstalled_or_lost_on_repair(self):
        self.helper("install")
        original = self.script.read_bytes()
        changed = original + b"\n# local customization\n"
        self.script.write_bytes(changed)
        self.helper("uninstall", expected=1)
        self.assertTrue(self.command.exists())
        self.assertTrue(self.receipt.exists())
        self.assertEqual(self.script.read_bytes(), changed)
        self.helper("install")
        backups = list(self.bin_dir.glob(self.script.name + ".*.bak"))
        self.assertEqual(len(backups), 1)
        self.assertEqual(backups[0].read_bytes(), changed)
        self.assertEqual(self.script.read_bytes(), original)
        self.helper("uninstall")
        self.helper("uninstall")
        self.assertEqual(set(self.bin_dir.iterdir()), set(backups))

    def test_legacy_standalone_is_recognized_without_a_receipt(self):
        source = (PROJECT_ROOT / "src/kvmcontrol/standalone.py").read_bytes()
        old = b"\n".join(source.splitlines()[:3]) + b"\n# Older release\n"
        self.script.write_bytes(old)
        self.helper("install")
        self.assertTrue(self.receipt.is_file())
        self.assertEqual(self.script.read_bytes(), source.replace(b"\r\n", b"\n"))
        self.assertFalse(list(self.bin_dir.glob("*.bak")))
        self.receipt.unlink()
        self.script.write_bytes(old)
        self.helper("uninstall")
        self.assertFalse(list(self.bin_dir.iterdir()))

    def test_destination_links_are_never_followed(self):
        self.helper("install")
        reference = self.prefix / "other program"
        reference.write_bytes(b"keep this")
        self.command.unlink()
        try:
            self.command.symlink_to(reference)
        except OSError as exc:
            self.skipTest(f"cannot create symbolic links here: {exc}")
        for action in ("install", "uninstall"):
            self.helper(action, expected=1)
            self.assertTrue(self.command.is_symlink())
            self.assertEqual(reference.read_bytes(), b"keep this")
            self.assertTrue(self.receipt.is_file())



if __name__ == "__main__":
    unittest.main()
