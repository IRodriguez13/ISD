# SPDX-License-Identifier: GPL-3.0-only
"""Which kernel goes in an image, and whether it can boot it."""

from __future__ import annotations

import hashlib
import shutil
import struct
import subprocess
from dataclasses import dataclass
from pathlib import Path

from . import IR0_ROOT

URL = "https://github.com/IRodriguez13/IR0.git"
PRODUCT = "kernel-x64.bin"
IN_ISO = "/boot/kernel-x64.bin"

STABLE, DEVELOPMENT, CUSTOM = "stable", "development", "custom"

MULTIBOOT_MAGIC = struct.pack("<I", 0x1BADB002)
MULTIBOOT_SEARCH = 8192
EM_X86_64 = 62


class KernelError(Exception):
    """The kernel cannot be used; str() says why, with {0} for its path."""


@dataclass(frozen=True)
class Kernel:
    path: Path
    channel: str
    revision: str   # the commit, or "" for a kernel of the user's
    sha256: str


def check(path: Path) -> None:
    """Raise KernelError unless @path is a kernel that boots these images."""
    data = path.read_bytes()
    if data[:4] != b"\x7fELF" or len(data) < 64:
        raise KernelError("{0} is not a kernel: it is neither an ELF file nor an ISO with one")
    if data[4] != 2 or struct.unpack_from("<H", data, 18)[0] != EM_X86_64:
        raise KernelError("{0} is a kernel for another architecture")
    if MULTIBOOT_MAGIC not in data[:MULTIBOOT_SEARCH]:
        raise KernelError("{0} has no Multiboot header: GRUB cannot start it")
    if b"root=PARTUUID=" not in data:
        raise KernelError("{0} cannot find its disk by PARTUUID: it is older than these images")


def _take(path: Path, work: Path, channel: str, revision: str) -> Kernel:
    """A copy in @work, checked: @path may be rebuilt before it is used."""
    own = work / "kernel"
    shutil.copyfile(path, own)
    check(own)
    return Kernel(own, channel, revision, hashlib.sha256(own.read_bytes()).hexdigest())


def custom(path: Path, work: Path) -> Kernel:
    """The kernel at @path: the ELF file, or an ISO that has it."""
    if not path.is_file():
        raise KernelError("{0} does not exist")
    with path.open("rb") as f:
        f.seek(0x8001)
        is_iso = f.read(5) == b"CD001"
    if is_iso:
        if not shutil.which("xorriso"):
            raise KernelError("reading {0} needs xorriso")
        out = work / PRODUCT
        out.unlink(missing_ok=True)
        subprocess.run(["xorriso", "-osirrox", "on", "-indev", str(path),
                        "-extract", IN_ISO, str(out)],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
        if not out.is_file():
            raise KernelError("{0} is an ISO without " + IN_ISO)
        path = out
    return _take(path, work, CUSTOM, "")


def development_steps(tree: Path = IR0_ROOT) -> list[tuple[str, list[str]]]:
    """What is still to run for the development kernel to be there."""
    steps = []
    if not (tree / "Makefile").is_file():
        steps.append(("kernel-get", ["git", "clone", "--progress", "--depth", "1", URL, str(tree)]))
    if not (tree / PRODUCT).is_file():
        steps.append(("kernel-build", ["make", "-C", str(tree), "ir0", "x86-64"]))
    return steps


def development(work: Path, tree: Path = IR0_ROOT) -> Kernel:
    git = subprocess.run(["git", "-C", str(tree), "describe", "--always", "--dirty", "--abbrev=12"],
                         stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, check=False)
    return _take(tree / PRODUCT, work, DEVELOPMENT, git.stdout.strip())
