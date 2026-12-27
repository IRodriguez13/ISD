# SPDX-License-Identifier: GPL-3.0-only
"""The text of the clipboard, shared between a QEMU machine and this desktop.

The guest's side is spice-vdagent, over a virtio-serial port. This is the other
end, in place of a SPICE viewer: QEMU's SDL window has no clipboard, and its GTK
one only when it was built with it (Debian's and Ubuntu's are not). It is a
process of its own, which ends with the machine.

    python3 studio/clipboard.py qemu-system-x86_64 <arguments>

is that QEMU with a shared clipboard, or without one and saying why. Only plain
text of the clipboard goes through, not the selection of the middle button.
"""

from __future__ import annotations

import os
import select
import socket
import struct
import subprocess
import sys
from collections.abc import Callable

try:
    from PyQt6.QtCore import QSocketNotifier
    from PyQt6.QtGui import QGuiApplication
except ImportError:
    try:
        from PyQt5.QtCore import QSocketNotifier
        from PyQt5.QtGui import QGuiApplication
    except ImportError:
        QSocketNotifier = QGuiApplication = None

PORT = "com.redhat.spice.0"     # what spice-vdagent looks for in the guest
READY = "ready"
READY_TIMEOUT = 10

NO_QT = "that needs PyQt6 or PyQt5 (sudo apt install python3-pyqt6)"
NO_DISPLAY = "that needs an X display (Xwayland will do)"

# spice-protocol, spice/vd_agent.h. All of it is little endian.
CHUNK = struct.Struct("<II")            # port, bytes that follow
MESSAGE = struct.Struct("<IIQI")        # protocol, type, opaque, bytes that follow
CLIENT_PORT, PROTOCOL = 1, 1
CHUNK_MAX = 2048
CLIPBOARD, CAPABILITIES, GRAB, REQUEST, RELEASE, MAX_CLIPBOARD = 4, 6, 7, 8, 9, 14
CAP_BY_DEMAND, CAP_SELECTION = 1 << 5, 1 << 6
NONE, UTF8_TEXT = 0, 1
SELECTION_CLIPBOARD = 0
TEXT_MAX = 16 << 20


class Agent:
    """The host's half of the protocol. @send takes bytes for the guest,
    @text gives what the host has copied, @copied takes what the guest has."""

    def __init__(self, send: Callable[[bytes], None], text: Callable[[], str],
                 copied: Callable[[str], None]) -> None:
        self.send, self.text, self.copied = send, text, copied
        self.input = bytearray()        # chunks, as they come
        self.message = bytearray()      # one message, out of its chunks
        self.connected = False          # the guest's agent is there
        self.offered = False            # the guest was told of the host's text
        self.waiting = False            # for the text of the guest's last copy

    def _say(self, kind: int, body: bytes) -> None:
        data = MESSAGE.pack(PROTOCOL, kind, 0, len(body)) + body
        for at in range(0, len(data), CHUNK_MAX):
            part = data[at:at + CHUNK_MAX]
            self.send(CHUNK.pack(CLIENT_PORT, len(part)) + part)

    def _say_clipboard(self, kind: int, *words: int, data: bytes = b"") -> None:
        self._say(kind, struct.pack(f"<{1 + len(words)}I", SELECTION_CLIPBOARD, *words) + data)

    def host_copied(self, has_text: bool) -> None:
        """The host's clipboard has something new."""
        self.waiting = False            # the guest's copy is older
        if not self.connected:
            return
        if has_text:
            self._say_clipboard(GRAB, UTF8_TEXT)
        elif self.offered:
            self._say_clipboard(RELEASE)
        self.offered = has_text

    def feed(self, data: bytes) -> None:
        """Bytes from the guest, cut anywhere. ValueError: they are not its agent's."""
        self.input += data
        while len(self.input) >= CHUNK.size:
            _, size = CHUNK.unpack_from(self.input)
            if size > CHUNK_MAX:
                raise ValueError("chunk too large")
            if len(self.input) < CHUNK.size + size:
                return
            self.message += self.input[CHUNK.size:CHUNK.size + size]
            del self.input[:CHUNK.size + size]
            if len(self.message) < MESSAGE.size:
                continue
            _, kind, _, size = MESSAGE.unpack_from(self.message)
            if size > TEXT_MAX + CHUNK_MAX:
                raise ValueError("message too large")
            if len(self.message) >= MESSAGE.size + size:
                body = bytes(self.message[MESSAGE.size:MESSAGE.size + size])
                self.message.clear()
                self._received(kind, body)

    def _received(self, kind: int, body: bytes) -> None:
        words = struct.unpack_from(f"<{min(len(body) // 4, 16)}I", body)
        if kind == CAPABILITIES and words and words[0]:     # it asks for ours: it has just come
            self.connected, self.waiting = True, False
            self._say(CAPABILITIES, struct.pack("<II", 0, CAP_BY_DEMAND | CAP_SELECTION))
            self._say(MAX_CLIPBOARD, struct.pack("<i", TEXT_MAX))
            self.host_copied(bool(self.text()))
        elif kind not in (GRAB, REQUEST, CLIPBOARD) or not words or words[0] & 0xff != SELECTION_CLIPBOARD:
            return
        elif kind == GRAB:
            self.offered = False
            self.waiting = UTF8_TEXT in words[1:]
            if self.waiting:
                self._say_clipboard(REQUEST, UTF8_TEXT)
        elif kind == REQUEST:
            data = self.text().encode("utf-8", "replace") if words[1:] == (UTF8_TEXT,) else b""
            if data and len(data) <= TEXT_MAX:
                self._say_clipboard(CLIPBOARD, UTF8_TEXT, data=data)
            else:
                self._say_clipboard(CLIPBOARD, NONE)
        elif self.waiting and words[1:2] == (UTF8_TEXT,):
            self.waiting = False
            self.copied(body[8:].decode("utf-8", "replace"))


class Bridge:
    """An Agent between a socket and Qt's clipboard; @done when the machine ends."""

    def __init__(self, end: socket.socket, clipboard, done: Callable[[], None]) -> None:
        self.end, self.clipboard, self.done = end, clipboard, done
        self.output = bytearray()       # what the guest has not taken yet
        self.putting = False            # the change is the guest's copy, not news for it
        end.setblocking(False)
        self.agent = Agent(self.send, clipboard.text, self.put)
        kinds = getattr(QSocketNotifier, "Type", QSocketNotifier)
        self.readable = QSocketNotifier(end.fileno(), kinds.Read)
        self.readable.activated.connect(self.read)
        self.writable = QSocketNotifier(end.fileno(), kinds.Write)
        self.writable.setEnabled(False)
        self.writable.activated.connect(self.write)
        clipboard.dataChanged.connect(self.changed)

    def put(self, text: str) -> None:
        self.putting = True
        self.clipboard.setText(text)
        self.putting = False

    def changed(self) -> None:
        if not self.putting:
            self.agent.host_copied(self.clipboard.mimeData().hasText())

    def read(self) -> None:
        try:
            data = self.end.recv(1 << 16)
            self.agent.feed(data)
        except BlockingIOError:
            return
        except (OSError, ValueError):
            data = b""
        if not data:
            self.close()

    def send(self, data: bytes) -> None:
        self.output += data
        self.write()

    def write(self) -> None:
        try:
            while self.output:
                del self.output[:self.end.send(self.output)]
        except BlockingIOError:
            pass
        except OSError:
            self.output.clear()         # read() finds out too, and ends
        self.writable.setEnabled(bool(self.output))

    def close(self) -> None:
        self.readable.setEnabled(False)
        self.writable.setEnabled(False)
        self.clipboard.dataChanged.disconnect(self.changed)
        self.done()


def share() -> tuple[list[str], socket.socket | None, str]:
    """Start a bridge. Return QEMU's arguments for it and the socket they name,
    which QEMU must inherit; or none, and why there is no shared clipboard."""
    ours, theirs = socket.socketpair()
    with ours:
        # A session of its own: it outlives Studio, as QEMU's -daemonize does.
        bridge = subprocess.Popen([sys.executable, os.path.abspath(__file__), "--bridge", str(ours.fileno())],
                                  pass_fds=[ours.fileno()], stdin=subprocess.DEVNULL,
                                  stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
                                  start_new_session=True)
    with bridge.stdout:
        heard, _, _ = select.select([bridge.stdout], [], [], READY_TIMEOUT)
        said = bridge.stdout.readline().strip() if heard else ""
    if said != READY:
        theirs.close()
        if bridge.poll() is None:
            bridge.terminate()
        return [], None, said or NO_DISPLAY
    return ["-chardev", f"socket,id=clipboard,fd={theirs.fileno()}", "-device", "virtio-serial-pci",
            "-device", f"virtserialport,chardev=clipboard,name={PORT}"], theirs, ""


def bridge(end: socket.socket) -> int:
    if QSocketNotifier is None:
        print(NO_QT, flush=True)
        return 1
    # A program without a window cannot read a Wayland clipboard; the
    # compositor gives X programs the same one.
    if os.environ.get("QT_QPA_PLATFORM", "wayland").startswith("wayland"):
        os.environ["QT_QPA_PLATFORM"] = "xcb"
    if os.environ["QT_QPA_PLATFORM"] == "xcb" and not os.environ.get("DISPLAY"):
        print(NO_DISPLAY, flush=True)
        return 1
    app = QGuiApplication(["isd-clipboard"])    # it aborts when the display cannot be used
    app.setQuitOnLastWindowClosed(False)
    keep = Bridge(end, app.clipboard(), app.quit)  # noqa: F841 - it lives as long as the loop
    print(READY, flush=True)
    return app.exec()


def main() -> int:
    if len(sys.argv) == 3 and sys.argv[1] == "--bridge":
        return bridge(socket.socket(fileno=int(sys.argv[2])))
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    arguments, end, why = share()
    if end is None:
        print(f"! no clipboard shared with the machine: {why}", file=sys.stderr)
    else:
        end.set_inheritable(True)
    try:
        os.execvp(sys.argv[1], sys.argv[1:] + arguments)
    except OSError as e:
        sys.exit(f"✗ {sys.argv[1]}: {e.strerror}")


if __name__ == "__main__":
    sys.exit(main())
