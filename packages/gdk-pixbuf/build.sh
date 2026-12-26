#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-only
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
exec "$ROOT/scripts/build-dyn.sh" gdk-pixbuf meson '-Dintrospection=disabled' '-Dgtk_doc=false' '-Dman=false' '-Dtests=false' '-Dinstalled_tests=false' '-Dpng=enabled' '-Dtiff=disabled' '-Djpeg=disabled' '-Dothers=disabled' '-Dbuiltin_loaders=png' '-Drelocatable=false'
