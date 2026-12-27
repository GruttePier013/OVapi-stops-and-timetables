"""NDOV Loket stop file (CHB): file list, extraction with progress, and search.

Source: https://data.ndovloket.nl/haltes/ (open data of the Central Stop File).

* ``ExportCHB_<datum>.xml.gz`` (~13 MB, ~300 MB unpacked): StopPlaces with Quays. A *quay* is one
  physical stop pole and thus one direction of travel; it has a name, RD coordinates and a compass direction.
* ``PassengerStopAssignmentExportCHB_<datum>.xml.gz`` (~1 MB): links the operator's stop code
  (``UserStopCode``) to the quay. The OVapi TPC codes come from this.

The large file is streamed and processed (never fully on disk or in memory);
only a compact index of bus, tram, metro and ferry quays remains. No Home Assistant imports.
"""
from __future__ import annotations

import json
import math
import re
import unicodedata
import xml.etree.ElementTree as ET
import zlib
from collections.abc import Callable, Iterable, Iterator
from datetime import date
from pathlib import Path
from typing import Any, cast
from urllib.parse import urljoin, urlparse

from .parser import distance_m

NDOV = "https://data.ndovloket.nl/"  # only over a verified connection: there is no way back to http
LISTING_URL = f"{NDOV}haltes/"
INDEX_VERSION = 2  # 2: also has tram, metro and ferry (column 9 = transport types)
MODES = ("bus", "tram", "metro", "boat")
CHUNK = 1 << 18
MAX_FIELD_BYTES = 16 << 20  # the real fields are a few hundred bytes; refuse one that fills the memory
MAX_UNPACKED_BYTES = 2 * 1024**3  # the real file unpacks to ~300 MB; refuse a gzip bomb

_CHB_LINK = re.compile(r'href="([^"]*?(?<![A-Za-z])ExportCHB_(\d{4}-\d{2}-\d{2})\.xml\.gz)"')
_PSA_LINK = re.compile(r'href="([^"]*?PassengerStopAssignmentExportCHB_(\d{4}-\d{2}-\d{2})\.xml\.gz)"')
# Skip quays that are no longer in use
_INACTIVE = {"plan", "expired", "unavailable", "outofuse", "deleted"}

_PLATFORM = re.compile(r"[a-z]\d{0,2}|\d{1,2}")  # 'C', 'C8', '12'

Progress = Callable[[float], None]

# rijrichting (graden, 0 = noord) -> (pijl, sleutel van de vertaalde windrichting)
_COMPASS = (("↑", "n"), ("↗", "ne"), ("→", "e"), ("↘", "se"), ("↓", "s"), ("↙", "sw"), ("←", "w"), ("↖", "nw"))


# ---------------------------------------------------------------------- hulpfuncties
def compass(bearing: int | float | None) -> tuple[str, str] | None:
    """('↙', 'sw') for the heading right after the stop; None if unknown."""
    if bearing is None or bearing < 0:
        return None
    return _COMPASS[int(((bearing % 360) + 22.5) // 45) % 8]


def rd_to_wgs84(x: float, y: float) -> tuple[float, float]:
    """Rijksdriehoek (EPSG:28992) -> (lat, lon) in graden; benadering (Schreutelkamp/Strang van Hees), ~1 m."""
    dx, dy = (x - 155000) / 100000, (y - 463000) / 100000
    lat_terms = (
        (0, 1, 3235.65389), (2, 0, -32.58297), (0, 2, -0.24750), (2, 1, -0.84978), (0, 3, -0.06550),
        (2, 2, -0.01709), (1, 0, -0.00738), (4, 0, 0.00530), (2, 3, -0.00039), (4, 1, 0.00033), (1, 1, -0.00012),
    )
    lon_terms = (
        (1, 0, 5260.52916), (1, 1, 105.94684), (1, 2, 2.45656), (3, 0, -0.81885), (1, 3, 0.05594),
        (3, 1, -0.05607), (0, 1, 0.01199), (3, 2, -0.00256), (1, 4, 0.00128), (0, 2, 0.00022),
        (2, 0, -0.00022), (5, 0, 0.00026),
    )
    lat = 52.15517440 + sum(k * dx**p * dy**q for p, q, k in lat_terms) / 3600
    lon = 5.38720621 + sum(k * dx**p * dy**q for p, q, k in lon_terms) / 3600
    return lat, lon


def same_site(url: str, base: str) -> bool:
    """Is a link on a page of the same site, over the same kind of connection?"""
    link, page = urlparse(url), urlparse(base)
    return (link.scheme, link.netloc) == (page.scheme, page.netloc)


def parse_listing(html: str, base: str) -> tuple[str, str | None, str]:
    """(ExportCHB url, PassengerStopAssignment url or None, date) from the directory listing; the newest date."""
    chb = max(_CHB_LINK.findall(html), key=lambda m: m[1], default=None)
    if chb is None:
        raise ValueError("No ExportCHB file found in the NDOV Loket listing")
    psa_all = _PSA_LINK.findall(html)
    psa = max([m for m in psa_all if m[1] == chb[1]] or psa_all, key=lambda m: m[1], default=None)
    chb_url, psa_url = urljoin(base, chb[0]), (urljoin(base, psa[0]) if psa else None)
    if any(not same_site(u, base) for u in (chb_url, psa_url) if u):
        raise ValueError("The NDOV Loket listing points to another host")  # only download from the host we asked
    return chb_url, psa_url, chb[1]


def _ln(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _text(el: ET.Element, path: str) -> str:
    return (el.findtext(path) or "").strip()


_RELEASED = "\x00released"  # tag of an element the consumer is done with (see _release)


def _release(el: ET.Element) -> None:
    """Free a processed element: empty it and mark it so ``_iter_xml`` also detaches it from its parent.

    ``el.clear()`` alone leaves the empty element attached to its parent, so a parent with tens of thousands
    of StopPlaces would still keep every (empty) one of them in memory until the end of the file.
    """
    el.clear()
    el.tag = _RELEASED


def _iter_xml(path: Path, progress: Progress | None) -> Iterator[ET.Element]:
    """Stream-unpack a .xml.gz and yield each closed element; progress = bytes read / file size.

    Elements the consumer passes to ``_release`` are detached from their parent right after the yield.
    """
    size = max(path.stat().st_size, 1)
    parser: ET.XMLPullParser[ET.Element] = ET.XMLPullParser(events=("start", "end"))
    open_elements: list[ET.Element] = []

    def closed(events: Iterator[tuple[str, ET.Element]]) -> Iterator[ET.Element]:
        for event, el in events:
            if event == "start":
                open_elements.append(el)
                continue
            open_elements.pop()
            yield el
            if el.tag == _RELEASED and open_elements:
                parent = open_elements[-1]
                if len(parent) and parent[-1] is el:  # normally the last child: O(1)
                    del parent[-1]
                else:
                    parent.remove(el)

    inflater = zlib.decompressobj(zlib.MAX_WBITS | 16)  # gzip
    done, last, unpacked, silent = 0, -1.0, 0, 0
    with path.open("rb") as fh:
        while chunk := fh.read(CHUNK):
            done += len(chunk)
            data = chunk
            while data:  # bounded output per step and in total: a gzip bomb cannot fill the memory
                out = inflater.decompress(data, CHUNK * 4)
                unpacked += len(out)
                if unpacked > MAX_UNPACKED_BYTES:
                    raise ValueError("The stop file unpacks to more than expected")
                parser.feed(out)
                data = inflater.unconsumed_tail
                # handle the events per piece of output: a well-compressed chunk can unpack to many MB
                silent += len(out)
                for el in closed(cast("Iterator[tuple[str, ET.Element]]", parser.read_events())):
                    silent = 0
                    yield el
                if silent > MAX_FIELD_BYTES:
                    raise ValueError("Unexpected data in the stop file")
            fraction = done / size
            if progress and fraction - last >= 0.005:
                last = fraction
                progress(min(fraction, 0.999))
    parser.feed(inflater.flush())
    parser.close()
    yield from closed(cast("Iterator[tuple[str, ET.Element]]", parser.read_events()))
    if progress:
        progress(1.0)


# ---------------------------------------------------------------------- ExportCHB
def _stopplace_rows(sp: ET.Element) -> list[list[Any]]:
    code = _text(sp, "{*}stopplacecode")
    place_name = _text(sp, "{*}stopplacename/{*}publicname")
    place_town = _text(sp, "{*}stopplacename/{*}town")
    rows: list[list[Any]] = []
    for quay in sp.iterfind("{*}quays/{*}quay"):
        modes = {
            (m.text or "").strip().lower()
            for m in quay.iterfind("{*}quaytransportmodes/{*}transportmodedata/{*}transportmode")
        }
        wanted = sorted(modes & set(MODES))
        if not wanted or _text(quay, "{*}quaystatusdata/{*}quaystatus").lower() in _INACTIVE:
            continue
        loc = quay.find("{*}quaylocationdata")
        if loc is None:
            continue
        try:
            lat, lon = rd_to_wgs84(float(_text(loc, "{*}rd-x")), float(_text(loc, "{*}rd-y")))
        except ValueError:
            continue
        quay_name = _text(quay, "{*}quaynamedata/{*}quayname")
        try:
            bearing = int(_text(quay, "{*}quaybearing/{*}compassdirection"))
        except ValueError:
            bearing = -1
        rows.append(
            [
                _text(quay, "{*}quaycode"),
                code,
                place_name or quay_name,
                _text(loc, "{*}town") or place_town,
                _text(quay, "{*}quaynamedata/{*}stopsidecode"),
                round(lat, 6),
                round(lon, 6),
                bearing,
                ",".join(wanted),
            ]
        )
    return [r for r in rows if r[0]]


def parse_chb(path: Path, progress: Progress | None = None) -> list[list[Any]]:
    """Bus quays from ExportCHB: ``[quaycode, stopplacecode, name, place, platform, lat, lon, heading]``."""
    rows: list[list[Any]] = []
    for el in _iter_xml(path, progress):
        tag = el.tag
        if tag == "stopplace" or tag.endswith("}stopplace"):
            rows.extend(_stopplace_rows(el))
            _release(el)  # never hold the whole large file in memory
        elif tag in ("place", "dataowner") or tag.endswith(("}place", "}dataowner")):
            _release(el)
    return rows


# ---------------------------------------------------------------------- PassengerStopAssignment
def _flat(el: ET.Element) -> dict[str, str]:
    out = {k.lower(): (v or "").strip() for k, v in el.attrib.items()}
    for child in el:
        out[_ln(child.tag).lower()] = (child.text or "").strip()
    return out


def parse_psa(path: Path, progress: Progress | None = None, today: str | None = None) -> dict[str, list[str]]:
    """``{quaycode: [numeric UserStopCodes]}`` from the stop lookup table (currently valid links only)."""
    today = today or date.today().isoformat()
    out: dict[str, set[str]] = {}
    for el in _iter_xml(path, progress):
        if not 2 <= len(el) <= 30:
            continue
        base = _flat(el)
        user_stop = base.get("userstopcode", "")
        if not user_stop:
            continue
        # The link (quay code, validity) can be in the record itself or in a child element.
        groups = [_flat(c) for c in el if len(c) and "quaycode" in _flat(c)] or [base]
        for g in groups:
            quay, thru = g.get("quaycode", ""), g.get("validthru", "")
            if quay and user_stop.isascii() and user_stop.isdigit() and not (thru and thru < today):
                out.setdefault(quay, set()).add(user_stop)
        _release(el)
    return {quay: sorted(codes) for quay, codes in out.items()}


# ---------------------------------------------------------------------- index
def build_index(
    chb_path: Path,
    psa_path: Path | None,
    out_path: Path,
    progress: Progress | None = None,
    source_date: str = "",
) -> int:
    """Unpack both files and write the compact index; returns the number of bus quays.

    Progress: first the small lookup table (0-5 %), then the large file (5-100 %).
    """
    def scaled(lo: float, hi: float) -> Progress | None:
        return (lambda f: progress(lo + (hi - lo) * f)) if progress else None

    psa = parse_psa(psa_path, scaled(0.0, 0.05)) if psa_path and psa_path.exists() else {}
    rows = parse_chb(chb_path, scaled(0.05, 1.0))
    if not rows:
        raise ValueError("No bus quays found in the CHB file")
    known = {r[0] for r in rows}
    index = {
        "version": INDEX_VERSION,
        "source_date": source_date,
        "built": date.today().isoformat(),
        "quays": rows,
        "psa": {q: c for q, c in psa.items() if q in known},
    }
    out_path.parent.mkdir(parents=True, exist_ok=True)
    _write_atomic(out_path, json.dumps(index, separators=(",", ":")))
    write_meta(out_path, index)
    return len(rows)


def _write_atomic(path: Path, text: str) -> None:
    """Write to a temporary file next to ``path`` and swap it in: never a half-written file."""
    tmp = path.with_name(path.name + ".part")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(path)


def meta_of(index: dict[str, Any]) -> dict[str, Any]:
    """The small metadata record that belongs to ``index``."""
    return {
        "source_date": index.get("source_date", ""),
        "built": index.get("built", ""),
        "quays": len(index.get("quays", [])),
        "version": index.get("version", 1),
    }


def write_meta(index_path: Path, index: dict[str, Any]) -> None:
    """Small metadata file next to the index: shows the age of the stop file without loading the whole index.

    The index is written first and is the source of truth; the metadata is derived from it. If Home Assistant
    stops between the two writes, ``ensure_meta`` repairs the metadata the next time the index is loaded.
    """
    _write_atomic(index_path.with_name("chb_meta.json"), json.dumps(meta_of(index)))


def ensure_meta(index_path: Path, index: dict[str, Any]) -> bool:
    """Rewrite the metadata file when it is missing or does not match ``index``; True if it was rewritten."""
    meta_path = index_path.with_name("chb_meta.json")
    try:
        current = json.loads(meta_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        current = None
    if current == meta_of(index):
        return False
    write_meta(index_path, index)
    return True


def tpc_candidates(quay_code: str, psa: dict[str, list[str]]) -> list[str]:
    """Possible OVapi TPC codes of a quay: the numeric UserStopCodes and the quay number itself.

    Many operators use their UserStopCode as TPC, others (e.g. RET/GVB) the national
    quay number; so both are checked live against OVapi.
    """
    codes = list(psa.get(quay_code, []))
    number = quay_code.rsplit(":", 1)[-1]
    if number.isdigit() and number not in codes:
        codes.append(number)
    return codes


def _plain(text: str) -> list[str]:
    """Words without accents and punctuation: 'Café 't Hoekje' -> ['cafe', 't', 'hoekje']."""
    folded = unicodedata.normalize("NFKD", text.casefold())
    return "".join(c if c.isalnum() else " " for c in folded if not unicodedata.combining(c)).split()


def _names_it(word: str, name: list[str], query: list[str]) -> bool:
    """Does a typed word name this stop? 'Centraal (Station)' is often called 'CS' in the stop file, and the other way round."""
    if any(n.startswith(word) for n in name):
        return True
    if word == "cs":
        return "centraal" in name and ("station" in name or name[-1] == "centraal")
    return "cs" in name and (word == "centraal" or (word == "station" and "centraal" in query))


def split_platform(query: str) -> tuple[list[str], str | None]:
    """The words without the platform, and its code: 'Dorp CS perron C8' -> (['dorp', 'cs'], 'c8'); None: not asked for."""
    words = _plain(query)
    for n, word in enumerate(words):
        if word in ("perron", "platform"):
            has_code = n + 1 < len(words) and _PLATFORM.fullmatch(words[n + 1])
            return words[:n] + words[n + (2 if has_code else 1) :], words[n + 1] if has_code else ""
    return words, None


def _on_platform(side: str, code: str) -> bool:
    """'C' also means C1, C2 and so on; 'C8' is just that one."""
    own = "".join(_plain(side))
    return own == code or (code.isalpha() and own.startswith(code) and own[len(code) :].isdigit())


def find_stops(
    index: dict[str, Any], query: str, lat: float, lon: float, modes: Iterable[str] = ("bus",), limit: int = 25
) -> list[dict[str, Any]]:
    """Stops whose name matches ``query`` ('neude', 'neude utrecht'), one per name and town.

    Every word must start a word of the name or the town, and at least one must be in the name. Stops called
    exactly that come first, then the nearest to (lat, lon). With the town in the query ('neude utrecht') an exact
    name is the answer and the rest is left out. A query that is just a town gives nothing, unless a stop is
    called that: a town is a place to search in, not a stop.

    A platform ('utrecht centraal perron c') is no part of the name. It points out the quay; when no stop has it, the
    stops without looking at the platform are still better than nothing.
    """
    wanted = set(modes) or {"bus"}
    found = _find_named(index, _plain(query), lat, lon, wanted)
    if not found:
        words, platform = split_platform(query)
        if platform:
            found = _find_named(index, words, lat, lon, wanted, platform)
        if not found and platform is not None:
            found = _find_named(index, words, lat, lon, wanted)
    return found[:limit]


def _find_named(
    index: dict[str, Any], words: list[str], lat: float, lon: float, wanted: set[str], platform: str = ""
) -> list[dict[str, Any]]:
    if not words:
        return []
    groups: dict[tuple[str, str], dict[str, Any]] = {}
    split: dict[str, list[str]] = {}  # names and towns repeat a lot
    is_town = with_town = False
    for row in index["quays"]:
        _quay, _place, name, town, side, qlat, qlon = row[:7]
        town_words = split.setdefault(town, _plain(town))
        is_town = is_town or town_words == words
        kinds = (row[8] if len(row) > 8 else "bus").split(",")
        if not wanted & set(kinds) or (platform and not _on_platform(side, platform)):
            continue
        name_words = split.setdefault(name, _plain(name))
        in_name = [w for w in words if _names_it(w, name_words, words)]
        if not in_name or not all(w in in_name or any(t.startswith(w) for t in town_words) for w in words):
            continue
        group = groups.setdefault(
            (name, town), {"name": name, "town": town, "points": [], "mode": kinds[0], "exact": False}
        )
        group["points"].append((qlat, qlon))
        rest = [w for w in words if w not in town_words or w in name_words]
        group["exact"] = group["exact"] or name_words in (words, rest)
        with_town = with_town or (name_words == rest != words)
    found = list(groups.values())
    if is_town or with_town:
        found = [g for g in found if g["exact"]]
    for group in found:
        points = group.pop("points")
        # a quay, not the average: one name can be used at both ends of a town
        group["lat"], group["lon"] = min(points, key=lambda p: distance_m(lat, lon, *p))
        group["distance_m"] = round(distance_m(lat, lon, group["lat"], group["lon"]))
    found.sort(key=lambda g: (not g["exact"], g["distance_m"], g["name"], g["town"]))
    return found


def town_points(index: dict[str, Any], query: str) -> list[tuple[float, float]]:
    """The positions of the stops in the town(s) named in ``query``; empty when it names no town with a stop."""
    words = f" {' '.join(_plain(query))} "
    named: dict[str, bool] = {}
    points = []
    for row in index["quays"]:
        town = row[3]
        if town not in named:
            plain = " ".join(_plain(town))
            named[town] = bool(plain) and f" {plain} " in words
        if named[town]:
            points.append((row[5], row[6]))
    return points


def find_quays(
    index: dict[str, Any], lat: float, lon: float, radius_m: float, limit: int = 60, modes: Iterable[str] = ("bus",)
) -> list[dict[str, Any]]:
    """Bus quays within ``radius_m`` plus the other quays (opposite side) of the same StopPlace, nearest first."""
    dlat = radius_m / 111_320
    dlon = radius_m / (111_320 * max(math.cos(math.radians(lat)), 0.01))
    psa: dict[str, list[str]] = index.get("psa", {})
    hits: dict[str, float] = {}
    places: set[str] = set()
    wanted = set(modes) or {"bus"}
    rows = [r for r in index["quays"] if wanted & set((r[8] if len(r) > 8 else "bus").split(","))]
    for quay, place, _name, _town, _side, qlat, qlon, _bearing, *_rest in rows:
        if abs(qlat - lat) <= dlat and abs(qlon - lon) <= dlon:
            near = distance_m(lat, lon, qlat, qlon)
            if near <= radius_m:
                hits[quay] = near
                if place:
                    places.add(place)
    found: list[dict[str, Any]] = []
    for quay, place, name, town, side, qlat, qlon, bearing, *_rest in rows:
        if quay not in hits and not (place and place in places):
            continue
        hit = hits.get(quay)
        d = hit if hit is not None else distance_m(lat, lon, qlat, qlon)
        found.append(
            {
                "quay": quay,
                "place": place,
                "name": name,
                "town": town,
                "side": side,
                "lat": qlat,
                "lon": qlon,
                "bearing": bearing,
                "mode": (_rest[0] if _rest else "bus").split(",")[0],
                "distance_m": round(d),
                "tpc_candidates": tpc_candidates(quay, psa),
            }
        )
    found.sort(key=lambda q: (q["distance_m"], q["quay"]))
    return found[:limit]
