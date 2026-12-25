#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-only
# A Debian root image for IR0: mmdebstrap (rootless, user namespaces) then
# an ext2 filesystem IR0 mounts (4 KiB blocks, no htree directories).
#
#   userlands/debian/build.sh <isa> <desktop> <out.ext2>
#
# <desktop> is none or a list under desktops/. DEBIAN_USER/DEBIAN_PASSWORD
# name the administrator (sudo); root stays locked.
set -euo pipefail

HERE="$(CDPATH= cd -- "$(dirname "$0")" && pwd)"
ROOT="$(CDPATH= cd -- "$HERE/../.." && pwd)"
ISA="${1:?isa}"
DESKTOP="${2:?desktop}"
OUT="${3:?out image}"
DEBIAN_USER="${DEBIAN_USER:-ir0}"
DEBIAN_PASSWORD="${DEBIAN_PASSWORD:-ir0}"

# shellcheck source=/dev/null
source "$HERE/userland.conf"
# shellcheck source=/dev/null
source "$ROOT/scripts/arch-policy.sh"
isd_arch_load "$ISA" || { echo "✗ unknown ISA $ISA" >&2; exit 2; }
[ -n "${ISD_ARCH_DEBIAN:-}" ] || { echo "✗ $ISA: no ISD_ARCH_DEBIAN" >&2; exit 2; }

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
fi

work="$(dirname "$OUT")/debian-$ISA.work"
mkdir -p "$work"
tar="$work/root.tar"

hooks=(
	--customize-hook="tar -C '$HERE/overlay' -c . | tar -C \"\$1\" -x --no-same-owner"
	--customize-hook="tar -C '$ROOT/rootfs/base/etc/xdg' -c fastfetch | tar -C \"\$1/etc/xdg\" -x --no-same-owner"
	--customize-hook='echo isd-debian > "$1/etc/hostname"'
	--customize-hook="chroot \"\$1\" sh -c 'useradd -m -s /bin/bash -G sudo $DEBIAN_USER && echo $DEBIAN_USER:$DEBIAN_PASSWORD | chpasswd && passwd -l root'"
)
# A desktop starts with startx from the administrator's ~/.xinitrc.
if [ -f "$HERE/desktops/$DESKTOP.session" ]; then
	hooks+=(--customize-hook="install -m 0644 '$HERE/desktops/$DESKTOP.session' \"\$1/home/$DEBIAN_USER/.xinitrc\" && chroot \"\$1\" chown $DEBIAN_USER: /home/$DEBIAN_USER/.xinitrc")
fi

# A foreign ISA runs its maintainer scripts through qemu-user (binfmt_misc).
if [ "$ISA" != "$(uname -m)" ] && [ ! -e "/proc/sys/fs/binfmt_misc/qemu-$ISA" ]; then
	echo "✗ $ISA on $(uname -m): register qemu-user in binfmt_misc (qemu-user-static)" >&2
	exit 2
fi
"$MMDEBSTRAP" --mode=unshare --variant="$DEBIAN_VARIANT" --architectures="$ISD_ARCH_DEBIAN" \
	--include="$packages" "${hooks[@]}" \
	"$DEBIAN_SUITE" "$tar" "$DEBIAN_MIRROR"

# Unpack as root of a user namespace, so the image keeps root's files.
rm -f "$OUT"
unshare --map-auto --map-root-user sh -euc '
	tree="$1/tree"; tar="$2"; out="$3"; mb="$4"
	rm -rf "$tree"; mkdir "$tree"
	tar -C "$tree" -xpf "$tar"
	truncate -s "${mb}M" "$out"
	mkfs.ext2 -q -F -b 4096 -L IR0ROOT -O ^dir_index -d "$tree" "$out"
	rm -rf "$tree"' sh "$work" "$tar" "$OUT" "$size_mb"
echo "✓ Debian $DEBIAN_SUITE $ISD_ARCH_DEBIAN ($DESKTOP): $OUT"
