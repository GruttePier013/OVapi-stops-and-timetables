"""PDOK, OVapi and NDOV Loket client (stop file CHB)."""
from __future__ import annotations

import asyncio
import difflib
import json
import logging
import re
import ssl
import time
from collections.abc import Callable
from datetime import UTC, date, datetime
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any

from aiohttp import ClientError, ClientResponseError, ClientSSLError, ClientTimeout
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.util.ssl import SSL_ALPN_HTTP11, create_client_context

from . import chb, const, tls
from .alerts import Alerts
from .const import (
    API_BACKOFF_BASE,
    API_BACKOFF_MAX,
    BAD_CODE_QUARANTINE,
    BATCH_CHUNK,
    CHB_INDEX_MAX_AGE,
    DOMAIN,
    MAX_DOWNLOAD_BYTES,
    MAX_FALLBACK_REQUESTS,
    MAX_PARALLEL_REQUESTS,
    MODES,
    OVAPI_BASE,
    PDOK_REVERSE_URL,
    PDOK_SUGGEST_URL,
    PDOK_URL,
    RATE_LIMIT_DEFAULT_WAIT,
    RATE_LIMIT_MAX_WAIT,
    REQUEST_TIMEOUT,
    USER_AGENT,
)
from .parser import (
    build_view,
    clean_town,
    dedupe_departures,
    describe_tpc,
    distance_m,
    line_options,
    main_destination,
    parse_passes,
    sort_lines,
)
from .privacy import error_details, error_text
from .timetable import quay_number
from .usual_lines import UsualLines

_LOGGER = logging.getLogger(__name__)

Progress = Callable[[float], None]
ADDRESS_MAX_M = 250  # an address further from the home location than this is not 'my address'
TOWN_MAX_M = 5000  # an address further than this from every stop in the typed town is not in that town
USUAL_LINES_TIMEOUT = 180  # seconds a search waits for the timetables
HEADERS = {"User-Agent": USER_AGENT}  # OVapi asks for a User-Agent


class OvapiBlocked(Exception):
    """Automatic call skipped because the API is paused (circuit breaker open)."""


class OvapiRateLimited(OvapiBlocked):
    """OVapi answered HTTP 429: no request at all (manual ones included) until its ``Retry-After`` has passed."""


class OvapiCodeRejected(Exception):
    """A TPC code OVapi recently refused (HTTP 4xx); automatic refreshes skip it for a while."""


TLS_OK = "ok"  # certificate chain verified and issued for the OVapi operator (see tls.py)
TLS_FAILED = "failed"  # certificate not accepted: OVapi cannot be reached until it is fixed
TLS_VERIFICATION = "certificate chain + a name under " + " or ".join(tls.OVAPI_CERT_DOMAINS)  # shown in diagnostics


def _is_ssl_error(err: BaseException) -> bool:
    return isinstance(err, (ClientSSLError, ssl.SSLError, ssl.CertificateError))


class AddressNotFound(ValueError):
    """PDOK does not know the address."""


def _words(text: str) -> list[str]:
    return [w for w in "".join(c if c.isalnum() else " " for c in text.casefold()).split() if w]


def covers(text: str, doc: dict[str, Any]) -> bool:
    """True when every word of the input appears (exactly) in the name PDOK returned."""
    known = set(_words(str(doc.get("weergavenaam", ""))))
    return all(w in known or any(k.startswith(w) for k in known) for w in _words(text))


def similarity(text: str, doc: dict[str, Any]) -> float:
    """0..1: how well the words of the input match the words of the PDOK name (tolerant for typos)."""
    wanted, known = _words(text), _words(str(doc.get("weergavenaam", "")))
    if not wanted or not known:
        return 0.0
    best = (max(difflib.SequenceMatcher(None, w, k).ratio() for k in known) for w in wanted)
    return sum(best) / len(wanted)


def canonical_text(doc: dict[str, Any]) -> str:
    """A search text for the place of ``doc`` (for example ``Voorbeeldlaan Voorbeeldstad``)."""
    parts = [p.strip() for p in str(doc.get("weergavenaam", "")).split(",") if p.strip()]
    if doc.get("type") == "woonplaats":
        parts = parts[:1]
        parts[0:1] = [parts[0].removeprefix("Woonplaats ").strip()] if parts else []
    else:
        parts = parts[:2]
    return " ".join(parts)


def _located(doc: dict[str, Any], text: str) -> tuple[float, float, str, str]:
    lon, lat = map(float, str(doc["centroide_ll"])[6:-1].split())
    return lat, lon, text, str(doc.get("type", ""))


def spelling_corrections(text: str, spellcheck: Any) -> list[str]:
    """Corrected texts from a Solr ``spellcheck`` block (``collations`` first, then word by word)."""
    if not isinstance(spellcheck, dict):
        return []
    found: list[str] = []
    collations = spellcheck.get("collations") or []
    items = collations if isinstance(collations, list) else [collations]
    for item in items:
        value = item.get("collationQuery") if isinstance(item, dict) else item
        if isinstance(value, str) and value != "collation":
            found.append(value)
    suggestions = spellcheck.get("suggestions") or []
    if isinstance(suggestions, list):
        replaced = text
        for word, info in zip(suggestions[::2], suggestions[1::2], strict=False):
            options = info.get("suggestion") if isinstance(info, dict) else None
            first = options[0] if isinstance(options, list) and options else None
            first = first.get("word") if isinstance(first, dict) else first
            if isinstance(word, str) and isinstance(first, str):
                replaced = replaced.replace(word, first)
        if replaced != text:
            found.append(replaced)
    return list(dict.fromkeys(f for f in found if f.strip()))


def parse_retry_after(value: Any) -> float:
    """Seconds from a ``Retry-After`` header (seconds or an HTTP date), between 0 and ``RATE_LIMIT_MAX_WAIT``."""
    text = str(value).strip() if value is not None else ""
    if text.isdigit():
        return float(min(int(text), RATE_LIMIT_MAX_WAIT))
    try:
        when = parsedate_to_datetime(text)
    except (TypeError, ValueError, IndexError):
        return float(RATE_LIMIT_DEFAULT_WAIT)
    if when.tzinfo is None:
        when = when.replace(tzinfo=UTC)  # an HTTP date is always GMT
    return float(min(max((when - datetime.now(UTC)).total_seconds(), 0.0), RATE_LIMIT_MAX_WAIT))


def _content_length(r: Any) -> int:
    n = getattr(r, "content_length", None)
    if n is None:
        try:
            n = int(r.headers.get("Content-Length", 0))
        except (AttributeError, TypeError, ValueError):
            n = 0
    return n or 0


def _line_text(usual: dict[str, Any]) -> str:
    """'74 → Noord', the same as for a live line."""
    return f"{usual['line']} → {usual['destination']}" if usual["destination"] else str(usual["line"])


def _quay_codes(candidate: dict[str, Any]) -> list[str]:
    """How the timetable knows a stop: the quay, or the codes that were typed."""
    return [candidate["quay"]] if candidate["quay"] else list(candidate["tpc_codes"])


def scaled(cb: Progress | None, lo: float, hi: float) -> Progress | None:
    """Map 0..1 onto the sub-range lo..hi of the total progress."""
    if cb is None:
        return None
    return lambda f: cb(lo + (hi - lo) * min(max(f, 0.0), 1.0))


def get_api(hass: HomeAssistant) -> DutchBusApi:
    """One shared client (and in-memory stop cache) per Home Assistant."""
    store = hass.data.setdefault(DOMAIN, {})
    if "api" not in store:
        store["api"] = DutchBusApi(hass)
    return store["api"]


class DutchBusApi:
    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass
        self.session = async_get_clientsession(hass)  # PDOK / NDOV Loket
        self._ovapi_ssl: ssl.SSLContext | None = None  # own context, see tls.py; built once in the executor
        self._ovapi_ssl_lock = asyncio.Lock()
        self.cache_dir = Path(hass.config.path(".storage", DOMAIN))
        self.chb_gz = self.cache_dir / "chb.xml.gz"  # temporary: only while unpacking
        self.psa_gz = self.cache_dir / "chb-psa.xml.gz"
        self.index_path = self.cache_dir / "chb_index.json"  # kept (.storage survives updates)
        self._source_date = ""
        self.tls_state = TLS_OK
        self.tls_since: float | None = None  # wall clock (time.time) of the last TLS state change, for diagnostics
        self.tls_error = ""
        self.cert_names: list[str] = []  # DNS names of the last accepted OVapi certificate, for diagnostics
        self.on_tls_change: Callable[[str], None] | None = None  # used for the repair issue
        self._rejected: dict[str, float] = {}  # TPC code -> monotonic time until which it is left out
        self.stats = {"requests": 0, "fallback_requests": 0, "rejected_codes": 0}
        self._pending: list[tuple[list[str], asyncio.Future, bool]] = []
        self._flush_task: asyncio.Task | None = None
        # health, circuit breaker and pacing of automatic calls (manual calls and the config flow bypass them)
        self.spacing = 0.0
        self.max_errors = 10
        self.consecutive_errors = 0
        self._blocked_until = 0.0
        self._rate_limited_until = 0.0  # monotonic; set by HTTP 429, blocks every request (not reset by a reload)
        self._was_outage = False
        self._pace_lock = asyncio.Lock()
        self.headers = HEADERS
        self.usual = UsualLines(hass, self)  # the lines of a stop according to the timetable
        self.alerts = Alerts(hass, self)  # the passenger messages of the operators
        self._chb_lock = asyncio.Lock()  # one download/unpack at a time (shared temporary files)
        self._last_call = 0.0
        # called with True/False when the outage state changes (used for the repair issue)
        self.on_outage_change: Callable[[bool], None] | None = None

    # ------------------------------------------------------------------ health / circuit breaker
    def configure(self, *, spacing: float, max_errors: int) -> None:
        """Apply the error protection settings and start with a clean state (after a reload)."""
        self.spacing = spacing
        self.max_errors = max_errors
        self.tls_state, self.tls_since, self.tls_error = TLS_OK, None, ""
        self._rejected.clear()
        self.consecutive_errors = 0
        self._blocked_until = 0.0
        self._was_outage = False
        self._last_call = 0.0

    @property
    def outage(self) -> bool:
        """True while automatic calls are paused because of repeated API errors or rate limiting."""
        return time.monotonic() < max(self._blocked_until, self._rate_limited_until)

    @property
    def trouble(self) -> bool:
        """Something is wrong at OVapi itself or on the way to it: that says nothing about a single stop."""
        return self.outage or self.consecutive_errors > 0 or self.tls_state == TLS_FAILED

    @property
    def blocked(self) -> bool:
        return self.outage

    @property
    def blocked_for(self) -> float:
        return max(max(self._blocked_until, self._rate_limited_until) - time.monotonic(), 0.0)

    @property
    def rate_limited(self) -> bool:
        """True while OVapi's ``Retry-After`` runs: then no request is sent at all, not even a manual one."""
        return time.monotonic() < self._rate_limited_until

    @property
    def rate_limited_for(self) -> float:
        return max(self._rate_limited_until - time.monotonic(), 0.0)

    def _set_rate_limit(self, wait: float) -> None:
        if wait > 0:
            self._rate_limited_until = max(self._rate_limited_until, time.monotonic() + wait)
            _LOGGER.warning("OVapi asked to slow down (HTTP 429): no requests for %d s", wait)
        self._notify()

    def _notify(self) -> None:
        outage = self.outage
        if outage != self._was_outage:
            self._was_outage = outage
            if self.on_outage_change:
                self.on_outage_change(outage)

    def _record_success(self) -> None:
        self.consecutive_errors = 0
        self._blocked_until = 0.0
        self._notify()

    def _record_failure(self, retry_after: float | None = None) -> None:
        self.consecutive_errors += 1
        wait = 0.0
        if retry_after is not None:
            wait = min(retry_after, RATE_LIMIT_MAX_WAIT)
        elif self.consecutive_errors >= self.max_errors:
            wait = min(API_BACKOFF_BASE * 2 ** (self.consecutive_errors - self.max_errors), API_BACKOFF_MAX)
        if wait:
            self._blocked_until = max(self._blocked_until, time.monotonic() + wait)
            _LOGGER.warning("OVapi paused for %d s after %d consecutive errors", wait, self.consecutive_errors)
        self._notify()

    @staticmethod
    def _retry_after(err: BaseException) -> float | None:
        """Seconds to wait after an HTTP 429; None for other errors.

        ``Retry-After`` may hold seconds or an HTTP date. Without a readable value the default wait applies;
        the result is capped at ``RATE_LIMIT_MAX_WAIT`` (a date in the past gives 0).
        """
        if not (isinstance(err, ClientResponseError) and err.status == 429):
            return None
        return parse_retry_after(err.headers.get("Retry-After") if err.headers else None)

    async def _pace(self) -> None:
        """Spread automatic calls: at least ``spacing`` seconds between them (FIFO), even with equal schedules."""
        if self.spacing <= 0:
            return
        async with self._pace_lock:
            wait = self._last_call + self.spacing - time.monotonic()
            if wait > 0:
                await asyncio.sleep(wait)
            self._last_call = time.monotonic()

    def _set_tls(self, state: str, error: str = "") -> None:
        if error:
            self.tls_error = error
        if state == self.tls_state:
            return
        self.tls_state, self.tls_since = state, time.time()
        if state == TLS_OK:
            self.tls_error = ""
        if self.on_tls_change:
            self.on_tls_change(state)

    def _is_rejected(self, code: str) -> bool:
        until = self._rejected.get(code)
        if until is None:
            return False
        if time.monotonic() >= until:
            del self._rejected[code]
            return False
        return True

    def _note_single(self, code: str, result: Any) -> None:
        """Remember a code that OVapi refuses on its own (HTTP 4xx other than 429); forget it once it works."""
        if isinstance(result, ClientResponseError) and 400 <= result.status < 500 and result.status != 429:
            if code not in self._rejected:
                self.stats["rejected_codes"] += 1
                _LOGGER.warning("OVapi refuses the code of a stop (HTTP %s); automatic refreshes skip it for a while", result.status)
            self._rejected[code] = time.monotonic() + BAD_CODE_QUARANTINE
        elif not isinstance(result, BaseException):
            self._rejected.pop(code, None)

    @property
    def rejected_codes(self) -> dict[str, int]:
        """Codes currently left out of automatic requests, with the seconds remaining (diagnostics)."""
        now = time.monotonic()
        return {c: round(t - now) for c, t in self._rejected.items() if t > now}

    # ------------------------------------------------------------------ PDOK
    async def _pdok_free(self, query: str, rows: int = 5) -> list[dict[str, Any]]:
        params: dict[str, str | int] = {
            "q": query,
            "rows": rows,
            "fl": "weergavenaam,centroide_ll,type",
            "fq": "type:(woonplaats OR weg OR adres OR postcode)",
        }
        async with self.session.get(PDOK_URL, params=params, headers=HEADERS, timeout=ClientTimeout(total=25)) as r:
            r.raise_for_status()
            data = await r.json(content_type=None)
        docs = data.get("response", {}).get("docs", []) if isinstance(data, dict) else []
        return [d for d in docs if isinstance(d, dict) and str(d.get("centroide_ll", "")).startswith("POINT(")]

    async def async_address(self, lat: float, lon: float) -> str | None:
        """The street at a position ('Voorbeeldlaan, Voorbeeldstad'); None abroad or when PDOK does not answer.

        Without the house number: it is often a neighbour's, and searching uses the position itself.
        """
        params: dict[str, str | float] = {"lat": lat, "lon": lon, "rows": 1, "type": "adres"}
        try:
            async with self.session.get(
                PDOK_REVERSE_URL, params=params, headers=HEADERS, timeout=ClientTimeout(total=8)
            ) as r:
                r.raise_for_status()
                data = await r.json(content_type=None)
            found = data["response"]["docs"][0]
            if float(found.get("afstand") or 0) > ADDRESS_MAX_M:
                return None
            name = str(found["weergavenaam"])
        except Exception as err:  # noqa: BLE001 - only a convenience: the search field then starts with an example
            _LOGGER.debug("Looking up the home address failed: %s", type(err).__name__)
            return None
        name = re.sub(r",\s*\d{4}\s?[A-Z]{2}\s+", ", ", name)
        return re.sub(r"\s+\d+[A-Za-z]?(?:-\w+)*(?=,)", "", name).strip() or None

    async def _pdok_spelling(self, text: str) -> list[str]:
        """Corrected versions of ``text`` according to the PDOK spell checker (best effort, may be empty)."""
        params: dict[str, str | int] = {"q": text, "rows": 1}
        async with self.session.get(PDOK_SUGGEST_URL, params=params, headers=HEADERS, timeout=ClientTimeout(total=25)) as r:
            r.raise_for_status()
            data = await r.json(content_type=None)
        return spelling_corrections(text, data.get("spellcheck") if isinstance(data, dict) else None)

    async def async_locate(self, text: str) -> tuple[float, float, str, str]:
        """Address lookup: place name, street + place or address -> (lat, lon, text, type).

        ``type`` is ``woonplaats`` (town centre), ``weg`` (point on the street), ``adres`` or ``postcode``.
        ``text`` is the input, or the corrected spelling when the input had typos and a better match was found.
        PDOK always answers with something, also when only one word looks like it: a place that is not near the town
        in the text is no answer.
        """
        text = " ".join(text.split())
        docs = await self._pdok_free(text)
        best = docs[0] if docs else None
        if best is not None and covers(text, best):
            return _located(best, text)
        # Not (fully) recognised: try fuzzy matching and the PDOK spell checker; keep the best candidate
        town = await self._async_town_points(text)

        def in_town(doc: dict[str, Any]) -> bool:
            here = _located(doc, "")[:2]
            return not town or any(distance_m(*here, *point) <= TOWN_MAX_M for point in town)

        candidates: list[tuple[dict[str, Any], str]] = [(d, text) for d in docs]
        attempts = [" ".join(f"{w}~1" if len(w) >= 4 and w.isalpha() else w for w in text.split())]
        try:
            attempts += (await self._pdok_spelling(text))[:2]
        except (ClientError, TimeoutError, ValueError) as err:
            _LOGGER.debug("PDOK spell checker not available: %s", type(err).__name__)
        for query in attempts:
            if query == text:
                continue
            try:
                candidates += [(d, query) for d in await self._pdok_free(query)]
            except (ClientError, TimeoutError, ValueError) as err:  # a fuzzy query may be refused; the rest still works
                _LOGGER.debug("A PDOK query failed: %s", type(err).__name__)
        candidates = [(doc, query) for doc, query in candidates if in_town(doc)]
        if not candidates:
            raise AddressNotFound(text)
        if best is not None and not in_town(best):
            best = None
        doc, query = max(candidates, key=lambda c: (similarity(text, c[0]), c[1] == text))
        if doc is best or (best is not None and similarity(text, doc) <= similarity(text, best) + 0.05):
            return _located(best or doc, text)
        return _located(doc, canonical_text(doc))

    async def _async_town_points(self, text: str) -> list[tuple[float, float]]:
        """Where the town(s) in a typed text are, according to the stop file."""
        def find() -> list[tuple[float, float]]:
            try:
                index = json.loads(self.index_path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                return []
            return chb.town_points(index, text)

        return await self.hass.async_add_executor_job(find)

    # ------------------------------------------------------------------ OVapi
    async def _async_ovapi_ssl(self) -> ssl.SSLContext:
        """The SSL context for OVapi (chain verified, operator name check); built once, off the event loop."""
        if self._ovapi_ssl is None:
            async with self._ovapi_ssl_lock:
                if self._ovapi_ssl is None:
                    self._ovapi_ssl = await self.hass.async_add_executor_job(self._build_ovapi_ssl)
        return self._ovapi_ssl

    def _build_ovapi_ssl(self) -> ssl.SSLContext:
        # an independent context (loads the CA bundle = blocking I/O); Home Assistant's shared one stays untouched
        return tls.apply_ovapi_check(create_client_context(alpn_protocols=SSL_ALPN_HTTP11), self._note_cert_names)

    def _note_cert_names(self, names: list[str]) -> None:
        self.cert_names = names

    async def _ovapi_request(self, path: str, timeout: int) -> Any:
        async with self.session.get(
            f"{OVAPI_BASE}/{path}",
            headers=HEADERS,
            timeout=ClientTimeout(total=timeout),
            ssl=await self._async_ovapi_ssl(),
            allow_redirects=False,  # OVapi does not redirect; never follow one away from the checked host
        ) as r:
            r.raise_for_status()
            data = await r.json(content_type=None)
        if not isinstance(data, dict):
            raise ValueError("Unexpected response from OVapi")
        return data

    async def _ovapi_get_once(self, path: str, timeout: int) -> Any:
        """One OVapi request over a verified connection (see tls.py for why the name check is widened).

        There is no fallback without verification: a certificate that is not accepted is reported through
        ``tls_state`` (repair issue and diagnostics) and is not retried.
        """
        if self.rate_limited:
            raise OvapiRateLimited(f"OVapi asked to slow down; no requests for another {self.rate_limited_for:.0f} s")
        self.stats["requests"] += 1
        try:
            data = await self._ovapi_request(path, timeout)
        except ClientResponseError as err:
            if err.status == 429:
                self._set_rate_limit(self._retry_after(err) or 0.0)
            raise
        except (ClientSSLError, ssl.SSLError, ssl.CertificateError) as err:
            if self.tls_state != TLS_FAILED:
                _LOGGER.warning("OVapi certificate not accepted, no departures until it is fixed: %s", err)
            self._set_tls(TLS_FAILED, str(err))
            raise
        self._set_tls(TLS_OK)
        return data

    @staticmethod
    def _transient(err: BaseException) -> bool:
        if _is_ssl_error(err):
            return False  # a certificate problem does not go away by retrying a second later
        if isinstance(err, ClientResponseError):
            return err.status >= 500  # 429 is not retried: the circuit breaker handles rate limiting
        return isinstance(err, (ClientError, TimeoutError, asyncio.TimeoutError))

    async def _ovapi_get(self, path: str, timeout: int = REQUEST_TIMEOUT, retries: int = 0) -> Any:
        """GET with (optional) retries on transient errors: wait times from ``const.RETRY_DELAYS``."""
        attempt = 0
        while True:
            try:
                return await self._ovapi_get_once(path, timeout)
            except Exception as err:
                if attempt >= retries or not self._transient(err):
                    raise
                delay = const.RETRY_DELAYS[min(attempt, len(const.RETRY_DELAYS) - 1)]
                _LOGGER.debug("OVapi request failed (%s), retrying in %s s", error_text(err), delay)
                attempt += 1
                await asyncio.sleep(delay)

    async def async_fetch_tpcs(self, codes: list[str], timeout: int = REQUEST_TIMEOUT, retries: int = 0) -> dict[str, Any]:
        """GET /tpc/<c1>,<c2>,… (recommended by OVapi: one request for several codes)."""
        if not codes or not all(c.isascii() and c.isdigit() for c in codes):
            raise ValueError("TPC codes must be numeric")  # also keeps anything but digits out of the request path
        return await self._ovapi_get(f"tpc/{','.join(codes)}", timeout, retries)

    async def async_fetch_tpc(self, code: str, timeout: int = REQUEST_TIMEOUT, retries: int = 0) -> dict[str, Any]:
        return await self.async_fetch_tpcs([code], timeout, retries)

    async def async_fetch_many(self, codes: list[str], retries: int = 0) -> dict[str, Any]:
        """Fetch each code separately (concurrently); the response or the exception per code."""
        limit = asyncio.Semaphore(MAX_PARALLEL_REQUESTS)

        async def one(code: str) -> dict[str, Any]:
            async with limit:
                return await self.async_fetch_tpc(code, retries=retries)

        results = await asyncio.gather(*(one(c) for c in codes), return_exceptions=True)
        return dict(zip(codes, results, strict=True))

    async def async_fetch_group(self, codes: list[str], *, auto: bool = False) -> dict[str, Any]:
        """Codes of one stop. When several stops refresh at once, all codes go along in one request.

        ``auto=True`` (schedule, zone) honours the circuit breaker and the pacing; manual calls never wait.
        An OVapi rate limit (HTTP 429) blocks both until its ``Retry-After`` has passed.
        """
        future: asyncio.Future = self.hass.loop.create_future()
        self._pending.append((list(codes), future, auto))
        if self._flush_task is None:
            self._flush_task = self.hass.async_create_task(self._flush_pending())
        return await future

    async def _flush_pending(self) -> None:
        await asyncio.sleep(0)  # wait until all stops that refresh at the same moment have registered
        pending, self._pending, self._flush_task = self._pending, [], None
        try:
            await self._flush(pending)
        except BaseException as err:  # so no stop waits forever
            for _, future, _ in pending:
                if not future.done():
                    future.set_exception(err if isinstance(err, Exception) else RuntimeError("cancelled"))
            if not isinstance(err, Exception):
                raise

    async def _flush(self, pending: list[tuple[list[str], asyncio.Future, bool]]) -> None:
        # Only a batch of purely automatic refreshes is paced and blocked; one manual refresh lets it all through,
        # except during an OVapi rate limit (HTTP 429): then nothing is sent until its Retry-After has passed.
        if self.rate_limited:
            self._fail_all(pending, OvapiRateLimited(f"OVapi asked to slow down; no requests for another {self.rate_limited_for:.0f} s"))
            return
        automatic = all(auto for _, _, auto in pending)
        if automatic:
            if self.blocked:
                self._fail_all(pending, OvapiBlocked(f"OVapi paused for another {self.blocked_for:.0f} s"))
                return
            await self._pace()
            if self.blocked:  # the state may have changed while waiting
                self._fail_all(pending, OvapiBlocked(f"OVapi paused for another {self.blocked_for:.0f} s"))
                return
        all_codes = list(dict.fromkeys(c for codes, _, _ in pending for c in codes))
        results: dict[str, Any] = {}
        # Codes OVapi recently refused stay out of the combined request, so one bad code cannot break it every time.
        # Automatic refreshes skip them; a manual refresh asks for each of them on its own (and may clear them).
        rejected = [c for c in all_codes if self._is_rejected(c)]
        if rejected:
            if automatic:
                for c in rejected:
                    results[c] = OvapiCodeRejected(f"OVapi refused this code; skipped for another {self.rejected_codes.get(c, 0)} s")
            else:
                singles = await self.async_fetch_many(rejected)
                for c, res in singles.items():
                    self._note_single(c, res)
                results.update(singles)
        codes = [c for c in all_codes if c not in results]
        for i in range(0, len(codes), BATCH_CHUNK):
            chunk = codes[i : i + BATCH_CHUNK]
            try:
                payload = await self.async_fetch_tpcs(chunk, retries=2)
                results.update(dict.fromkeys(chunk, payload))
                self._record_success()
            except Exception as err:  # noqa: BLE001
                if isinstance(err, OvapiRateLimited):  # an earlier chunk was rate limited: send nothing more
                    results.update(dict.fromkeys(chunk, err))
                    continue
                if self._retry_after(err) is not None:  # rate limited: do not hammer with single requests
                    self._record_failure(self._retry_after(err))
                    results.update(dict.fromkeys(chunk, err))
                    continue
                if self._transient(err) or _is_ssl_error(err):
                    # a failing or unreachable server: asking per code would only multiply the requests
                    results.update(dict.fromkeys(chunk, err))
                    self._record_failure()
                    continue
                _LOGGER.debug("Combined request failed (%s), narrowing down the failing code", error_text(err))
                found = await self._split(chunk, err, [MAX_FALLBACK_REQUESTS])
                results.update(found)
                if all(isinstance(v, BaseException) for v in found.values()):
                    self._record_failure(next((self._retry_after(v) for v in found.values() if self._retry_after(v)), None))
                else:
                    self._record_success()
        for codes_, future, _ in pending:
            if not future.done():
                future.set_result({c: results[c] for c in codes_})

    async def _split(self, codes: list[str], err: BaseException, budget: list[int]) -> dict[str, Any]:
        """Find the code(s) that break a combined request by halving it (``budget``: extra requests left).

        With one bad code among 40 this costs about a dozen requests instead of 40 single ones. A code that fails
        on its own is remembered (``_note_single``); codes left over when the budget runs out keep ``err``.
        """
        if len(codes) == 1:
            self._note_single(codes[0], err)
            return {codes[0]: err}
        out: dict[str, Any] = {}
        mid = len(codes) // 2
        for half in (codes[:mid], codes[mid:]):
            if budget[0] <= 0:
                out.update(dict.fromkeys(half, err))
                continue
            budget[0] -= 1
            self.stats["fallback_requests"] += 1
            try:
                payload = await self.async_fetch_tpcs(half)
            except Exception as sub_err:  # noqa: BLE001
                if (
                    isinstance(sub_err, OvapiBlocked)
                    or self._retry_after(sub_err) is not None
                    or self._transient(sub_err)
                    or _is_ssl_error(sub_err)
                ):
                    budget[0] = 0  # the server itself is in trouble now: stop narrowing down
                    out.update(dict.fromkeys(half, sub_err))
                else:
                    out.update(await self._split(half, sub_err, budget))
            else:
                out.update(dict.fromkeys(half, payload))
                for c in half:
                    self._rejected.pop(c, None)
        return out

    @staticmethod
    def _fail_all(pending: list[tuple[list[str], asyncio.Future, bool]], err: Exception) -> None:
        for _, future, _ in pending:
            if not future.done():
                future.set_exception(err)

    async def _async_payloads(self, codes: list[str]) -> dict[str, Any]:
        """The answer or the exception per code, in as few requests as possible (for the config flow)."""
        results: dict[str, Any] = {}
        for i in range(0, len(codes), BATCH_CHUNK):
            chunk = codes[i : i + BATCH_CHUNK]
            if len(chunk) > 1:
                try:
                    payload = await self.async_fetch_tpcs(chunk)
                except Exception as err:  # noqa: BLE001
                    if self._no_answer(err):  # asking per code would only multiply the requests
                        results.update(dict.fromkeys(chunk, err))
                        continue
                    _LOGGER.debug("Combined check failed (%s), checking per code", error_text(err))
                else:
                    results.update(dict.fromkeys(chunk, payload))
                    continue
            results.update(await self.async_fetch_many(chunk))
        return results

    def _no_answer(self, err: BaseException) -> bool:
        """OVapi cannot be reached or is too busy: that says nothing about the codes that were asked for."""
        limited = isinstance(err, OvapiBlocked) or self._retry_after(err) is not None
        return limited or self._transient(err) or _is_ssl_error(err)

    # ------------------------------------------------------------------ NDOV Loket stop file (CHB)
    def _index_age(self) -> float | None:
        try:
            return time.time() - self.index_path.stat().st_mtime
        except OSError:
            return None

    def _index_version(self) -> int:
        try:
            return int(json.loads(self.index_path.with_name("chb_meta.json").read_text(encoding="utf-8")).get("version", 1))
        except (OSError, ValueError):
            return 1

    async def async_chb_state(self) -> str:
        """'fresh' (index recent enough), 'stale' (present but old or of an older layout) or 'missing'."""
        age = await self.hass.async_add_executor_job(self._index_age)
        if age is None:
            return "missing"
        if await self.hass.async_add_executor_job(self._index_version) < chb.INDEX_VERSION:
            return "stale"  # an old index only knows buses: rebuild it for tram/metro/ferry
        return "fresh" if age <= CHB_INDEX_MAX_AGE else "stale"

    async def async_chb_info(self) -> dict[str, Any] | None:
        """Age of the processed NDOV stop file: ``{source_date, built, quays, age_days, state}``."""
        def read() -> dict[str, Any] | None:
            try:
                mtime = self.index_path.stat().st_mtime
            except OSError:
                return None
            try:
                meta = json.loads(self.index_path.with_name("chb_meta.json").read_text(encoding="utf-8"))
            except (OSError, ValueError):
                meta = {}
            age = max(int((time.time() - mtime) // 86400), 0)
            # age of the source file itself (date stamp in the file name), otherwise of the processing
            stamp = meta.get("source_date") or meta.get("built") or ""
            try:
                file_age = max((date.today() - date.fromisoformat(stamp)).days, 0)
            except ValueError:
                file_age = age
            return {
                "file_age_days": file_age,
                "source_date": meta.get("source_date") or "",
                "built": meta.get("built") or "",
                "quays": meta.get("quays"),
                "age_days": age,
                "state": "fresh" if age * 86400 <= CHB_INDEX_MAX_AGE else "stale",
            }

        return await self.hass.async_add_executor_job(read)

    async def async_page(self, url: str) -> str:
        """A page with links of NDOV Loket, over a verified connection and without following it to another place."""
        async with self.session.get(url, headers=HEADERS, timeout=ClientTimeout(total=30), allow_redirects=False) as r:
            r.raise_for_status()
            if r.status != 200:
                raise ValueError("NDOV Loket sent us to another address")
            return await r.text()

    async def _async_chb_urls(self) -> tuple[str, str | None, str]:
        return chb.parse_listing(await self.async_page(chb.LISTING_URL), chb.LISTING_URL)

    async def async_lookup_table_url(self) -> str:
        """The stop lookup table (~1 MB): which operators use a quay."""
        _chb, table, _date = await self._async_chb_urls()
        if table is None:
            raise ValueError("NDOV Loket has no stop lookup table")
        return table

    async def async_download(self, url: str, dest: Path, progress: Progress | None = None) -> None:
        """Download a file of NDOV Loket; from nowhere else, and never more than MAX_DOWNLOAD_BYTES."""
        if not chb.same_site(url, chb.NDOV):
            raise ValueError("This is no file of NDOV Loket")
        job = self.hass.async_add_executor_job
        await job(lambda: dest.parent.mkdir(parents=True, exist_ok=True))
        tmp = dest.with_suffix(".part")
        headers = {**HEADERS, "Accept-Encoding": "identity"}  # Content-Length = echte bytes
        try:
            async with self.session.get(url, headers=headers, timeout=ClientTimeout(total=1800, sock_read=120), allow_redirects=False) as r:
                r.raise_for_status()
                if r.status != 200:
                    raise ValueError("NDOV Loket sent us to another address")
                total, done = _content_length(r), 0
                if total > MAX_DOWNLOAD_BYTES:
                    raise ValueError("Download is larger than expected")
                fh = await job(tmp.open, "wb")
                try:
                    async for chunk in r.content.iter_chunked(1 << 18):
                        done += len(chunk)
                        if done > MAX_DOWNLOAD_BYTES:
                            raise ValueError("Download is larger than expected")
                        await job(fh.write, chunk)
                        if progress and total:
                            progress(min(done / total, 1.0))
                finally:
                    await job(fh.close)
            await job(tmp.replace, dest)
        except BaseException:  # also on cancel (the flow was closed): no half-written file left behind
            await asyncio.shield(job(lambda: tmp.unlink(missing_ok=True)))
            raise
        if progress:
            progress(1.0)

    async def async_download_chb(self, progress: Progress | None = None) -> None:
        """Download ExportCHB (~13 MB) and the stop lookup table (~1 MB) from NDOV Loket; progress 0 → 1."""
        async with self._chb_lock:
            chb_url, psa_url, self._source_date = await self._async_chb_urls()
            weight = 0.93 if psa_url else 1.0
            await self.async_download(chb_url, self.chb_gz, scaled(progress, 0.0, weight))
            if psa_url:
                try:
                    await self.async_download(psa_url, self.psa_gz, scaled(progress, weight, 1.0))
                except Exception as err:  # noqa: BLE001
                    _LOGGER.warning("Stop lookup table not downloaded (%s); only the quay number is tried as TPC", error_text(err))
        if progress:
            progress(1.0)

    async def async_build_chb_index(self, progress: Progress | None = None) -> int:
        """Unpack the downloads (~300 MB, streamed) and store a compact index; progress 0 → 1."""
        loop = self.hass.loop

        def report(fraction: float) -> None:  # runs in a thread
            if progress:
                loop.call_soon_threadsafe(progress, fraction)

        def build() -> int:
            psa = self.psa_gz if self.psa_gz.exists() else None
            return chb.build_index(self.chb_gz, psa, self.index_path, report, self._source_date)

        async with self._chb_lock:
            try:
                return await self.hass.async_add_executor_job(build)
            finally:
                await self.hass.async_add_executor_job(self._remove_download_files)

    def _remove_download_files(self) -> None:
        for path in (self.chb_gz, self.psa_gz):
            path.unlink(missing_ok=True)

    async def async_find_stops(
        self, query: str, lat: float, lon: float, modes: tuple[str, ...] | list[str] = ("bus",)
    ) -> list[dict[str, Any]]:
        """Stops with this name in the stop file (see ``chb.find_stops``); none when there is no stop file."""
        def find() -> list[dict[str, Any]]:
            try:
                index = json.loads(self.index_path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                return []
            return chb.find_stops(index, query, lat, lon, modes=modes)

        return await self.hass.async_add_executor_job(find)

    async def async_quays_near(
        self, lat: float, lon: float, radius: float, modes: tuple[str, ...] | list[str] = ("bus",)
    ) -> list[dict[str, Any]]:
        def find() -> list[dict[str, Any]]:
            index = json.loads(self.index_path.read_text(encoding="utf-8"))
            try:
                if chb.ensure_meta(self.index_path, index):
                    _LOGGER.info("Metadata of the stop file did not match the index and was repaired")
            except OSError as err:  # best effort: the search itself does not depend on it
                _LOGGER.debug("Repairing the stop file metadata failed: %s", err)
            return chb.find_quays(index, lat, lon, radius, modes=modes)

        return await self.hass.async_add_executor_job(find)

    async def async_towns(self, points: list[tuple[float, float]]) -> list[str]:
        """The town of each stop position according to the stop file ('' when there is nothing within 250 m)."""

        def find() -> list[str]:
            try:
                index = json.loads(self.index_path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                return [""] * len(points)
            near = (chb.find_quays(index, lat, lon, 250, limit=1, modes=MODES) for lat, lon in points)
            return [clean_town(found[0]["town"]) if found else "" for found in near]

        return await self.hass.async_add_executor_job(find)

    def quay_towns(self) -> dict[str, str]:
        """``{quay number: town}`` from the stop file, empty without one. Reads a file: not in the event loop."""
        try:
            index = json.loads(self.index_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return {quay_number(row[0]): town for row in index["quays"] if (town := clean_town(row[3]))}

    # ------------------------------------------------------------------ candidates for the config flow
    async def async_candidates(
        self, lat: float, lon: float, radius: int, modes: tuple[str, ...] | list[str] = ("bus",)
    ) -> list[dict[str, Any]]:
        """Stops (quays = one direction of travel) in the zone, from the stop file: OVapi is not asked anything.

        ``async_check_stops`` asks OVapi about the stops that are chosen from these.
        """
        return [
            {
                "id": quay_number(q["quay"]),
                "tpc": q["tpc_candidates"][0],
                "tpc_codes": q["tpc_candidates"],
                "quay": q["quay"],
                "name": q["name"] or f"Stop {q['quay']}",
                "town": clean_town(q["town"]),
                "side": q["side"],
                "bearing": q["bearing"],
                "lat": q["lat"],
                "lon": q["lon"],
                "distance_m": q["distance_m"],
                "destination": "",
                "lines": {},  # what departs now, or what the timetable says when that is nothing
                "line_modes": {},
                "planned": {},  # the other lines of the timetable, next to those that depart now
                "towards": {},  # every line of the stop, with its destination
                "busiest": [],  # the lines in the timetable, the one with the most journeys first
                "via": {},  # line -> the other towns on its way, as far as the timetable knows it
                "mode": q["mode"],
                "usual": False,  # True when the lines come from the timetable
                "in_use": None,  # False: no departures and no lines in the timetable; None: cannot tell
                "checked": False,  # OVapi was asked about this stop
            }
            for q in await self.async_quays_near(lat, lon, radius, modes)
            if q["tpc_candidates"]
        ]

    async def async_add_usual_lines(self, candidates: list[dict[str, Any]], progress: Progress | None = None) -> None:
        """Add the lines and the destination of the timetable, which is only downloaded when it is not known yet."""
        await self._async_read_usual([code for c in candidates for code in _quay_codes(c)], progress)
        for c in candidates:
            if usual := self.usual.known(_quay_codes(c)):
                c["lines"] = sort_lines({x["line"]: _line_text(x) for x in usual})
                c["line_modes"] = {x["line"]: x["mode"] for x in usual}
                c["towards"] = sort_lines({x["line"]: x["destination"] for x in usual})
                c["busiest"] = [x["line"] for x in usual]
                c["via"] = {x["line"]: x["via"] for x in usual if "via" in x} if c["quay"] else {}
                c["destination"] = usual[0]["destination"] if c["quay"] else ""  # typed codes can be both directions
                c["usual"] = c["in_use"] = True
            else:
                c["in_use"] = self.usual.in_use(_quay_codes(c))

    async def async_check_stops(
        self, chosen: list[dict[str, Any]], tz: Any, now: Any, progress: Progress | None = None
    ) -> list[dict[str, Any]]:
        """Ask OVapi about the chosen stops, all in one request: what departs now goes before the timetable.

        Returns the stops that OVapi does not know. Raises when it did not answer. A stop is asked for once.
        """
        todo = [c for c in chosen if not c["checked"]]
        results = await self._async_payloads(list(dict.fromkeys(code for c in todo for code in c["tpc_codes"])))
        for res in results.values():
            if isinstance(res, BaseException) and self._no_answer(res):
                raise res
        info = {code: describe_tpc(code, res) for code, res in results.items() if not isinstance(res, BaseException)}
        unknown = []
        for c in todo:
            codes = [code for code in c["tpc_codes"] if info.get(code)]
            # every code that was typed has to exist; for a stop from the stop file they are possible codes
            if not codes or (c["quay"] is None and len(codes) < len(c["tpc_codes"])):
                unknown.append(c)
                continue
            c["checked"] = True
            c["tpc"], c["tpc_codes"] = codes[0], codes
            known = [found for code in codes if (found := info[code])]
            c["name"] = c["name"] or known[0].get("name") or ""
            c["town"] = c["town"] or clean_town(known[0].get("town"))
            if c["lat"] is None and (placed := [x for x in known if x["lat"] is not None]):
                c["lat"], c["lon"] = (sum(x[key] for x in placed) / len(placed) for key in ("lat", "lon"))
            departures = [d for code in codes for d in parse_passes(results[code], code, tz)]
            if departures:
                live = line_options(departures)
                c["planned"] = {line: mode for line, mode in c["line_modes"].items() if line not in live}
                modes = {d["line"]: d["transport_type"] for d in departures if d["transport_type"]}
                c["lines"], c["line_modes"] = sort_lines(live), {**c["line_modes"], **modes}
                view = build_view(dedupe_departures(departures), now)
                for line in live:
                    towards = main_destination([d for d in view if d["line"] == line])
                    c["towards"][line] = towards or c["towards"].get(line, "")
                c["towards"] = sort_lines(c["towards"])
                if c["quay"]:
                    c["destination"] = main_destination(view) or c["destination"]
                c["usual"], c["in_use"] = False, True
        if progress:
            progress(1.0)
        return unknown

    async def _async_read_usual(self, codes: list[str], progress: Progress | None = None) -> None:
        try:
            async with asyncio.timeout(USUAL_LINES_TIMEOUT):
                await self.usual.async_update(codes, progress)
        except TimeoutError:
            _LOGGER.debug("The timetables took too long; showing what is known")

    async def async_line_options(self, codes: list[str], tz: Any, quay: str | None = None) -> dict[str, str]:
        """The lines of a stop for the line filter: what departs now and what the timetable says."""
        departures: list[dict[str, Any]] = []
        try:
            for code, res in (await self.async_fetch_group(codes)).items():
                if not isinstance(res, BaseException):
                    departures += parse_passes(res, code, tz)
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("Fetching the live lines failed: %s", error_details(err))
        usual = {x["line"]: _line_text(x) for x in self.usual.known([quay] if quay else codes)}
        return sort_lines({**usual, **line_options(dedupe_departures(departures))})
