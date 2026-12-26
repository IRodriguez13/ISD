#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-only
#
# build-dyn.sh — one package of a dynamic profile, built with the shared
# musl toolchain of scripts/build-toolchain.sh (toolchain/<arch>).
#
#   build-dyn.sh <package> autotools|meson|zlib|make|fonts [args...]
#
# The package is configured out of tree in out/<arch>/dyn-build/<package>,
# installed with DESTDIR into packages/<package>/dyn/<arch> (what the
# rootfs takes), and merged into the staging sysroot out/<arch>/dyn-sysroot
# that the packages after it compile and link against. pkg-config only
# looks there (PKG_CONFIG_LIBDIR) and prefixes its paths with it
# (PKG_CONFIG_SYSROOT_DIR), so nothing of the build host leaks in.
set -euo pipefail
ROOT="$(CDPATH= cd -- "$(dirname "$0")/.." && pwd)"
source "${ROOT}/scripts/arch-policy.sh"
ARCH="$(isd_arch_canonical "${ARCH:-x86_64}")"
isd_arch_load "$ARCH"
TRIPLE="$ISD_ARCH_TRIPLE"
TOOLCHAIN="${ISD_DYN_TOOLCHAIN:-${ROOT}/toolchain/${ARCH}}"
STAGING="${ROOT}/out/${ARCH}/dyn-sysroot"
NAME="${1:?usage: build-dyn.sh <package> autotools|meson|zlib [args...]}"
SYSTEM="${2:?usage: build-dyn.sh <package> autotools|meson|zlib [args...]}"
shift 2
PKG="${ROOT}/packages/${NAME}"
SRC="${PKG}/src"
DEST="${PKG}/dyn/${ARCH}"
BUILD="${ROOT}/out/${ARCH}/dyn-build/${NAME}"
JOBS="${ISD_JOBS:-$(nproc)}"

case "$JOBS" in
*[!0-9]*|''|0) echo "✗ ISD_JOBS must be a positive integer" >&2; exit 2 ;;
esac
[ -x "${TOOLCHAIN}/bin/${TRIPLE}-gcc" ] ||
	{ echo "✗ no ${TRIPLE}-gcc in ${TOOLCHAIN}; run: scripts/build-toolchain.sh gcc" >&2; exit 1; }
[ -d "$SRC" ] || { echo "✗ missing ${NAME} source; run: scripts/fetch-package.sh ${NAME}" >&2; exit 1; }
"${ROOT}/scripts/apply-isd-patches.sh" "${NAME}"

export PATH="${TOOLCHAIN}/bin:${PATH}"
export CC="${TRIPLE}-gcc" CXX="${TRIPLE}-g++" AR="${TRIPLE}-ar"
export RANLIB="${TRIPLE}-ranlib" STRIP="${TRIPLE}-strip" NM="${TRIPLE}-nm"
export LD="${TRIPLE}-ld" OBJCOPY="${TRIPLE}-objcopy"
export PKG_CONFIG="pkg-config"
export PKG_CONFIG_SYSROOT_DIR="$STAGING"
export PKG_CONFIG_LIBDIR="${STAGING}/usr/lib/pkgconfig:${STAGING}/usr/share/pkgconfig"
unset PKG_CONFIG_PATH
# The sysroot prefixes -I and -L only: variables (prefix, fontrootdir...)
# keep the target's paths, which programs bake in for run time. A build
# that reads files through a variable names the staging copy explicitly.
export PKG_CONFIG_FDO_SYSROOT_RULES=1
# A recipe may export ISD_EXTRA_CPPFLAGS (no spaces inside a flag): a
# definition the C library lacks, never a change to the package's code.
EXTRA_CPPFLAGS="${ISD_EXTRA_CPPFLAGS:-}"
export CPPFLAGS="-I${STAGING}/usr/include${EXTRA_CPPFLAGS:+ ${EXTRA_CPPFLAGS}}"
# __FILE__ (assertions, g_return_if_fail) must not carry the build host's
# paths: sources read as <package>/..., staged headers as /usr/include/...
PREFIX_MAP="-ffile-prefix-map=${ROOT}/= -ffile-prefix-map=${STAGING}/=/ -ffile-prefix-map=${SRC}=${NAME}"
export CFLAGS="-O2 -pipe ${PREFIX_MAP}"
export CXXFLAGS="-O2 -pipe ${PREFIX_MAP}"
export LDFLAGS="-L${STAGING}/usr/lib -Wl,-rpath-link,${STAGING}/usr/lib"
# Answers for the autoconf run tests a cross build cannot run.
export CONFIG_SITE="${ROOT}/dyn/musl.config.site"

mkdir -p "$STAGING/usr/lib" "$STAGING/usr/include"
# The Linux UAPI headers (<linux/*.h>, <asm/*.h>) are IR0's, as the
# kernel the programs run on.
# install-uapi.sh owns its destination's usr/include: install there, then
# copy into the staging sysroot.
if [ ! -f "${STAGING}/usr/include/linux/limits.h" ]; then
	IR0_UAPI_SYSROOT="${ROOT}/out/${ARCH}/dyn-uapi" ARCH="$ARCH" \
		"${ROOT}/scripts/install-uapi.sh" > /dev/null
	cp -a "${ROOT}/out/${ARCH}/dyn-uapi/usr/include/." "${STAGING}/usr/include/"
fi
rm -rf "$BUILD" "$DEST"
mkdir -p "$BUILD" "$DEST"

meson_cross()
{
	local f="${BUILD}/cross.ini"
	local cpu="${ISD_ARCH_MESON_CPU:-$ARCH}"
	local family="${ISD_ARCH_MESON_FAMILY:-$ARCH}"

	cat > "$f" <<EOF
[binaries]
c = '${CC}'
cpp = '${CXX}'
ar = '${AR}'
strip = '${STRIP}'
nm = '${NM}'
pkg-config = 'pkg-config'
# Code generators run on the build host: its own glib tools, not the
# target's in the staging sysroot.
glib-compile-resources = '/usr/bin/glib-compile-resources'
glib-compile-schemas = '/usr/bin/glib-compile-schemas'
glib-mkenums = '/usr/bin/glib-mkenums'
glib-genmarshal = '/usr/bin/glib-genmarshal'
gdbus-codegen = '/usr/bin/gdbus-codegen'

[built-in options]
c_args = ['-I${STAGING}/usr/include', $(printf "'%s', " ${PREFIX_MAP} ${EXTRA_CPPFLAGS} | sed 's/, $//')]
cpp_args = ['-I${STAGING}/usr/include', $(printf "'%s', " ${PREFIX_MAP} ${EXTRA_CPPFLAGS} | sed 's/, $//')]
c_link_args = ['-L${STAGING}/usr/lib', '-Wl,-rpath-link,${STAGING}/usr/lib']
cpp_link_args = ['-L${STAGING}/usr/lib', '-Wl,-rpath-link,${STAGING}/usr/lib']

[properties]
sys_root = '${STAGING}'
pkg_config_libdir = '${PKG_CONFIG_LIBDIR}'

[host_machine]
system = 'linux'
cpu_family = '${family}'
cpu = '${cpu}'
endian = 'little'
EOF
	echo "$f"
}

echo "  DYN     ${NAME} (${SYSTEM})"
case "$SYSTEM" in
autotools)
	# Tarballs older than musl ship a config.sub that rejects *-linux-musl:
	# refresh it and config.guess from the host's automake (as Alpine's
	# default_prepare does). Build tooling only; the program is untouched.
	if ! "${SRC}/config.sub" "$TRIPLE" > /dev/null 2>&1; then
		aux="$(dirname "$(ls /usr/share/automake-*/config.sub | sort -V | tail -1)")"
		find "$SRC" -name config.sub -exec cp "${aux}/config.sub" {} \;
		find "$SRC" -name config.guess -exec cp "${aux}/config.guess" {} \;
	fi
	(cd "$BUILD" && "${SRC}/configure" --host="$TRIPLE" --build="$(gcc -dumpmachine)" \
		--prefix=/usr --libdir=/usr/lib --sysconfdir=/etc --localstatedir=/var \
		--enable-shared --disable-static "$@" > configure.log 2>&1) ||
		{ tail -30 "${BUILD}/configure.log" >&2; exit 1; }
	make -C "$BUILD" -j"$JOBS" > "${BUILD}/make.log" 2>&1 ||
		{ tail -30 "${BUILD}/make.log" >&2; exit 1; }
	make -C "$BUILD" DESTDIR="$DEST" install > "${BUILD}/install.log" 2>&1 ||
		{ tail -30 "${BUILD}/install.log" >&2; exit 1; }
	;;
meson)
	cross="$(meson_cross)"
	meson setup "$BUILD/b" "$SRC" --cross-file "$cross" --prefix=/usr \
		--libdir=lib --sysconfdir=/etc --localstatedir=/var \
		--buildtype=release --default-library=shared --wrap-mode=nodownload \
		"$@" > "${BUILD}/configure.log" 2>&1 ||
		{ tail -30 "${BUILD}/configure.log" >&2; exit 1; }
	ninja -C "$BUILD/b" -j"$JOBS" > "${BUILD}/make.log" 2>&1 ||
		{ tail -30 "${BUILD}/make.log" >&2; exit 1; }
	DESTDIR="$DEST" ninja -C "$BUILD/b" install > "${BUILD}/install.log" 2>&1 ||
		{ tail -30 "${BUILD}/install.log" >&2; exit 1; }
	;;
zlib)
	# zlib's own configure: no --host; CHOST names the cross tools.
	cp -a "${SRC}/." "$BUILD/"
	(cd "$BUILD" && CHOST="$TRIPLE" ./configure --prefix=/usr --shared "$@" \
		> configure.log 2>&1) || { tail -30 "${BUILD}/configure.log" >&2; exit 1; }
	make -C "$BUILD" -j"$JOBS" > "${BUILD}/make.log" 2>&1 ||
		{ tail -30 "${BUILD}/make.log" >&2; exit 1; }
	make -C "$BUILD" DESTDIR="$DEST" install > "${BUILD}/install.log" 2>&1 ||
		{ tail -30 "${BUILD}/install.log" >&2; exit 1; }
	rm -f "${DEST}/usr/lib/libz.a"
	;;
make)
	# A plain Makefile honouring CC, PREFIX and DESTDIR, built in a copy.
	cp -a "${SRC}/." "$BUILD/"
	make -C "$BUILD" -j"$JOBS" PREFIX=/usr "$@" > "${BUILD}/make.log" 2>&1 ||
		{ tail -30 "${BUILD}/make.log" >&2; exit 1; }
	make -C "$BUILD" PREFIX=/usr DESTDIR="$DEST" "$@" install > "${BUILD}/install.log" 2>&1 ||
		{ tail -30 "${BUILD}/install.log" >&2; exit 1; }
	find "${DEST}/usr/lib" -maxdepth 1 -name '*.a' -delete
	;;
fonts)
	# Prebuilt font files: copied, nothing compiled.
	mkdir -p "${DEST}/usr/share/fonts/${NAME}"
	find "$SRC" \( -name '*.ttf' -o -name '*.otf' \) \
		-exec cp {} "${DEST}/usr/share/fonts/${NAME}/" \;
	;;
*)
	echo "✗ ${NAME}: unknown build system ${SYSTEM}" >&2
	exit 2
	;;
esac

# Some installs leave files read-only (Xorg.wrap is r-sr-xr-x): the owner
# may write what it owns, so the cleanup below and later merges can.
chmod -R u+w "$DEST"
python3 "${ROOT}/scripts/dyn-runpath.py" "$DEST"
# libtool archives point at DESTDIR-less paths: the .pc files are enough.
find "$DEST" -name '*.la' -delete
# meson and some autotools packages put x86_64 libraries in lib64.
if [ -d "${DEST}/usr/lib64" ]; then
	cp -a "${DEST}/usr/lib64/." "${DEST}/usr/lib/"
	rm -rf "${DEST}/usr/lib64"
fi
cp -a "${DEST}/." "$STAGING/"
echo "✓ ${NAME} → ${DEST}"
