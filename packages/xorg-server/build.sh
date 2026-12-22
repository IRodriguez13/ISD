#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-only
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
exec "$ROOT/scripts/build-dyn.sh" xorg-server meson '-Dxorg=true' '-Dxephyr=false' '-Dxnest=false' '-Dxvfb=false' '-Dglamor=false' '-Dglx=false' '-Dpciaccess=true' '-Dudev=false' '-Dudev_kms=false' '-Dhal=false' '-Dsystemd_logind=false' '-Dsecure-rpc=false' '-Dxselinux=false' '-Ddri1=false' '-Ddri2=false' '-Ddri3=false' '-Ddrm=false' '-Dint10=false' '-Dvgahw=false' '-Dagp=false' '-Dlibunwind=false' '-Ddocs=false' '-Ddevel-docs=false' '-Dsuid_wrapper=false' '-Ddtrace=false' '-Dxf86-input-inputtest=false' '-Dsha1=libmd' '-Dxkb_dir=/usr/share/X11/xkb' '-Dxkb_output_dir=/var/lib/xkb' '-Dxkb_bin_dir=/usr/bin'
