#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only
"""Drop build-host entries from the DT_RUNPATH/DT_RPATH of installed ELF files.

meson keeps, on install, the run paths of dependencies found outside the
system directories: here the staging sysroot of the build host, plus
$ORIGIN paths into its build tree. On the guest every library of a dynamic
profile is in the loader's default path, so only absolute target paths
(/usr..., /lib...) are kept. The string is rewritten in place, shorter and
NUL padded, so no section moves.

    dyn-runpath.py <dir>
"""
from __future__ import annotations

import os
import struct
import sys

DT_NULL, DT_STRTAB, DT_RPATH, DT_RUNPATH = 0, 5, 15, 29
PT_LOAD, PT_DYNAMIC = 1, 2
# Every build-host path of a dynamic profile lies under out/<arch>/dyn-*.
BUILD_MARK = b"/dyn-sysroot/"


def keep(entry: str) -> bool:
    return entry.startswith(("/usr/", "/lib")) and BUILD_MARK.decode() not in entry


def fix(path: str) -> bool:
    # A write by a non-root owner clears setuid/setgid: restore the mode.
    mode = os.stat(path).st_mode & 0o7777
    changed = edit(path)
    if changed:
        os.chmod(path, mode)
    return changed


def edit(path: str) -> bool:
    with open(path, "r+b") as f:
        head = f.read(64)
        # ELF64, little endian only (every ISD dynamic target today).
        if len(head) < 64 or head[:4] != b"\x7fELF" or head[4] != 2 or head[5] != 1:
            return False
        phoff, = struct.unpack_from("<Q", head, 32)
        phentsize, phnum = struct.unpack_from("<HH", head, 54)
        f.seek(phoff)
        phdrs = [struct.unpack("<IIQQQQQQ", f.read(phentsize)[:56]) for _ in range(phnum)]
        loads = [p for p in phdrs if p[0] == PT_LOAD]
        dyn = [p for p in phdrs if p[0] == PT_DYNAMIC]
        if not dyn:
            return False

        def off(vaddr: int) -> int:
            for _, _, p_off, p_vaddr, _, p_filesz, _, _ in loads:
                if p_vaddr <= vaddr < p_vaddr + p_filesz:
                    return p_off + vaddr - p_vaddr
            raise ValueError(f"{path}: address {vaddr:#x} not in a PT_LOAD")

        f.seek(dyn[0][2])
        raw = f.read(dyn[0][5])
        tags = [struct.unpack_from("<qQ", raw, i) for i in range(0, len(raw) - 15, 16)]
        strtab = next((v for t, v in tags if t == DT_STRTAB), None)
        if strtab is None:
            return False
        changed = False
        for tag, val in tags:
            if tag == DT_NULL:
                break
            if tag not in (DT_RPATH, DT_RUNPATH):
                continue
            at = off(strtab) + val
            f.seek(at)
            old = f.read(4096).split(b"\0", 1)[0]
            new = b":".join(e for e in old.split(b":") if keep(e.decode("utf-8", "replace")))
            if new != old:
                f.seek(at)
                f.write(new + b"\0" * (len(old) - len(new)))
                changed = True
        # Dead strings: meson deletes the DT_RUNPATH entry on install but
        # leaves its text in .dynstr. Blank what still names the build host.
        shoff, = struct.unpack_from("<Q", head, 40)
        shentsize, shnum = struct.unpack_from("<HH", head, 58)
        if shoff and shnum:
            f.seek(shoff)
            shdrs = [struct.unpack("<IIQQQQIIQQ", f.read(shentsize)[:64]) for _ in range(shnum)]
            for sh in shdrs:
                # The section whose address is DT_STRTAB is .dynstr.
                if sh[3] != strtab or sh[1] != 3:
                    continue
                f.seek(sh[4])
                data = bytearray(f.read(sh[5]))
                pos = 0
                while pos < len(data):
                    end = data.find(b"\0", pos)
                    if end < 0:
                        break
                    text = bytes(data[pos:end])
                    if BUILD_MARK in text:
                        data[pos:end] = b"\0" * (end - pos)
                        changed = True
                    pos = end + 1
                f.seek(sh[4])
                f.write(data)
        return changed


def main() -> int:
    root = sys.argv[1]
    n = 0
    for d, _, files in os.walk(root):
        for name in files:
            p = os.path.join(d, name)
            if os.path.isfile(p) and not os.path.islink(p):
                try:
                    n += fix(p)
                except (OSError, ValueError, struct.error) as e:
                    print(f"✗ {e}", file=sys.stderr)
                    return 1
    if n:
        print(f"  RUNPATH {n} file(s) cleaned")
    return 0


if __name__ == "__main__":
    sys.exit(main())
