#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-only
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
exec "$ROOT/scripts/build-dyn.sh" dbus autotools '--disable-systemd' '--disable-selinux' '--disable-libaudit' '--without-x' '--disable-doxygen-docs' '--disable-xml-docs' '--with-system-socket=/run/dbus/system_bus_socket' '--disable-tests' '--disable-asserts'
