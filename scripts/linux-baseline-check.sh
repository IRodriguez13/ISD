#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-only
# Check the userspace contract that must remain runnable on ordinary Linux.
set -euo pipefail

TREE="${1:?usage: linux-baseline-check.sh ROOTFS}"
ARCH="${ARCH:-x86_64}"
fail=0
need() {
    if [ ! -e "$TREE/$1" ]; then
        echo "✗ Linux baseline missing /$1" >&2
        fail=1
    fi
}
[ -d "$TREE" ] || { echo "✗ missing rootfs: $TREE" >&2; exit 1; }

# These paths are ordinary Linux/Unix userspace contracts.  Device, procfs,
# and IR0-specific service details are intentionally outside this check.
for path in bin/sh sbin/init etc/passwd etc/group etc/os-release; do
    need "$path"
done
if [ -d "$TREE/tmp" ]; then
    mode=$(stat -c '%a' "$TREE/tmp")
    [ "$mode" = 1777 ] || { echo "✗ Linux baseline /tmp mode=$mode (want 1777)" >&2; fail=1; }
else
    echo "✗ Linux baseline missing /tmp" >&2
    fail=1
fi

# Host execution is best-effort.  A cross-ISA image is SKIP, not a false
# failure; if the staged binary executes on this host, its shell must work.
busybox=
for candidate in "$TREE/bin/busybox" "$TREE/usr/bin/busybox" "$TREE/usr/bin/busybox-full"; do
    if [ -x "$candidate" ]; then busybox=$candidate; break; fi
done
if [ -n "$busybox" ]; then
    if "$busybox" true >/dev/null 2>&1; then
        "$busybox" sh -c 'exit 0' >/dev/null 2>&1 \
            && echo "✓ Linux baseline host probe: busybox/sh" \
            || { echo "✗ Linux baseline busybox shell probe failed" >&2; fail=1; }
    else
        echo "· Linux baseline host probe: SKIP (cross-ISA or unavailable loader)"
    fi
else
    echo "· Linux baseline host probe: SKIP (no BusyBox executable in staged tree)"
fi
[ "$fail" -eq 0 ] || exit 1
echo "✓ linux-baseline-check OK ARCH=$ARCH TREE=$TREE"
