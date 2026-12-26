# ISD — IR0 Software Distribution

Declarative, stamp-based builder for the canonical product image on top of the
IR0 kernel: runit PID 1, BusyBox, login/auth, firstboot, recovery, and `/etc`
overlays.

Sibling kernel: [`IR0`](https://github.com/IRodriguez13/IR0) — public UAPI
(`headers_install`), pack adapters, and QEMU/`first-boot` orchestration. See
[`Documentation/DISTRO_CONTRACT.md`](Documentation/DISTRO_CONTRACT.md) and
[`Documentation/PACKAGES.md`](Documentation/PACKAGES.md).

| Layer | Repo | Role |
|-------|------|------|
| Kernel | [IR0](https://github.com/IRodriguez13/IR0) | mechanisms, drivers, UAPI, boot ISO |
| Distro | **ISD** (this tree) | packages, init, services, rootfs, `disk.img` |

<p align="center">
  <img src="Documentation/assets/isd-firstboot.png" alt="ISD first boot — create your account" width="720" />
</p>

<p align="center"><em>ISD first boot wizard (generic account; password also authenticates doas).</em></p>

<p align="center">
  <img src="Documentation/assets/isd-vi-editor.png" alt="ISD guest — BusyBox vi editing main.c" width="720" />
</p>

<p align="center"><em>After login: BusyBox <code>vi</code> on the MINIX rootfs — edit guest sources under QEMU (<code>make run PROFILE=minimal</code> from IR0).</em></p>

<p align="center">
  <img src="Documentation/assets/isd-top.png" alt="ISD guest — BusyBox top under runit" width="720" />
</p>

<p align="center"><em>BusyBox <code>top</code>: runit as PID 1 with supervised services (<code>runsvdir</code>/<code>runsv</code>) and an interactive shell — product process tree on QEMU.</em></p>

<p align="center">
  <img src="Documentation/assets/isd-doom.png" alt="IR0/Unix — Doom on QEMU (desktop profile)" width="720" />
</p>

<p align="center"><em>Doom on the desktop profile: fbdev + evdev clients on the ISD rootfs under QEMU (<code>make run PROFILE=desktop</code> from IR0).</em></p>

<p align="center">
  <img src="Documentation/assets/isd-x11-desktop.png" alt="ISD upstream X11 desktop running on IR0 with uname output" width="960" />
</p>

<p align="center"><em>Experimental <code>desktop</code> profile: unmodified X.Org clients on TinyX/Xfbdev with twm, xterm, Xaw widgets, mouse and keyboard. The terminal shows the exact IR0 kernel build used by the graphical smoke.</em></p>

## Fastest path (from IR0)

```bash
git clone https://github.com/IRodriguez13/IR0.git
cd IR0
make first-boot PROFILE=minimal    # clones ../ISD, asks before sudo install
make run PROFILE=minimal
```

Layout:

```text
parent/
├── IR0/          # kernel + first-boot / run-isd
└── ISD/          # this repo — owns out/<arch>/images/<profile>/disk.img
```

`make first-boot` does **not** inject BusyBox/runit one-by-one. It builds the
ISD image for `PROFILE` and boots that disk. Legacy inject remains behind
`IR0_LEGACY_USERSPACE=1` for smokes.

## From this tree alone

```bash
export IR0_ROOT=../IR0
make                                # instant help; no compiler or package probe
make menuconfig                     # choose ISA, init and packages; saves selection
make build                          # build exactly the saved selection
make run                            # boot that image through IR0/QEMU
make doctor                         # verify host tools and selected packages
```

## ISD Studio: one bootable image from a picture

```bash
make studio                         # a window with the catalog (PyQt6 or PyQt5)
python3 -m studio.cli list          # the same from a terminal
python3 -m studio.cli create xfce-full -o xfce.img
python3 -m studio.cli create none -f qcow2 -k ~/my/kernel-x64.iso
python3 -m studio.cli start xfce.img  # in a QEMU window
```

The window speaks English and Spanish: it starts in the language of the system,
and the menu at its top right changes it at once and remembers it.

You choose an edition (Debian with Xfce, MATE, LXQt or LXDE, or without a
desktop) and get one disk file with GRUB, the IR0 kernel and the whole system.
It starts by itself, with no ISO beside it: Studio starts it in QEMU, from the
window too, and any other machine takes it as a virtio disk. The first start
asks for a user name and a password. See
[studio/README.md](studio/README.md).

## What a build gives

The default selection is `x86-64 desktop`. Outputs are ISA-local under
`out/<arch>/` and `sysroot/<arch>/`, so an x86-64 and aarch64 build cannot
overwrite one another. Positional selectors such as `make arm minimal` remain
available for CI and scripted builds, but are not needed for normal use.
The build graph automatically parallelizes independent packages using a
bounded worker count derived from available CPUs and memory (capped at four),
while each package keeps one inner job by default. This avoids both the old
serial desktop build and nested-job memory spikes. `ISD_BUILD_JOBS` and
`ISD_JOBS` remain explicit escape hatches for CI or large builders.

The `desktop` image is the current basic-X development desktop (TinyX/Xfbdev,
twm, xterm and small X clients). XFCE is intentionally a later layer; its
plan is tracked in `docs/xfce-plan.md` and is not silently pulled into the
default image.

Extras (interactive — packages + BusyBox applets such as `top`):

```bash
make menuconfig
# or non-interactive:
#   python3 scripts/isdconfig.py set CONFIG_PKG_NANO=y
#   python3 scripts/isdconfig.py set CONFIG_APPLET_TOP=y
make x86-64 minimal               # apply the saved minimal selection
```

`profiles/*/packages.txt` is lean (busybox+runit). Defconfig enables nano, ncurses, sudo, and applet `top` by default.

## Profiles

| Profile | Role |
|---------|------|
| `minimal` | Canonical small image — first-boot user registration + sudo + nano |
| `development` | Basic-X development image (root autologin / fixtures; not production) |
| `desktop` | **Default** — desktop policy + nano/ncurses |
| `appliance` | Services only (busybox + runit) |

Per-profile outputs:

```text
out/<arch>/rootfs/<profile>/
out/<arch>/images/<profile>/disk.img
out/<arch>/stamps/{toolchain,uapi,packages,services,rootfs,images}/
```

Package stamps depend on the **toolchain only** (not UAPI). Services need UAPI.
See [`Documentation/PACKAGES.md`](Documentation/PACKAGES.md).

## Layout

```text
packages/        upstream recipes + setuid.allowlist
profiles/        profile.conf (policy), packages.txt (truth), overlay/
rootfs/base/     canonical /etc (no personal accounts)
scripts/         resolve-packages, isdconfig, stamp-run, stage-rootfs, …
services/        runit stages, console, firstboot, …
out/<arch>/      product/ stamps/ rootfs/<profile>/ images/<profile>/
Documentation/   distro contract and guides
```

## Gates

```bash
./tests/contracts/run.sh
make toolchain-check ARCH=x86_64
make profiles-check
make personal-data-check
make rootfs-check PROFILE=minimal
make release-check PROFILE=minimal ARCH=x86_64
```
