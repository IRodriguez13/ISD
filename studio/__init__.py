# SPDX-License-Identifier: GPL-3.0-only
"""ISD Studio: from an edition of the catalog to one bootable image file."""

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
IR0_ROOT = Path(os.environ.get("IR0_ROOT") or ROOT.parent / "IR0")

sys.path.insert(0, str(ROOT / "scripts"))
