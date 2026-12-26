#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-only
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
exec "$ROOT/scripts/build-dyn.sh" gtk3 meson '-Dx11_backend=true' '-Dwayland_backend=false' '-Dbroadway_backend=false' '-Dquartz_backend=false' '-Dintrospection=false' '-Dcolord=no' '-Dcloudproviders=false' '-Dprint_backends=file' '-Dtests=false' '-Ddemos=false' '-Dexamples=false' '-Dgtk_doc=false' '-Dman=false' '-Dtracker3=false'
