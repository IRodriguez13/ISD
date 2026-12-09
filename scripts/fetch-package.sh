#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-only
# Fetch and unpack one package from packages/<name>/{url,version,sha256,srcroot}.
# Downloads land in packages/<name>/dist and the verified tree in
# packages/<name>/src. Already-unpacked trees are left untouched so `make build`
# works offline.

set -euo pipefail

NAME="${1:?usage: fetch-package.sh <package>}"
# Do not let a caller's CDPATH contaminate the captured absolute path.
ROOT="$(CDPATH= cd -- "$(dirname "$0")/.." && pwd)"
PKG="${ROOT}/packages/${NAME}"

[ -d "$PKG" ] || { echo "✗ unknown package: $NAME" >&2; exit 1; }

# Optional custom fetch (e.g. packages/doom from IR0_ROOT — no tarball).
if [ -x "$PKG/fetch.sh" ] || [ -f "$PKG/fetch.sh" ]; then
	chmod +x "$PKG/fetch.sh"
	exec bash "$PKG/fetch.sh"
fi

URL="$(cat "$PKG/url")"
SRCROOT="$(cat "$PKG/srcroot")"
TARBALL="$(basename "$URL")"
# Upstream file names do not always match the archive URL (GitHub tag tarballs).
CHECKED_NAME="$(awk '{print $2}' "$PKG/sha256")"
[ -n "$CHECKED_NAME" ] && TARBALL="$CHECKED_NAME"

mkdir -p "$PKG/dist"

# A populated source tree is the immutable build input for this checkout.  Do
# not touch the network (or even require the archive) on subsequent builds;
# this is what makes offline rebuilds deterministic and cheap.
if [ -d "$PKG/src" ]; then
	echo "  FETCH   $NAME already unpacked (packages/$NAME/src)"
	exit 0
fi

verify_archive() {
	if command -v sha256sum >/dev/null 2>&1; then
		( cd "$PKG/dist" && sha256sum -c "$PKG/sha256" >/dev/null )
	elif command -v shasum >/dev/null 2>&1; then
		# macOS/some BSDs — accept if present on exotic hosts
		( cd "$PKG/dist" && awk '{print $1"  "$2}' "$PKG/sha256" | shasum -a 256 -c >/dev/null )
	else
		echo "✗ need sha256sum (or shasum) to verify $NAME" >&2
		return 1
	fi
}

download_archive() {
	local tmp
	tmp="$(mktemp "$PKG/dist/.${TARBALL}.download.XXXXXX")"
	trap 'rm -f "$tmp"' RETURN
	echo "  FETCH   $NAME → $TARBALL"
	# Never leave a truncated archive at the canonical cache path.  A failed
	# transfer can therefore be retried safely on the next invocation.
	curl -fL --retry 2 --retry-delay 1 --connect-timeout 15 "$URL" -o "$tmp"
	mv -f "$tmp" "$PKG/dist/$TARBALL"
	trap - RETURN
}

# Existing archives are reused.  If verification proves corruption, remove
# only that cache entry and fetch one clean copy; never silently use it.
if [ -f "$PKG/dist/$TARBALL" ]; then
	if ! verify_archive; then
		echo "  FETCH   $NAME cached archive failed checksum; refreshing" >&2
		rm -f "$PKG/dist/$TARBALL"
		download_archive
		verify_archive
	fi
else
	download_archive
	verify_archive
fi
echo "  FETCH   $NAME checksum OK"

TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
tar -xf "$PKG/dist/$TARBALL" -C "$TMP"
[ -d "$TMP/$SRCROOT" ] || { echo "✗ $NAME: missing $SRCROOT in archive" >&2; exit 1; }
mv "$TMP/$SRCROOT" "$PKG/src"

chmod +x "$ROOT/scripts/apply-isd-patches.sh"
"$ROOT/scripts/apply-isd-patches.sh" "$NAME"

echo "✓ fetch $NAME OK"
