"""Which lines of a busy stop go the same way.

The final stop says little: a line that ends in the next town and two that go on from there go the same way. So a line
belongs to the first town on its way where a line of this stop ends. A town they only pass does not count: lines to
different places often go through it together. No Home Assistant imports.
"""
from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from typing import NamedTuple

BUSY_LINES = 5  # from this many lines on, a stop is shown per direction (about 1 in 30 stops)
TOWARDS, SEVERAL, WITHIN, OTHER, NIGHT = "towards", "several", "within", "other", "night"
_NIGHT_LINE = re.compile(r"N\d", re.IGNORECASE)


class Direction(NamedTuple):
    kind: str
    town: str  # only for TOWARDS; for SEVERAL the towns with a comma between them
    lines: list[str]


def is_night(line: str) -> bool:
    return _NIGHT_LINE.match(line) is not None


def directions(via: Mapping[str, list[str]], lines: Iterable[str]) -> list[Direction]:
    """The lines per direction, the one with the most lines first; then within the town, unknown, and the night lines.

    ``via`` has the other towns on the way of each line, in order; none means that it stays in the town of the stop.
    Empty when no route is known.
    """
    lines = list(lines)
    if not any(line in via for line in lines):
        return []
    ends = {via[line][-1] for line in lines if via.get(line) and not is_night(line)}
    found: dict[tuple[str, str], list[str]] = {}
    for line in lines:
        if is_night(line):
            key = NIGHT, ""
        elif line not in via:
            key = OTHER, ""
        elif not via[line]:
            key = WITHIN, ""
        else:
            key = TOWARDS, next(town for town in via[line] if town in ends)
        found.setdefault(key, []).append(line)
    order = (TOWARDS, WITHIN, OTHER, NIGHT)
    return sorted((Direction(*key, own) for key, own in found.items()), key=lambda d: (order.index(d.kind), -len(d.lines)))


def compact(found: list[Direction]) -> list[Direction]:
    """The directions with only one line together: that keeps the screen short, and each line says where it goes."""
    single = [d for d in found if d.kind == TOWARDS and len(d.lines) == 1]
    if len(single) < 2:
        return found
    several = Direction(SEVERAL, ", ".join(d.town for d in single), [line for d in single for line in d.lines])
    bigger = [d for d in found if d.kind == TOWARDS and d not in single]
    return [*bigger, several, *(d for d in found if d.kind != TOWARDS)]
