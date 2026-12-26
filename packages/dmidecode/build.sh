#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-only
# Build dmidecode static musl: it reads SMBIOS from /sys/firmware/dmi/tables,
# as on Linux, so it shows what the kernel hands userspace on every ISA.

set -euo pipefail
JOBS="${ISD_JOBS:-2}"

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
# shellcheck disable=SC1091
source "${ROOT}/scripts/toolchain.sh"
PKG="${ROOT}/packages/dmidecode"
SRC="${PKG}/src"
OUT_DIR="${PRODUCT_OUT}/stage-bin"
if [ ! -d "$SRC" ]; then
	echo "✗ missing dmidecode source; run: make fetch" >&2
	exit 1
fi

mkdir -p "$OUT_DIR"
echo "  DMIDEC  Building $(cat "${PKG}/version") static (${ARCH})..."
make -s -C "$SRC" clean >/dev/null 2>&1 || true
make -s -j"$JOBS" -C "$SRC" dmidecode \
	CC="$CC" \
	CFLAGS="-Os -fno-pie -W -Wall -D_FILE_OFFSET_BITS=64" \
	LDFLAGS="-static -no-pie"
install -m 0755 "$SRC/dmidecode" "$OUT_DIR/dmidecode"
if file "$OUT_DIR/dmidecode" | grep -q dynamically; then
	echo "✗ dmidecode is dynamically linked" >&2
	exit 1
fi
"$STRIP" "$OUT_DIR/dmidecode" 2>/dev/null || true
echo "✓ build dmidecode OK → $OUT_DIR/dmidecode ($(wc -c < "$OUT_DIR/dmidecode") bytes)"
