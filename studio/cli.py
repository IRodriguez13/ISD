#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only
"""ISD Studio from a terminal: python3 -m studio.cli list | create | start."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import ROOT, catalog, engine, kernel, machine

STEPS = {
    "index": "reading Debian's package index", "base-get": "downloading the base system",
    "base-install": "installing the base system", "desktop": "downloading and installing the rest",
    "pack": "packing the system", "filesystem": "writing its filesystem",
    "kernel-get": "downloading the kernel", "kernel-build": "building the kernel",
    "kernel-check": "checking the kernel", "compose": "making the disk image",
    "convert": "converting the image",
}


def main() -> int:
    parser = argparse.ArgumentParser(prog="studio")
    parser.add_argument("--json", action="store_true", help="one JSON object per line")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list", help="the editions of the catalog")
    create = sub.add_parser("create", help="make a bootable disk image")
    create.add_argument("edition")
    create.add_argument("-o", "--output", type=Path)
    create.add_argument("-k", "--kernel", default=kernel.DEVELOPMENT,
                        help="development (default), stable, or the path of a kernel or its ISO")
    create.add_argument("-f", "--format", default="raw", choices=engine.FORMATS)
    create.add_argument("-v", "--verbose", action="store_true", help="show the builder's output")
    start = sub.add_parser("start", help="start an image in a QEMU window")
    start.add_argument("image", type=Path)
    start.add_argument("-f", "--format", choices=engine.FORMATS,
                       help="when the name of the image does not say it")
    args = parser.parse_args()

    if args.cmd == "list":
        for e in catalog.editions():
            if args.json:
                print(json.dumps({"name": e.name, "title": e.title, "summary": e.summary,
                                  "available": e.available,
                                  "picture": str(e.picture) if e.picture else None}))
            else:
                print(f"{e.name:10} {e.title:10} {'' if e.available else '(not yet) '}{e.summary}")
        return 0

    if args.cmd == "start":
        try:
            started = machine.start(args.image, args.format)
        except (engine.EngineError, OSError) as e:
            print(f"✗ {e}", file=sys.stderr)
            return 1
        if args.json:
            print(json.dumps(started))
        else:
            print(f"✓ {started['image']} is running in its own window")
            if not started["kvm"]:
                print("! KVM cannot be used here: it will be slow", file=sys.stderr)
            if not started["clipboard"]:
                print("! text cannot be copied to it or from it: " + started["why_no_clipboard"],
                      file=sys.stderr)
        return 0

    def report(event: dict) -> None:
        if args.json:
            print(json.dumps(event), flush=True)
        elif event["event"] == "step":
            print("  " + STEPS[event["step"]], flush=True)
        elif event["event"] == "log" and args.verbose:
            print("    " + event["text"], flush=True)
        elif event["event"] == "done":
            print(f"✓ {event['image']}")
            print(f"  {ROOT / 'scripts' / 'run-qemu-image.sh'} {event['image']}")

    try:
        edition = catalog.edition(args.edition)
    except KeyError:
        parser.error(f"unknown edition {args.edition}")
    out = args.output or Path(f"isd-{edition.title.lower()}-{engine.ARCH}{engine.FORMATS[args.format]}")
    if args.kernel not in (kernel.STABLE, kernel.DEVELOPMENT):
        print("! a kernel of your own: only the stable ones are tested with these images", file=sys.stderr)
    maker = engine.Engine(report)
    try:
        maker.create(edition, out.absolute(), args.kernel, args.format)
    except KeyboardInterrupt:
        maker.cancel()
        return 130
    except (engine.EngineError, OSError) as e:
        print(f"✗ {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
