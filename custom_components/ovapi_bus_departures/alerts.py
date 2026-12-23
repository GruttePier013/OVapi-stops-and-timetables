"""Passenger messages of the operators for the stops you follow: a closed stop, a holiday timetable.

The departures of OVapi hardly ever carry them. OVapi publishes them for the whole country in one small file (GTFS
Realtime, about 0.7 MB), which only knows its own stop ids. Those are in ``stops.txt`` of the national timetable: 1.5 MB
in a zip file of 220 MB, so only that part of the zip is asked for.

What is asked for says nothing about you or your stops: the choice is made here.
"""
from __future__ import annotations

import asyncio
import csv
import io
import logging
import re
import time
import zipfile
import zlib
from collections.abc import Callable, Iterable, Iterator
from typing import TYPE_CHECKING, Any

from aiohttp import ClientTimeout
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.storage import Store

from .const import DOMAIN
from .privacy import error_details, error_text
from .timetable import quay_number

if TYPE_CHECKING:
    from .api import DutchBusApi

_LOGGER = logging.getLogger(__name__)
BASE = "http://gtfs.ovapi.nl/nl"  # there is no https: it sends you back to http
ALERTS_URL, ZIP_URL = f"{BASE}/alerts.pb", f"{BASE}/gtfs-nl.zip"
CHECK_S = 3600  # look for new messages this often
REFRESHED_S = 900  # sooner after a refresh of a stop, when somebody is about to travel
STOPS_S = 86400  # the stop ids change with every national timetable, which is made once a day
RETRY_S = 1800
START_DELAY_S = 30
TAIL = 1 << 16  # the table of contents is at the end of a zip file
MAX_BYTES = 10 << 20  # the real files are 0.7 and 1.5 MB
MAX_UNPACKED = 40 << 20  # and 6 MB unpacked
MAX_CLOSED_S = 3 * 365 * 86400  # an end later than this only means 'not known'
# Only asked when nothing departs, so words are enough: 'Halte vervallen t/m …', 'Lijn 95 stopt niet bij deze halte'
CLOSED = re.compile(
    r"\bhaltes?\b[^.]*\b(?:vervallen|vervalt|opgeheven|gesloten|buiten (?:gebruik|dienst)|niet in gebruik)\b"
    r"|\b(?:vervallen|vervalt|opgeheven|gesloten)\b[^.]*\bhaltes?\b"
    r"|\bniet (?:op|bij|aan) (?:deze |de )?haltes?\b|\b(?:stopt|stoppen) hier niet\b|\bstop (?:is )?(?:closed|not served)\b",
    re.IGNORECASE,
)
OPEN_END = re.compile(r"\bnader(?:e|)? (?:bericht|order|aankondiging)\b|\bfurther notice\b", re.IGNORECASE)
MAX_MESSAGES = 200  # for the followed stops together
MAX_TEXT = 1000  # characters of one message


# ---------------------------------------------------------------------- the messages (protocol buffers)
def _fields(data: bytes) -> Iterator[tuple[int, Any]]:
    """(field number, value) of one protocol buffer message: a number, or bytes for a text or a nested message."""
    at, size = 0, len(data)

    def number() -> int:
        nonlocal at
        value = shift = 0
        while True:
            if at >= size or shift > 63:
                raise ValueError("Unexpected data in the messages")
            byte = data[at]
            at += 1
            value |= (byte & 0x7F) << shift
            if byte < 0x80:
                return value
            shift += 7

    while at < size:
        key = number()
        kind = key & 7
        if kind == 0:
            yield key >> 3, number()
            continue
        length = {1: 8, 5: 4}.get(kind) or (number() if kind == 2 else 0)
        if not length and kind != 2 or at + length > size:
            raise ValueError("Unexpected data in the messages")
        yield key >> 3, data[at : at + length]
        at += length


def _plain(text: str) -> str:
    """Only readable text on one line. There is no https for this file, so its text is not to be trusted: no HTML and
    no Markdown links, wherever a dashboard shows it."""
    text = "".join(c if c.isprintable() else " " for c in text)
    return " ".join(text.replace("<", "‹").replace(">", "›").replace("](", "] (").split())


def _texts(data: bytes) -> dict[str, str]:
    """``{language: text}`` of a translated text; the language is often left out ('')."""
    out: dict[str, str] = {}
    for field, translation in _fields(data):
        if field == 1:
            parts = dict(_fields(translation))
            text = _plain(parts.get(1, b"").decode("utf-8", "replace"))
            if text:
                out.setdefault(parts.get(2, b"").decode("utf-8", "replace").lower()[:2], text)
    return out


def _whole(title: str, text: str) -> str:
    """Title and text as one message; the title is often just the first part of the text."""
    if not title or not text:
        return title or text
    return text if text.startswith(title.rstrip("….").rstrip()) else f"{title}: {text}"


def parse_alerts(data: bytes, stops: dict[str, list[str]]) -> list[dict[str, Any]]:
    """The messages for these stops (``{quay number: [stop ids]}``), also those that start later.

    ``[{"id", "quays", "periods": [[from, until], …], "texts": {language: text}}]`` with times in seconds, 0 is open.
    """
    quays = {stop: quay for quay, ids in stops.items() for stop in ids}
    out = []
    for field, entity in _fields(data):
        if field != 2:
            continue
        parts = dict(_fields(entity))
        if not isinstance(alert := parts.get(5), bytes):
            continue
        found: set[str] = set()
        periods: list[list[int]] = []
        titles: dict[str, str] = {}
        texts: dict[str, str] = {}
        for name, value in _fields(alert):
            if name == 1:
                period = dict(_fields(value))
                periods.append([period.get(1, 0), period.get(2, 0)])
            elif name == 5:
                stop = dict(_fields(value)).get(5, b"").decode("utf-8", "replace")
                if stop in quays:
                    found.add(quays[stop])
            elif name == 10:
                titles = _texts(value)
            elif name == 11:
                texts = _texts(value)
        whole = {lang: _whole(titles.get(lang, ""), texts.get(lang, ""))[:MAX_TEXT] for lang in {**titles, **texts}}
        if found and whole:
            out.append({
                "id": parts.get(1, b"").decode("utf-8", "replace"), "quays": sorted(found), "periods": periods, "texts": whole,
            })
            if len(out) == MAX_MESSAGES:
                break
    return out


# ---------------------------------------------------------------------- the stop ids (a part of a zip file)
def find_member(tail: bytes, size: int, name: str) -> tuple[int, int]:
    """(position, compressed size) of a file in a zip file of ``size`` bytes, from the last part of that zip file."""
    with zipfile.ZipFile(io.BytesIO(tail)) as archive:
        info = archive.getinfo(name)
    # zipfile takes what is missing in front of the tail into account, so count it back in
    return info.header_offset + size - len(tail), info.compress_size


def unpack_member(data: bytes, compressed: int) -> str:
    """The text of a file in a zip file, from its own header on."""
    if data[:4] != b"PK\x03\x04":
        raise ValueError("Unexpected data in the national timetable")
    start = 30 + int.from_bytes(data[26:28], "little") + int.from_bytes(data[28:30], "little")
    body = data[start : start + compressed]
    if int.from_bytes(data[8:10], "little") == zipfile.ZIP_STORED:
        return body.decode("utf-8-sig", "replace")
    inflater = zlib.decompressobj(-zlib.MAX_WBITS)
    out = inflater.decompress(body, MAX_UNPACKED)
    if not inflater.eof:
        raise ValueError("The list of stops is not complete")
    return out.decode("utf-8-sig", "replace")


def parse_stops(text: str, quays: Iterable[str]) -> dict[str, list[str]]:
    """``{quay number: [stop ids]}`` for these stops; an empty list when a stop is not in it."""
    out: dict[str, list[str]] = {quay: [] for quay in quays}
    by_code: dict[str, list[str]] = {}
    for row in csv.DictReader(io.StringIO(text)):
        quay = quay_number(row.get("stop_ifopt") or "")
        code = row.get("stop_code") or ""
        if quay in out:
            out[quay].append(row["stop_id"])
        elif code in out and len(code) >= 7:  # a stop added by its code
            by_code.setdefault(code, []).append(row["stop_id"])
    return {quay: ids or by_code.get(quay, []) for quay, ids in out.items()}


# ----------------------------------------------------------------------
class Alerts:
    """The messages for the followed stops, kept in a small file so they are there after a restart."""

    def __init__(self, hass: HomeAssistant, api: DutchBusApi) -> None:
        self.hass = hass
        self._api = api
        self._store: Store[dict[str, Any]] = Store(hass, 1, f"{DOMAIN}.messages")
        self._data: dict[str, Any] | None = None
        self._followed: dict[str, tuple[set[str], Callable[[], None]]] = {}  # stop -> its quays, whom to tell
        self._task: asyncio.Task[None] | None = None
        self._tried = 0.0  # monotonic
        self._again_at = 0.0
        self.last_error = ""

    # ------------------------------------------------------------------ what is known
    @property
    def loaded(self) -> bool:
        """Is it known what was reported before the restart?"""
        return self._data is not None

    def current(self, codes: Iterable[str], language: str, now: float | None = None) -> list[dict[str, Any]]:
        """The messages that apply now: ``[{id, message, from, until}]`` (seconds or None), the newest last."""
        numbers = {quay_number(c) for c in codes if c}
        now = time.time() if now is None else now
        out: dict[str, dict[str, Any]] = {}
        for alert in (self._data or {}).get("alerts", ()):
            if numbers.isdisjoint(alert["quays"]):
                continue
            texts = alert["texts"]
            message = texts.get(language[:2]) or texts.get("") or texts.get("nl") or next(iter(texts.values()))
            for start, end in alert["periods"] or [[0, 0]]:
                if start <= now and (not end or now < end):
                    item = {"id": alert["id"], "message": message, "from": start or None, "until": end or None}
                    if message not in out or (end or 9e99) > (out[message]["until"] or 9e99):
                        out[message] = item  # the same text twice: the one that lasts longest
        return sorted(out.values(), key=lambda m: (m["from"] or 0, m["id"]))

    def closes(self, codes: Iterable[str], now: float | None = None) -> tuple[bool, float | None]:
        """(does a message that applies now say that this stop is closed, until when).

        Operators have no code for this, so it is read from the text. No end when a message has none or says that it is
        not known yet; with several messages the last end counts.
        """
        numbers = {quay_number(c) for c in codes if c}
        now = time.time() if now is None else now
        ends: list[float | None] = []
        for alert in (self._data or {}).get("alerts", ()):
            if numbers.isdisjoint(alert["quays"]) or not any(CLOSED.search(text) for text in alert["texts"].values()):
                continue
            open_end = any(OPEN_END.search(text) for text in alert["texts"].values())
            ends += [
                None if open_end or not end or end - now > MAX_CLOSED_S else end
                for start, end in alert["periods"] or [[0, 0]]
                if start <= now and (not end or now < end)
            ]
        known = [end for end in ends if end is not None]
        return bool(ends), max(known) if ends and len(known) == len(ends) else None

    @callback
    def async_changes(self, key: str, current: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        """(ended, new) messages of a stop since the last time this was asked, also over a restart."""
        if self._data is None:
            return [], []
        before = {m["message"]: m for m in self._data["told"].get(key, ())}
        after = {m["message"]: m for m in current}
        if before.keys() != after.keys():
            self._data["told"][key] = current
            self._save()
        return [m for t, m in before.items() if t not in after], [m for t, m in after.items() if t not in before]

    def info(self) -> dict[str, Any]:
        """For the diagnostics."""
        data = self._data or {}
        return {  # without the ids and the texts: those tell which stops it is about
            "stops": {"followed": len(self._wanted()), "found": sum(bool(ids) for ids in data.get("stops", {}).values())},
            "stops_read": data.get("stops_read"),
            "file": data.get("modified"),
            "messages": [{"stops": len(a["quays"]), "periods": len(a["periods"]), "languages": sorted(a["texts"])} for a in data.get("alerts", ())],
            "last_error": self.last_error,
        }

    # ------------------------------------------------------------------ following
    @callback
    def async_follow(self, key: str, codes: Iterable[str], listener: Callable[[], None]) -> Callable[[], None]:
        """Keep the messages of a stop up to date; the listener is called when something may have changed."""
        self._followed[key] = ({quay_number(c) for c in codes if c}, listener)
        if self._task is None or self._task.done():
            self._task = self.hass.async_create_background_task(self._async_start(), "ovapi messages")

        @callback
        def stop() -> None:
            if key in self._followed and self._followed[key][1] is listener:
                del self._followed[key]

        return stop

    async def _async_start(self) -> None:
        await self._async_load()
        self._notify()
        await asyncio.sleep(START_DELAY_S)  # leave the start of Home Assistant alone; all stops are here by then
        if self._followed and (not self._tried or self._stops_due()):
            await self.async_update()

    @callback
    def async_check(self, refreshed: bool = False) -> None:
        """Called every minute, and after a refresh of a stop: look for new messages when it is time."""
        now = time.monotonic()
        if not self._tried:
            return  # the first time is up to _async_start
        if self._data is None or not self._followed or now < self._again_at or (self._task and not self._task.done()):
            return
        if now - self._tried >= (REFRESHED_S if refreshed else CHECK_S):
            self._task = self.hass.async_create_background_task(self.async_update(), "ovapi messages")

    def _notify(self) -> None:
        for _quays, listener in list(self._followed.values()):
            listener()

    # ------------------------------------------------------------------ fetching
    async def _async_load(self) -> None:
        if self._data is None:
            data = await self._store.async_load()
            empty = {"stops": {}, "stops_read": 0, "alerts": [], "modified": "", "told": {}}
            self._data = {**empty, **data} if isinstance(data, dict) else empty

    def _save(self) -> None:
        self._store.async_delay_save(lambda: self._data or {}, 10)

    def _wanted(self) -> set[str]:
        return {quay for quays, _listener in self._followed.values() for quay in quays}

    def _stops_due(self) -> bool:
        data = self._data or {}
        return time.time() - data.get("stops_read", 0) > STOPS_S or not self._wanted() <= set(data.get("stops", {}))

    async def async_update(self) -> None:
        """Fetch what is new. Never raises: without messages everything works as before."""
        await self._async_load()
        self._tried = time.monotonic()
        if self._data is None or self._api.rate_limited:
            return
        try:
            await self._async_update(self._data)
            self.last_error = ""
        except Exception as err:  # noqa: BLE001
            self.last_error = error_text(err)
            self._again_at = time.monotonic() + RETRY_S
            _LOGGER.debug("The messages could not be read: %s", error_details(err))
        self._notify()  # also without news: a message can have ended

    async def _async_update(self, data: dict[str, Any]) -> None:
        job = self.hass.async_add_executor_job
        if new_stops := self._stops_due():
            data["stops"] = await self._async_stops(self._wanted())
            data["stops_read"] = time.time()
        # a file that did not change is not sent again, unless it has to be read for other stops
        since = {"If-Modified-Since": data["modified"]} if data["modified"] and not new_stops else {}
        status, body, headers = await self._async_get(ALERTS_URL, since)
        if status == 304:
            return
        data["alerts"] = await job(parse_alerts, body, data["stops"])
        data["modified"] = headers.get("Last-Modified", "")
        data["told"] = {key: told for key, told in data["told"].items() if key in self._followed}
        self._save()

    async def _async_stops(self, quays: set[str]) -> dict[str, list[str]]:
        """The ids of these stops in the national timetable, from the only part of the file that is needed."""
        async with self._api.session.head(ZIP_URL, headers=self._api.headers, timeout=ClientTimeout(total=30), allow_redirects=False) as answer:
            answer.raise_for_status()
            size = int(answer.headers.get("Content-Length", 0))
        if size <= TAIL:
            raise ValueError("The national timetable is not complete")
        job = self.hass.async_add_executor_job
        start, packed = await job(find_member, await self._async_part(size - TAIL, size - 1), size, "stops.txt")
        if not 0 <= start < size or packed > MAX_BYTES:
            raise ValueError("Unexpected data in the national timetable")
        data = await self._async_part(start, min(start + packed + 1024, size - 1))
        return await job(lambda: parse_stops(unpack_member(data, packed), quays))

    async def _async_part(self, first: int, last: int) -> bytes:
        status, body, _headers = await self._async_get(ZIP_URL, {"Range": f"bytes={first}-{last}"})
        if status != 206:
            raise ValueError("Only the whole national timetable can be downloaded, which is too big")
        return body

    async def _async_get(self, url: str, headers: dict[str, str]) -> tuple[int, bytes, Any]:
        timeout = ClientTimeout(total=120, sock_read=30)
        async with self._api.session.get(url, headers={**self._api.headers, **headers}, timeout=timeout, allow_redirects=False) as answer:
            answer.raise_for_status()
            if answer.status not in (200, 206, 304):
                raise ValueError("OVapi sent us to another address")
            if "Range" in headers and answer.status != 206:
                return answer.status, b"", answer.headers  # the whole file: do not read it
            body = bytearray()
            async for chunk in answer.content.iter_chunked(1 << 16):
                body += chunk
                if len(body) > MAX_BYTES:
                    raise ValueError("Download is larger than expected")
            return answer.status, bytes(body), answer.headers
