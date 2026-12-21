"""Install or remove the standalone tesmart-kvm command. Called by the Makefile."""

import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import sys
import tempfile


def bin_directory():
    prefix = os.environ.get("PREFIX")
    if prefix:
        return Path(prefix).expanduser() / "bin"
    if os.name == "nt":
        local = os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local"
        return Path(local) / "tesmart-kvm" / "bin"
    return Path.home() / ".local" / "bin"


# A Windows terminal looks up .cmd files by name. Disable CWD binary lookup and
# qualify System32\where.exe so an untrusted working directory cannot hijack it.
WINDOWS_LAUNCHER = """@echo off
setlocal DisableDelayedExpansion
set "NoDefaultCurrentDirectoryInExePath=1"
set "kvm_python=py -3"
if exist "%SystemRoot%\\py.exe" set "kvm_python="%SystemRoot%\\py.exe" -3"
if not exist "%SystemRoot%\\py.exe" (
  "%SystemRoot%\\System32\\where.exe" py.exe >nul 2>&1
  if errorlevel 1 set "kvm_python=python"
)
%kvm_python% "%~dp0tesmart-kvm.py" %*
exit /b %errorlevel%
"""

# Older copies installed before the receipt existed have one of these headers.
SCRIPT_HEADERS = (
    b'#!/usr/bin/env python3\n# SPDX-License-Identifier: MIT\n'
    b'"""Command-line control for the TESmart DKS403-M24-USBK."""\n',
    b'#!/usr/bin/env python3\n# SPDX-License-Identifier: 0BSD\n'
    b'"""Command-line control for the TESmart DKS403-M24-USBK."""\n',
)
RECEIPT = b"TESmart DKS403-M24-USBK standalone installer\n"


def install_file(path, contents, mode):
    # Replace the file only after the new copy is complete. A running command
    # can finish with the old version while a fresh invocation gets the update.
    with tempfile.TemporaryDirectory(dir=path.parent) as staging:
        new_copy = Path(staging) / path.name
        new_copy.write_bytes(contents)
        new_copy.chmod(mode)
        new_copy.replace(path)


def existing_file(path):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(info.st_mode) or path.is_symlink():
        raise OSError(f"Move the existing link or non-regular file at {path} aside first")
    # O_NOFOLLOW also guards against replacement by a symlink after the lstat.
    flags = (os.O_RDONLY | getattr(os, "O_BINARY", 0)
             | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0))
    fd = os.open(path, flags)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise OSError(f"Move the existing link or non-regular file at {path} aside first")
    except BaseException:
        os.close(fd)
        raise
    with os.fdopen(fd, "rb") as stream:
        return stream.read()


def read_receipt(path, filenames):
    contents = existing_file(path)
    if contents is None:
        return None
    if contents == RECEIPT:
        return {}  # Earlier receipts identify the installer but carry no hashes.
    if contents.startswith(RECEIPT):
        try:
            hashes = json.loads(contents[len(RECEIPT):])
            if (isinstance(hashes, dict) and set(hashes) == filenames
                    and all(isinstance(h, str) and re.fullmatch(r"[0-9a-f]{64}", h)
                            for h in hashes.values())):
                return hashes
        except (ValueError, UnicodeError):
            pass
    raise OSError(f"Unrecognized installer receipt at {path}. Move it aside before retrying.")


def preserve_file(path):
    # Rename the replaced command itself, retaining its contents and permissions.
    # The reserved name never overwrites another backup, even after repeated repairs.
    fd, backup_name = tempfile.mkstemp(prefix=path.name + ".", suffix=".bak", dir=path.parent)
    os.close(fd)
    backup = Path(backup_name)
    try:
        path.replace(backup)
    except BaseException:
        try:
            backup.unlink()
        except OSError:
            pass
        raise
    print(f"Preserved the existing file at {backup}", flush=True)


def main(action):
    directory = bin_directory()
    if directory.is_symlink() or directory.parent.is_symlink():
        raise OSError(f"Choose an installation prefix and bin directory that are not symbolic links: {directory}")
    windows = os.name == "nt"
    script = directory / ("tesmart-kvm.py" if windows else "tesmart-kvm")
    command = directory / "tesmart-kvm.cmd" if windows else script
    receipt = directory / ".tesmart-kvm-install"
    targets = {script: None}
    if windows:
        targets[command] = None
    if action == "install":
        source = Path(__file__).resolve().parents[1] / "src" / "kvmcontrol" / "standalone.py"
        targets[script] = source.read_bytes().replace(b"\r\n", b"\n")
        if windows:
            targets[command] = WINDOWS_LAUNCHER.replace("\n", "\r\n").encode("ascii")

    # Check all destinations before touching any. The receipt records what we
    # actually installed, so a new checkout can recognize an older installation.
    recorded = read_receipt(receipt, {path.name for path in targets})
    changed = []
    for path, desired in targets.items():
        current = existing_file(path)
        if current is None or current == desired:
            continue
        if recorded:
            if hashlib.sha256(current).hexdigest() == recorded[path.name]:
                continue
        else:
            # Older standalone installations predate the content hashes.
            normalized = current.replace(b"\r\n", b"\n")
            if path == script and any(normalized.startswith(h) for h in SCRIPT_HEADERS):
                continue
            if windows and path == command and normalized == WINDOWS_LAUNCHER.encode("ascii"):
                continue
        if action == "uninstall" or recorded is None:
            raise OSError(f"{path} belongs to another installation or was changed. "
                          f"Move it aside or choose a different PREFIX.")
        changed.append(path)

    if action == "uninstall":
        for path in targets:
            path.unlink(missing_ok=True)
        receipt.unlink(missing_ok=True)
        print(f"Uninstalled tesmart-kvm from {directory}")
        return

    directory.mkdir(parents=True, exist_ok=True)
    for path, desired in targets.items():
        if path in changed:
            preserve_file(path)
        install_file(path, desired, 0o755)
    hashes = {path.name: hashlib.sha256(data).hexdigest() for path, data in targets.items()}
    install_file(receipt, RECEIPT + json.dumps(hashes, sort_keys=True).encode("ascii") + b"\n", 0o644)
    print(f"Installed {command}")
    on_path = shutil.which("tesmart-kvm")
    if on_path is None or Path(on_path).resolve() != command.resolve():
        print(f"Add {directory} to the front of PATH to use this command by name.")
    print("Try: tesmart-kvm --dry-run switch 2")


if __name__ == "__main__":
    if sys.version_info < (3, 9):
        sys.exit("tesmart-kvm requires Python 3.9 or newer.")
    if sys.argv[1:] not in (["install"], ["uninstall"]):
        sys.exit("Use make install or make uninstall.")
    try:
        main(sys.argv[1])
    except OSError as error:
        sys.exit(f"tesmart-kvm installation failed: {error}")
