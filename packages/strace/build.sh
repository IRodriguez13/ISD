#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-only
# Build strace static musl: traces a program's system calls through ptrace,
# on Linux and on IR0 alike, to compare the two kernels' answers.

set -euo pipefail
JOBS="${ISD_JOBS:-2}"

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
# shellcheck disable=SC1091
source "${ROOT}/scripts/toolchain.sh"
PKG="${ROOT}/packages/strace"
SRC="${PKG}/src"
OUT_DIR="${PRODUCT_OUT}/stage-bin"
if [ ! -d "$SRC" ]; then
	echo "✗ missing strace source; run: make fetch" >&2
	exit 1
fi

# The kernel headers are the IR0 target UAPI, never the build host's.
UAPI_INC="${SYSROOT:?SYSROOT (IR0 UAPI) not set}/usr/include"
CPPFLAGS_T="-idirafter ${UAPI_INC}"
mkdir -p "$OUT_DIR"
cd "$SRC"

echo "  STRACE  Configuring $(cat "${PKG}/version") static..."
make distclean >/dev/null 2>&1 || true
cfg_log="${PKG}/configure-${ARCH}.log"
if ! CC="$CC" \
	CFLAGS="-Os" \
	CPPFLAGS="$CPPFLAGS_T" \
	LDFLAGS="-static" \
	./configure \
	--host="${TARGET_TRIPLE}" \
	--prefix=/usr \
	--enable-mpers=no \
	--disable-gcc-Werror \
	--without-libunwind \
	--without-libdw \
	--without-libselinux \
	>"${cfg_log}" 2>&1; then
	tail -40 "${cfg_log}" >&2
	exit 1
fi

echo "  STRACE  Building..."
make -s -j"$JOBS" -C bundled
make -s -j"$JOBS" -C src all
install -m 0755 src/strace "$OUT_DIR/strace"
if file "$OUT_DIR/strace" | grep -q dynamically; then
	echo "✗ strace is dynamically linked" >&2
	exit 1
fi
strip "$OUT_DIR/strace" 2>/dev/null || true
echo "✓ build strace OK → $OUT_DIR/strace ($(wc -c < "$OUT_DIR/strace") bytes)"
