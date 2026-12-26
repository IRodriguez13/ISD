#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-only
# Build fastfetch static: it reads the system the way it does on Linux
# (/proc, /sys, os-release, uname), so it shows what the kernel hands
# userspace. Optional libraries are left out (no pkg-config): the
# modules that need them fall back to the kernel interfaces. The Linux
# UAPI headers come from IR0's sysroot (make headers), after the libc's.
#
# Built with the ISA's glibc toolchain, static: fastfetch is C23, and the
# musl 1.2.4 headers distributions ship declare basename() in a way C23
# rejects (fixed in musl 1.2.5).

set -euo pipefail
JOBS="${ISD_JOBS:-2}"

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
# shellcheck disable=SC1091
source "${ROOT}/scripts/toolchain.sh"
PKG="${ROOT}/packages/fastfetch"
SRC="${PKG}/src"
BUILD="${PKG}/build-${ARCH}"
OUT_DIR="${PRODUCT_OUT}/stage-bin"
if [ ! -f "$SRC/CMakeLists.txt" ]; then
	echo "✗ missing fastfetch source; run: make fetch" >&2
	exit 1
fi
FF_CC="${FASTFETCH_CC:-${ISD_ARCH_GLIBC_TRIPLE}-gcc}"
FF_STRIP="${FF_CC%-*}-strip"
command -v "$FF_CC" >/dev/null || { echo "✗ fastfetch needs $FF_CC" >&2; exit 1; }
command -v cmake >/dev/null || { echo "✗ fastfetch needs cmake on the host" >&2; exit 1; }

mkdir -p "$OUT_DIR"
echo "  FFETCH  Building $(cat "${PKG}/version") static (${ARCH})..."
# The logo table is generated at configure time: configure afresh.
rm -rf "$BUILD"
mkdir -p "$BUILD"
LOG="$BUILD/build.log"
cmake -S "$SRC" -B "$BUILD" -DCMAKE_BUILD_TYPE=Release \
	-DCMAKE_C_COMPILER="$FF_CC" \
	-DCMAKE_SYSTEM_NAME=Linux \
	-DCMAKE_C_FLAGS="-idirafter ${SYSROOT}/usr/include" \
	-DCMAKE_EXE_LINKER_FLAGS="-static" \
	-DCMAKE_DISABLE_FIND_PACKAGE_PkgConfig=ON \
	-DPKG_CONFIG_EXECUTABLE=/bin/false \
	-DBUILD_TESTS=OFF -DBUILD_FLASHFETCH=OFF \
	-DENABLE_SYSTEM_YYJSON=OFF >"$LOG" 2>&1 ||
	{ tail -20 "$LOG" >&2; exit 1; }
cmake --build "$BUILD" -j"$JOBS" --target fastfetch >>"$LOG" 2>&1 ||
	{ tail -20 "$LOG" >&2; exit 1; }
install -m 0755 "$BUILD/fastfetch" "$OUT_DIR/fastfetch"
if file "$OUT_DIR/fastfetch" | grep -q dynamically; then
	echo "✗ fastfetch is dynamically linked" >&2
	exit 1
fi
"$FF_STRIP" "$OUT_DIR/fastfetch" 2>/dev/null || true
echo "✓ build fastfetch OK → $OUT_DIR/fastfetch ($(wc -c < "$OUT_DIR/fastfetch") bytes)"
