"""Review December 2026: TLS fallback, narrowing down a failing combined request, parser and CHB robustness."""
import json
import ssl
from datetime import datetime
from zoneinfo import ZoneInfo

from aiohttp import ClientSSLError
from aiohttp.client_reqrep import ConnectionKey
from homeassistant.helpers import issue_registry as ir

from custom_components.ovapi_bus_departures import chb
from custom_components.ovapi_bus_departures.api import (
    TLS_FAILED,
    TLS_INSECURE,
    TLS_OK,
    DutchBusApi,
    OvapiCodeRejected,
)
from custom_components.ovapi_bus_departures.const import CONF_ALLOW_INSECURE, DOMAIN
from custom_components.ovapi_bus_departures.defaults import get_protection
from custom_components.ovapi_bus_departures.parser import build_view, dedupe_departures, parse_passes

from .chb_data import chb_xml, gz

URL = "https://v0.ovapi.nl/tpc/{}"
TZ = ZoneInfo("Europe/Amsterdam")


def _ssl_error() -> ClientSSLError:
    key = ConnectionKey("v0.ovapi.nl", 443, True, None, None, None, None)
    return ClientSSLError(key, ssl.SSLError("certificate verify failed"))


def _payload(*codes: str) -> dict:
    return {c: {"Stop": {}, "Passes": {}} for c in codes}


# ---------------------------------------------------------------------- 1. TLS fallback
async def test_insecure_fallback_is_reported_and_cleared(hass):
    api = DutchBusApi(hass)
    api.configure(spacing=0, max_errors=10)
    states: list[str] = []
    api.on_tls_change = states.append
    calls: list[bool] = []

    async def fake(session, path, timeout, *, verified=True):
        calls.append(verified)
        if verified and len(calls) == 1:
            raise _ssl_error()
        return _payload("1")

    api._ovapi_request = fake
    await api.async_fetch_tpc("1")
    assert calls == [True, False] and api.tls_state == TLS_INSECURE and states == [TLS_INSECURE]
    assert api.tls_error and api.tls_since
    await api.async_fetch_tpc("1")  # within INSECURE_RETRY_AFTER: straight to the unverified session
    assert calls == [True, False, False]
    api._insecure_since = -1e9  # retry period over: verified again, and it works now
    await api.async_fetch_tpc("1")
    assert calls[-1] is True and api.tls_state == TLS_OK and states == [TLS_INSECURE, TLS_OK] and not api.tls_error


async def test_strict_mode_never_skips_verification(hass):
    api = DutchBusApi(hass)
    api.configure(spacing=0, max_errors=10, allow_insecure=False)
    calls: list[bool] = []

    async def fake(session, path, timeout, *, verified=True):
        calls.append(verified)
        raise _ssl_error()

    api._ovapi_request = fake
    result = await api.async_fetch_group(["1", "2"], auto=True)
    assert all(isinstance(v, ClientSSLError) for v in result.values())
    assert calls == [True]  # no unverified request, no retries, no per-code fallback
    assert api.tls_state == TLS_FAILED and api.consecutive_errors == 1


async def test_tls_repair_issues(hass):
    from custom_components.ovapi_bus_departures import _make_tls_handler

    handler = _make_tls_handler(hass)
    registry = ir.async_get(hass)
    handler(TLS_INSECURE)
    assert registry.async_get_issue(DOMAIN, "ovapi_insecure") and not registry.async_get_issue(DOMAIN, "ovapi_tls_failed")
    handler(TLS_FAILED)
    assert registry.async_get_issue(DOMAIN, "ovapi_tls_failed") and not registry.async_get_issue(DOMAIN, "ovapi_insecure")
    handler(TLS_OK)
    assert not registry.async_get_issue(DOMAIN, "ovapi_tls_failed") and not registry.async_get_issue(DOMAIN, "ovapi_insecure")


def test_insecure_fallback_option_defaults_to_on():
    assert get_protection({})[CONF_ALLOW_INSECURE] is True
    assert get_protection({CONF_ALLOW_INSECURE: False})[CONF_ALLOW_INSECURE] is False


# ---------------------------------------------------------------------- 2. narrowing down a failing combined request
CODES = [str(90000100 + i) for i in range(16)]
BAD = CODES[11]


def _mock_with_bad_code(aioclient_mock, codes, bad):
    """Every combination without ``bad`` answers; every combination with it gives HTTP 404."""

    def register(group):
        if bad in group:
            aioclient_mock.get(URL.format(",".join(group)), status=404)
        else:
            aioclient_mock.get(URL.format(",".join(group)), json=_payload(*group))
        if len(group) > 1:
            mid = len(group) // 2
            register(group[:mid])
            register(group[mid:])

    register(codes)


async def test_one_bad_code_is_found_by_halving_and_then_left_out(hass, aioclient_mock):
    _mock_with_bad_code(aioclient_mock, CODES, BAD)
    api = DutchBusApi(hass)
    api.configure(spacing=0, max_errors=10)
    result = await api.async_fetch_group(CODES, auto=True)
    assert isinstance(result[BAD], Exception)
    assert all(not isinstance(result[c], Exception) for c in CODES if c != BAD)
    first = aioclient_mock.call_count
    assert first <= 1 + 2 * 4  # combined + two halves per level (log2 16 = 4), instead of 16 single requests
    assert api.rejected_codes.keys() == {BAD} and api.stats["fallback_requests"] == first - 1
    assert api.consecutive_errors == 0  # the other codes answered: OVapi itself is fine

    # next automatic refresh: the bad code stays out, the rest goes in one combined request that works
    aioclient_mock.clear_requests()
    rest = [c for c in CODES if c != BAD]
    aioclient_mock.get(URL.format(",".join(rest)), json=_payload(*rest))
    result = await api.async_fetch_group(CODES, auto=True)
    assert aioclient_mock.call_count == 1 and isinstance(result[BAD], OvapiCodeRejected)


async def test_manual_refresh_retries_a_rejected_code_on_its_own(hass, aioclient_mock):
    api = DutchBusApi(hass)
    api.configure(spacing=0, max_errors=10)
    api._rejected[BAD] = 1e18
    aioclient_mock.get(URL.format(BAD), json=_payload(BAD))
    aioclient_mock.get(URL.format(CODES[0]), json=_payload(CODES[0]))
    result = await api.async_fetch_group([CODES[0], BAD])
    assert not isinstance(result[BAD], Exception) and BAD not in api.rejected_codes  # works again: forgotten
    assert aioclient_mock.call_count == 2


async def test_narrowing_down_stops_at_the_budget(hass, aioclient_mock, monkeypatch):
    from custom_components.ovapi_bus_departures import api as api_module

    monkeypatch.setattr(api_module, "MAX_FALLBACK_REQUESTS", 2)
    _mock_with_bad_code(aioclient_mock, CODES, BAD)
    api = DutchBusApi(hass)
    api.configure(spacing=0, max_errors=10)
    result = await api.async_fetch_group(CODES, auto=True)
    assert aioclient_mock.call_count == 3  # combined + 2
    assert not isinstance(result[CODES[0]], Exception)  # the good half
    assert isinstance(result[BAD], Exception)


async def test_server_trouble_while_narrowing_down_stops_it(hass, aioclient_mock):
    aioclient_mock.get(URL.format(",".join(CODES)), status=404)
    aioclient_mock.get(URL.format(",".join(CODES[:8])), status=503)
    api = DutchBusApi(hass)
    api.configure(spacing=0, max_errors=10)
    result = await api.async_fetch_group(CODES, auto=True)
    assert all(isinstance(v, Exception) for v in result.values())
    assert aioclient_mock.call_count == 2  # no further requests after the 503
    assert not api.rejected_codes and api.consecutive_errors == 1


# ---------------------------------------------------------------------- 3. parser
def _pass(status="DRIVING", planned="2026-10-21T14:05:00", expected="2026-10-21T14:07:00"):
    return {
        "LinePublicNumber": "74",
        "DestinationName50": "Station",
        "TargetDepartureTime": planned,
        "ExpectedDepartureTime": expected,
        "TripStopStatus": status,
    }


def test_status_is_normalised():
    payload = {"1": {"Passes": {"a": _pass(" cancel "), "b": _pass("driving"), "c": _pass(None)}}}
    statuses = {d["journey_id"]: d["status"] for d in parse_passes(payload, "1", TZ)}
    assert statuses == {"a": "CANCEL", "b": "DRIVING", "c": ""}
    view = build_view(parse_passes(payload, "1", TZ), datetime(2026, 10, 21, 14, 0, tzinfo=TZ))
    assert len(view) == 2 and any(v["live"] for v in view)  # the cancelled one is hidden, 'driving' counts as live


def test_same_journey_via_two_codes_is_shown_once_and_live_wins():
    payload = {
        "1": {"Passes": {"QBUZZ_20261021_g501_1234_0": _pass("PLANNED")}},
        "2": {"Passes": {"QBUZZ_20261021_g501_1234_0": _pass("DRIVING")}},
    }
    deps = dedupe_departures(parse_passes(payload, "1", TZ) + parse_passes(payload, "2", TZ))
    assert len(deps) == 1 and deps[0]["status"] == "DRIVING" and deps[0]["tpc"] == "2"


def test_loop_line_passing_twice_stays_twice():
    payload = {
        "1": {"Passes": {"J": _pass()}},
        "2": {"Passes": {"J": _pass(planned="2026-10-21T14:35:00", expected="2026-10-21T14:35:00")}},
    }
    assert len(dedupe_departures(parse_passes(payload, "1", TZ) + parse_passes(payload, "2", TZ))) == 2


def test_early_departure_keeps_negative_delay():
    payload = {"1": {"Passes": {"a": _pass(expected="2026-10-21T14:03:00")}}}
    view = build_view(parse_passes(payload, "1", TZ), datetime(2026, 10, 21, 14, 0, tzinfo=TZ))
    assert view[0]["delay_min"] == -2


# ---------------------------------------------------------------------- 5. CHB
def test_released_elements_are_detached_from_their_parent(tmp_path):
    path = tmp_path / "chb.xml.gz"
    path.write_bytes(gz(chb_xml("")))

    def leftovers(release: bool) -> int:
        root = None
        for el in chb._iter_xml(path, None):
            if el.tag == "stopplace":
                chb._release(el) if release else el.clear()
            root = el  # the root element closes last
        assert root is not None
        return sum(1 for e in root.iter() if e.tag in ("stopplace", chb._RELEASED))

    assert leftovers(release=False) >= 3  # plain clear(): empty StopPlaces stay attached to the tree
    assert leftovers(release=True) == 0


def test_parse_results_unchanged_with_release(tmp_path):
    path = tmp_path / "chb.xml.gz"
    path.write_bytes(gz(chb_xml("urn:bison:chb")))
    assert len(chb.parse_chb(path)) == 6


def test_meta_is_written_atomically_and_repaired_from_the_index(tmp_path):
    src = tmp_path / "chb.xml.gz"
    src.write_bytes(gz(chb_xml("")))
    index_path = tmp_path / "chb_index.json"
    chb.build_index(src, None, index_path, source_date="2026-11-01")
    meta_path = tmp_path / "chb_meta.json"
    meta = json.loads(meta_path.read_text())
    assert meta == {"source_date": "2026-11-01", "built": meta["built"], "quays": 6, "version": chb.INDEX_VERSION}
    assert not list(tmp_path.glob("*.part"))

    index = json.loads(index_path.read_text())
    assert chb.ensure_meta(index_path, index) is False  # consistent: untouched
    meta_path.write_text(json.dumps({**meta, "quays": 1, "source_date": "2020-01-01"}))  # interrupted between writes
    assert chb.ensure_meta(index_path, index) is True
    assert json.loads(meta_path.read_text()) == meta
    meta_path.unlink()
    assert chb.ensure_meta(index_path, index) is True and meta_path.exists()


async def test_quay_search_repairs_mismatching_meta(hass, tmp_path):
    api = DutchBusApi(hass)
    api.index_path = tmp_path / "chb_index.json"
    src = tmp_path / "c.gz"
    src.write_bytes(gz(chb_xml("")))
    chb.build_index(src, None, api.index_path, source_date="2026-11-01")
    (tmp_path / "chb_meta.json").write_text("{}")
    await api.async_quays_near(52.08, 4.25, 300)
    assert json.loads((tmp_path / "chb_meta.json").read_text())["source_date"] == "2026-11-01"
