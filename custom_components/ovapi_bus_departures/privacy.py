"""What may be written to the log and to the diagnostics download: nothing that tells where someone lives or travels.

The text of a network error holds the whole address that was asked for, with the codes of the stops or the address
somebody typed. People share logs and diagnostics when they report a problem, so that is left out here.
"""
from __future__ import annotations

import traceback
from collections.abc import Callable, Mapping
from typing import Any

from aiohttp import ClientConnectorError, ClientError, ClientResponseError, ContentTypeError

# Of a pass in the raw answer of OVapi only this is shown; the rest is listed by name
PASS_FIELDS = (
    "TripStopStatus", "TransportType", "LinePublicNumber", "TargetDepartureTime", "ExpectedDepartureTime",
    "TargetArrivalTime", "ExpectedArrivalTime", "LastUpdateTimeStamp", "JourneyStopType", "IsTimingStop",
    "WheelChairAccessible", "ProductFormulaType",
)
DEPARTURE_FIELDS = ("line", "time", "planned", "minutes_until", "delay_min", "status", "live", "transport_type")


def error_text(err: BaseException) -> str:
    """An error without the address that was asked for: 'HTTP 500'."""
    if isinstance(err, ContentTypeError):
        return f"HTTP {err.status}, not the expected kind of answer"
    if isinstance(err, ClientResponseError):
        return f"HTTP {err.status}"
    if isinstance(err, ClientError) and not isinstance(err, ClientConnectorError):
        return type(err).__name__
    return str(err) or type(err).__name__


def error_details(err: BaseException, text: bool = True) -> str:
    """The error and where it happened in the code; ``text=False`` when its text can hold what somebody typed."""
    where = "".join(traceback.format_tb(err.__traceback__))
    return f"{type(err).__name__}{f': {error_text(err)}' if text else ''}\n{where}".rstrip()


def line_labels() -> Callable[[Any], str]:
    """'line 1' for the first line number it sees, and so on: the lines and times together would tell which stop it is."""
    seen: dict[str, str] = {}
    return lambda line: seen.setdefault(str(line), f"line {len(seen) + 1}")


def shown_stop(stop: Mapping[str, Any], label: Callable[[Any], str]) -> dict[str, Any]:
    """The configuration of a stop without its name, codes, lines and place."""
    hidden = ("persons", "marker", "origin", "destinations")
    return {
        "tpc_codes": len(stop.get("tpc_codes") or ()),
        "has_stop_code": bool(stop.get("stop_code")),
        "has_location": stop.get("lat") is not None,
        "lines": [label(line) for line in stop.get("lines") or ()],
        "follow": stop.get("follow", True),
        "settings": stop.get("settings"),
        "profile": stop.get("profile"),
        **{f"has_{key}": bool(stop.get(key)) for key in hidden},
    }


def shown_departure(departure: Mapping[str, Any], label: Callable[[Any], str]) -> dict[str, Any]:
    """A departure without where it goes and at which stop."""
    return {**{key: departure.get(key) for key in DEPARTURE_FIELDS}, "line": label(departure.get("line"))}


def shown_answer(answer: Any, limit: int, label: Callable[[Any], str]) -> Any:
    """The answer of OVapi for one code: the first ``limit`` passes, without the stop and the destination."""
    if isinstance(answer, BaseException):
        return error_text(answer)
    if not isinstance(answer, dict):
        return None if answer is None else type(answer).__name__
    passes = answer.get("Passes")
    if not isinstance(passes, dict):
        return {"fields": sorted(answer)}
    ordered = sorted((p for p in passes.values() if isinstance(p, dict)), key=lambda p: str(p.get("ExpectedDepartureTime", "")))
    return {
        "Passes": [
            {**{k: p[k] for k in PASS_FIELDS if k in p}, "LinePublicNumber": label(p.get("LinePublicNumber")), "other_fields": sorted(set(p) - set(PASS_FIELDS))}
            for p in ordered[:limit]
        ],
        "passes_total": len(passes),
        "general_messages": len(answer.get("GeneralMessages") or ()),
        "stop_fields": sorted(answer.get("Stop") or ()),
    }
