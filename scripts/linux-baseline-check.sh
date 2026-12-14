#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-only
# Check the userspace contract that must remain runnable on ordinary Linux.
set -euo pipefail

TREE="${1:?usage: linux-baseline-check.sh ROOTFS}"
ARCH="${ARCH:-x86_64}"
PROFILE="${PROFILE:-minimal}"
fail=0
need() {
    if [ ! -e "$TREE/$1" ]; then
        echo "✗ Linux baseline missing /$1" >&2
        fail=1
    fi
}
[ -d "$TREE" ] || { echo "✗ missing rootfs: $TREE" >&2; exit 1; }

profile_conf="$(CDPATH= cd -- "$(dirname "$0")/.." && pwd)/profiles/${PROFILE}/profile.conf"
libc="${LIBC:-musl}"
init="${INIT_SYSTEM:-unknown}"
if [ -f "$profile_conf" ]; then
    configured_libc=$(grep -E '^LIBC=' "$profile_conf" | tail -1 | cut -d= -f2- | tr -d '[:space:]' || true)
    configured_init=$(grep -E '^INIT_SYSTEM=' "$profile_conf" | tail -1 | cut -d= -f2- | tr -d '[:space:]' || true)
    [ -n "$configured_libc" ] && libc="$configured_libc"
    [ -n "$configured_init" ] && init="$configured_init"
fi
# A custom menu selection is authoritative over the named profile, just as it
# is for rootfs staging.  Keep this check honest about the image being tested.
config_file="${ISD_CONFIG:-}"
if [ -z "$config_file" ]; then
    config_file="$(CDPATH= cd -- "$(dirname "$0")/.." && pwd)/.isdconfig.d/${PROFILE}"
fi
if [ "$PROFILE" = custom ] && [ -f "$config_file" ]; then
    selected_libc=$(grep -E '^LIBC=' "$config_file" | tail -1 | cut -d= -f2- | tr -d '[:space:]' || true)
    selected_init=$(grep -E '^INIT_SYSTEM=' "$config_file" | tail -1 | cut -d= -f2- | tr -d '[:space:]' || true)
    [ -n "$selected_libc" ] && libc="$selected_libc"
    [ -n "$selected_init" ] && init="$selected_init"
fi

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

# libc is metadata-driven.  Static musl images do not need a loader; a glibc
# selection, however, must carry both its libc and dynamic loader somewhere in
# the staged tree.  The broad names cover normal Linux multiarch layouts.
case "$libc" in
musl) ;;
glibc)
    find "$TREE/lib" "$TREE/usr/lib" -type f \( -name 'libc.so.6' -o -name 'ld-linux*.so.*' \) -print -quit 2>/dev/null | grep -q . \
        || { echo "✗ Linux baseline glibc loader/libc missing" >&2; fail=1; }
    ;;
*)
    echo "✗ Linux baseline unsupported LIBC=$libc" >&2
    fail=1
    ;;
esac

# Host execution is best-effort.  A cross-ISA image is SKIP, not a false
# failure; if the staged binary executes on this host, its shell must work.
shell=
for candidate in "$TREE/bin/sh" "$TREE/usr/bin/sh" "$TREE/bin/busybox" \
    "$TREE/usr/bin/busybox" "$TREE/usr/bin/busybox-full"; do
    if [ -x "$candidate" ]; then shell=$candidate; break; fi
done
if [ -n "$shell" ]; then
    set +e
    "$shell" -c 'exit 0' >/dev/null 2>&1
    probe_rc=$?
    set -e
    if [ "$probe_rc" -eq 0 ]; then
        echo "✓ Linux baseline host probe: shell (libc=$libc init=$init)"
    elif [ "$probe_rc" -eq 126 ] || [ "$probe_rc" -eq 127 ]; then
        echo "· Linux baseline host probe: SKIP (cross-ISA or unavailable loader)"
    else
        echo "✗ Linux baseline shell probe failed (rc=$probe_rc)" >&2
        fail=1
    fi
else
    echo "· Linux baseline host probe: SKIP (no staged shell executable)"
fi
[ "$fail" -eq 0 ] || exit 1
echo "✓ linux-baseline-check OK ARCH=$ARCH TREE=$TREE"
