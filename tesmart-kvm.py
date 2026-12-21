#!/usr/bin/env python3
"""Run the TESmart KVM controller directly from this checkout."""

from pathlib import Path
import sys

# Python starts its search beside this script. Add the checkout's source
# directory so this launcher also works before the package is installed.
sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))
from kvmcontrol import main


if __name__ == "__main__":
    # Return the same exit code as the installed tesmart-kvm command.
    raise SystemExit(main())
