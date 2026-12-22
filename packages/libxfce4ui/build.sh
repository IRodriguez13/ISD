#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-only
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
exec "$ROOT/scripts/build-dyn.sh" libxfce4ui autotools '--disable-introspection' '--disable-vala' '--disable-gladeui2' '--disable-glibtop' '--disable-epoxy'
