"""The lines that normally serve a stop and the times of your own stops, kept in a small file (see timetable.py)."""
from __future__ import annotations

import asyncio
import json
import logging
import time
from collections.abc import Callable, Iterable
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any

from aiohttp import ClientResponseError
from homeassistant.core import HomeAssistant, callback
from homeassistant.util import dt as dt_util

from . import timetable
from .chb import Progress
from .privacy import error_details, error_text
from .timetable import quay_number

if TYPE_CHECKING:
    from .api import DutchBusApi

_LOGGER = logging.getLogger(__name__)
VERSION = 3  # 2: version 1 found no operator for any stop; 3: version 2 counted cancelled journeys
MAX_AGE_S = 7 * 86400  # how long a file and the stop lookup table count as recent
CHECK_S = 30 * 86400  # look for a new timetable this often (one small page per operator)
CHANGED_S = 86400  # or this often, when OVapi has departures that are not in the timetable
RETRY_S = 6 * 3600  # after a failed attempt
START_DELAY_S = 90  # leave the start of Home Assistant alone


class UsualLines:
    def __init__(self, hass: HomeAssistant, api: DutchBusApi) -> None:
        self.hass = hass
        self._api = api
        self._data: dict[str, Any] | None = None
        self._lock = asyncio.Lock()
        self._task: asyncio.Task[None] | None = None
        self._asked: set[str] = set()
        self._listeners: set[Callable[[], None]] = set()
        self._retry_at = 0.0
        self._changed: set[str] = set()  # operators that seem to have a new timetable
        self.version = 0  # goes up when something changed

    @property
    def _path(self) -> Path:
        return self._api.cache_dir / "timetable.json"  # kept (.storage survives updates)

    @property
    def _psa(self) -> Path:
        return self._api.cache_dir / "timetable-psa.xml.gz"  # kept for a week: a search asks about new stops

    @property
    def _work(self) -> Path:
        return self._api.cache_dir / "timetable.xml.gz"  # temporary: only while reading

    # ------------------------------------------------------------------ what is known
    def known(self, codes: Iterable[str]) -> list[dict[str, Any]]:
        """``[{line, mode, destination}]`` of a stop, the busiest line first; empty while nothing is known."""
        data = self._data or {}
        links = data.get("links", {})
        parts = []
        for code in dict.fromkeys(quay_number(c) for c in codes if c):
            for quay, owner in links.get(code, ()):
                areas = data["operators"].get(owner, {}).get("areas", {})
                parts += [_with_towns(a, lines) for a in areas.values() if (lines := (a["lines"] or {}).get(quay))]
        return timetable.merged(parts)

    def in_use(self, codes: Iterable[str]) -> bool | None:
        """Does a stop have lines in the timetable? None when we cannot tell: not looked up, not read, or no timetable."""
        codes = list(codes)
        if self.known(codes):
            return True
        numbers = {quay_number(c) for c in codes if c}
        data = self._data
        if not data or not numbers or any(n not in data["links"] for n in numbers):
            return None
        if not (owners := self._quays_of(numbers)):  # no operator uses this quay; a typed code may just be another number
            return False if all(":" in c for c in codes) else None
        operators = [data["operators"].get(owner, {}) for owner in owners]
        if any(not op.get("checked") for op in operators) or self._unread(numbers):
            return None
        return False if any(op["areas"] for op in operators) else None

    def upcoming(
        self, codes: Iterable[str], after: datetime, wanted: Callable[[str, str], bool]
    ) -> list[dict[str, Any]]:
        """The first departures of a followed stop according to the timetable (``timetable.upcoming``)."""
        parts = self._times(codes)
        return timetable.upcoming(parts, after, wanted) if parts else []

    def whole_day(
        self, codes: Iterable[str], now: datetime, wanted: Callable[[str, str], bool]
    ) -> tuple[date | None, list[dict[str, Any]]] | None:
        """The timetable of a followed stop for one day (``timetable.whole_day``); None while there are no times."""
        parts = self._times(codes)
        return timetable.whole_day(parts, now, wanted) if parts else None

    def times_known(self, codes: Iterable[str]) -> bool:
        """Were the times of this stop read, or is it known that no line serves it?"""
        codes = list(codes)
        if (served := self.in_use(codes)) is not True:
            return served is False
        data = self._data or {}
        return any(
            quay in area.get("times", {})
            for owner, quays in self._quays_of({quay_number(c) for c in codes if c}).items()
            for area in data["operators"].get(owner, {}).get("areas", {}).values()
            for quay in quays
        )

    def lines_with_times(self, codes: Iterable[str], wanted: Callable[[str, str], bool]) -> set[str]:
        """The lines of a followed stop in the timetable, after the filter of the stop."""
        return {row[1] for _first, rows in self._times(codes) for row in rows if wanted(row[1], row[3])}

    def _times(self, codes: Iterable[str]) -> list[tuple[str, list[list[Any]]]]:
        """(first day, times) of a followed stop, per timetable it is in."""
        data = self._data or {}
        return [
            (area["from"], rows)
            for owner, quays in (self._quays_of({quay_number(c) for c in codes if c}) if data else {}).items()
            for area in data["operators"].get(owner, {}).get("areas", {}).values()
            for quay in quays
            if (rows := area.get("times", {}).get(quay))
        ]

    def info(self) -> list[dict[str, Any]]:
        """For the diagnostics: how old the timetables are. Not whose they are, that tells the region."""
        return [
            {
                "checked": time.strftime("%Y-%m-%d", time.gmtime(op["checked"])),
                "files": len(op["areas"]),
                "in_use": sum(a["lines"] is not None for a in op["areas"].values()),
            }
            for op in (self._data or {}).get("operators", {}).values()
        ]

    async def _async_load(self) -> dict[str, Any]:
        def read() -> dict[str, Any]:
            try:
                data = json.loads(self._path.read_text(encoding="utf-8"))
                if data["version"] == VERSION and isinstance(data["operators"], dict):
                    return data
            except (OSError, ValueError, KeyError, TypeError):
                pass
            return {"version": VERSION, "links": {}, "linked": 0, "operators": {}}

        if self._data is None:
            self._data = await self.hass.async_add_executor_job(read)
        return self._data

    async def _async_save(self) -> None:
        text = json.dumps(self._data, separators=(",", ":"), ensure_ascii=False)

        def write() -> None:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self._path.with_suffix(".part")
            tmp.write_text(text, encoding="utf-8")
            tmp.replace(self._path)

        await self.hass.async_add_executor_job(write)

    # ------------------------------------------------------------------ in the background, for the stops you follow
    @callback
    def async_follow(self, codes: Iterable[str], listener: Callable[[], None]) -> Callable[[], None]:
        """Keep the lines of a stop up to date; the listener is called when they changed."""
        self._asked.update(quay_number(c) for c in codes if c)
        self._listeners.add(listener)
        if self._task is None or self._task.done():
            self._task = self.hass.async_create_background_task(self._async_background(), "ovapi usual lines")
        return lambda: self._listeners.discard(listener)

    @callback
    def async_check(self) -> None:
        """Called after a refresh of a stop: look for newer timetables when it is time."""
        if self._data is not None and (self._task is None or self._task.done()) and self._needs(self._asked):
            self._task = self.hass.async_create_background_task(self._async_background(), "ovapi usual lines")

    async def _async_background(self) -> None:
        await self._async_load()
        self._notify()
        await asyncio.sleep(START_DELAY_S)
        if self._needs(self._asked):
            await self.async_update(set(self._asked))

    def _needs(self, codes: Iterable[str]) -> bool:
        return time.monotonic() >= self._retry_at and (self._due(codes) or self._unread(codes))

    def _notify(self) -> None:
        self.version += 1
        for listener in list(self._listeners):
            listener()

    def _due(self, codes: Iterable[str]) -> bool:
        if time.monotonic() < self._retry_at or self._data is None:
            return False
        links, now = self._data["links"], time.time()
        if any(c not in links for c in codes):
            return True
        owners = {owner for c in codes for _quay, owner in links[c]}
        operators = self._data["operators"]
        return any(self._operator_due(o, operators.get(o, {}), now) for o in owners)

    def _operator_due(self, owner: str, operator: dict[str, Any], now: float) -> bool:
        age = now - operator.get("checked", 0)
        if age > CHECK_S or (owner in self._changed and age > CHANGED_S):
            return True
        return "" < operator.get("next", "") <= date.today().isoformat()  # a timetable that was announced starts

    @callback
    def async_compare(self, codes: Iterable[str], departures: Iterable[dict[str, Any]]) -> None:
        """A new timetable shows itself: OVapi has a planned time that is not in the one kept here."""
        codes = list(codes)
        if not (parts := self._times(codes)):
            return
        for d in departures:
            if not timetable.is_planned(parts, d["line"], dt_util.as_local(d["planned"])):
                self._changed.update(self._quays_of({quay_number(c) for c in codes if c}))
                return

    # ------------------------------------------------------------------ fetching
    async def async_update(self, codes: Iterable[str], progress: Progress | None = None) -> None:
        """Make sure the lines of these stops are known. Never raises: without them everything works as before."""
        wanted = {quay_number(c) for c in codes if c}
        async with self._lock:
            data = await self._async_load()
            if not self._due(wanted) and not self._unread(wanted):
                return
            try:
                await self._async_update(data, wanted, progress)
            except Exception as err:  # noqa: BLE001
                self._retry_at = time.monotonic() + RETRY_S
                _LOGGER.warning(
                    "Not every timetable could be read, trying again in %s hours: %s", RETRY_S // 3600, error_text(err)
                )
                _LOGGER.debug("Details: %s", error_details(err))
            finally:
                await self.hass.async_add_executor_job(lambda: self._work.unlink(missing_ok=True))
        self._notify()

    def _quays_of(self, codes: Iterable[str]) -> dict[str, set[str]]:
        """``{operator: {quays}}`` of these stops."""
        out: dict[str, set[str]] = {}
        for code in codes:
            for quay, owner in (self._data or {})["links"].get(code, ()):
                out.setdefault(owner, set()).add(quay)
        return out

    def _unread(self, codes: Iterable[str]) -> bool:
        """Is one of these stops in a file that was not read (completely) for it before?"""
        codes = {c for c in codes if c in (self._data or {})["links"]}
        operators, own = (self._data or {})["operators"], self._quays_of(codes & self._asked)
        return any(
            self._incomplete(area, quays, own.get(owner, set()))
            for owner, quays in self._quays_of(codes).items()
            for area in operators.get(owner, {}).get("areas", {}).values()
        )

    @staticmethod
    def _incomplete(area: dict[str, Any], quays: set[str], followed: set[str]) -> bool:
        """The lines (or in a file from an earlier version their ways) are missing, or the times of a followed stop (or they run out soon)."""
        known = set(area["quays"])
        if quays & known and (area["lines"] is None or "towns" not in area):
            return True
        if not (needed := followed & known):
            return False
        if not needed <= set(area.get("times", {})):
            return True
        left = timetable.DAYS - (date.today() - date.fromisoformat(area["from"])).days
        return left <= timetable.LOOK_AHEAD_DAYS + 1

    async def _async_update(self, data: dict[str, Any], wanted: set[str], progress: Progress | None) -> None:
        now = time.time()
        renew = now - data["linked"] > 4 * MAX_AGE_S  # a stop can move to another operator
        if missing := {c for c in (wanted | set(data["links"]) if renew else wanted) if renew or c not in data["links"]}:
            links = await self._async_links(missing)
            data["links"].update({c: [list(link) for link in links[c]] for c in missing})
            if renew:
                data["linked"] = now
            await self._async_save()
        # the quays of every stop known here, so a new file is read when one of them is in it
        operators = self._quays_of(wanted)
        failed: list[Exception] = []
        for n, (owner, quays) in enumerate(sorted(operators.items())):
            part = _part(progress, n, len(operators))
            try:
                await self._async_operator(data["operators"], owner, quays, part)
            except Exception as err:  # noqa: BLE001
                failed.append(err)  # the other operators do not have to wait for this one
            await self._async_save()
            self._notify()  # what is known now can be shown
        if failed:
            raise failed[0]
        if progress:
            progress(1.0)

    async def _async_links(self, codes: set[str]) -> dict[str, list[tuple[str, str]]]:
        """Which quay and operators belong to these stops, from the stop lookup table (~1 MB)."""
        def recent() -> bool:
            try:
                return time.time() - self._psa.stat().st_mtime < MAX_AGE_S
            except OSError:
                return False

        job = self.hass.async_add_executor_job
        if not await job(recent):
            url = await self._api.async_lookup_table_url()
            await self._api.async_download(url, self._psa)
        return await job(timetable.parse_links, self._psa, codes)

    async def _async_listing(self, owner: str) -> tuple[str, str] | None:
        """(page, address) of the folder of an operator; None when there is none."""
        url = f"{timetable.NETEX_URL}{owner.lower()}/"
        try:
            return await self._api.async_page(url), url
        except ClientResponseError as err:
            if err.status == 404:
                return None
            raise

    async def _async_operator(
        self, operators: dict[str, Any], owner: str, quays: set[str], progress: Progress | None
    ) -> None:
        """Read the timetables of one operator that these quays are in."""
        job = self.hass.async_add_executor_job
        known = operators.setdefault(owner, {"checked": 0, "areas": {}})
        if not owner.isalnum():  # it becomes part of an address
            known["checked"] = time.time()
            return
        listing = await self._async_listing(owner)
        files = timetable.current_files(*listing, date.today()) if listing else {}
        areas = {area: known["areas"][area] for area in files if area in known["areas"]}
        followed = self._quays_of(self._asked).get(owner, set())
        todo = [
            area
            for area, (name, _url) in files.items()
            if area not in areas
            or self._incomplete(areas[area], quays, followed)
            or (quays & set(areas[area]["quays"]) and _is_newer_file(areas[area], name))
        ]
        start = date.today() - timedelta(days=1)  # yesterday's service runs until after midnight
        towns = await job(self._api.quay_towns) if todo else {}
        loop = self.hass.loop
        failed: list[tuple[str, Exception]] = []
        for n, area in enumerate(todo):
            name, url = files[area]
            part = _part(progress, n, len(todo))

            def read(
                part: Progress | None = part,
            ) -> tuple[list[str], dict[str, list[list[Any]]] | None, dict[str, list[list[Any]]]]:
                found = timetable.quays_in(self._work)
                if not quays & found:
                    return sorted(found), None, {}

                def report(fraction: float) -> None:  # runs in a thread
                    if part:
                        loop.call_soon_threadsafe(_part(part, 1, 2) or part, fraction)

                wanted = (quays | followed) & found
                return sorted(found), *timetable.read_timetable(self._work, report, wanted, start, towns)

            try:
                await self._api.async_download(url, self._work, _part(part, 0, 2))
                found, lines, times = await job(read)
            except Exception as err:  # noqa: BLE001
                failed.append((name, err))  # one bad file does not stop the other areas
                continue
            areas[area] = {
                "file": name, "quays": found, "lines": lines, "times": times, "from": start.isoformat(), "read": time.time(),
                "towns": _number_towns(lines or {}),
            }
            known["areas"] = areas
        known["areas"] = areas
        known["next"] = timetable.next_start(listing[0], date.today()) if listing else ""
        if failed:
            name, err = failed[0]
            raise ValueError(f"{name}: {error_text(err)}") from err
        self._changed.discard(owner)
        known["checked"] = time.time()


def _number_towns(lines: dict[str, list[list[Any]]]) -> list[str]:
    """Replace the towns on the way of each line by their number in the list this gives: that keeps the file small."""
    numbers: dict[str, int] = {}
    for served in lines.values():
        for line in served:
            line[3:] = [[numbers.setdefault(town, len(numbers)) for town in way] for way in line[3:]]
    return list(numbers)


def _with_towns(area: dict[str, Any], lines: list[list[Any]]) -> list[list[Any]]:
    """The lines of a stop with the names of the towns on their way, see ``_number_towns``."""
    return [[*line[:3], *([area["towns"][n] for n in way] for way in line[3:])] for line in lines]


def _is_newer_file(area: dict[str, Any], name: str) -> bool:
    if area["file"] == name:
        return False
    # a new timetable right away; just another delivery of the same one at most once a week (these files are big)
    other = timetable.starts_on(name) != timetable.starts_on(area["file"])
    return other or time.time() - area.get("read", 0) > MAX_AGE_S


def _part(progress: Progress | None, n: int, parts: int) -> Progress | None:
    """Progress of step n of a number of equal steps."""
    if progress is None:
        return None
    return lambda fraction: progress((n + min(fraction, 1.0)) / parts)
