#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-only
# A Debian root image for IR0: mmdebstrap (rootless, user namespaces) then
# an ext2 filesystem IR0 mounts (4 KiB blocks, no htree directories).
#
#   userlands/debian/build.sh <isa> <desktop> <out.ext2>
#
# <desktop> is none or a list under desktops/. The image has no account and
# root is locked: the first boot asks for one (overlay/usr/sbin/isd-firstboot).
# DEBIAN_USER and DEBIAN_PASSWORD together make it at build time instead, for
# images nobody sits at (tests).
set -euo pipefail

HERE="$(CDPATH= cd -- "$(dirname "$0")" && pwd)"
ROOT="$(CDPATH= cd -- "$HERE/../.." && pwd)"
ISA="${1:?isa}"
DESKTOP="${2:?desktop}"
OUT="${3:?out image}"
export DEBIAN_USER="${DEBIAN_USER:-}"
export DEBIAN_PASSWORD="${DEBIAN_PASSWORD:-}"
if [ "${DEBIAN_USER:+set}" != "${DEBIAN_PASSWORD:+set}" ]; then
	echo "✗ DEBIAN_USER and DEBIAN_PASSWORD go together" >&2
	exit 2
fi

# shellcheck source=/dev/null
source "$HERE/userland.conf"
# shellcheck source=/dev/null
source "$ROOT/scripts/arch-policy.sh"
isd_arch_load "$ISA" || { echo "✗ unknown ISA $ISA" >&2; exit 2; }
[ -n "${ISD_ARCH_DEBIAN:-}" ] || { echo "✗ $ISA: no ISD_ARCH_DEBIAN" >&2; exit 2; }

DEBIAN_CACHE="${DEBIAN_CACHE:-${XDG_CACHE_HOME:-$HOME/.cache}/isd/debian/$DEBIAN_SUITE-$ISD_ARCH_DEBIAN}"
MMDEBSTRAP="${MMDEBSTRAP:-mmdebstrap}"
for tool in "$MMDEBSTRAP" unshare mkfs.ext2; do
	command -v "$tool" >/dev/null || { echo "✗ $tool not found (MMDEBSTRAP= names one outside PATH)" >&2; exit 2; }
done

list()
{
	grep -v '^[[:space:]]*\(#\|$\)' "$1" | paste -sd, -
}

packages="$(list "$HERE/packages.txt")"
size_mb="$DEBIAN_IMAGE_MB"
if [ "$DESKTOP" != none ]; then
	[ -f "$HERE/desktops/$DESKTOP.txt" ] || { echo "✗ unknown desktop $DESKTOP" >&2; exit 2; }
	packages="$packages,$(list "$HERE/desktops/$DESKTOP.txt")"
	size_mb="$DEBIAN_IMAGE_DESKTOP_MB"
	# desktops/<desktop>.conf (optional): DESKTOP_APT_RECOMMENDS=true
	# installs what the list recommends; DESKTOP_IMAGE_MB sizes the image.
	DESKTOP_APT_RECOMMENDS=false
	DESKTOP_IMAGE_MB=
	if [ -f "$HERE/desktops/$DESKTOP.conf" ]; then
		# shellcheck source=/dev/null
		source "$HERE/desktops/$DESKTOP.conf"
	fi
	size_mb="${DESKTOP_IMAGE_MB:-$size_mb}"
fi
aptopts=()
if [ "${DESKTOP_APT_RECOMMENDS:-false}" = true ]; then
	aptopts+=(--aptopt='APT::Install-Recommends "true"')
fi

work="$(dirname "$OUT")/debian-$ISA.work"
mkdir -p "$work"
# Whatever ends this, the unpacked system goes: its files belong to other
# users of the namespace, so only the namespace's root can remove them.
trap 'unshare --map-auto --map-root-user rm -rf "$work"' EXIT
tar="$work/root.tar"

# The overlay and ISD's fastfetch configuration, as one archive of root's
# files: the hooks run in mmdebstrap's user namespace, which may not read
# this tree, and the image must not keep the builder's owner or modes.
overlay="$work/overlay.tar"
stage="$work/overlay"
rm -rf "$stage"
mkdir -p "$stage/etc/xdg"
cp -R "$HERE/overlay/." "$stage/"
cp -R "$ROOT/rootfs/base/etc/xdg/fastfetch" "$stage/etc/xdg/"
tar -C "$stage" --owner=0 --group=0 --numeric-owner --mode=u=rwX,go=rX -cf "$overlay" .
rm -rf "$stage"

# The packages stay here between builds and are shared by every desktop, so
# apt downloads only what is new. It checks each file against the archive's
# signed index, so a damaged or outdated one is downloaded again.
mkdir -p "$DEBIAN_CACHE"

hooks=(
	--setup-hook='mkdir -p "$1/var/cache/apt/archives"'
	--setup-hook="sync-in '$DEBIAN_CACHE' /var/cache/apt/archives"
	--customize-hook="sync-out /var/cache/apt/archives '$DEBIAN_CACHE'"
	# dpkg syncs no file while the image is made, and does on the image.
	--customize-hook='rm -f "$1/etc/dpkg/dpkg.cfg.d/99mmdebstrap"'
	--customize-hook="tar-in '$overlay' /"
	--customize-hook='echo isd-debian > "$1/etc/hostname"'
	# As debian-installer: the host's name resolves (127.0.1.1), or sudo
	# and others wait on DNS for it.
	--customize-hook='printf "127.0.1.1\tisd-debian\n" >> "$1/etc/hosts"'
	# The build host's resolver is not the image's: dhcpcd writes its own.
	--customize-hook='rm -f "$1/etc/resolv.conf"'
	# initscripts' checkroot.sh and checkfs.sh keep fsck's output in these
	# files (a Debian install has them); without them checkfs says "Cannot
	# persist the following output on disc".
	--customize-hook='mkdir -p "$1/var/log/fsck" && touch "$1/var/log/fsck/checkroot" "$1/var/log/fsck/checkfs"'
	# As Debian's installer does with no swap partition: a swap file
	# (written, not sparse) that checkroot's swapon -a turns on. The
	# host's mkswap: in the chroot, /proc/swaps is the host's.
	--customize-hook="dd if=/dev/zero of=\"\$1/swapfile\" bs=1M count=$DEBIAN_SWAP_MB status=none && chmod 600 \"\$1/swapfile\" && /sbin/mkswap -q \"\$1/swapfile\""
	--customize-hook='printf "/swapfile\tnone\tswap\tsw\t0\t0\n" >> "$1/etc/fstab"'
	--customize-hook='chroot "$1" passwd -l root'
	# Before the runlevels, so before getty and the display manager.
	--customize-hook='sed -i "0,/^l0:/s||fb:2345:wait:/usr/sbin/isd-firstboot\nl0:|" "$1/etc/inittab"'
)
# A desktop also starts with startx, from the ~/.xinitrc every account gets.
if [ -f "$HERE/desktops/$DESKTOP.session" ]; then
	hooks+=(--customize-hook="upload '$HERE/desktops/$DESKTOP.session' /etc/skel/.xinitrc")
fi
if [ -n "$DEBIAN_USER" ]; then
	hooks+=(--customize-hook='chroot "$1" isd-firstboot "$DEBIAN_USER" && printf "%s:%s\n" "$DEBIAN_USER" "$DEBIAN_PASSWORD" | chroot "$1" chpasswd')
fi

# A foreign ISA runs its maintainer scripts through qemu-user (binfmt_misc).
if [ "$ISA" != "$(uname -m)" ] && [ ! -e "/proc/sys/fs/binfmt_misc/qemu-$ISA" ]; then
	echo "✗ $ISA on $(uname -m): register qemu-user in binfmt_misc (qemu-user-static)" >&2
	exit 2
fi
"$MMDEBSTRAP" --mode=unshare --variant="$DEBIAN_VARIANT" --architectures="$ISD_ARCH_DEBIAN" \
	--skip=essential/unlink \
	--dpkgopt=force-unsafe-io \
	"${aptopts[@]}" --include="$packages" "${hooks[@]}" \
	"$DEBIAN_SUITE" "$tar" "$DEBIAN_MIRROR"

# Unpack as root of a user namespace, so the image keeps root's files;
# device nodes cannot be made there, and the kernel provides /dev anyway.
# The image being replaced may hold someone's files: keep it as .old.
if [ -e "$OUT" ]; then
	mv -f "$OUT" "$OUT.old"
	echo "  KEEP    the previous image is $OUT.old"
fi
unshare --map-auto --map-root-user sh -euc '
	tree="$1/tree"; tar="$2"; out="$3"; mb="$4"
	rm -rf "$tree"; mkdir "$tree"
	tar -C "$tree" -xpf "$tar" --exclude="./dev/*"
	truncate -s "${mb}M" "$out"
	mkfs.ext2 -q -F -b 4096 -L IR0ROOT -O ^dir_index -d "$tree" "$out"
	# mkfs -d leaves the zero blocks of /swapfile as holes, and swapon
	# refuses a file with holes: give it every block.
	debugfs -w -R "fallocate /swapfile 0 $(($5 * 256 - 1))" "$out" >/dev/null 2>&1
	rm -rf "$tree"' sh "$work" "$tar" "$OUT" "$size_mb" "$DEBIAN_SWAP_MB"
echo "✓ Debian $DEBIAN_SUITE $ISD_ARCH_DEBIAN ($DESKTOP): $OUT"
