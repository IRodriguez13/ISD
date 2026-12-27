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

# Tool, and the Debian package that has it. An empty package is not apt's:
# the kernel's Rust comes from rustup.
TOOLS = (("mmdebstrap", "mmdebstrap"), ("unshare", "util-linux"),
         ("newuidmap", "uidmap"), ("newgidmap", "uidmap"),
         ("mkfs.ext2", "e2fsprogs"), ("debugfs", "e2fsprogs"),
         ("grub-mkimage", "grub-common"), ("tar", "tar"),
         ("truncate", "coreutils"), ("dd", "coreutils"), ("mkswap", "util-linux"))
KERNEL_FETCH = (("git", "git"),)
KERNEL_BUILD = (("make", "make"), ("gcc", "build-essential"), ("ld", "binutils"),
                ("nasm", "nasm"), ("objdump", "binutils"), ("python3", "python3"),
                ("grub-mkrescue", "grub-pc-bin"), ("xorriso", "xorriso"))
SBIN = "/usr/sbin:/sbin"
CARGO_BIN = Path(os.environ.get("CARGO_HOME", Path.home() / ".cargo")) / "bin"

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
        try:
            self.child = subprocess.Popen(argv, cwd=ROOT, env=env, stdin=subprocess.DEVNULL,
                                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                          text=True, errors="replace", start_new_session=True)
        except FileNotFoundError:
            raise EngineError(*missing_message([(Path(argv[0]).name, package_of(Path(argv[0]).name))]))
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
        env["PATH"] = tool_path()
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
            env = dict(os.environ, PATH=tool_path())
            for step, argv in kernel.development_steps():
                self._step(step)
                self._run(argv, env=env)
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
        check_dependencies(fmt, choice)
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


def tool_path() -> str:
    """PATH, with the places these tools are installed even when a login left them out."""
    parts = [p for p in os.environ.get("PATH", "").split(":") if p]
    for extra in (*SBIN.split(":"), str(CARGO_BIN)):
        if extra not in parts:
            parts.append(extra)
    return ":".join(parts)


def which(tool: str) -> str | None:
    return shutil.which(tool, path=tool_path())


def package_of(tool: str) -> str:
    for name, package in (*TOOLS, *KERNEL_FETCH, *KERNEL_BUILD, ("qemu-img", "qemu-utils"),
                          ("xorriso", "xorriso"), ("GRUB for BIOS", "grub-pc-bin")):
        if name == tool:
            return package
    return tool


def _iso(choice: str) -> bool:
    path = Path(choice)
    if choice in (kernel.STABLE, kernel.DEVELOPMENT) or not path.is_file():
        return path.suffix.lower() == ".iso"
    with path.open("rb") as f:
        f.seek(0x8001)
        return f.read(5) == b"CD001"


def missing_tools(fmt: str = "raw", choice: str = kernel.DEVELOPMENT) -> list[tuple[str, str]]:
    """The (tool, package) pairs this computer lacks to make an image."""
    need = list(TOOLS) + ([("qemu-img", "qemu-utils")] if fmt != "raw" else [])
    if choice == kernel.DEVELOPMENT:
        steps = {step for step, _ in kernel.development_steps()}
        if "kernel-get" in steps:
            need += list(KERNEL_FETCH)
        if "kernel-build" in steps:
            need += list(KERNEL_BUILD)
    elif _iso(choice):
        need.append(("xorriso", "xorriso"))
    missing = [(t, p) for t, p in need if not which(t)]
    if choice == kernel.DEVELOPMENT and "kernel-build" in {
            step for step, _ in kernel.development_steps()} and not rust_for_kernel():
        missing.append(("rustc", ""))
    if not (bootdisk.GRUB_DIR / "boot.img").is_file() or any(
            not (bootdisk.GRUB_DIR / f"{mod}.mod").is_file() for mod in bootdisk.GRUB_MODULES):
        missing.append(("GRUB for BIOS", "grub-pc-bin"))
    return missing


def rust_for_kernel() -> bool:
    """Whether some installed Rust can build the kernel. The name is not fixed."""
    script = kernel.IR0_ROOT / "scripts" / "rust_toolchain.sh"
    if script.is_file():
        done = subprocess.run([str(script)], stdin=subprocess.DEVNULL,
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                              check=False)
        return done.returncode == 0
    # The tree is not here yet: a compiler and cargo are enough to start.
    return bool(which("rustc") and which("cargo"))


def missing_message(missing: list[tuple[str, str]]) -> tuple:
    """The EngineError arguments for the tools this computer lacks."""
    names = ", ".join(t for t, _ in missing)
    packages = " ".join(dict.fromkeys(p for _, p in missing if p))
    rust = any(not p for _, p in missing)
    if packages and rust:
        return ("missing: {0}. Install them with: sudo apt install {1}. "
                "The kernel build also needs Rust nightly: https://rustup.rs", names, packages)
    if rust:
        return ("missing: {0}. The kernel build needs Rust nightly: https://rustup.rs", names)
    return ("missing: {0}. Install them with: sudo apt install {1}", names, packages)


def user_namespaces() -> bool:
    """Whether mmdebstrap can become root of a user namespace."""
    if not which("unshare"):
        return False
    try:
        done = subprocess.run([which("unshare"), "--map-auto", "--map-root-user", "true"],
                              stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL, timeout=10, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return done.returncode == 0


def check_dependencies(fmt: str = "raw", choice: str = kernel.DEVELOPMENT) -> None:
    """Raise EngineError before any work if this computer cannot make the image."""
    os.environ["PATH"] = tool_path()
    missing = missing_tools(fmt, choice)
    if missing:
        raise EngineError(*missing_message(missing))
    if not user_namespaces():
        raise EngineError("making an image needs user namespaces")
