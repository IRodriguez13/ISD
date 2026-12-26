#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-only
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
exec "$ROOT/scripts/build-dyn.sh" at-spi2-core meson '-Dintrospection=disabled' '-Dx11=enabled' '-Ddocs=false' '-Dsystemd_user_dir=/nonexistent' '-Duse_systemd=false'
