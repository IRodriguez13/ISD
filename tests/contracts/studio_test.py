#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only
"""ISD Studio's engine without a Debian build: a small ext2 image stands in for
the edition's system, a made-up ELF header for the kernel, and a script for
QEMU."""

from __future__ import annotations

import json
import os
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
os.environ["QT_QPA_PLATFORM"] = "offscreen"     # never the clipboard of who runs this

from studio import ROOT, bootdisk, catalog, clipboard, engine, kernel, machine  # noqa: E402

shutil_which = shutil.which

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
fd=$(sed -n 's/^socket,id=clipboard,fd=//p' "$0.argv")
[ -z "$fd" ] || [ -S "/proc/$$/fd/$fd" ] || echo "fd $fd is not a socket" >> "$0.argv"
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

    def test_missing_tools(self) -> None:
        """A missing dependency is named, with the package, before any work."""
        real = engine.which
        self.addCleanup(lambda: setattr(engine, "which", real))

        def hide(*gone: str):
            engine.which = lambda tool: None if tool in gone else real(tool)

        hide("mmdebstrap", "unshare")
        with self.assertRaises(engine.EngineError) as caught:
            self.create("none", str(self.dir / "kernel"))
        self.assertIn("mmdebstrap", str(caught.exception))
        self.assertIn("unshare", str(caught.exception))
        self.assertIn("sudo apt install mmdebstrap util-linux", str(caught.exception))
        self.assertEqual(list(self.dir.glob("out/*")), [])

        hide("qemu-img")
        with self.assertRaisesRegex(engine.EngineError, "qemu-img"):
            engine.check_dependencies("qcow2", str(self.dir / "kernel"))
        engine.check_dependencies("raw", str(fake_kernel(self.dir / "kernel")))

        iso = self.dir / "kernel.iso"
        iso.write_bytes(bytes(0x8001) + b"CD001")
        hide("xorriso")
        with self.assertRaisesRegex(engine.EngineError, "xorriso"):
            engine.check_dependencies("raw", str(iso))

        hide()
        namespaces = engine.user_namespaces
        self.addCleanup(lambda: setattr(engine, "user_namespaces", namespaces))
        engine.user_namespaces = lambda: False
        with self.assertRaisesRegex(engine.EngineError, "user namespaces"):
            self.create("none", str(self.dir / "kernel"))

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
        self.assertEqual(self.after(argv, "-device")[:2], ["virtio-tablet-pci", "rtl8139,netdev=net0"])

    @unittest.skipIf(clipboard.QGuiApplication is None, "no PyQt")
    def test_clipboard(self) -> None:
        argv = self.start(self.disk())
        self.assertEqual(self.after(argv, "-device")[2:], [
            "virtio-serial-pci", "virtserialport,chardev=clipboard,name=com.redhat.spice.0"])
        self.assertRegex(self.after(argv, "-chardev")[0], r"^socket,id=clipboard,fd=\d+$")
        self.assertRegex(argv[-1], "^virtserialport")   # QEMU got the socket
        self.assertTrue(machine.start(self.disk())["clipboard"])

    def test_no_clipboard(self) -> None:
        # No X display: the machine starts all the same, and the user is told once.
        said = self.fake_qemu()
        display = {name: os.environ.pop(name, None) for name in ("DISPLAY", "QT_QPA_PLATFORM")}
        self.addCleanup(lambda: os.environ.update({n: v for n, v in display.items() if v is not None}))
        image = self.disk()
        event = machine.start(image)
        self.assertFalse(event["clipboard"])
        self.assertNotIn("-chardev", said.read_text())
        code, out, err = self.cli("start", str(image))
        self.assertEqual((code, err.count("text cannot be copied")), (0, 1))
        self.assertIn("is running", out)
        self.assertIn(event["why_no_clipboard"], err)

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

    def test_qemu_script(self) -> None:
        """The image starts with QEMU alone, and says so when QEMU is not there."""
        script = ROOT / "scripts" / "run-qemu-image.sh"
        image = self.disk("my disk,x.img")
        said = self.fake_qemu()
        run = subprocess.run([str(script), str(image)], stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE, text=True, check=False)
        self.assertEqual(run.returncode, 0, run.stderr)
        argv = said.read_text()
        self.assertIn(f"file={str(image).replace(',', ',,')},format=raw,if=virtio", argv)
        self.assertIn("-display\ngtk\n", argv)
        bare = self.dir / "no-qemu"
        bare.mkdir()
        for tool in ("bash", "dirname", "basename", "uname", "nproc", "awk"):
            (bare / tool).symlink_to(shutil_which(tool))
        run = subprocess.run([str(script), str(image)], stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE, text=True, check=False,
                             env={**os.environ, "PATH": str(bare)})
        self.assertEqual(run.returncode, 1)
        self.assertIn("sudo apt install qemu-system-x86", run.stderr)
        self.assertNotIn("Traceback", run.stderr)


def guest_says(kind: int, body: bytes, chunk: int = 2048) -> bytes:
    """A message as spice-vdagentd sends it."""
    data = struct.pack("<IIQI", 1, kind, 0, len(body)) + body
    parts = [data[at:at + chunk] for at in range(0, len(data), chunk)]
    return b"".join(struct.pack("<II", 1, len(part)) + part for part in parts)


def guest_hears(data: bytes) -> list[tuple[int, bytes]]:
    """The (type, body) of each message in @data."""
    stream, messages = b"", []
    while data:
        port, size = struct.unpack_from("<II", data)
        assert port == 1 and size <= 2048 and len(data) >= 8 + size
        stream, data = stream + data[8:8 + size], data[8 + size:]
    while stream:
        protocol, kind, _, size = struct.unpack_from("<IIQI", stream)
        assert protocol == 1 and len(stream) >= 20 + size
        messages.append((kind, stream[20:20 + size]))
        stream = stream[20 + size:]
    return messages


# As spice-vdagentd says them: capabilities (it asks for ours), then of the
# clipboard, not the middle button's selection, the word 1 for UTF-8 text.
HELLO = guest_says(6, struct.pack("<II", 1, 0x387ff))
GRAB, REQUEST = guest_says(7, struct.pack("<III", 0, 9, 1)), guest_says(8, struct.pack("<II", 0, 1))
TEXT = "año, pingüino, €\nsegunda línea\n\tテ 🐧\n"


class Clipboard(unittest.TestCase):
    """The host's end of spice-vdagent's protocol, with no Qt and no machine."""

    def setUp(self) -> None:
        self.sent, self.copied, self.host = bytearray(), [], ""
        self.agent = clipboard.Agent(self.sent.extend, lambda: self.host, self.copied.append)

    def heard(self) -> list[tuple[int, bytes]]:
        data = bytes(self.sent)
        self.sent.clear()
        return guest_hears(data)

    def test_guest_copies(self) -> None:
        self.agent.feed(HELLO)
        self.assertEqual(self.heard(), [(6, struct.pack("<II", 0, 0x60)), (14, struct.pack("<i", 16 << 20))])
        for text in (TEXT, TEXT * 5000):
            self.agent.feed(GRAB)
            self.assertEqual(self.heard(), [(8, struct.pack("<II", 0, 1))])
            data = guest_says(4, struct.pack("<II", 0, 1) + text.encode())
            for at in range(0, len(data), 777):         # however the bytes come
                self.agent.feed(data[at:at + 777])
            self.assertEqual(self.copied.pop(), text)
        for byte in GRAB:
            self.agent.feed(bytes([byte]))
        self.assertEqual(len(self.heard()), 1)
        # The host copied something meanwhile: that is the newer one.
        self.agent.host_copied(True)
        self.agent.feed(guest_says(4, struct.pack("<II", 0, 1) + b"old"))
        self.assertEqual(self.copied, [])

    def test_host_copies(self) -> None:
        # Copied before the guest's session was up: it is told when it comes.
        self.host = TEXT
        self.agent.host_copied(True)
        self.assertEqual(self.heard(), [])
        self.agent.feed(HELLO)
        self.assertEqual(self.heard()[2:], [(7, struct.pack("<II", 0, 1))])
        for self.host in (TEXT, TEXT * 5000):
            self.agent.host_copied(True)
            self.agent.feed(REQUEST)
            self.assertEqual(self.heard(), [(7, struct.pack("<II", 0, 1)),
                                            (4, struct.pack("<II", 0, 1) + self.host.encode())])
        self.agent.host_copied(False)       # a picture: nothing for the guest
        self.assertEqual(self.heard(), [(9, struct.pack("<I", 0))])

    def test_not_text(self) -> None:
        self.agent.feed(HELLO)
        self.heard()
        for silent in (guest_says(7, struct.pack("<II", 1, 1)),     # the middle button's selection
                       guest_says(7, struct.pack("<II", 0, 2)),     # a picture
                       guest_says(4, struct.pack("<II", 0, 1) + b"nobody asked"),
                       guest_says(7, b""), guest_says(1, bytes(13))):
            self.agent.feed(silent)
            self.assertEqual((self.heard(), self.copied), ([], []))
        # A request always has an answer: the guest's program waits for it.
        for asked in (guest_says(8, struct.pack("<II", 0, 2)), REQUEST):
            self.agent.feed(asked)
            self.assertEqual(self.heard(), [(4, struct.pack("<II", 0, 0))])

    def test_garbage(self) -> None:
        for bad in (struct.pack("<II", 1, 1 << 31), guest_says(4, b"")[:-4] + struct.pack("<I", 1 << 31)):
            with self.assertRaises(ValueError):
                self.agent.feed(bad)
            self.setUp()

    @unittest.skipIf(clipboard.QGuiApplication is None, "no PyQt")
    def test_bridge_process(self) -> None:
        arguments, end, why = clipboard.share()
        self.assertEqual((len(arguments), why), (6, ""))
        with end:
            end.settimeout(30)
            end.sendall(HELLO)
            self.assertEqual(guest_hears(end.recv(4096))[0][0], 6)
            end.shutdown(socket.SHUT_WR)        # the machine is gone: so is the bridge
            while end.recv(4096):
                pass


if __name__ == "__main__":
    os.environ.setdefault("LC_ALL", "C")
    unittest.main()
