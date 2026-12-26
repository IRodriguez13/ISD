#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-only
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
exec "$ROOT/scripts/build-dyn.sh" harfbuzz meson '-Dglib=enabled' '-Dfreetype=enabled' '-Dcairo=disabled' '-Dicu=disabled' '-Dgobject=disabled' '-Dintrospection=disabled' '-Dtests=disabled' '-Ddocs=disabled'
