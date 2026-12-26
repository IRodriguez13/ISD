# SPDX-License-Identifier: GPL-3.0-only
"""A disk that boots by itself: MBR, GRUB in the gap after it, and one ext2
partition with the system and its kernel in /boot. Nothing here needs root.
"""

from __future__ import annotations

import errno
import os
import secrets
import shutil
import struct
import subprocess
import tempfile
from collections.abc import Callable
from pathlib import Path

SECTOR = 512
GAP = 1 << 20                   # the partition starts here, as fdisk aligns it
GRUB_DIR = Path("/usr/lib/grub/i386-pc")
GRUB_MODULES = ("biosdisk", "part_msdos", "ext2", "normal", "configfile", "multiboot",
                "all_video", "gfxterm", "echo", "reboot", "halt")
TYPE_LINUX = 0x83

# Linux's and GRUB's boot.S: what grub-install changes in its boot sector.
BOOT_KERNEL_SECTOR = 0x5C       # where core.img starts
BOOT_DRIVE_CHECK = 0x66         # a jump, not taken on a hard disk
MBR_SIGNATURE = 440
MBR_TABLE = 446

COPY_CHUNK = 64 << 20
KERNEL = "/boot/ir0"              # whatever the file was called outside

GRUB_CFG = """\
set timeout=3
set default=0
insmod all_video
menuentry "{title}" {{
	set gfxpayload=1280x800x32
	multiboot {kernel} root=PARTUUID={partuuid} ir0.loglevel=normal
}}
menuentry "{title} (text console)" {{
	set gfxpayload=text
	multiboot {kernel} root=PARTUUID={partuuid} ir0.loglevel=normal
}}
menuentry "{title} (recovery)" {{
	set gfxpayload=text
	multiboot {kernel} root=PARTUUID={partuuid} ir0.recovery=1
}}
"""


def _copy_sparse(src: Path, out, at: int, progress: Callable[[float], None]) -> None:
    """The contents of @src at offset @at of @out; its holes stay holes."""
    with src.open("rb") as f:
        fd, size, pos = f.fileno(), src.stat().st_size, 0
        out.truncate(at + size)
        while pos < size:
            try:
                pos = os.lseek(fd, pos, os.SEEK_DATA)
            except OSError as e:
                if e.errno == errno.ENXIO:
                    break
                raise
            end = os.lseek(fd, pos, os.SEEK_HOLE)
            while pos < end:
                n = os.copy_file_range(fd, out.fileno(), min(COPY_CHUNK, end - pos), pos, at + pos)
                if n == 0:
                    raise OSError(errno.EIO, "short copy", str(src))
                pos += n
                progress(pos / size)
    progress(1.0)


def _boot_sectors(work: Path) -> tuple[bytearray, bytes]:
    """GRUB's boot sector and its core, which finds /boot in partition 1."""
    core = work / "core.img"
    subprocess.run(["grub-mkimage", "-O", "i386-pc", "-d", str(GRUB_DIR), "-o", str(core),
                    "-p", "(hd0,msdos1)/boot/grub", *GRUB_MODULES], check=True)
    boot = bytearray((GRUB_DIR / "boot.img").read_bytes())
    struct.pack_into("<Q", boot, BOOT_KERNEL_SECTOR, 1)
    boot[BOOT_DRIVE_CHECK:BOOT_DRIVE_CHECK + 2] = b"\x90\x90"
    data = core.read_bytes()
    if SECTOR + len(data) > GAP:
        raise ValueError("GRUB does not fit before the partition")
    return boot, data


def _partition(mbr: bytearray, signature: int, sectors: int) -> None:
    # boot.img has code for floppies where the table goes.
    mbr[MBR_SIGNATURE:510] = bytes(510 - MBR_SIGNATURE)
    struct.pack_into("<I", mbr, MBR_SIGNATURE, signature)
    # CHS fields say "beyond what they can hold": LBA is what counts.
    struct.pack_into("<B3sB3sII", mbr, MBR_TABLE, 0x80, b"\xfe\xff\xff", TYPE_LINUX,
                     b"\xfe\xff\xff", GAP // SECTOR, sectors)
    mbr[510:512] = b"\x55\xaa"


def _install_boot(image: Path, files: dict[str, Path], work: Path) -> None:
    """Write @files (path in the image: source) into its partition, as root's."""
    commands = ["mkdir /boot", "mkdir /boot/grub"]
    for name, src in files.items():
        commands += [f"rm {name}", f'write "{src}" {name}',
                     f"sif {name} mode 0100644", f"sif {name} uid 0", f"sif {name} gid 0"]
    script = work / "debugfs.cmd"
    script.write_text("\n".join(commands) + "\n")
    target = f"{image}?offset={GAP}"
    subprocess.run(["debugfs", "-w", "-f", str(script), target],
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
    # debugfs exits 0 whatever happened: read back what matters.
    for name, src in files.items():
        got = work / "check"
        got.unlink(missing_ok=True)
        subprocess.run(["debugfs", "-R", f'dump {name} "{got}"', target],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
        if not got.is_file() or got.read_bytes() != src.read_bytes():
            raise OSError(errno.EIO, f"cannot write {name} into the image", str(image))


def make(rootfs: Path, kernel: Path, title: str, manifest: str, out: Path,
         progress: Callable[[float], None]) -> None:
    """@out: a raw disk with a copy of the ext2 image @rootfs that boots @kernel."""
    signature = secrets.randbits(32) or 1
    partuuid = f"{signature:08x}-01"
    with tempfile.TemporaryDirectory(prefix="isd-boot-") as tmp:
        work = Path(tmp)
        mbr, core = _boot_sectors(work)
        _partition(mbr, signature, rootfs.stat().st_size // SECTOR)
        with out.open("wb+") as f:
            _copy_sparse(rootfs, f, GAP, progress)
            f.seek(0)
            f.write(mbr)
            f.write(core)
        cfg, info = work / "grub.cfg", work / "isd-image.json"
        cfg.write_text(GRUB_CFG.format(title=title, kernel=KERNEL, partuuid=partuuid))
        info.write_text(manifest)
        staged = work / "kernel"
        shutil.copyfile(kernel, staged)
        _install_boot(out, {KERNEL: staged, "/boot/grub/grub.cfg": cfg,
                            "/boot/isd-image.json": info}, work)
