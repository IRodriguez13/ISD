# Userlands

A profile's `USERLAND_BASE` names the userland of its image. `busybox` is
ISD's own: its packages are built from `packages/` and staged by
`scripts/stage-rootfs.sh`. Every other userland is a directory here, and
`make build` hands the image to its `build.sh`.

```
userlands/<name>/
  build.sh          <isa> <desktop> <out.ext2>: makes the root image
  userland.conf     the userland's facts (suite, mirror, image sizes)
  packages.txt      what every image of it holds
  desktops/<d>.txt  what desktop <d> adds; <d>.session starts it from startx
  desktops/<d>.conf how to build it, and its title and text in ISD Studio;
                    <d>.png is its picture there
  overlay/          files copied over the image
```

Adding a userland means adding a directory: `scripts/isdconfig.py` lists the
entries, `make menuconfig` offers them under Userland and their desktops under
Desktop, and `mk/userland.mk` rebuilds the image when the entry changes.

## debian

Debian (trixie), made by `mmdebstrap` from the Debian archive without root
(user namespaces), so IR0 runs Debian's own unpatched binaries and `apt` works
on it. The ISA's Debian name is `ISD_ARCH_DEBIAN` in
`packages/arch/<isa>/arch.conf`. A foreign ISA needs `qemu-user` registered
in binfmt_misc on the host; `build.sh` says so when it is missing.
`MMDEBSTRAP=` names an mmdebstrap outside `PATH`.

The image holds no account and root is locked: the first boot asks for a user
name and a password on the console, before the login prompt or the display
manager (`overlay/usr/sbin/isd-firstboot`). That account administers the system
through `sudo`. For an image nobody sits at (tests), `DEBIAN_USER` and
`DEBIAN_PASSWORD` in the environment, both of them, make the account at build
time instead.

Downloaded packages stay in `~/.cache/isd/debian` (`DEBIAN_CACHE`), shared by
all desktops: a rebuild downloads only what is new. A build that replaces an
image keeps the previous one as `<image>.old`. `make run` starts the image that
is there and builds only when there is none.

The image uses Debian's own network setup (ifupdown + dhcpcd on eth0) and ISD's
fastfetch configuration, whose Kernel line shows IR0.

The desktops `xfce-full`, `mate-full`, `lxqt-full` and `lxde-full` are what
Debian's installer gives for each (its tasksel task with what it recommends:
display manager, applications, themes, Firefox). `xfce` and `mate` are the
small ones, started with `startx`.

```
make x86-64 debian build          # console image
make menuconfig                   # Userland: debian, Desktop: xfce-full, mate-full, …
```
