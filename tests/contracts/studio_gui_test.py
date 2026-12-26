#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only
"""ISD Studio's window, driven with clicks and keys on Qt's offscreen platform.
The engine is the real one; a small ext2 image stands in for Debian's system."""

from __future__ import annotations

import ast
import os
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

from studio import ROOT, engine, gui, kernel  # noqa: E402
from studio_test import MISSING, Case, fake_kernel  # noqa: E402

LEFT = Qt.MouseButton.LeftButton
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
        self.patch(gui.engine, "missing_tools", lambda fmt: [("mmdebstrap", "mmdebstrap")])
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
        for name, calls in (("gui", {"tr"}), ("engine", {"EngineError"}), ("kernel", {"KernelError"})):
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


if __name__ == "__main__":
    unittest.main()
