# SPDX-License-Identifier: GPL-3.0-only
"""The editions: every desktop of userlands/debian that presents itself.

desktops/<name>.conf holds the title and the text, <name>.png the picture and
<name>.txt the packages. An edition with no package list is announced, not
offered.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from . import ROOT

USERLAND = ROOT / "userlands" / "debian"
HEADLESS = "none"


@dataclass(frozen=True)
class Edition:
    name: str
    title: str
    summary: str
    order: int
    available: bool
    picture: Path | None


def _conf(path: Path) -> dict[str, str]:
    """The KEY=value lines of a .conf."""
    text = path.read_text(encoding="utf-8")
    return {k: v.strip().strip('"') for k, v in re.findall(r"^(\w+)=(.*)$", text, re.M)}


def editions() -> list[Edition]:
    found = []
    for path in (USERLAND / "desktops").glob("*.conf"):
        conf = _conf(path)
        if "DESKTOP_TITLE" not in conf:
            continue
        picture = path.with_suffix(".png")
        found.append(Edition(
            name=path.stem,
            title=conf["DESKTOP_TITLE"],
            summary=conf.get("DESKTOP_SUMMARY", ""),
            order=int(conf.get("DESKTOP_ORDER", "50")),
            available=path.stem == HEADLESS or path.with_suffix(".txt").is_file(),
            picture=picture if picture.is_file() else None))
    return sorted(found, key=lambda e: (e.order, e.title))


def edition(name: str) -> Edition:
    for e in editions():
        if e.name == name:
            return e
    raise KeyError(name)
