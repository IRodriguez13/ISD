# ISD Studio

From an edition of the catalog to one bootable disk image, and that image
running.

| File | What it does |
|------|--------------|
| `catalog.py` | The editions: `userlands/debian/desktops/<name>.conf` with a title, the text, the picture `<name>.png`. One with no `<name>.txt` is announced, not offered. |
| `kernel.py` | The kernel channels, and whether a kernel can boot these images. |
| `bootdisk.py` | The disk: MBR, GRUB, one ext2 partition, the kernel in `/boot`. No root needed. |
| `engine.py` | `Engine.create()`, the whole operation, with its events. |
| `machine.py` | `start()`: an image in a QEMU window. |
| `clipboard.py` | The text of the clipboard, shared with that machine. |
| `cli.py`, `gui.py` | Two faces of the engine and the machine. Neither decides anything. |
| `../scripts/run-qemu-image.sh` | The image in QEMU, with no Studio. |

## Kernels

- **Stable**: frozen kernels tested with these images. None is out yet.
- **Development** (default until then): the sibling IR0 tree (`IR0_ROOT`),
  fetched and built when it is not there.
- **Custom**: the path of a kernel or of its ISO. It is checked before anything
  is built: x86-64, Multiboot, and able to find its root by PARTUUID. Nothing
  more is promised about it.

Every image has `/boot/isd-image.json`: the edition, a digest of what built its
system, and the channel, commit and SHA-256 of its kernel.

## Editions are built once

The system of an edition is kept in `out/x86_64/editions` and never started, so
each image begins from a clean one: the second image of an edition is a copy.
A change in the package lists, the overlay or the builder makes it anew.

## What this computer needs

Making an image needs `mmdebstrap`, `unshare`, `uidmap`, `e2fsprogs`,
`grub-common`, `grub-pc-bin`, `tar` and `coreutils`, and user namespaces.
A format other than raw also needs `qemu-img`. The development kernel, when
it is not already built, also needs `git`, `make`, a compiler, `nasm`,
`grub-mkrescue`, `xorriso` and a Rust nightly with rust-src. Studio picks
whichever installed nightly can build the kernel; the name is not fixed.
Studio names what is missing
and the `apt` line that installs it, before it starts.

## Starting an image

`scripts/run-qemu-image.sh <image>` starts it with QEMU only. The same image
also starts with `python3 -m studio.cli start <image>`, or in the window with
`Start it` for the one just made and `Start an image…` for any other. Those
two need `qemu-system-x86`, and share the clipboard when they can.

- KVM when `/dev/kvm` can be used, emulation when not: slow, and it says so.
- 4 GiB and 4 CPUs, as `make run` gives a desktop; never more than half of this
  computer's memory, nor more CPUs than it has.
- A virtio disk, QEMU's standard VGA (1280x800), a virtio tablet (the pointer is
  not grabbed) and an rtl8139 card on QEMU's user network: it reaches the
  Internet, and nothing reaches it.
- The text of the clipboard, both ways, with a desktop image (`spice-vdagent`
  is in it). It needs PyQt, as the window does, and an X display: Xwayland
  gives a Wayland session one. Without them the machine starts all the same,
  and Studio says once that text cannot be copied to it or from it.
- The name decides the format: `.img`, `.qcow2`, `.vdi`, `.vmdk`, raw for any
  other. The command line takes `-f` when the name does not say it. QEMU never
  guesses: a guest could make its raw disk look like another format.

The machine is QEMU's, not Studio's: it goes on when Studio is closed. Turn it
off from inside; closing its window is pulling the plug. QEMU locks the image
it has open, so starting it twice is refused.

## Events

With `--json` the CLI prints one object per line, those the window receives:

```
{"event": "step", "step": "compose"}
{"event": "progress", "done": 0.42}
{"event": "log", "text": "..."}
{"event": "done", "image": "/path/xfce.img", "edition": "xfce-full", "kernel": {...}}
```

`start` prints one, once the machine is up:

```
{"event": "started", "image": "/path/xfce.img", "format": "raw", "kvm": true,
 "clipboard": true, "why_no_clipboard": ""}
```

## Limits

x86-64 with a BIOS (no UEFI yet). virtio disks are fast; IDE works slowly.
Images are made here: there are no published ones to download yet.
Studio starts them in QEMU only: for VirtualBox or VMware, make a VDI or a VMDK
and give it to a machine of theirs. The machine has no sound. Pictures and
files are not copied with the clipboard, only text.
