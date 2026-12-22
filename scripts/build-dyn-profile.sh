#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-only
#
# build-dyn-profile.sh — every package of a dynamic profile, in the order
# of dyn/<profile>.order, each through scripts/build-dyn.sh.
#
#   build-dyn-profile.sh <profile>
#
# A package whose build.sh is already a build-dyn.sh recipe runs it; one
# whose recipe is static gives its shared build in packages/<p>/dyn.conf,
# a bash snippet setting SYSTEM and ARGS (and exporting what the build
# needs), sourced with STAGING and ARCH set. A package built at its
# recipe's version is skipped.
set -euo pipefail
ROOT="$(CDPATH= cd -- "$(dirname "$0")/.." && pwd)"
source "${ROOT}/scripts/arch-policy.sh"
ARCH="$(isd_arch_canonical "${ARCH:-x86_64}")"
export ARCH
PROFILE="${1:?usage: build-dyn-profile.sh <profile>}"
ORDER="${ROOT}/dyn/${PROFILE}.order"
STAGING="${ROOT}/out/${ARCH}/dyn-sysroot"
[ -f "$ORDER" ] || { echo "✗ no ${ORDER}" >&2; exit 1; }

for p in $(sed 's/#.*//' "$ORDER"); do
	pkg="${ROOT}/packages/${p}"
	stamp="${pkg}/dyn/${ARCH}/.isd-dyn-version"
	want="$(cat "${pkg}/version")"
	if [ -f "$stamp" ] && [ "$(cat "$stamp")" = "$want" ]; then
		continue
	fi
	[ -d "${pkg}/src" ] || "${ROOT}/scripts/fetch-package.sh" "$p"
	if [ -f "${pkg}/dyn.conf" ]; then
		(
			SYSTEM=""
			ARGS=()
			# shellcheck disable=SC1090
			source "${pkg}/dyn.conf"
			exec "${ROOT}/scripts/build-dyn.sh" "$p" "$SYSTEM" "${ARGS[@]}"
		)
	elif grep -q 'build-dyn\.sh\|build-toolchain\.sh' "${pkg}/build.sh"; then
		bash "${pkg}/build.sh"
	else
		echo "✗ ${p}: neither dyn.conf nor a build-dyn.sh recipe" >&2
		exit 1
	fi
	mkdir -p "$(dirname "$stamp")"
	echo "$want" > "$stamp"
done
echo "✓ dynamic profile ${PROFILE} (${ARCH})"
