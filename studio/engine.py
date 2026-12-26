# SPDX-License-Identifier: GPL-3.0-only
"""What the command line and the window both do: make an image.

create() is the whole operation. It reports through a callback that takes one
dict per event, {"event": "step"|"progress"|"log"|"done", ...}: the command
line prints them (as JSON with --json) and the window shows them.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import shutil
import signal
import subprocess
import tempfile
from collections.abc import Callable
from pathlib import Path

from . import ROOT, bootdisk, kernel
from .catalog import USERLAND, Edition

ARCH = "x86_64"
FORMATS = {"raw": ".img", "qcow2": ".qcow2", "vdi": ".vdi", "vmdk": ".vmdk"}
BASES = ROOT / "out" / ARCH / "editions"

# Tool, and the Debian package that has it.
TOOLS = (("mmdebstrap", "mmdebstrap"), ("mkfs.ext2", "e2fsprogs"), ("debugfs", "e2fsprogs"),
         ("grub-mkimage", "grub-common"))
SBIN = "/usr/sbin:/sbin"

# What the Debian builder prints, and the step it means.
BUILD_STEPS = (
    (r"I: running apt-get update", "index"),
    (r"I: downloading packages", "base-get"),
    (r"I: installing essential", "base-install"),
    (r"I: installing remaining", "desktop"),
    (r"I: creating tarball", "pack"),
    (r"I: success", "filesystem"),
)

Report = Callable[[dict], None]


class EngineError(Exception):
    """Why it could not be done: a text with {0}, {1}... for @args, so that a face
    can say it in the user's language."""

    def __init__(self, text: str, *args: object) -> None:
        super().__init__(text.format(*args))
        self.text, self.values = text, args


class Cancelled(Exception):
    pass


class Engine:
    """One image at a time; cancel() may come from another thread."""

    def __init__(self, report: Report) -> None:
        self.report = report
        self.child: subprocess.Popen | None = None
        self.cancelled = False

    def cancel(self) -> None:
        self.cancelled = True
        child = self.child
        if child is not None and child.poll() is None:
            # The child leads a session: this reaches all it started.
            os.killpg(child.pid, signal.SIGTERM)

    def _step(self, name: str) -> None:
        if self.cancelled:
            raise Cancelled
        self.report({"event": "step", "step": name})

    def _progress(self, done: float) -> None:
        if self.cancelled:
            raise Cancelled
        self.report({"event": "progress", "done": round(done, 3)})

    def _run(self, argv: list[str], steps=(), env: dict[str, str] | None = None) -> None:
        """Run argv with its output as log events; a line may start a step."""
        self.report({"event": "log", "text": "$ " + " ".join(argv)})
        self.child = subprocess.Popen(argv, cwd=ROOT, env=env, stdin=subprocess.DEVNULL,
                                      stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                      text=True, errors="replace", start_new_session=True)
        if self.cancelled:      # cancel() may have come before there was a child
            self.cancel()
        for line in self.child.stdout:
            line = line.rstrip("\n").rsplit("\r", 1)[-1]
            self.report({"event": "log", "text": line})
            for pattern, step in steps:
                if re.search(pattern, line) and not self.cancelled:
                    self._step(step)
        self.child.stdout.close()
        code = self.child.wait()
        self.child = None
        if self.cancelled:
            raise Cancelled
        if code != 0:
            raise EngineError("{0} failed ({1})", Path(argv[0]).name, code)

    def _base(self, edition: Edition) -> Path:
        """The edition's system as an ext2 image nobody has started."""
        base = BASES / f"{edition.name}.ext2.img"
        stamp = base.with_suffix(".sha256")
        inputs = base_inputs(edition)
        if base.is_file() and stamp.is_file() and stamp.read_text() == inputs:
            return base
        self._step("index")
        BASES.mkdir(parents=True, exist_ok=True)
        stamp.unlink(missing_ok=True)
        # An account made at build time is for tests, never for these.
        env = {k: v for k, v in os.environ.items() if k not in ("DEBIAN_USER", "DEBIAN_PASSWORD")}
        try:
            self._run([str(USERLAND / "build.sh"), ARCH, edition.name, str(base)], BUILD_STEPS, env)
        finally:
            # build.sh keeps what it replaces; this one holds nobody's files.
            Path(f"{base}.old").unlink(missing_ok=True)
        stamp.write_text(inputs)
        return base

    def _kernel(self, choice: str, work: Path) -> kernel.Kernel:
        if choice == kernel.STABLE:
            raise EngineError("there is no stable IR0 kernel yet: use the development one")
        path = Path(choice)
        try:
            if choice != kernel.DEVELOPMENT:
                self._step("kernel-check")
                return kernel.custom(path, work)
            path = kernel.IR0_ROOT / kernel.PRODUCT
            for step, argv in kernel.development_steps():
                self._step(step)
                self._run(argv)
            self._step("kernel-check")
            return kernel.development(work)
        except kernel.KernelError as e:
            raise EngineError(str(e), path) from e

    def create(self, edition: Edition, out: Path, choice: str = kernel.DEVELOPMENT,
               fmt: str = "raw") -> Path:
        """@edition as the bootable disk image @out, which must not exist."""
        if not edition.available:
            raise EngineError("{0} is not available yet", edition.title)
        check_output(out)
        missing = missing_tools(fmt)
        if missing:
            raise EngineError("missing: {0}", ", ".join(t for t, _ in missing))
        part = out.with_name(out.name + ".part")
        raw = part if fmt == "raw" else out.with_name(out.name + ".raw.part")
        with tempfile.TemporaryDirectory(prefix="isd-studio-") as tmp:
            # The kernel first: a wrong one is known before an hour of work.
            chosen = self._kernel(choice, Path(tmp))
            base = self._base(edition)
            manifest = {
                "edition": edition.name, "arch": ARCH,
                "userland_inputs": base_inputs(edition),
                "kernel": {"channel": chosen.channel, "revision": chosen.revision,
                           "sha256": chosen.sha256},
            }
            text = json.dumps(manifest, indent=2) + "\n"
            try:
                self._step("compose")
                # The holes of the system take no room, nor does a format's copy
                # more than what the raw one holds.
                need = base.stat().st_blocks * 512 * (1 if fmt == "raw" else 2)
                if shutil.disk_usage(out.parent).free < need:
                    raise EngineError("{0} has no room for the image: it needs {1} GB free",
                                      out.parent, math.ceil(need / 1e9))
                bootdisk.make(base, chosen.path, f"ISD {edition.title}", text, raw, self._progress)
                if fmt != "raw":
                    self._step("convert")
                    self._run(["qemu-img", "convert", "-f", "raw", "-O", fmt, str(raw), str(part)])
                part.rename(out)
            finally:
                raw.unlink(missing_ok=True)
                part.unlink(missing_ok=True)
        self.report({"event": "done", "image": str(out), **manifest})
        return out


def check_output(out: Path) -> None:
    """Raise EngineError unless an image can be made at @out: before the work."""
    if out.is_dir():
        raise EngineError("{0} is a folder: give the image a name", out)
    if out.exists():
        raise EngineError("{0} exists already. Choose another name.", out)
    if not out.parent.is_dir():
        raise EngineError("the folder {0} does not exist", out.parent)
    if not os.access(out.parent, os.W_OK | os.X_OK):
        raise EngineError("you cannot write in {0}", out.parent)


def base_inputs(edition: Edition) -> str:
    """A digest of all that decides what the edition's system holds."""
    files = [USERLAND / "build.sh", USERLAND / "userland.conf", USERLAND / "packages.txt",
             *(p for p in (USERLAND / "overlay").rglob("*") if p.is_file()),
             *(USERLAND / "desktops").glob(f"{edition.name}.*"),
             ROOT / "rootfs/base/etc/xdg/fastfetch/config.jsonc",
             ROOT / "packages/arch" / ARCH / "arch.conf"]
    digest = hashlib.sha256()
    for path in sorted(files):
        if path.suffix != ".png" and path.is_file():
            digest.update(str(path.relative_to(ROOT)).encode() + b"\0")
            digest.update(hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()


def missing_tools(fmt: str = "raw") -> list[tuple[str, str]]:
    """The (tool, Debian package) pairs this computer lacks."""
    path = os.environ.get("PATH", "") + ":" + SBIN
    os.environ["PATH"] = path if SBIN not in os.environ.get("PATH", "") else os.environ["PATH"]
    need = list(TOOLS) + ([("qemu-img", "qemu-utils")] if fmt != "raw" else [])
    missing = [(t, p) for t, p in need if not shutil.which(t)]
    if not (bootdisk.GRUB_DIR / "boot.img").is_file():
        missing.append(("GRUB for BIOS", "grub-pc-bin"))
    return missing
