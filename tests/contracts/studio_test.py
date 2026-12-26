#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only
"""ISD Studio's engine without a Debian build: a small ext2 image stands in for
the edition's system, and a made-up ELF header for the kernel."""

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

from studio import bootdisk, catalog, engine, kernel  # noqa: E402

MISSING = engine.missing_tools("qcow2")


def fake_kernel(path: Path, machine: int = kernel.EM_X86_64, magic: bytes = kernel.MULTIBOOT_MAGIC,
                option: bytes = b"root=PARTUUID=") -> Path:
    head = bytearray(64)
    head[:5] = b"\x7fELF\x02"
    struct.pack_into("<H", head, 18, machine)
    path.write_bytes(bytes(head) + magic + bytes(100) + option + b"\0")
    return path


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


if __name__ == "__main__":
    os.environ.setdefault("LC_ALL", "C")
    unittest.main()
