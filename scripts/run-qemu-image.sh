#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-only
# Start an ISD Studio disk image with QEMU only: no Studio, no Python.
#
#   scripts/run-qemu-image.sh <image> [raw|qcow2|vdi|vmdk]
#
# The format comes from the name (.img, .qcow2, .vdi, .vmdk), or from the
# second argument. ISD_QEMU_DISPLAY=none starts it with no window.
set -euo pipefail

die() { echo "✗ $*" >&2; exit 1; }

image=${1:-}
[ -n "$image" ] || die "usage: $0 <image> [raw|qcow2|vdi|vmdk]"
[ -f "$image" ] || die "$image does not exist"
image=$(CDPATH= cd -- "$(dirname "$image")" && pwd)/$(basename "$image")

fmt=${2:-}
if [ -z "$fmt" ]; then
	case "$image" in
	*.qcow2) fmt=qcow2 ;;
	*.vdi) fmt=vdi ;;
	*.vmdk) fmt=vmdk ;;
	*) fmt=raw ;;
	esac
fi
case "$fmt" in raw|qcow2|vdi|vmdk) ;; *) die "unknown format $fmt" ;; esac

command -v qemu-system-x86_64 >/dev/null || die "starting an image needs QEMU: sudo apt install qemu-system-x86"

mem_kb=$(awk '/MemTotal:/ {print $2; exit}' /proc/meminfo)
mem_mb=$((mem_kb / 1024 / 2))
[ "$mem_mb" -le 4096 ] || mem_mb=4096
[ "$mem_mb" -ge 256 ] || mem_mb=256
cpus=$(nproc 2>/dev/null || echo 1)
[ "$cpus" -le 4 ] || cpus=4

accel=(-accel tcg)
if [ "$(uname -m)" = x86_64 ] && [ -r /dev/kvm ] && [ -w /dev/kvm ]; then
	accel=(-accel kvm -cpu host)
else
	echo "! KVM cannot be used here: it will be slow" >&2
fi

display=${ISD_QEMU_DISPLAY:-gtk}
serial=()
[ -z "${ISD_QEMU_SERIAL:-}" ] || serial=(-serial "file:${ISD_QEMU_SERIAL}")

exec qemu-system-x86_64 -name "guest=$(basename "$image")" \
	"${accel[@]}" -m "${mem_mb}M" -smp "$cpus" \
	-drive "file=${image//,/,,},format=${fmt},if=virtio" \
	-vga std -display "$display" \
	-device virtio-tablet-pci \
	-netdev user,id=net0 -device rtl8139,netdev=net0 \
	"${serial[@]}"
