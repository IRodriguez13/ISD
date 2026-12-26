#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-only
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
exec "$ROOT/scripts/build-dyn.sh" pango meson '-Dintrospection=disabled' '-Dgtk_doc=false' '-Dxft=disabled' '-Dlibthai=disabled' '-Dbuild-testsuite=false' '-Dbuild-examples=false'
