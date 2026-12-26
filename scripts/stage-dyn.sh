#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-only
#
# stage-dyn.sh — the dynamic layer of a profile with dyn/<profile>.order:
# the musl dynamic loader, libgcc_s and libstdc++ of toolchain/<arch>, then
# every packages/<p>/dyn/<arch> tree of the order, over the staged rootfs.
#
#   stage-dyn.sh <profile> <rootfs-dir>
set -euo pipefail
ROOT="$(CDPATH= cd -- "$(dirname "$0")/.." && pwd)"
source "${ROOT}/scripts/arch-policy.sh"
ARCH="$(isd_arch_canonical "${ARCH:-x86_64}")"
isd_arch_load "$ARCH"
PROFILE="${1:?usage: stage-dyn.sh <profile> <rootfs-dir>}"
DEST="${2:?usage: stage-dyn.sh <profile> <rootfs-dir>}"
ORDER="${ROOT}/dyn/${PROFILE}.order"
[ -f "$ORDER" ] || exit 0
SYSROOT="${ISD_DYN_TOOLCHAIN:-${ROOT}/toolchain/${ARCH}}/${ISD_ARCH_TRIPLE}"

mkdir -p "${DEST}/lib" "${DEST}/usr/lib"
cp -a "${SYSROOT}/lib/libc.so" "${DEST}/usr/lib/libc.so"
loader="$(basename "$(ls "${SYSROOT}"/lib/ld-musl-*.so.1)")"
ln -sf /usr/lib/libc.so "${DEST}/lib/${loader}"
for lib in libgcc_s.so.1 libstdc++.so.6; do
	cp -L "$(ls "${SYSROOT}"/lib*/${lib} | head -1)" "${DEST}/usr/lib/${lib}"
done

for p in $(sed 's/#.*//' "$ORDER"); do
	tree="${ROOT}/packages/${p}/dyn/${ARCH}"
	[ -d "$tree" ] || { echo "✗ ${p}: not built; run scripts/build-dyn-profile.sh ${PROFILE}" >&2; exit 1; }
	cp -a "${tree}/." "${DEST}/"
done
# Build-time only: headers, static archives, pkg-config and aclocal data.
rm -rf "${DEST}/usr/include" "${DEST}/usr/lib/pkgconfig" "${DEST}/usr/share/pkgconfig" \
	"${DEST}/usr/share/aclocal" "${DEST}/usr/share/gtk-doc" "${DEST}/usr/share/man" \
	"${DEST}/usr/share/doc" "${DEST}/usr/local"
find "${DEST}/usr/lib" -name '*.a' -delete
# foo-config scripts describe the build, for building against foo.
for f in "${DEST}"/usr/bin/*-config; do
	[ -f "$f" ] && [ "$(head -c 2 "$f")" = '#!' ] && rm -f "$f"
done
rm -f "${DEST}"/.isd-dyn-version
# Symbols are not needed on the guest. strip rewrites files and drops
# setuid/setgid bits (Xorg.wrap): note them and put them back.
special="$(find "${DEST}/usr" -type f -perm /6000 -printf '%m %p\n')"
find "${DEST}/usr/bin" "${DEST}/usr/sbin" "${DEST}/usr/lib" "${DEST}/usr/libexec" \
	-type f \( -perm -u+x -o -name '*.so*' \) 2>/dev/null |
	xargs -r "${SYSROOT%/*}/bin/${ISD_ARCH_TRIPLE}-strip" --strip-unneeded 2>/dev/null || true
while read -r mode file; do
	[ -n "$file" ] && chmod "$mode" "$file"
done <<< "$special"
# Package triggers: the caches built after install.
"${ROOT}/scripts/dyn-triggers.sh" "$DEST" "$ISD_ARCH_TRIPLE" "${SYSROOT}/lib/libc.so"
echo "✓ dynamic layer ${PROFILE} → ${DEST}"
