"""Release text from CHANGELOG.md for one version, including the versions that never had a release of their own.

Usage: python scripts/release_notes.py <version> [<previous released version>]

Prints every '## [x]' section with previous < x <= version, newest first. Without a previous version only the
section of <version> itself is printed. A section of a version that has no release of its own (for example 0.10.3,
whose changes were released in 0.11.0) gets its own heading, so nothing in the changelog is lost.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

CHANGELOG = Path(__file__).resolve().parent.parent / "CHANGELOG.md"
HEADING = re.compile(r"^## \[([^\]]+)\]")


def version_key(version: str) -> tuple[int, ...]:
    """'1.0.3' -> (1, 0, 3); 'x' in '0.6.x' counts as the highest patch of that minor version."""
    return tuple(999 if part == "x" else int(part) for part in version.split(".") if part.isdigit() or part == "x")


def sections(text: str) -> list[tuple[str, str]]:
    found: list[tuple[str, str]] = []
    current: str | None = None
    lines: list[str] = []
    for line in text.splitlines():
        match = HEADING.match(line)
        if match:
            if current is not None:
                found.append((current, "\n".join(lines).strip()))
            current, lines = match.group(1), []
        elif current is not None:
            lines.append(line)
    if current is not None:
        found.append((current, "\n".join(lines).strip()))
    return [(v, body) for v, body in found if v.lower() != "unreleased"]


def notes(version: str, previous: str | None = None) -> str:
    target = version_key(version)
    lower = version_key(previous) if previous else target
    parts: list[str] = []
    for name, body in sections(CHANGELOG.read_text(encoding="utf-8")):
        key = version_key(name)
        if name == version:
            parts.insert(0, body)
        elif previous and lower < key < target:
            parts.append(f"## Also included: {name}\n\n{body}")
    return "\n\n".join(p for p in parts if p).strip()


if __name__ == "__main__":
    if len(sys.argv) not in (2, 3):
        sys.exit(__doc__)
    text = notes(sys.argv[1], sys.argv[2] if len(sys.argv) == 3 else None)
    if not text:
        sys.exit(f"No section '## [{sys.argv[1]}]' in {CHANGELOG.name}")
    print(text)
