#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-only
#
# build-toolchain.sh — the <triple>-gcc/g++ toolchain of dynamic profiles:
# binutils, a C-only gcc, musl, then gcc with C and C++ and shared
# libstdc++/libgcc_s, installed in toolchain/<arch> with the sysroot in
# toolchain/<arch>/<triple> (musl-cross-make layout: include/ and lib/ at
# the sysroot top, no usr/). The static profiles keep scripts/toolchain.sh.
#
#   build-toolchain.sh binutils|musl|gcc   build up to that stage
#   build-toolchain.sh intltool            the build host's intltool
#   build-toolchain.sh gmp|mpfr|mpc        nothing: gcc builds them in tree
#
# Each stage is stamped in the prefix and runs once.
set -euo pipefail

ROOT="$(CDPATH= cd -- "$(dirname "$0")/.." && pwd)"
source "${ROOT}/scripts/arch-policy.sh"
ARCH="$(isd_arch_canonical "${ARCH:-x86_64}")"
isd_arch_load "$ARCH"
TRIPLE="$ISD_ARCH_TRIPLE"
PREFIX="${ISD_DYN_TOOLCHAIN:-${ROOT}/toolchain/${ARCH}}"
SYSROOT="${PREFIX}/${TRIPLE}"
BUILD="${ROOT}/out/${ARCH}/toolchain-build"
JOBS="${JOBS:-$(nproc)}"
STAGE="${1:?usage: build-toolchain.sh binutils|musl|gcc|intltool|gmp|mpfr|mpc}"

export PATH="${PREFIX}/bin:${PATH}"

src()
{
	local dir="${ROOT}/packages/$1/src"

	[ -d "$dir" ] || { echo "✗ missing $1 source; run: scripts/fetch-package.sh $1" >&2; exit 1; }
	echo "$dir"
}

stamp() { echo "${PREFIX}/.stamp-$1"; }

done_stage() { [ -f "$(stamp "$1")" ]; }

mark() { mkdir -p "$PREFIX"; touch "$(stamp "$1")"; }

build_binutils()
{
	done_stage binutils && return 0
	echo "  TOOLCHAIN binutils ($TRIPLE)"
	rm -rf "${BUILD}/binutils"
	mkdir -p "${BUILD}/binutils"
	cd "${BUILD}/binutils"
	"$(src binutils)/configure" --target="$TRIPLE" --prefix="$PREFIX" \
		--with-sysroot="$SYSROOT" --disable-nls --disable-werror \
		--disable-multilib --disable-gprofng
	make -j"$JOBS" MAKEINFO=true
	make MAKEINFO=true install
	mark binutils
}

# intltool runs on the build host (Xfce's configure needs it): a perl
# tool installed next to the cross compilers, in the PATH of build-dyn.sh.
build_intltool()
{
	done_stage intltool && return 0
	echo "  TOOLCHAIN intltool (build host)"
	rm -rf "${BUILD}/intltool"
	mkdir -p "${BUILD}/intltool"
	cd "${BUILD}/intltool"
	"$(src intltool)/configure" --prefix="$PREFIX"
	make -j"$JOBS"
	make install
	mark intltool
}

# gmp, mpfr and mpc are built by gcc from links in its tree.
link_gcc_deps()
{
	local gcc dep

	gcc="$(src gcc)"
	for dep in gmp mpfr mpc; do
		[ -e "${gcc}/${dep}" ] || ln -s "$(src "$dep")" "${gcc}/${dep}"
	done
}

build_gcc1()
{
	done_stage gcc1 && return 0
	build_binutils
	link_gcc_deps
	echo "  TOOLCHAIN gcc stage 1 (C, no libc)"
	rm -rf "${BUILD}/gcc1"
	mkdir -p "${BUILD}/gcc1"
	cd "${BUILD}/gcc1"
	"$(src gcc)/configure" --target="$TRIPLE" --prefix="$PREFIX" \
		--with-sysroot="$SYSROOT" --with-native-system-header-dir=/include \
		--with-newlib --without-headers \
		--enable-languages=c --disable-shared --disable-threads \
		--disable-multilib --disable-nls --disable-libssp \
		--disable-libgomp --disable-libquadmath --disable-libatomic \
		--disable-libsanitizer --disable-libvtv --disable-libitm
	make -j"$JOBS" all-gcc all-target-libgcc
	make install-gcc install-target-libgcc
	mark gcc1
}

build_musl()
{
	done_stage musl && return 0
	build_gcc1
	echo "  TOOLCHAIN musl"
	rm -rf "${BUILD}/musl"
	mkdir -p "${BUILD}/musl"
	cd "${BUILD}/musl"
	CC="${TRIPLE}-gcc" CROSS_COMPILE="${TRIPLE}-" \
		"$(src musl)/configure" --prefix= --target="$TRIPLE" \
		--syslibdir=/lib
	make -j"$JOBS" MAKEINFO=true
	make DESTDIR="$SYSROOT" install
	mark musl
}

build_gcc()
{
	done_stage gcc && return 0
	build_musl
	link_gcc_deps
	echo "  TOOLCHAIN gcc (C, C++, shared runtime)"
	rm -rf "${BUILD}/gcc"
	mkdir -p "${BUILD}/gcc"
	cd "${BUILD}/gcc"
	"$(src gcc)/configure" --target="$TRIPLE" --prefix="$PREFIX" \
		--with-sysroot="$SYSROOT" --with-native-system-header-dir=/include \
		--enable-languages=c,c++ \
		--enable-shared --enable-threads=posix --enable-tls \
		--disable-multilib --disable-nls --disable-libsanitizer \
		--disable-libvtv --disable-libitm --enable-libstdcxx-time \
		--enable-default-pie --enable-initfini-array
	# libstdc++'s __FILE__ (debug mode, ryu asserts) must not carry the
	# build host's paths into the guest.
	local flags="-g -O2 -ffile-prefix-map=${ROOT}/="
	make -j"$JOBS" MAKEINFO=true CFLAGS_FOR_TARGET="$flags" CXXFLAGS_FOR_TARGET="$flags"
	make MAKEINFO=true install
	mark gcc
}

case "$STAGE" in
binutils) build_binutils ;;
gcc1) build_gcc1 ;;
musl) build_musl ;;
gcc) build_gcc ;;
intltool) build_intltool ;;
gmp | mpfr | mpc) src "$STAGE" >/dev/null ;;
*) echo "✗ unknown toolchain stage: $STAGE" >&2; exit 2 ;;
esac
echo "✓ toolchain $STAGE ($TRIPLE in $PREFIX)"
