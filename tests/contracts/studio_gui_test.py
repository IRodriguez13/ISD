#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only
"""ISD Studio's window, driven with clicks and keys on Qt's offscreen platform.
The engine is the real one; a small ext2 image stands in for Debian's system."""

from __future__ import annotations

import ast
import os
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path

os.environ["QT_QPA_PLATFORM"] = "offscreen"
CONFIG = tempfile.TemporaryDirectory()      # the choice of language, not the user's own
os.environ["XDG_CONFIG_HOME"] = CONFIG.name
sys.path[:0] = [str(Path(__file__).resolve().parents[2]), str(Path(__file__).resolve().parent)]

try:
    from PyQt6.QtCore import QPoint, Qt
    from PyQt6.QtTest import QTest
    from PyQt6.QtWidgets import QApplication, QLabel, QMessageBox, QPushButton, QRadioButton
except ImportError:
    try:
        from PyQt5.QtCore import QPoint, Qt
        from PyQt5.QtTest import QTest
        from PyQt5.QtWidgets import QApplication, QLabel, QMessageBox, QPushButton, QRadioButton
    except ImportError:
        print("SKIP: no PyQt")
        sys.exit(0)

from studio import ROOT, clipboard, engine, gui, kernel  # noqa: E402
from studio_test import (GRAB, HELLO, LOCKED, MISSING, REQUEST, TEXT, Case, fake_kernel,  # noqa: E402
                         guest_hears, guest_says)

LEFT = Qt.MouseButton.LeftButton
NO_CLIPBOARD = " Text cannot be copied to it or from it: that needs an X display."
app = QApplication([])


@unittest.skipIf(MISSING, "tools missing")
class Studio(Case):
    def setUp(self) -> None:
        super().setUp()
        self.out = self.dir / "out"
        self.out.mkdir()
        self.good = fake_kernel(self.dir / "good.bin")
        self.hold = threading.Event()
        self.hold.set()
        base = self.small_base()
        self.asked: list[str] = []

        def fake_base(maker, edition):
            maker._step("desktop")
            maker._run(["echo", f"building {edition.name}"])
            while not self.hold.wait(0.01):
                maker._step("desktop")      # raises when cancelled
            return base

        self.patch(engine.Engine, "_base", fake_base)
        self.patch(Path, "home", lambda: self.out)
        self.patch(gui.Window, "confirm_close", self.confirm)
        self.patch(gui.QMessageBox, "information", lambda *a: self.asked.append(a[-1]))
        self.answer = False
        self.window = gui.Window()
        self.window.show()
        self.addCleanup(self.close)

    def patch(self, where, name: str, value) -> None:
        old = where.__dict__.get(name)
        setattr(where, name, value)
        self.addCleanup(lambda: setattr(where, name, old) if old is not None else delattr(where, name))

    def confirm(self) -> bool:
        self.asked.append("close?")
        return self.answer

    def close(self) -> None:
        self.answer = True
        self.window.close()

    def until(self, done, what: str) -> None:
        for _ in range(6000):      # a minute: the disk may be busy
            app.processEvents()
            if done():
                return
            QTest.qWait(10)
        self.fail(f"never {what}: {self.window.step.text()}")

    def click(self, widget) -> None:
        self.assertTrue(widget.isVisible() and widget.isEnabled())
        QTest.mouseClick(widget, LEFT)

    def card(self, name: str):
        return next(c for c in self.window.cards.buttons() if c.edition.name == name)

    def use_kernel(self, path: Path | str) -> None:
        # A radio button takes clicks on its mark and its text only.
        QTest.mouseClick(self.window.custom, LEFT, pos=QPoint(8, self.window.custom.height() // 2))
        self.assertTrue(self.window.custom.isChecked())
        self.window.kernel_path.setText(str(path))

    def make(self) -> str:
        self.click(self.window.make)
        self.until(lambda: self.window.work is None, "finished")
        return self.window.step.text()

    def test_make(self) -> None:
        w = self.window
        self.assertFalse(w.warning.isVisible())
        self.assertFalse(w.show_folder.isVisible())
        self.click(self.card("lxqt-full"))
        self.assertIn("isd-lxqt-", w.output.text())
        self.use_kernel(self.good)
        self.assertTrue(w.warning.isVisible())
        w.format.setCurrentIndex(w.format.findData("qcow2"))
        out = Path(w.output.text())
        self.assertEqual(out.suffix, ".qcow2")
        self.assertIn(str(out), self.make())
        self.assertEqual(out.read_bytes()[:4], b"QFI\xfb")
        self.assertEqual([p.name for p in self.out.iterdir()], [out.name])
        self.assertTrue(w.show_folder.isVisible())
        self.assertIn("building lxqt-full", w.log.toPlainText())
        # Ready for another one, with a name of its own.
        self.assertTrue(w.make.isVisible() and w.settings.isEnabled())
        self.assertNotEqual(w.output.text(), str(out))
        self.assertIn(w.output.text(), self.make())
        self.assertEqual(len(list(self.out.iterdir())), 2)

    def launched(self) -> str:
        self.until(lambda: self.window.launching is None, "started")
        return self.window.step.text()

    def test_start(self) -> None:
        w = self.window
        self.assertFalse(w.start_made.isVisible())
        said = self.fake_qemu()
        self.use_kernel(self.good)
        out = Path(w.output.text())
        self.make()
        self.click(w.start_made)
        # One at a time, and the window goes on.
        self.assertFalse(w.start_made.isEnabled() or w.start_other.isEnabled() or w.make.isEnabled())
        self.assertIn(gui.tr("Starting {0}").format(out), w.step.text())
        self.assertIn(gui.tr("{0} is running").format(out), self.launched())
        self.assertIn(f"file={out},format=raw,if=virtio", said.read_text())
        self.assertTrue(w.start_made.isEnabled() and w.start_other.isEnabled() and w.make.isEnabled())
        # A machine that runs is not lost with the window: no question.
        self.assertTrue(w.close())
        self.assertEqual(self.asked, [])

    def test_start_another(self) -> None:
        w = self.window
        said = self.fake_qemu()
        old = self.disk("old.qcow2", "qcow2")
        chosen = [""]
        self.patch(gui.QFileDialog, "getOpenFileName", lambda *a: (chosen[0], ""))
        self.click(w.start_other)       # the dialog was cancelled
        self.assertIsNone(w.launching)
        chosen[0] = str(old)
        self.click(w.start_other)
        self.assertIn(str(old), self.launched())
        self.assertIn(f"file={old},format=qcow2,if=virtio", said.read_text())
        self.patch(gui.machine, "has_kvm", lambda: False)
        self.click(w.start_other)
        self.assertIn("KVM", self.launched())
        # The clipboard is a detail: without it the machine runs, and it says so.
        self.assertNotIn(gui.tr(NO_CLIPBOARD), w.step.text())
        self.patch(gui.machine.clipboard, "share", lambda: ([], None, clipboard.NO_DISPLAY))
        self.click(w.start_other)
        self.assertTrue(self.launched().endswith(gui.tr(NO_CLIPBOARD)))
        self.assertIn(gui.tr(NO_CLIPBOARD), gui.SPANISH.values() if gui.language == "es" else gui.SPANISH)
        # Not while an image is being made.
        self.use_kernel(self.good)
        self.hold.clear()
        self.click(w.make)
        self.assertFalse(w.start_other.isEnabled())
        self.click(w.cancel)
        self.until(lambda: w.work is None, "cancelled")
        self.assertTrue(w.start_other.isEnabled())

    def test_start_fails(self) -> None:
        w = self.window
        old = self.disk("old.img")
        self.patch(gui.QFileDialog, "getOpenFileName", lambda *a: (str(old), ""))
        for code, says, why in ((1, LOCKED, "{0} is in use: another machine has it"),
                                (1, "gtk initialization failed", "QEMU did not start: {0}")):
            self.fake_qemu(code, says)
            self.click(w.start_other)
            self.assertEqual(self.launched(), gui.tr(why).format(old if says == LOCKED else says))
        self.no_qemu()
        self.click(w.start_other)
        self.assertIn("apt install qemu-system-x86", self.launched())
        old.unlink()
        self.click(w.start_other)
        self.assertEqual(self.launched(), gui.tr("{0} does not exist").format(old))
        self.assertTrue(w.start_other.isEnabled() and w.make.isEnabled())

    def test_close_while_starting(self) -> None:
        w = self.window
        started = threading.Event()
        self.patch(gui.machine, "start", lambda image: (self.hold.wait(), started.set(), {
            "event": "started", "image": str(image), "format": "raw", "kvm": True, "clipboard": True})[-1])
        self.hold.clear()
        w.launch(self.disk())
        threading.Timer(0.2, self.hold.set).start()
        self.assertTrue(w.close())
        self.assertTrue(started.is_set())       # not left half done

    def test_not_offered(self) -> None:
        QTest.mouseClick(self.card("gnome"), LEFT)
        self.assertFalse(self.card("gnome").isChecked())
        self.assertFalse(self.window.stable.isEnabled())
        self.assertEqual(sum(c.isChecked() for c in self.window.cards.buttons()), 1)

    def test_busy_and_cancel(self) -> None:
        w = self.window
        self.use_kernel(self.good)
        w.output.selectAll()
        QTest.keyClicks(w.output, str(self.out / "mine.img"))
        self.hold.clear()
        self.click(w.make)
        self.until(lambda: "building" in w.log.toPlainText(), "started")
        self.assertFalse(w.settings.isEnabled())
        self.assertFalse(any(c.isEnabled() for c in w.cards.buttons()))
        self.assertFalse(w.make.isVisible())
        self.click(w.cancel)
        self.until(lambda: w.work is None, "cancelled")
        self.assertEqual(w.step.text(), gui.tr("Cancelled."))
        self.assertEqual(list(self.out.iterdir()), [])
        # The name the user gave stays, and the window works again.
        self.assertEqual(w.output.text(), str(self.out / "mine.img"))
        self.hold.set()
        self.make()
        self.assertEqual([p.name for p in self.out.iterdir()], ["mine.img"])

    def test_close(self) -> None:
        w = self.window
        self.use_kernel(self.good)
        self.hold.clear()
        self.click(w.make)
        self.until(lambda: "building" in w.log.toPlainText(), "started")
        self.assertFalse(w.close())
        self.assertTrue(w.isVisible() and w.work is not None)
        self.answer = True
        self.assertTrue(w.close())
        self.assertEqual(len(self.asked), 2)
        self.assertEqual(list(self.out.iterdir()), [])

    def test_refusals(self) -> None:
        w = self.window
        self.use_kernel("")
        for path, why in (("", "Choose a kernel first."), (self.dir / "nothing", "{0} does not exist"),
                          (fake_kernel(self.dir / "old", option=b""),
                           "{0} cannot find its disk by PARTUUID: it is older than these images")):
            w.kernel_path.setText(str(path))
            shown = self.make()
            self.assertIn(gui.tr(why).format(path), shown)
        self.use_kernel(self.good)
        locked = self.dir / "locked"
        locked.mkdir(mode=0o500)
        (self.out / "old.img").write_text("x")
        for path, why in (("", "Choose where to save the image."),
                          (self.out, "{0} is a folder: give the image a name"),
                          (self.dir / "no/a.img", "the folder {0} does not exist"),
                          (locked / "a.img", "you cannot write in {0}"),
                          (self.out / "old", "{0} exists already. Choose another name.")):
            w.output.selectAll()
            QTest.keyClick(w.output, Qt.Key.Key_Delete)
            QTest.keyClicks(w.output, str(path))
            self.click(w.make)
            self.assertIsNone(w.work, why)
            self.assertIn(gui.tr(why).split("{0}")[-1], w.step.text())
        self.assertEqual((self.out / "old.img").read_text(), "x")
        self.patch(gui.engine, "missing_tools", lambda *args: [("mmdebstrap", "mmdebstrap")])
        self.click(w.make)
        self.assertIsNone(w.work)
        self.assertIn("apt install mmdebstrap", self.asked[-1])

    def test_no_room(self) -> None:
        self.use_kernel(self.good)
        full = engine.shutil.disk_usage(self.out)._replace(free=0)
        self.patch(engine.shutil, "disk_usage", lambda path: full)
        self.assertIn(gui.tr("{0} has no room for the image: it needs {1} GB free").format(self.out, 1),
                      self.make())
        self.assertEqual(list(self.out.iterdir()), [])

    def test_fits(self) -> None:
        room = self.window.screen().availableGeometry()
        self.assertLessEqual(self.window.height(), room.height())
        self.assertLessEqual(self.window.width(), room.width())
        for width in (700, 1000, 1500):
            self.window.resize(width, 700)
            app.processEvents()
            self.assertEqual(self.window.area.horizontalScrollBar().maximum(), 0, width)
        self.assertGreater(self.window.columns, 3)

    def test_choice_is_seen(self) -> None:
        for name in ("mate-full", "none"):
            self.window.area.ensureWidgetVisible(self.card(name))
            self.click(self.card(name))
            self.assertIn(self.card(name).edition.title, self.window.system.text())
            color = self.window.palette().highlight().color()
            for card in self.window.cards.buttons():
                framed = card.grab().toImage().pixelColor(1, card.height() // 2) == color
                self.assertEqual(framed, card.edition.name == name)

    def shown(self) -> list[str]:
        w = self.window
        texts = [x.text() for kind in (QLabel, QPushButton, QRadioButton) for x in w.findChildren(kind)]
        return [t for t in texts + [w.format.itemText(i) for i in range(w.format.count())] if t]

    def test_language(self) -> None:
        w = self.window
        self.addCleanup(lambda: setattr(gui, "language", "en"))
        self.use_kernel(self.good)
        self.hold.clear()
        self.click(w.make)
        self.until(lambda: "building" in w.log.toPlainText(), "started")
        english = self.shown()
        self.assertIn("Choose your system", english)
        w.language.setFocus()
        QTest.keyClick(w.language, Qt.Key.Key_Down)      # as a user picks it, in the middle of a build
        self.assertEqual(w.language.currentText(), "Español")
        spanish = self.shown()
        self.assertEqual(w.step.text(), gui.SPANISH[gui.STEPS["desktop"]] + "…")
        self.assertIn("Elegí tu sistema", spanish)
        # Nothing that has a translation stays in English.
        same = {t for t, s in gui.SPANISH.items() if t == s}
        self.assertEqual({t for t in spanish if t in gui.SPANISH} - same, set())
        self.assertEqual(gui.first_language(), "es")
        QTest.keyClick(w.language, Qt.Key.Key_Up)
        self.assertEqual(self.shown(), english)
        self.assertEqual(gui.first_language(), "en")
        self.click(w.cancel)
        self.until(lambda: w.work is None, "cancelled")
        QTest.keyClick(w.language, Qt.Key.Key_Down)
        self.assertEqual(w.step.text(), "Cancelado.")

    def test_every_text_is_translated(self) -> None:
        said = set(gui.STEPS.values()) | {text for _, text in gui.FORMATS}
        said |= {c.edition.summary for c in self.window.cards.buttons()}
        for name, calls in (("gui", {"tr"}), ("engine", {"EngineError"}), ("kernel", {"KernelError"}),
                            ("machine", {"EngineError"})):
            calls = calls | ({"say", "label", "button", "status"} if name == "gui" else set())
            for node in ast.walk(ast.parse((ROOT / "studio" / f"{name}.py").read_text())):
                if isinstance(node, ast.Call) and (
                        getattr(node.func, "id", "") or getattr(node.func, "attr", "")) in calls:
                    for arg in node.args[:2]:
                        said |= self.texts(arg)
        said -= {"", "{0}"}
        self.assertGreater(len(said), 50)
        self.assertEqual({t for t in said if t not in gui.SPANISH}, set())
        for text, spanish in gui.SPANISH.items():
            self.assertEqual([f"{{{i}}}" in text for i in range(3)], [f"{{{i}}}" in spanish for i in range(3)])

    def texts(self, node: ast.AST) -> set[str]:
        if isinstance(node, ast.Constant):
            return {node.value} if isinstance(node.value, str) else set()
        if isinstance(node, ast.IfExp):
            return self.texts(node.body) | self.texts(node.orelse)
        if isinstance(node, ast.BinOp):
            return {node.left.value + kernel.IN_ISO}
        return set()


class Bridge(unittest.TestCase):
    """studio/clipboard.py on Qt's clipboard, with this test as the guest's agent."""

    def setUp(self) -> None:
        self.guest, host = socket.socketpair()
        self.addCleanup(self.guest.close)
        self.addCleanup(host.close)
        self.guest.settimeout(10)
        self.ended = False
        self.host = app.clipboard()
        self.host.clear()
        self.bridge = clipboard.Bridge(host, self.host, lambda: setattr(self, "ended", True))

    def hears(self, *kinds: int) -> bytes:
        """Wait for messages of @kinds; return the body of the last one."""
        data = b""
        self.guest.setblocking(False)
        for _ in range(200):
            app.processEvents()
            try:
                data += self.guest.recv(1 << 20)
            except BlockingIOError:
                QTest.qWait(5)
            try:
                heard = guest_hears(data)
            except (AssertionError, struct.error):      # half a message
                continue
            if len(heard) >= len(kinds):
                self.assertEqual([kind for kind, _ in heard], list(kinds))
                return heard[-1][1]
        self.fail(f"the guest did not hear {kinds}")

    def test_both_ways(self) -> None:
        self.guest.sendall(HELLO)
        self.hears(6, 14)
        self.guest.sendall(GRAB)
        self.hears(8)
        self.guest.sendall(guest_says(4, struct.pack("<II", 0, 1) + TEXT.encode()))
        for _ in range(200):
            if self.host.text() == TEXT:
                break
            QTest.qWait(5)
        self.assertEqual(self.host.text(), TEXT)
        # More than a socket holds, and the guest takes its time.
        big = TEXT * 20000
        self.guest.sendall(REQUEST)
        self.assertEqual(self.hears(4)[8:].decode(), TEXT)
        self.bridge.agent.text = lambda: big
        self.guest.sendall(REQUEST)
        self.assertEqual(self.hears(4)[8:].decode(), big)

    def test_ends_with_the_machine(self) -> None:
        self.guest.close()
        for _ in range(200):
            if self.ended:
                break
            QTest.qWait(5)
        self.assertTrue(self.ended)


if __name__ == "__main__":
    unittest.main()
