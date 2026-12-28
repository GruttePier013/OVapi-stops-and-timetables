"""Which lines normally serve a stop, from the timetables of the operators (NeTEx, NDOV Loket).

OVapi only knows the departures that are coming up. At night, or for a stop with little service, that says nothing
about the lines that normally stop there. The timetables do: https://data.ndovloket.nl/netex/<operator>/ has one file
per operator or per area (0.4-13 MB, ~100-200 MB unpacked).

A file is streamed. Its journeys (most of the file) are only counted with a regular expression, which is much faster
than building XML elements; the rest gives stop -> route -> line and destination. Journeys that run less than once a
week are left out: those are extras, not the normal service. No Home Assistant imports.

For the stops you follow the times are kept too: the start of a journey plus its run and wait times up to the stop,
with the days it runs in the next DAYS days. They fill the gap when OVapi has nothing left, see ``upcoming``.
"""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET
import zlib
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Iterator, Mapping
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, cast
from urllib.parse import urljoin

from .chb import CHUNK, MAX_FIELD_BYTES, NDOV, Progress, _flat, _iter_xml, _ln, _release, same_site

NETEX_URL = f"{NDOV}netex/"
MAX_TIMETABLE_BYTES = 1 << 30  # unpacked; the biggest real one is a few hundred MB
MAX_JOURNEY_BYTES = 4 << 20  # the real ones are a few kB
MODES = {"bus": "bus", "coach": "bus", "trolleyBus": "bus", "tram": "tram", "metro": "metro", "water": "boat"}
MIN_PER_WEEK = 1.0
DAYS = 60  # the times are kept this far ahead, so a big file is rarely read again only for that
SAME_MINUTES = 3  # OVapi and the timetable can differ a little for the same journey
LOOK_AHEAD_DAYS = 7  # a stop without service for longer than this shows nothing
SERVICE_DAY_S = 20 * 3600  # from the first departure: one day of service, not the same bus a day later
DAY_STARTS_AT = 4  # o'clock
SHOWN = 10  # departures from the timetable, plus the first one of every other line

_FILE = re.compile(r'href="([^"]*?(NeTEx_[^"/]+?\.xml\.gz))"', re.IGNORECASE)
_DATE = re.compile(r"(?<!\d)(20\d\d)-?([01]\d)-?([0-3]\d)")
_JOURNEY_START = re.compile(rb"<((?:\w{1,20}:)?)ServiceJourney[\s>]")
_PATTERN = re.compile(rb"ServiceJourneyPatternRef\b[^>]*?\bref=\"([^\"]+)\"")
_CONDITION = re.compile(rb"AvailabilityConditionRef\b[^>]*?\bref=\"([^\"]+)\"")
_TIME = re.compile(rb"DepartureTime>\s*(\d+):(\d\d):(\d\d)")
_DAY_OFFSET = re.compile(rb"DepartureDayOffset>\s*(\d+)")
_RUN = re.compile(rb"TimeDemandTypeRef\b[^>]*?\bref=\"([^\"]+)\"")
_DURATION = re.compile(r"PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+(?:\.\d+)?)S)?$")
_QUAY = re.compile(rb"<(?:\w+:)?QuayRef\b[^>]*?\bref=\"([^\"]+)\"")
_TAIL = 64  # bytes kept between two pieces so a tag name is never cut in half


def quay_number(code: str) -> str:
    """'99900411' for 'NL:Q:99900411' (stop file) and 'NL:CHB:Quay:99900411' (timetable)."""
    return code.rsplit(":", 1)[-1].strip()


# ---------------------------------------------------------------------- which files
def current_files(html: str, base: str, today: date) -> dict[str, tuple[str, str]]:
    """``{area: (file name, url)}``: per area the delivery that applies today.

    A name holds the area, the day it was made and the first day it applies, such as
    ``NeTEx_CXX_GOOI_20261222_2026-12-27_202700022_9.3.0.xml.gz``.
    """
    best: dict[str, tuple[tuple[bool, date, date, str], str, str]] = {}
    for href, name in _FILE.findall(html):
        dates = []
        for match in _DATE.finditer(name):
            try:
                dates.append((match.start(), date(*map(int, match.groups()))))
            except ValueError:
                continue
        area = name[6 : dates[0][0]].strip("_") if dates else name[6:].partition(".")[0]
        if "vehicle" in area.lower():
            continue
        made = dates[0][1] if dates else date.min
        start = dates[1][1] if len(dates) > 1 else made
        applies = start <= today
        # what applies now: the latest start, then the latest delivery; otherwise the first one to come
        if not same_site(url := urljoin(base, href), base):
            continue  # only download from the site we asked
        rank = (applies, start if applies else date.max - (start - date.min), made, name)
        if area not in best or rank > best[area][0]:
            best[area] = (rank, name, url)
    return {area: (name, url) for area, (_rank, name, url) in best.items()}


def next_start(html: str, today: date) -> str:
    """The first day after today that a file in the folder starts to apply ('2027-01-04'), '' when there is none."""
    days = ("-".join((s[:4], s[4:6], s[6:])) for _href, name in _FILE.findall(html) if (s := starts_on(name)))
    return min((day for day in days if day > today.isoformat()), default="")


def starts_on(name: str) -> str:
    """The first day a file applies, as written in its name ('' when it has no two dates)."""
    dates = ["".join(m.groups()) for m in _DATE.finditer(name)]
    return dates[1] if len(dates) > 1 else ""


# ---------------------------------------------------------------------- which operator
def parse_links(path: Path, wanted: set[str], today: str | None = None) -> dict[str, list[tuple[str, str]]]:
    """``{number: [(quay number, operator code)]}`` from the stop lookup table for these quay numbers.

    A number that is no quay is tried as the operator's own stop code (stops added by TPC code), but only when it is
    long enough to be unique in the country.
    """
    today = today or date.today().isoformat()
    by_quay: dict[str, set[tuple[str, str]]] = {}
    by_code: dict[str, set[tuple[str, str]]] = {}
    for el in _iter_xml(path, None):
        # <quay><quaycode/>…<userstopcodes><userstopcodedata><dataownercode/><userstopcode/><validfrom/>…
        if _ln(el.tag).lower() != "quay":
            continue
        quay = quay_number(_flat(el).get("quaycode", ""))
        for data in el.iter():
            if not quay or _ln(data.tag).lower() != "userstopcodedata":
                continue
            link = _flat(data)
            owner, user, thru = link.get("dataownercode", ""), link.get("userstopcode", ""), link.get("validthru", "")
            if not owner or (thru and thru < today):
                continue
            if quay in wanted:
                by_quay.setdefault(quay, set()).add((quay, owner))
            if user in wanted and len(user) >= 7:
                by_code.setdefault(user, set()).add((quay, owner))
        _release(el)
    return {n: sorted(by_quay.get(n) or by_code.get(n) or ()) for n in wanted}


# ---------------------------------------------------------------------- reading a file
def _unpack(path: Path, progress: Progress | None = None) -> Iterator[bytes]:
    size, done, unpacked = max(path.stat().st_size, 1), 0, 0
    inflater = zlib.decompressobj(zlib.MAX_WBITS | 16)
    with path.open("rb") as fh:
        while chunk := fh.read(CHUNK):
            done += len(chunk)
            while chunk:  # bounded output per step and in total: a gzip bomb cannot fill the memory
                out = inflater.decompress(chunk, CHUNK * 4)
                unpacked += len(out)
                if unpacked > MAX_TIMETABLE_BYTES:
                    raise ValueError("The timetable unpacks to more than expected")
                yield out
                chunk = inflater.unconsumed_tail
            if progress:
                progress(done / size)
    yield inflater.flush()


def quays_in(path: Path) -> set[str]:
    """All quay numbers a timetable mentions; a quick look before reading it completely."""
    found: set[str] = set()
    rest = b""
    for piece in _unpack(path):
        data = rest + piece
        found.update(quay_number(m.decode("utf-8", "replace")) for m in _QUAY.findall(data))
        rest = data[max(data.rfind(b"<"), len(data) - 1024) :]  # a tag that continues in the next piece
    return found


type Runs = dict[tuple[str, tuple[str, ...], str], list[int]]  # pattern, calendars, run times -> starts (-1 = unknown)


def _without_journeys(pieces: Iterable[bytes], runs: Runs) -> Iterator[bytes]:
    """Pass everything on except the journeys, whose starts are collected per route pattern, calendar and run times."""

    def count(body: bytes) -> None:
        if pattern := _PATTERN.search(body):
            start = -1
            if at := _TIME.search(body):
                later = _DAY_OFFSET.search(body)
                start = int(at[1]) * 3600 + int(at[2]) * 60 + int(at[3]) + (int(later[1]) * 86400 if later else 0)
            calendars = tuple(c.decode() for c in _CONDITION.findall(body))
            run = _RUN.search(body)
            runs[pattern.group(1).decode(), calendars, run.group(1).decode() if run else ""].append(start)

    def split(data: bytes) -> tuple[bytes, bytes]:
        """(what is no journey, a journey that continues in the next piece)."""
        out, at = [], 0
        while opened := _JOURNEY_START.search(data, at):
            closing = b"</" + opened[1] + b"ServiceJourney>"
            end = data.find(closing, opened.end())
            out.append(data[at : opened.start()])
            if end < 0:
                return b"".join(out), data[opened.start() :]
            at = end + len(closing)
            count(data[opened.start() : at])
        return b"".join([*out, data[at:]]), b""

    rest = b""
    for piece in pieces:
        data, rest = split(rest + piece)
        if len(rest) > MAX_JOURNEY_BYTES:
            raise ValueError("Unexpected data in the timetable")
        if not rest:  # the start of a journey can be cut in half
            data, rest = data[: max(len(data) - _TAIL, 0)], data[max(len(data) - _TAIL, 0) :]
        yield data
    data, rest = split(rest)
    yield data + rest


def _ref(el: ET.Element, name: str) -> str:
    found = el.find("{*}" + name)
    return (found.get("ref") or "") if found is not None else ""


def _text(el: ET.Element, name: str) -> str:
    return (el.findtext("{*}" + name) or "").strip()


def _seconds(text: str) -> float:
    """'PT1M35.4S' -> 95.4."""
    if not (found := _DURATION.match(text)):
        raise ValueError(f"Unexpected duration {text!r}")
    hours, minutes, seconds = found.groups()
    return int(hours or 0) * 3600 + int(minutes or 0) * 60 + float(seconds or 0)


def _mask(first: str, bits: str, start: date) -> int:
    """The days a calendar runs as a number: bit 0 is ``start``, at most DAYS days."""
    try:
        skip = (start - date.fromisoformat(first[:10])).days
    except ValueError:
        return 0
    days = bits[skip:] if skip >= 0 else "0" * -skip + bits
    return sum(1 << n for n, bit in enumerate(days[:DAYS]) if bit == "1")


def parse_timetable(path: Path, progress: Progress | None = None) -> dict[str, list[list[str]]]:
    """``{quay number: [[line, transport type, destination], …]}`` for bus, tram, metro and ferry."""
    return read_timetable(path, progress)[0]


def read_timetable(
    path: Path,
    progress: Progress | None = None,
    followed: Iterable[str] = (),
    start: date | None = None,
    towns: Mapping[str, str] | None = None,
) -> tuple[dict[str, list[list[Any]]], dict[str, list[list[Any]]]]:
    """The lines per quay as in ``parse_timetable``, and the times of the ``followed`` quays.

    The times are ``{quay number: [[minute, line, transport type, destination, days], …]}``: minutes after midnight of
    the day the service belongs to (a night bus can be past 24:00) and the days it runs from ``start`` on, see ``_mask``.

    With the town of each quay in ``towns`` a line also has a fourth part: the other towns on its way after that quay.
    """
    followed, start = set(followed), start or date.today()
    runs: Runs = defaultdict(list)
    links: dict[str, list[str]] = {}
    whole_patterns: dict[str, list[str]] = {}
    only_boarding: dict[str, set[int]] = {}  # pattern -> the places in it where nobody can get off
    demands: dict[str, tuple[dict[str, list[float]], dict[str, float]]] = {}
    masks: dict[str, int] = {}
    not_running: set[str] = set()  # calendars with the days a journey is cancelled, such as while a stop is closed
    lines: dict[str, tuple[str, str]] = {}
    routes: dict[str, str] = {}
    quays: dict[str, str] = {}
    displays: dict[str, str] = {}
    calendars: dict[str, tuple[int, int]] = {}
    patterns: dict[str, tuple[str, list[tuple[str, str]]]] = {}

    def take(tag: str, el: ET.Element) -> None:
        key = el.get("id") or ""
        if tag == "Line":
            mode = MODES.get(_text(el, "TransportMode"))
            if mode and (number := _text(el, "PublicCode")):
                lines[key] = (number, mode)
        elif tag == "Route":
            routes[key] = _ref(el, "LineRef")
        elif tag == "PassengerStopAssignment":
            if quay := _ref(el, "QuayRef"):
                quays[_ref(el, "ScheduledStopPointRef")] = quay_number(quay)
        elif tag == "DestinationDisplay":
            displays[key] = _text(el, "Name") or _text(el, "FrontText")
        elif tag == "AvailabilityCondition":
            bits = _text(el, "ValidDayBits")
            if _text(el, "IsAvailable").lower() == "false":
                not_running.add(key)
            calendars[key] = 0 if key in not_running else bits.count("1"), len(bits)
            masks[key] = _mask(_text(el, "FromDate"), bits, start)
        elif tag == "TimeDemandType":
            if not followed:
                return
            run: dict[str, list[float]] = defaultdict(list)
            for x in el.findall("{*}runTimes/{*}JourneyRunTime"):
                run[_ref(x, "TimingLinkRef")].append(_seconds(_text(x, "RunTime")))
            wait = {
                _ref(x, "ScheduledStopPointRef"): _seconds(_text(x, "WaitTime"))
                for x in el.findall("{*}waitTimes/{*}JourneyWaitTime")
            }
            demands[key] = run, wait
        else:  # ServiceJourneyPattern
            whole = _ref(el, "DestinationDisplayRef")
            points = el.findall("{*}pointsInSequence/{*}StopPointInJourneyPattern")
            stops = [
                (_ref(p, "ScheduledStopPointRef"), _ref(p, "DestinationDisplayRef") or whole)
                for p in points[:-1]  # nobody departs from the last stop
                if _text(p, "ForBoarding").lower() != "false"
            ]
            patterns[key] = (_ref(el, "RouteRef"), stops)
            if followed or towns:
                whole_patterns[key] = [_ref(p, "ScheduledStopPointRef") for p in points]
            if towns:
                only_boarding[key] = {n for n, p in enumerate(points) if _text(p, "ForAlighting").lower() == "false"}
            if followed:
                links[key] = [_ref(p, "OnwardTimingLinkRef") for p in points]

    wanted = {
        "Line", "Route", "PassengerStopAssignment", "DestinationDisplay", "AvailabilityCondition", "ServiceJourneyPattern",
        "TimeDemandType",
    }
    parser: ET.XMLPullParser[ET.Element] = ET.XMLPullParser(events=("start", "end"))
    open_elements: list[ET.Element] = []

    def handle() -> bool:
        seen = False
        for event, el in cast("Iterator[tuple[str, ET.Element]]", parser.read_events()):
            seen = True
            if event == "start":
                open_elements.append(el)
                continue
            open_elements.pop()
            if (tag := _ln(el.tag)) in wanted:
                take(tag, el)
            elif len(open_elements) > 6 or len(el) == 0:
                continue  # a part of an element that is still needed
            if open_elements and len(open_elements[-1]):
                open_elements[-1].remove(el)
        return seen

    silent = 0
    for piece in _without_journeys(_unpack(path, progress), runs):
        parser.feed(piece)
        silent = 0 if handle() else silent + len(piece)
        if silent > MAX_FIELD_BYTES:
            raise ValueError("Unexpected data in the timetable")
    parser.close()
    handle()

    weeks = max((days for _runs, days in calendars.values()), default=0) / 7
    weekly: dict[str, float] = defaultdict(float)
    for (pattern, conditions, _run), starts in runs.items():
        count = len(starts)
        known = [calendars[c][0] for c in conditions if c in calendars]
        # without a calendar we cannot tell how often: count it as every day
        weekly[pattern] += count * (sum(known) / weeks if known and weeks else 7)

    found: dict[str, dict[tuple[str, str], dict[str, float]]] = defaultdict(
        lambda: defaultdict(lambda: defaultdict(float))
    )
    ways: dict[tuple[str, tuple[str, str], str], Counter[tuple[str, ...]]] = defaultdict(Counter)
    for pattern, (route, stops) in patterns.items():
        line = lines.get(routes.get(route, ""))
        if line is None or not weekly.get(pattern):
            continue
        if towns:
            boarding = dict(stops)
            points = [
                (p, towns.get(quays.get(p, ""), ""), n not in only_boarding[pattern])
                for n, p in enumerate(whole_patterns[pattern])
            ]
            for stop, way in _ways(points):
                if stop in boarding and way is not None:
                    ways[quays[stop], line, displays.get(boarding[stop], "")][way] += round(weekly[pattern] * 100)
        for stop, display in stops:
            if quay := quays.get(stop):
                found[quay][line][displays.get(display, "")] += weekly[pattern]
    out: dict[str, list[list[Any]]] = {}
    for quay, served in found.items():
        usual = [(sum(to.values()), line, to) for line, to in served.items() if sum(to.values()) >= MIN_PER_WEEK]
        if usual:  # the busiest line first
            usual.sort(key=lambda item: (-item[0], item[1]))
            out[quay] = []
            for _count, line, counts in usual:
                destination = max(counts, key=lambda name, counts=counts: counts[name])  # type: ignore[misc]
                known_ways = ways.get((quay, line, destination))
                out[quay].append([*line, destination, *([list(known_ways.most_common(1)[0][0])] if known_ways else [])])
    if not followed:
        return out, {}

    times: dict[str, dict[tuple[int, str, str, str], int]] = {quay: defaultdict(int) for quay in followed}
    for (pattern, conditions, demand), starts in runs.items():
        route, stops = patterns.get(pattern, ("", []))
        line = lines.get(routes.get(route, ""))
        days = cancelled = 0
        for condition in conditions:
            if condition in not_running:
                cancelled |= masks.get(condition, 0)
            else:
                days |= masks.get(condition, 0)
        days &= ~cancelled
        boarding = {stop: display for stop, display in stops if quays.get(stop) in followed}
        if line is None or not days or not boarding:
            continue
        for stop, after in _offsets(whole_patterns[pattern], links[pattern], demands.get(demand)):
            if stop not in boarding:
                continue
            to = displays.get(boarding[stop], "")
            for begin in starts:
                if begin >= 0:
                    times[quays[stop]][int(begin + round(after, 2)) // 60, *line, to] |= days
    return out, {quay: [[*key, days] for key, days in sorted(found.items())] for quay, found in times.items()}


def _ways(points: list[tuple[str, str, bool]]) -> Iterator[tuple[str, tuple[str, ...] | None]]:
    """(stop, the other towns where it stops after that, in order) of a journey; None when the town of the stop is not known.

    ``points`` are (stop, town, can you get off there). A town without a stop to get off is not on the way.
    """
    after: tuple[str, ...] = ()
    for stop, town, get_off in reversed(points):
        yield stop, tuple(t for t in after if t != town) if town else None
        if town and get_off:
            after = (town, *(t for t in after if t != town))


def _offsets(
    stops: list[str], links: list[str], demand: tuple[dict[str, list[float]], dict[str, float]] | None
) -> Iterator[tuple[str, float]]:
    """(stop, seconds after the start it leaves there), without the last stop; stops where a run time is missing."""
    if not stops:
        return
    yield stops[0], 0.0
    if demand is None:
        return
    run, wait = demand
    seen: Counter[str] = Counter()
    total = 0.0
    for stop, link in zip(stops[1:-1], links, strict=False):
        if not (found := run.get(link)):
            return
        total += found[min(seen[link], len(found) - 1)] + wait.get(stop, 0.0)
        seen[link] += 1
        yield stop, total


def upcoming(
    parts: Iterable[tuple[str, list[list[Any]]]], after: datetime, wanted: Callable[[str, str], bool] = lambda *_: True
) -> list[dict[str, Any]]:
    """The first departures after ``after`` (local time) on the first day there is service again.

    ``parts`` are (first day, times) as made by ``read_timetable``. At most SHOWN departures of the day that
    starts with the first one, plus the first of every other line. ``wanted(line, destination)`` is the filter of the stop.
    """
    parts = [(date.fromisoformat(first), rows) for first, rows in parts]
    found: dict[tuple[datetime, str, str], str] = {}
    for ahead in range(-1, LOOK_AHEAD_DAYS + 1):  # from yesterday: its last night buses run after midnight
        day = after.date() + timedelta(days=ahead)
        midnight = datetime(day.year, day.month, day.day)
        for first, rows in parts:
            if not 0 <= (n := (day - first).days) < DAYS:
                continue
            for minute, line, mode, destination, days in rows:
                if days >> n & 1 and wanted(line, destination):
                    at = (midnight + timedelta(minutes=minute)).replace(tzinfo=after.tzinfo)
                    if at.timestamp() > after.timestamp():
                        found[at, line, destination] = mode
        if ahead >= 0 and len(found) >= SHOWN:
            break
    out: list[dict[str, Any]] = []
    lines: set[str] = set()
    for (at, line, destination), mode in sorted(found.items(), key=lambda x: (x[0][0].timestamp(), x[0][1:])):
        if out and at.timestamp() - out[0]["at"].timestamp() > SERVICE_DAY_S:
            break
        if len(out) < SHOWN or line not in lines:
            out.append({"at": at, "line": line, "mode": mode, "destination": destination})
            lines.add(line)
    return out


def is_planned(parts: Iterable[tuple[str, list[list[Any]]]], line: str, at: datetime) -> bool:
    """Is this departure (local time) in the timetable, give or take a few minutes?"""
    for first, rows in parts:
        for ahead in (0, -1):  # a night bus belongs to the day before
            day = at.date() + timedelta(days=ahead)
            if not 0 <= (n := (day - date.fromisoformat(first)).days) < DAYS:
                continue
            minute = at.hour * 60 + at.minute - ahead * 1440
            if any(row[1] == line and row[4] >> n & 1 and abs(row[0] - minute) <= SAME_MINUTES for row in rows):
                return True
    return False


def service_day(now: datetime) -> date:
    """A day of service runs until 04:00: the night buses belong to the evening before."""
    return (now - timedelta(hours=DAY_STARTS_AT)).date()


def whole_day(
    parts: Iterable[tuple[str, list[list[Any]]]], now: datetime, wanted: Callable[[str, str], bool] = lambda *_: True
) -> tuple[date | None, list[dict[str, Any]]]:
    """Every departure of the day of service that is going on, also what has left; without service the next day with it."""
    parts = [(date.fromisoformat(first), rows) for first, rows in parts]
    today = service_day(now)
    for ahead in range(LOOK_AHEAD_DAYS + 1):
        day = today + timedelta(days=ahead)
        found = {
            (minute, line, destination): mode
            for first, rows in parts
            if 0 <= (n := (day - first).days) < DAYS
            for minute, line, mode, destination, days in rows
            if days >> n & 1 and wanted(line, destination)
        }
        if found:
            midnight = datetime(day.year, day.month, day.day)
            return day, [
                {
                    "at": (midnight + timedelta(minutes=minute)).replace(tzinfo=now.tzinfo),
                    "line": line,
                    "mode": mode,
                    "destination": destination,
                }
                for (minute, line, destination), mode in sorted(found.items())
            ]
    return None, []


def merged(parts: Iterable[list[list[Any]]]) -> list[dict[str, Any]]:
    """The lines of one or more timetables together, each line once; ``via`` only when the way is known."""
    out: dict[str, dict[str, Any]] = {}
    for part in parts:
        for line, mode, destination, *way in part:
            via = {"via": way[0]} if way else {}
            out.setdefault(line, {"line": line, "mode": mode, "destination": destination, **via})
    return list(out.values())
