#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-only
# Fast host preflight for the semantic `make build` / `make run` workflow.
set -euo pipefail

ROOT=$(CDPATH= cd -- "$(dirname "$0")/.." && pwd)
IR0_ROOT=${IR0_ROOT:-"$ROOT/../IR0"}
ARCH=${ARCH:-x86_64}
PROFILE=${PROFILE:-desktop}
fail=0

need() {
	if command -v "$1" >/dev/null 2>&1; then
		echo "  OK   $1"
	else
		echo "  MISS $1 ($2)"
		fail=1
	fi
}

echo "ISD host doctor"
echo "  root:    $ROOT"
echo "  IR0:     $IR0_ROOT"
echo "  target:  $ARCH / $PROFILE"

# Match the Makefile's bounded scheduler closely enough to make resource
# decisions visible before a long build.  This is informational; Make remains
# the source of truth and explicit -j/ISD_JOBS values still win there.
host_cpus=$(nproc 2>/dev/null || getconf _NPROCESSORS_ONLN 2>/dev/null || echo 1)
host_mem_mb=$(awk '/MemAvailable:/ {print int($2/1024); exit}' /proc/meminfo 2>/dev/null || echo 1024)
mem_jobs=$((host_mem_mb / 1024)); [ "$mem_jobs" -gt 0 ] || mem_jobs=1
build_jobs=$host_cpus
[ "$build_jobs" -lt "$mem_jobs" ] || build_jobs=$mem_jobs
[ "$build_jobs" -gt 4 ] && build_jobs=4
[ "$build_jobs" -gt 0 ] || build_jobs=1
echo "  plan:    ${build_jobs} package workers / ${ISD_JOBS:-1} inner job per worker"

need bash "required by the build scripts"
need python3 "configuration and rootfs tools"
need make "build orchestration"
need gcc "host helper compilation"
need xorriso "ISO generation (IR0 integration)"
need grub-mkrescue "IR0 boot ISO generation"
qemu_arch=$(printf '%s' "$ARCH" | sed \
	-e 's/^x86-64$/x86_64/' -e 's/^amd64$/x86_64/' \
	-e 's/^arm64$/aarch64/' -e 's/^arm$/aarch64/')
if [[ "$qemu_arch" != x86_64 && "$qemu_arch" != aarch64 ]]; then
	echo "  FAIL unknown ISA: $ARCH"
	fail=1
else
	need "qemu-system-$qemu_arch" "QEMU $qemu_arch smoke"
fi

read -r userland _ < <(python3 "$ROOT/scripts/isdconfig.py" --profile "$PROFILE" userland 2>/dev/null) || userland=busybox
if [[ "$userland" == debian ]]; then
	need "${MMDEBSTRAP:-mmdebstrap}" "Debian images: apt install mmdebstrap"
fi

if [[ ! -x "$IR0_ROOT/scripts/run_qemu.sh" ]]; then
	echo "  MISS IR0 scripts/run_qemu.sh"
	fail=1
else
	echo "  OK   IR0 QEMU runner"
fi

if [[ ! -d "$ROOT/packages/arch/${ARCH/x86-64/x86_64}" && ! -d "$ROOT/packages/arch/$ARCH" ]]; then
	echo "  WARN no exact package policy directory for $ARCH (aliases may still resolve)"
fi

if [[ -f "$ROOT/scripts/isdconfig.py" ]]; then
	if PROFILE="$PROFILE" ARCH="$ARCH" python3 "$ROOT/scripts/isdconfig.py" plan >/tmp/isd-doctor-plan.$$.txt 2>&1; then
		echo "  OK   selected package plan is buildable"
	else
		echo "  FAIL selected package plan is not buildable"
	sed -n '1,12p' /tmp/isd-doctor-plan.$$.txt
	fail=1
	fi
	rm -f /tmp/isd-doctor-plan.$$.txt
fi

if command -v df >/dev/null 2>&1; then
	free_kb=$(df -Pk "$ROOT" | awk 'NR==2 {print $4}')
	if [[ ${free_kb:-0} -lt 1048576 ]]; then
		echo "  WARN less than 1 GiB free in the ISD filesystem"
	else
		echo "  OK   disk headroom $(awk -v kb="$free_kb" 'BEGIN {printf "%.1f GiB", kb/1048576}')"
	fi
fi

if (( fail )); then
	echo "✗ doctor found blockers"
	exit 1
fi
echo "✓ doctor OK"
