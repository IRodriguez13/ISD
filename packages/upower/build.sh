#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-only
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
exec "$ROOT/scripts/build-dyn.sh" upower meson '-Dsystemdsystemunitdir=no' '-Dintrospection=disabled' '-Dgtk-doc=false' '-Dman=false' '-Didevice=disabled' '-Dudevrulesdir=/usr/lib/udev/rules.d' '-Dudevhwdbdir=/usr/lib/udev/hwdb.d'
