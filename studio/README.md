# ISD Studio

From an edition of the catalog to one bootable disk image.

| File | What it does |
|------|--------------|
| `catalog.py` | The editions: `userlands/debian/desktops/<name>.conf` with a title, the text, the picture `<name>.png`. One with no `<name>.txt` is announced, not offered. |
| `kernel.py` | The kernel channels, and whether a kernel can boot these images. |
| `bootdisk.py` | The disk: MBR, GRUB, one ext2 partition, the kernel in `/boot`. No root needed. |
| `engine.py` | `Engine.create()`, the whole operation, with its events. |
| `cli.py`, `gui.py` | Two faces of the engine. Neither decides anything. |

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

## Events

With `--json` the CLI prints one object per line, those the window receives:

```
{"event": "step", "step": "compose"}
{"event": "progress", "done": 0.42}
{"event": "log", "text": "..."}
{"event": "done", "image": "/path/xfce.img", "edition": "xfce-full", "kernel": {...}}
```

## Limits

x86-64 with a BIOS (no UEFI yet). virtio disks are fast; IDE works slowly.
Images are made here: there are no published ones to download yet.
