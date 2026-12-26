#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only
"""ISD Studio: pick an edition by its picture, get a bootable disk image.

It shows; studio/engine.py does the work, as for the command line.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

try:
    from PyQt6.QtCore import QLocale, QSize, Qt, QThread, QUrl, pyqtSignal
    from PyQt6.QtGui import QDesktopServices, QPainter, QPen, QPixmap
    from PyQt6.QtWidgets import (QApplication, QButtonGroup, QComboBox, QFileDialog, QFormLayout,
                                 QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QMessageBox,
                                 QPlainTextEdit, QProgressBar, QPushButton, QRadioButton,
                                 QScrollArea, QVBoxLayout, QWidget)
except ImportError:
    try:
        from PyQt5.QtCore import QLocale, QSize, Qt, QThread, QUrl, pyqtSignal
        from PyQt5.QtGui import QDesktopServices, QPainter, QPen, QPixmap
        from PyQt5.QtWidgets import (QApplication, QButtonGroup, QComboBox, QFileDialog, QFormLayout,
                                     QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QMessageBox,
                                     QPlainTextEdit, QProgressBar, QPushButton, QRadioButton,
                                     QScrollArea, QVBoxLayout, QWidget)
    except ImportError:
        sys.exit("✗ ISD Studio needs PyQt6 or PyQt5 (Debian, Ubuntu: apt install python3-pyqt6)")

from . import catalog, engine, kernel

PICTURE_W, PICTURE_H = 272, 170
COLUMNS = 3                 # as the window opens; then what fits
SELECTED = 3                # width of the frame of the chosen card
LOG_LINES = 5000

FORMATS = (("raw", "Raw disk: QEMU"), ("qcow2", "qcow2: QEMU, takes less room"),
           ("vdi", "VDI: VirtualBox"), ("vmdk", "VMDK: VMware"))

STEPS = {
    "index": "Reading Debian's package index",
    "base-get": "Downloading the base system",
    "base-install": "Installing the base system",
    "desktop": "Downloading and installing the desktop",
    "pack": "Packing the system",
    "filesystem": "Writing its filesystem",
    "kernel-get": "Downloading the kernel",
    "kernel-build": "Building the kernel",
    "kernel-check": "Checking the kernel",
    "compose": "Making the disk image",
    "convert": "Converting the image",
}

SPANISH = {
    "Choose your system": "Elegí tu sistema",
    "You get one disk image, ready to start, with everything the picture shows. "
    "Its first start asks you for a user name and a password.":
        "Te da una imagen de disco lista para arrancar, con todo lo que muestra la foto. "
        "El primer arranque te pide un usuario y una contraseña.",
    "Available": "Disponible",
    "Coming later": "Próximamente",
    "No picture yet": "Todavía sin foto",
    "System": "Sistema",
    "Architecture": "Arquitectura",
    "Kernel": "Kernel",
    "Format": "Formato",
    "Save as": "Guardar en",
    "Browse…": "Buscar…",
    "Stable": "Estable",
    "tested with these images; the first one is not out yet":
        "probado con estas imágenes; todavía no salió el primero",
    "Development": "Desarrollo",
    "the newest IR0; built here if it is not yet": "el IR0 más nuevo; se compila acá si hace falta",
    "Custom": "Personalizado",
    "a kernel of yours: its ISO or its .bin": "un kernel tuyo: su ISO o su .bin",
    "Only the stable kernels are tested with these images. Yours may not start this system, "
    "or not all of it may work.":
        "Sólo los kernels estables se prueban con estas imágenes. El tuyo puede no arrancar "
        "este sistema, o puede que no todo funcione.",
    "Raw disk: QEMU": "Disco crudo: QEMU",
    "qcow2: QEMU, takes less room": "qcow2: QEMU, ocupa menos",
    "VDI: VirtualBox": "VDI: VirtualBox",
    "VMDK: VMware": "VMDK: VMware",
    "Make the image": "Crear la imagen",
    "Cancel": "Cancelar",
    "Details": "Detalles",
    "Show in folder": "Ver en la carpeta",
    "Ready: {0}": "Lista: {0}",
    "Cancelled.": "Cancelado.",
    "It failed: {0}": "Falló: {0}",
    "Choose a kernel first.": "Primero elegí un kernel.",
    "Choose where to save the image.": "Elegí dónde guardar la imagen.",
    "Stop making the image?": "¿Dejar de crear la imagen?",
    "It is not finished: closing the window throws away what is done.":
        "No está terminada: si cerrás la ventana se pierde lo hecho.",
    "{0} exists already. Choose another name.": "{0} ya existe. Elegí otro nombre.",
    "{0} is a folder: give the image a name": "{0} es una carpeta: poné un nombre para la imagen",
    "the folder {0} does not exist": "la carpeta {0} no existe",
    "you cannot write in {0}": "no podés escribir en {0}",
    "{0} has no room for the image: it needs {1} GB free":
        "en {0} no hay lugar para la imagen: hacen falta {1} GB libres",
    "{0} is not available yet": "{0} todavía no está disponible",
    "there is no stable IR0 kernel yet: use the development one":
        "todavía no hay un kernel estable de IR0: usá el de desarrollo",
    "missing: {0}": "faltan: {0}",
    "{0} failed ({1})": "{0} falló ({1}); los detalles dicen por qué",
    "{0} does not exist": "{0} no existe",
    "{0} is not a kernel: it is neither an ELF file nor an ISO with one":
        "{0} no es un kernel: no es un archivo ELF ni una ISO que tenga uno",
    "{0} is a kernel for another architecture": "{0} es un kernel para otra arquitectura",
    "{0} has no Multiboot header: GRUB cannot start it":
        "{0} no tiene cabecera Multiboot: GRUB no puede arrancarlo",
    "{0} cannot find its disk by PARTUUID: it is older than these images":
        "{0} no sabe encontrar su disco por PARTUUID: es más viejo que estas imágenes",
    "reading {0} needs xorriso": "para leer {0} hace falta xorriso",
    "{0} is an ISO without /boot/kernel-x64.bin": "{0} es una ISO sin /boot/kernel-x64.bin",
    "Missing tools": "Faltan herramientas",
    "This computer lacks what makes the images. Install it with:\n\n{0}":
        "A esta computadora le falta lo que arma las imágenes. Instalalo con:\n\n{0}",
    "Kernels": "Kernels",
    "Reading Debian's package index": "Leyendo el índice de paquetes de Debian",
    "Downloading the base system": "Descargando el sistema base",
    "Installing the base system": "Instalando el sistema base",
    "Downloading and installing the desktop": "Descargando e instalando el escritorio",
    "Packing the system": "Empaquetando el sistema",
    "Writing its filesystem": "Escribiendo su sistema de archivos",
    "Downloading the kernel": "Descargando el kernel",
    "Building the kernel": "Compilando el kernel",
    "Checking the kernel": "Revisando el kernel",
    "Making the disk image": "Creando la imagen de disco",
    "Converting the image": "Convirtiendo la imagen",
    "Light, traditional, easy to adapt.": "Liviano, tradicional y fácil de adaptar.",
    "The classic GNOME 2 desktop, kept up to date.": "El GNOME 2 clásico, mantenido al día.",
    "Light, made with Qt.": "Liviano, hecho con Qt.",
    "The one that asks for the least memory.": "El que menos memoria pide.",
    "No desktop: a console, for servers and tests.": "Sin escritorio: una consola, para servidores y pruebas.",
    "Modern, all of one piece.": "Moderno e integrado.",
}
IN_SPANISH = QLocale().name().startswith("es")


def tr(text: str, *args: object) -> str:
    text = SPANISH.get(text, text) if IN_SPANISH else text
    return text.format(*args) if args else text


def larger(label: QLabel, points: int) -> QLabel:
    font = label.font()
    font.setPointSize(font.pointSize() + points)
    label.setFont(font)
    return label


class Work(QThread):
    """The engine in a thread of its own; its events come out as signals."""

    reported = pyqtSignal(dict)     # not "event": that is a method of QObject
    failed = pyqtSignal(str)        # why, in the user's language
    cancelled = pyqtSignal()

    def __init__(self, parent: QWidget, *args: object) -> None:
        super().__init__(parent)
        self.args = args
        self.engine = engine.Engine(self.reported.emit)

    def run(self) -> None:
        try:
            self.engine.create(*self.args)
        except engine.Cancelled:
            self.cancelled.emit()
        except engine.EngineError as e:
            self.failed.emit(tr(e.text, *e.values))
        except Exception as e:  # noqa: BLE001 - whatever it is, the window says it
            self.failed.emit(str(e))


class Card(QPushButton):
    """One edition: its picture, its name and what it is."""

    def __init__(self, edition: catalog.Edition, parent: QWidget) -> None:
        super().__init__(parent)
        self.edition = edition
        self.setCheckable(True)
        self.setEnabled(edition.available)
        self.setAccessibleName(edition.title)
        self.setAccessibleDescription(tr(edition.summary))

        picture = QLabel()
        picture.setFixedSize(PICTURE_W, PICTURE_H)
        picture.setAlignment(Qt.AlignmentFlag.AlignCenter)
        if edition.picture:
            picture.setPixmap(QPixmap(str(edition.picture)).scaled(
                PICTURE_W, PICTURE_H, Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation))
        else:
            picture.setText(tr("No picture yet") if edition.available else "")
        summary = QLabel(tr(edition.summary))
        summary.setWordWrap(True)
        layout = QVBoxLayout(self)
        layout.addWidget(picture)
        layout.addWidget(larger(QLabel(edition.title), 4))
        layout.addWidget(summary)
        layout.addWidget(QLabel(tr("Available" if edition.available else "Coming later")))
        for i in range(layout.count()):
            # A click anywhere is a click on the card.
            layout.itemAt(i).widget().setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setFixedSize(layout.sizeHint().expandedTo(self.minimumSize()))

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt's name
        super().paintEvent(event)
        if self.isChecked():
            painter = QPainter(self)
            painter.setPen(QPen(self.palette().highlight(), SELECTED))
            painter.drawRect(self.rect().adjusted(1, 1, -SELECTED + 1, -SELECTED + 1))


class Window(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("ISD Studio")
        self.work: Work | None = None
        self.made: Path | None = None
        self.named = False      # the user chose the file's name

        about = QLabel(tr("You get one disk image, ready to start, with everything the picture shows. "
                          "Its first start asks you for a user name and a password."))
        about.setWordWrap(True)
        layout = QVBoxLayout(self)
        layout.addWidget(larger(QLabel(tr("Choose your system")), 8))
        layout.addWidget(about)
        layout.addWidget(self._catalog(), 1)
        layout.addWidget(self._settings())
        layout.addLayout(self._job())
        self.log = QPlainTextEdit(readOnly=True)
        self.log.setMaximumBlockCount(LOG_LINES)
        self.log.setMinimumHeight(160)
        self.details.toggled.connect(self.log.setVisible)
        self.log.hide()
        layout.addWidget(self.log)
        room = self.screen().availableGeometry().size()
        self.resize(QSize(COLUMNS * (PICTURE_W + 40) + 60, 900).boundedTo(room))
        self.cards.buttons()[0].setChecked(True)
        self.refresh()

    def _catalog(self) -> QWidget:
        self.cards = QButtonGroup(self)
        self.grid = QGridLayout()
        self.grid.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        self.columns = 0
        inner = QWidget()
        for edition in catalog.editions():
            self.cards.addButton(Card(edition, inner))
        self.cards.buttonToggled.connect(lambda *_: self.refresh())
        inner.setLayout(self.grid)
        self.area = area = QScrollArea()
        area.setWidget(inner)
        area.setWidgetResizable(True)
        area.setFrameShape(QFrame.Shape.NoFrame)
        self.arrange(COLUMNS)
        return area

    def arrange(self, columns: int) -> None:
        """The cards in as many @columns, in the catalog's order."""
        if columns == self.columns:
            return
        self.columns = columns
        for i, card in enumerate(self.cards.buttons()):
            self.grid.addWidget(card, i // columns, i % columns)

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt's name
        super().resizeEvent(event)
        margins = self.grid.contentsMargins()
        # The bar's room counts always, or it could come and go with the columns.
        room = (self.area.width() - self.area.verticalScrollBar().sizeHint().width()
                - margins.left() - margins.right() + self.grid.horizontalSpacing())
        card = max(c.width() for c in self.cards.buttons()) + self.grid.horizontalSpacing()
        self.arrange(max(1, room // card))

    def _settings(self) -> QWidget:
        self.stable = QRadioButton(tr("Stable") + ": " + tr(
            "tested with these images; the first one is not out yet"))
        self.stable.setEnabled(False)
        self.development = QRadioButton(tr("Development") + ": " + tr(
            "the newest IR0; built here if it is not yet"))
        self.development.setChecked(True)
        self.custom = QRadioButton(tr("Custom") + ": " + tr("a kernel of yours: its ISO or its .bin"))
        self.kernel_path = QLineEdit()
        self.kernel_path.setAccessibleName(tr("Kernel"))
        self.kernel_browse = QPushButton(tr("Browse…"))
        self.kernel_browse.clicked.connect(self.browse_kernel)
        self.warning = QLabel(tr("Only the stable kernels are tested with these images. Yours may not "
                                 "start this system, or not all of it may work."))
        self.warning.setWordWrap(True)
        self.custom.toggled.connect(lambda *_: self.refresh())
        kernels = QVBoxLayout()
        for button in (self.stable, self.development, self.custom):
            kernels.addWidget(button)
        row = QHBoxLayout()
        row.addWidget(self.kernel_path, 1)
        row.addWidget(self.kernel_browse)
        kernels.addLayout(row)
        kernels.addWidget(self.warning)

        self.format = QComboBox()
        for name, text in FORMATS:
            self.format.addItem(tr(text), name)
        self.format.currentIndexChanged.connect(self.format_changed)
        self.output = QLineEdit()
        self.output.textEdited.connect(self.name_edited)
        self.output_browse = QPushButton(tr("Browse…"))
        self.output_browse.clicked.connect(self.browse_output)
        out = QHBoxLayout()
        out.addWidget(self.output, 1)
        out.addWidget(self.output_browse)

        self.settings = QFrame()
        form = QFormLayout(self.settings)
        self.system = QLabel()
        form.addRow(tr("System"), self.system)
        form.addRow(tr("Architecture"), QLabel(engine.ARCH.replace("_", "-")))
        form.addRow(tr("Kernel"), kernels)
        form.addRow(tr("Format"), self.format)
        form.addRow(tr("Save as"), out)
        return self.settings

    def _job(self) -> QHBoxLayout:
        self.step = QLabel()
        self.step.setWordWrap(True)
        self.step.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        self.show_folder = QPushButton(tr("Show in folder"))
        self.show_folder.clicked.connect(lambda: QDesktopServices.openUrl(
            QUrl.fromLocalFile(str(self.made.parent))))
        self.details = QPushButton(tr("Details"))
        self.details.setCheckable(True)
        self.cancel = QPushButton(tr("Cancel"))
        self.cancel.clicked.connect(self.stop)
        self.make = QPushButton(tr("Make the image"))
        self.make.setDefault(True)
        self.make.clicked.connect(self.start)
        row = QHBoxLayout()
        row.addWidget(self.step, 2)
        row.addWidget(self.bar, 1)
        for button in (self.show_folder, self.details, self.cancel, self.make):
            row.addWidget(button)
        return row

    def edition(self) -> catalog.Edition:
        return self.cards.checkedButton().edition

    def refresh(self) -> None:
        busy, custom = self.work is not None, self.custom.isChecked()
        self.system.setText(f"Debian, {self.edition().title}")
        for card in self.cards.buttons():
            card.setEnabled(card.edition.available and not busy)
        self.settings.setEnabled(not busy)
        for widget in (self.kernel_path, self.kernel_browse, self.warning):
            widget.setVisible(custom)
        self.bar.setVisible(busy)
        self.cancel.setVisible(busy)
        self.make.setVisible(not busy)
        self.show_folder.setVisible(not busy and self.made is not None)
        self.details.setVisible(busy or not self.log.document().isEmpty())
        if not self.named:
            self.output.setText(str(self.suggested(Path.home())))

    def suggested(self, folder: Path) -> Path:
        """A name for the image that no file has."""
        stem = f"isd-{self.edition().title.lower()}-{engine.ARCH}"
        suffix = engine.FORMATS[self.format.currentData()]
        path, n = folder / (stem + suffix), 2
        while path.exists():
            path, n = folder / f"{stem}-{n}{suffix}", n + 1
        return path

    def name_edited(self) -> None:
        self.named = True

    def format_changed(self) -> None:
        if self.named:
            path = Path(self.output.text())
            if path.suffix in engine.FORMATS.values():
                self.output.setText(str(path.with_suffix(engine.FORMATS[self.format.currentData()])))
        self.refresh()

    def browse_kernel(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, tr("Kernel"), str(Path.home()),
                                              tr("Kernels") + " (*.iso *.bin *.elf);;* (*)")
        if path:
            self.kernel_path.setText(path)

    def browse_output(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, tr("Save as"), self.output.text())
        if path:
            self.output.setText(path)
            self.named = True

    def start(self) -> None:
        choice = kernel.DEVELOPMENT
        if self.custom.isChecked():
            choice = os.path.expanduser(self.kernel_path.text().strip())
            if not choice:
                self.step.setText(tr("Choose a kernel first."))
                self.kernel_path.setFocus()
                return
        fmt = self.format.currentData()
        missing = engine.missing_tools(fmt)
        if missing:
            packages = " ".join(dict.fromkeys(p for _, p in missing))
            QMessageBox.information(self, tr("Missing tools"), tr(
                "This computer lacks what makes the images. Install it with:\n\n{0}",
                f"sudo apt install {packages}"))
            return
        name = self.output.text().strip()
        if not name:
            self.step.setText(tr("Choose where to save the image."))
            self.output.setFocus()
            return
        out = Path(os.path.expanduser(name)).absolute()
        if out.suffix != engine.FORMATS[fmt] and not out.is_dir():
            out = out.with_name(out.name + engine.FORMATS[fmt])
        try:
            engine.check_output(out)
        except engine.EngineError as e:
            self.step.setText(tr(e.text, *e.values))
            self.output.setFocus()
            return
        self.made = None
        self.log.clear()
        self.step.clear()
        self.bar.setRange(0, 0)
        self.work = Work(self, self.edition(), out, choice, fmt)
        self.work.reported.connect(self.on_event)
        self.work.failed.connect(self.on_failed)
        self.work.cancelled.connect(lambda: self.step.setText(tr("Cancelled.")))
        self.work.finished.connect(self.on_finished)
        self.work.start()
        self.refresh()

    def stop(self) -> None:
        if self.work is not None:
            self.cancel.setEnabled(False)
            self.work.engine.cancel()

    def on_event(self, event: dict) -> None:
        kind = event["event"]
        if kind == "log":
            self.log.appendPlainText(event["text"])
        elif kind == "step":
            self.step.setText(tr(STEPS[event["step"]]) + "…")
            self.bar.setRange(0, 0)
        elif kind == "progress":
            self.bar.setRange(0, 1000)
            self.bar.setValue(int(event["done"] * 1000))
        elif kind == "done":
            self.made = Path(event["image"])
            self.step.setText(tr("Ready: {0}", self.made))

    def on_failed(self, why: str) -> None:
        self.step.setText(tr("It failed: {0}", why))
        self.details.setChecked(True)

    def on_finished(self) -> None:
        self.work = None
        if self.made is not None:
            self.named = False      # the next image needs a name of its own
        self.cancel.setEnabled(True)
        self.refresh()

    def closeEvent(self, event) -> None:  # noqa: N802 - Qt's name
        if self.work is not None:
            answer = QMessageBox.question(
                self, tr("Stop making the image?"),
                tr("It is not finished: closing the window throws away what is done."))
            if answer != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
        # It may have finished while the question was up.
        if self.work is not None:
            self.work.engine.cancel()
            self.work.wait()
        event.accept()


def main() -> int:
    app = QApplication(sys.argv)
    window = Window()
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
