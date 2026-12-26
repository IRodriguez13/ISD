#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only
"""ISD Studio's engine without a Debian build: a small ext2 image stands in for
the edition's system, a made-up ELF header for the kernel, and a script for
QEMU."""

from __future__ import annotations

import json
import os
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from studio import ROOT, bootdisk, catalog, engine, kernel, machine  # noqa: E402

MISSING = engine.missing_tools("qcow2")


def fake_kernel(path: Path, machine: int = kernel.EM_X86_64, magic: bytes = kernel.MULTIBOOT_MAGIC,
                option: bytes = b"root=PARTUUID=") -> Path:
    head = bytearray(64)
    head[:5] = b"\x7fELF\x02"
    struct.pack_into("<H", head, 18, machine)
    path.write_bytes(bytes(head) + magic + bytes(100) + option + b"\0")
    return path


FAKE_QEMU = """#!/bin/sh
for a in "$@"; do printf '%s\\n' "$a"; done > "$0.argv"
cat "$0.says" >&2 2>/dev/null
exit "$(cat "$0.code")"
"""
LOCKED = """qemu-system-x86_64: -drive file=a: Failed to get "write" lock
Is another process using the image [a]?
"""


class Case(unittest.TestCase):
    """A directory of its own, with a small system in it."""

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)

    def small_base(self) -> Path:
        base = self.dir / "base.img"
        subprocess.run(["mkfs.ext2", "-q", "-F", "-b", "4096", str(base), "16M"], check=True)
        return base

    def disk(self, name: str = "disk.img", fmt: str = "raw") -> Path:
        """An image that says it is @fmt, and has nothing."""
        at, signature = machine.SIGNATURES[fmt]
        path = self.dir / name
        path.write_bytes(bytes(at) + signature + bytes(512))
        return path

    def fake_qemu(self, code: int = 0, says: str = "") -> Path:
        """A QEMU, the only one in PATH, that ends with @code; return where it
        leaves its arguments."""
        qemu = self.dir / "bin" / machine.QEMU
        if not qemu.parent.is_dir():
            qemu.parent.mkdir()
            path = os.environ["PATH"]
            self.addCleanup(lambda: os.environ.update(PATH=path))
            os.environ["PATH"] = f"{qemu.parent}:/usr/bin:/bin"
        qemu.write_text(FAKE_QEMU)
        qemu.chmod(0o755)
        Path(f"{qemu}.code").write_text(str(code))
        Path(f"{qemu}.says").write_text(says)
        return Path(f"{qemu}.argv")

    def no_qemu(self) -> None:
        path = os.environ["PATH"]
        self.addCleanup(lambda: os.environ.update(PATH=path))
        os.environ["PATH"] = str(self.dir)


class Studio(Case):
    def setUp(self) -> None:
        super().setUp()
        self.events: list[dict] = []
        self.engine = engine.Engine(self.events.append)

    def create(self, edition: str, choice: str, fmt: str = "raw") -> Path:
        out = self.dir / "out" / ("disk" + engine.FORMATS[fmt])
        out.parent.mkdir(exist_ok=True)
        return self.engine.create(catalog.edition(edition), out, choice, fmt)

    def refused(self, why: str, edition: str, choice: Path | str) -> None:
        with self.assertRaisesRegex(engine.EngineError, why):
            self.create(edition, str(choice))
        self.assertEqual(list(self.dir.glob("out/*")), [])

    def small_system(self) -> None:
        base = self.small_base()
        self.engine._base = lambda edition: base

    def test_catalog(self) -> None:
        found = {e.name: e for e in catalog.editions()}
        for name in ("lxqt-full", "mate-full", "lxde-full", "xfce-full", catalog.HEADLESS):
            self.assertTrue(found[name].available, name)
            self.assertTrue(found[name].summary, name)
        self.assertFalse(found["gnome"].available)

    @unittest.skipIf(MISSING, "tools missing")
    def test_refusals(self) -> None:
        good = fake_kernel(self.dir / "good")
        text = self.dir / "text"
        text.write_text("hello")
        self.refused("not available", "gnome", good)
        self.refused("no stable", "none", kernel.STABLE)
        self.refused("does not exist", "none", self.dir / "nothing")
        self.refused("not a kernel", "none", text)
        self.refused("another architecture", "none", fake_kernel(self.dir / "arm", machine=183))
        self.refused("Multiboot", "none", fake_kernel(self.dir / "elf", magic=b""))
        self.refused("PARTUUID", "none", fake_kernel(self.dir / "old", option=b""))

    @unittest.skipIf(MISSING, "tools missing")
    def test_image(self) -> None:
        good = fake_kernel(self.dir / "my kernel{0}")
        contents = good.read_bytes()
        self.small_system()
        # The file may change once it is checked: the image has what was checked.
        self.engine.report = lambda e: (self.events.append(e),
                                        good.write_bytes(b"rebuilt") if e.get("step") == "compose" else None)
        out = self.create("none", str(good))
        with out.open("rb") as f:
            mbr = f.read(512)
        self.assertEqual(mbr[510:], b"\x55\xaa")
        boot, kind, start, size = struct.unpack_from("<B3xB3xII", mbr, bootdisk.MBR_TABLE)
        self.assertEqual((boot, kind, start * 512, size * 512),
                         (0x80, bootdisk.TYPE_LINUX, bootdisk.GAP, 16 << 20))
        self.assertEqual(out.stat().st_size, bootdisk.GAP + (16 << 20))
        signature, = struct.unpack_from("<I", mbr, bootdisk.MBR_SIGNATURE)
        cfg = self.read(out, "/boot/grub/grub.cfg").decode()
        self.assertIn(f"root=PARTUUID={signature:08x}-01", cfg)
        installed = [w for w in cfg.split() if w.startswith("/boot/")]
        self.assertEqual(self.read(out, installed[0]), contents)
        info = json.loads(self.read(out, "/boot/isd-image.json"))
        self.assertEqual((info["edition"], info["kernel"]["channel"]), ("none", "custom"))
        self.assertEqual(self.events[-1]["event"], "done")
        with self.assertRaisesRegex(engine.EngineError, "exists already"):
            self.create("none", str(good))
        self.assertEqual([p.name for p in out.parent.iterdir()], [out.name])

    @unittest.skipIf(MISSING, "tools missing")
    def test_format_and_cancel(self) -> None:
        good = str(fake_kernel(self.dir / "good"))
        self.small_system()
        out = self.create("none", good, "qcow2")
        self.assertEqual(out.read_bytes()[:4], b"QFI\xfb")
        out.unlink()
        self.engine.report = lambda e: self.engine.cancel() if e.get("step") == "compose" else None
        with self.assertRaises(engine.Cancelled):
            self.create("none", good)
        self.assertEqual(list(out.parent.iterdir()), [])

    def read(self, image: Path, name: str) -> bytes:
        return subprocess.run(["debugfs", "-R", f"cat {name}", f"{image}?offset={bootdisk.GAP}"],
                              stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, check=True).stdout


class Start(Case):
    """Starting an image: what QEMU is asked for, and why it could not be."""

    def after(self, argv: list[str], option: str) -> list[str]:
        return [value for name, value in zip(argv, argv[1:]) if name == option]

    def start(self, image: Path, fmt: str | None = None) -> list[str]:
        said = self.fake_qemu()
        event = machine.start(image, fmt)
        self.assertEqual((event["event"], event["image"]), ("started", str(image)))
        return said.read_text().splitlines()

    def refused(self, why: str, image: Path, fmt: str | None = None) -> None:
        with self.assertRaisesRegex(engine.EngineError, why):
            machine.start(image, fmt)

    def test_machine(self) -> None:
        # Whatever the name has, it is one value of one argument.
        image = self.disk("my disk,format=qcow2;$(touch x) {0}.img")
        argv = self.start(image)
        drive, = self.after(argv, "-drive")
        self.assertEqual(drive.replace(",,", "\0").split(","),
                         ["file=" + str(image).replace(",", "\0"), "format=raw", "if=virtio"])
        self.assertIn("-daemonize", argv)       # it outlives Studio
        self.assertEqual(self.after(argv, "-vga"), ["std"])
        self.assertEqual(self.after(argv, "-device"), ["virtio-tablet-pci", "rtl8139,netdev=net0"])

    def test_formats(self) -> None:
        for fmt, suffix in engine.FORMATS.items():
            image = self.disk("disk" + suffix, fmt)
            self.assertIn(f"file={image},format={fmt},if=virtio", self.start(image))
        # The name decides, never what a guest may have written in its disk.
        self.refused("not a disk image in raw format", self.disk("lies.img", "qcow2"))
        self.refused("not a disk image in qcow2 format", self.disk("lies.qcow2", "raw"))
        named = self.disk("odd.disk", "qcow2")
        self.refused("not a disk image in raw format", named)
        self.assertIn(f"file={named},format=qcow2,if=virtio", self.start(named, "qcow2"))

    @unittest.skipIf(MISSING, "tools missing")
    def test_signatures(self) -> None:
        for fmt in ("qcow2", "vdi", "vmdk"):
            image = self.dir / ("real" + engine.FORMATS[fmt])
            subprocess.run(["qemu-img", "create", "-q", "-f", fmt, str(image), "1M"], check=True)
            machine.check(image, fmt)

    def test_kvm(self) -> None:
        kvm = machine.KVM
        self.addCleanup(lambda: setattr(machine, "KVM", kvm))
        image = self.disk()
        machine.KVM = str(self.dir / "no-kvm")
        argv = self.start(image)
        self.assertEqual((self.after(argv, "-accel"), self.after(argv, "-cpu")), (["tcg"], []))
        self.assertFalse(machine.start(image)["kvm"])
        Path(machine.KVM).touch()
        if machine.platform.machine() == "x86_64":
            argv = self.start(image)
            self.assertEqual((self.after(argv, "-accel"), self.after(argv, "-cpu")), (["kvm"], ["host"]))

    def test_size(self) -> None:
        sysconf, count = os.sysconf, os.cpu_count
        self.addCleanup(lambda: (setattr(os, "sysconf", sysconf), setattr(os, "cpu_count", count)))
        for host_mb, host_cpus, given in ((65536, 16, (4096, 4)), (4096, 2, (2048, 2))):
            os.sysconf = lambda name, mb=host_mb: mb * 256 if name == "SC_PHYS_PAGES" else 4096
            os.cpu_count = lambda n=host_cpus: n
            self.assertEqual(machine.size(), given)

    def test_refusals(self) -> None:
        said = self.fake_qemu()
        text = self.dir / "text.img"
        text.write_text("hello")
        self.refused("does not exist", self.dir / "nothing.img")
        self.refused("not a disk image", text)
        self.refused("not a disk image", self.dir)
        locked = self.disk("locked.img")
        locked.chmod(0o400)
        if os.getuid() != 0:
            self.refused("cannot write", locked)
        self.assertFalse(said.exists())
        image = self.disk()
        self.fake_qemu(1, LOCKED)
        self.refused("in use", image)
        self.fake_qemu(1, "gtk initialization failed\n")
        self.refused("did not start: gtk initialization failed", image)
        self.no_qemu()
        self.refused("needs QEMU: sudo apt install", image)

    def cli(self, *args: str) -> tuple[int, str, str]:
        run = subprocess.run([sys.executable, "-m", "studio.cli", *args], cwd=ROOT,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=False)
        return run.returncode, run.stdout, run.stderr

    def test_command_line(self) -> None:
        image = self.disk("odd.disk", "vdi")
        said = self.fake_qemu()
        code, out, _ = self.cli("start", str(image), "-f", "vdi")
        self.assertEqual(code, 0)
        self.assertIn(str(image), out)
        self.assertIn("format=vdi", said.read_text())
        code, out, _ = self.cli("--json", "start", str(image), "-f", "vdi")
        self.assertEqual((code, json.loads(out)["event"]), (0, "started"))
        nothing = str(self.dir / "nothing.img")
        self.assertEqual(self.cli("start", nothing), (1, "", f"✗ {nothing} does not exist\n"))
        self.fake_qemu(1, LOCKED)
        code, out, err = self.cli("start", str(image), "-f", "vdi")
        self.assertEqual((code, out), (1, ""))
        self.assertIn("in use", err)
        self.assertNotIn("Traceback", err)
        self.no_qemu()
        code, _, err = self.cli("start", str(image), "-f", "vdi")
        self.assertEqual(code, 1)
        self.assertIn("needs QEMU", err)


if __name__ == "__main__":
    os.environ.setdefault("LC_ALL", "C")
    unittest.main()
