#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-only
#
# Build the caches a distribution's package triggers build after install
# (Alpine: shared-mime-info, glib, gtk-update-icon-cache, gdk-pixbuf):
# the MIME database, compiled GSettings schemas, icon theme caches, the
# gdk-pixbuf loader list and the fontconfig cache. A rootfs without them runs, but GTK cannot
# tell a PNG from its bytes and has no settings schema.
#
# Usage: dyn-triggers.sh <rootfs-dir> <triple> <musl-libc.so>
#
# The first three are architecture-independent files the host tools
# write. The loader list and the font cache come from the target's own
# tools, run with the target's loader (musl's libc.so is its dynamic
# loader); that needs a host of the same architecture. Without the font
# cache every client scans each font file at start-up, as a user cannot
# write the system cache.
set -euo pipefail

USAGE="usage: dyn-triggers.sh <rootfs-dir> <triple> <musl-libc.so>"
DEST="${1:?$USAGE}"
TRIPLE="${2:?$USAGE}"
LOADER="${3:?$USAGE}"

need() {
	command -v "$1" >/dev/null 2>&1 && return 0
	echo "✗ dyn-triggers: host tool $1 missing (package: $2)" >&2
	exit 1
}

if [ -d "${DEST}/usr/share/mime/packages" ]; then
	need update-mime-database shared-mime-info
	XDG_DATA_DIRS="${DEST}/usr/share" update-mime-database "${DEST}/usr/share/mime"
fi

if [ -d "${DEST}/usr/share/glib-2.0/schemas" ]; then
	need glib-compile-schemas libglib2.0-bin
	glib-compile-schemas "${DEST}/usr/share/glib-2.0/schemas"
fi

for theme in "${DEST}"/usr/share/icons/*/; do
	[ -f "${theme}index.theme" ] || continue
	need gtk-update-icon-cache gtk-update-icon-cache
	gtk-update-icon-cache -q -f -t "${theme}"
done

same_arch() {
	[ "$(uname -m)" = "${TRIPLE%%-*}" ] && return 0
	echo "✗ dyn-triggers: $1 needs a ${TRIPLE%%-*} host" >&2
	exit 1
}

query="${DEST}/usr/bin/gdk-pixbuf-query-loaders"
for dir in "${DEST}"/usr/lib/gdk-pixbuf-2.0/*/; do
	[ -d "${dir}loaders" ] && [ -x "$query" ] || continue
	same_arch "${dir}loaders.cache"
	# The tool records each module's path as given; the guest sees /usr.
	"$LOADER" --library-path "${DEST}/usr/lib" "$query" "${dir}"loaders/*.so |
		sed "s|${DEST}/|/|g" > "${dir}loaders.cache"
done

fccache="${DEST}/usr/bin/fc-cache"
if [ -x "$fccache" ] && [ -d "${DEST}/usr/share/fonts" ]; then
	same_arch "the fontconfig cache"
	# --sysroot reads the guest's /etc/fonts and writes its /var/cache.
	"$LOADER" --library-path "${DEST}/usr/lib" "$fccache" -s -f -y "${DEST}"
fi
