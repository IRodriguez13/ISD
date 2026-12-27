# SPDX-License-Identifier: GPL-3.0-only
"""Start an image in QEMU, with devices IR0 has drivers for.

The machine is not part of Studio: QEMU goes to the background once it is up,
with a window of its own, and stays when Studio is closed. So does the process
that shares the clipboard with it.
"""

from __future__ import annotations

import os
import platform
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from . import clipboard
from .engine import FORMATS, EngineError

QEMU = "qemu-system-x86_64"
PACKAGE = "qemu-system-x86"
KVM = "/dev/kvm"
START_TIMEOUT = 60

# What `make run` gives a desktop, on a computer that can spare it.
MEMORY_MB = 4096
CPUS = 4

# Where each format says what it is. Only the name decides the format: a guest
# writes the first sectors of a raw disk, and could make it pass for another.
SIGNATURES = {"raw": (510, b"\x55\xaa"), "qcow2": (0, b"QFI\xfb"),
              "vdi": (64, b"\x7f\x10\xda\xbe"), "vmdk": (0, b"KDMV")}


def image_format(image: Path) -> str:
    """The format @image has by its name; raw when the name says nothing."""
    return next((f for f, suffix in FORMATS.items() if suffix == image.suffix.lower()), "raw")


def check(image: Path, fmt: str) -> None:
    """Raise EngineError unless @image is a disk that can be started."""
    if not image.exists():
        raise EngineError("{0} does not exist", image)
    at, signature = SIGNATURES[fmt]
    found = b""
    if image.is_file():
        with image.open("rb") as f:
            f.seek(at)
            found = f.read(len(signature))
    if found != signature:
        raise EngineError("{0} is not a disk image in {1} format", image, fmt)
    if not os.access(image, os.W_OK):
        raise EngineError("you cannot write in {0}", image)


def has_kvm() -> bool:
    return platform.machine() == "x86_64" and os.access(KVM, os.R_OK | os.W_OK)


def size() -> tuple[int, int]:
    """Memory in MiB, half of this computer's at most, and CPUs."""
    host = os.sysconf("SC_PHYS_PAGES") * os.sysconf("SC_PAGE_SIZE") >> 20
    return min(MEMORY_MB, host // 2), min(CPUS, os.cpu_count() or 1)


def command(image: Path, fmt: str, kvm: bool) -> list[str]:
    """QEMU's arguments for @image, an absolute path."""
    memory, cpus = size()

    def value(text: object) -> str:     # a comma ends a value of QEMU's; two are one
        return str(text).replace(",", ",,")

    return [QEMU, "-name", f"guest={value(image.name)}", "-daemonize",
            *(["-accel", "kvm", "-cpu", "host"] if kvm else ["-accel", "tcg"]),
            "-m", f"{memory}M", "-smp", str(cpus),
            "-drive", f"file={value(image)},format={fmt},if=virtio",
            # bochs-drm: 1280x800. virtio-gpu takes the size QEMU's window has
            # when IR0 finds it, 640x480.
            "-vga", "std", "-display", "gtk",
            # The pointer follows the host's: nothing to grab or release.
            "-device", "virtio-tablet-pci",
            "-netdev", "user,id=net0", "-device", "rtl8139,netdev=net0"]


def start(image: Path, fmt: str | None = None) -> dict:
    """Start @image; return the event that says so once its machine is up."""
    image = image.absolute()
    fmt = fmt or image_format(image)
    check(image, fmt)
    if not shutil.which(QEMU):
        raise EngineError("starting an image needs QEMU: sudo apt install {0}", PACKAGE)
    kvm = has_kvm()
    shared, end, why_not = clipboard.share()
    # With -daemonize it returns when the machine runs, or fails and says why.
    # A file, not a pipe: a pipe would wait for the one in the background too.
    with tempfile.TemporaryFile("w+", errors="replace") as said:
        try:
            code = subprocess.run(command(image, fmt, kvm) + shared, stdin=subprocess.DEVNULL,
                                  stdout=said, stderr=said, timeout=START_TIMEOUT, check=False,
                                  pass_fds=[end.fileno()] if end else []).returncode
        except subprocess.TimeoutExpired as e:
            raise EngineError("QEMU did not start in {0} seconds", START_TIMEOUT) from e
        finally:
            if end:         # QEMU has its own; when that closes, the bridge ends
                end.close()
        said.seek(0)
        why = said.read().strip()
    if code != 0:
        # QEMU locks the disks it has open.
        if re.search(r'Failed to get .*"write" lock', why):
            raise EngineError("{0} is in use: another machine has it", image)
        raise EngineError("QEMU did not start: {0}", why or code)
    return {"event": "started", "image": str(image), "format": fmt, "kvm": kvm,
            "clipboard": not why_not, "why_no_clipboard": why_not}
