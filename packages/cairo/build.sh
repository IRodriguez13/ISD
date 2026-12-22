#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-only
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
exec "$ROOT/scripts/build-dyn.sh" cairo meson '-Dxlib=enabled' '-Dxcb=enabled' '-Dpng=enabled' '-Dfreetype=enabled' '-Dfontconfig=enabled' '-Dglib=enabled' '-Dtests=disabled' '-Dgtk_doc=false' '-Dspectre=disabled' '-Dsymbol-lookup=disabled'
