#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-only
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
# musl has no W_EXITCODE (Alpine patches vte for it): glibc's definition.
export ISD_EXTRA_CPPFLAGS='-DW_EXITCODE(ret,sig)=((ret)<<8|(sig))'
exec "$ROOT/scripts/build-dyn.sh" vte3 meson '-Dgtk3=true' '-Dgtk4=false' '-Ddocs=false' '-D_systemd=false' '-Dgir=false' '-Dvapi=false' '-Dgnutls=false' '-Dicu=false'
