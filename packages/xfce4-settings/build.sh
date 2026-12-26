#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-only
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
exec "$ROOT/scripts/build-dyn.sh" xfce4-settings autotools '--disable-libnotify' '--disable-libxklavier' '--disable-upower-glib' '--disable-colord' '--disable-xorg-libinput' '--enable-xcursor'
