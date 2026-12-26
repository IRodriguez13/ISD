#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-only
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
exec "$ROOT/scripts/build-dyn.sh" sqlite autotools '--enable-threadsafe' '--enable-fts3' '--enable-fts4' '--enable-fts5' '--disable-static' '--disable-readline'
