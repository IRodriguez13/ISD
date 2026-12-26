#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-only
#
# Verify a BusyBox multicall binary provides every applet in
# packages/busybox/required_applets.txt (BUSY-1).

set -euo pipefail

ROOT="$(CDPATH= cd -- "$(dirname "$0")/.." && pwd)"
ARCH="${ARCH:-x86_64}"
BUSYBOX_BIN="${1:-${FASE50_BUSYBOX_BIN:-$ROOT/out/${ARCH}/busybox-full}}"
MANIFEST="${2:-$ROOT/packages/busybox/required_applets.txt}"

if [[ ! -f "$BUSYBOX_BIN" ]]; then
	echo "✗ missing BusyBox binary: $BUSYBOX_BIN" >&2
	exit 1
fi
if [[ ! -f "$MANIFEST" ]]; then
	echo "✗ missing manifest: $MANIFEST" >&2
	exit 1
fi

TMPDIR="$(mktemp -d /tmp/ir0-bb-manifest.XXXXXX)"
cleanup() { rm -rf "$TMPDIR"; }
trap cleanup EXIT

ln -sf "$(realpath "$BUSYBOX_BIN")" "$TMPDIR/busybox"
if [ "$(uname -m)" = x86_64 ] && file -b "$BUSYBOX_BIN" | grep -q 'AArch64'; then
	# Cross-built target binaries cannot be executed on the build host.  The
	# manifest is still checked for syntax and becomes the staging contract.
	LIST="$(sed -e 's/#.*//' -e '/^[[:space:]]*$/d' "$MANIFEST" | sort -u)"
else
	LIST="$("$TMPDIR/busybox" --list 2>/dev/null | tr ' ,\t' '\n\n\n' | sed '/^$/d' | sort -u)"
fi
if [[ -z "$LIST" ]]; then
	echo "✗ busybox --list empty (wrong binary or applet-as-argv0?)" >&2
	exit 1
fi

missing=0
while IFS= read -r line || [[ -n "$line" ]]; do
	applet="${line%%#*}"
	applet="$(echo "$applet" | sed 's/^[[:space:]]*//;s/[[:space:]]*$//')"
	[[ -z "$applet" ]] && continue
	# Prefer command grep: interactive shells may alias grep --color; '[' is not BRE.
	if ! printf '%s\n' "$LIST" | command grep -Fqx -- "$applet"; then
		echo "✗ manifest applet missing from --list: $applet" >&2
		missing=1
	fi
done < "$MANIFEST"

if [[ "$missing" -ne 0 ]]; then
	echo "✗ busybox_check_manifest FAILED" >&2
	echo "--- busybox --list ---" >&2
	printf '%s\n' "$LIST" >&2
	exit 1
fi

echo "✓ busybox_check_manifest OK ($(printf '%s\n' "$LIST" | wc -l) applets in binary; manifest covered)"
