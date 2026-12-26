#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-only
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
exec "$ROOT/scripts/build-dyn.sh" glib meson '-Dintrospection=disabled' '-Dtests=false' '-Dlibmount=disabled' '-Dselinux=disabled' '-Dman-pages=disabled' '-Dglib_debug=disabled' '-Dnls=disabled' '-Dsysprof=disabled'
