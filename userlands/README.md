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

The administrator is `DEBIAN_USER` (default `ir0`, password
`DEBIAN_PASSWORD`, in group sudo); root stays locked. The image uses Debian's
own network setup (ifupdown + dhcpcd on eth0) and ISD's fastfetch
configuration, whose Kernel line shows IR0.

```
make x86-64 debian build          # console image
make menuconfig                   # Userland: debian, Desktop: xfce or mate
```
