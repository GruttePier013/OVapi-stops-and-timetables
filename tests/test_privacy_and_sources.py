"""1.3.0: files only from the site we asked, limits for malformed files, and nothing personal in the log or diagnostics."""
import gzip
import json
import logging
import time
from datetime import date

import pytest
from aiohttp import ClientError
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import issue_registry as ir

from custom_components.ovapi_bus_departures import alerts, chb, timetable
from custom_components.ovapi_bus_departures.api import get_api
from custom_components.ovapi_bus_departures.const import DOMAIN
from custom_components.ovapi_bus_departures.coordinator import issue_id
from custom_components.ovapi_bus_departures.diagnostics import (
    async_get_config_entry_diagnostics,
)
from custom_components.ovapi_bus_departures.privacy import error_details, error_text

from .test_integration import URL, _tz, entry, passes, setup  # noqa: F401

CODE = "99900421"
PAGE = "https://data.ndovloket.nl/netex/arr/"


# ---------------------------------------------------------------- where files come from
@pytest.mark.parametrize("start", ["https://example.com/", "http://data.ndovloket.nl/netex/arr/", "file:///tmp/", "//192.168.1.1/", "https://data.ndovloket.nl:81/"])
def test_timetables_only_from_the_site_we_asked(start):
    name = "NeTEx_ARR_NL_20261001_20261001_1046.xml.gz"
    assert timetable.current_files(f'<a href="{name}">x</a>', PAGE, date(2026, 10, 21))
    assert timetable.current_files(f'<a href="{start}{name}">x</a>', PAGE, date(2026, 10, 21)) == {}


def test_no_unencrypted_address_for_ndov_loket():
    assert chb.LISTING_URL.startswith("https://") and timetable.NETEX_URL.startswith("https://")


@pytest.mark.parametrize("url", ["http://data.ndovloket.nl/a.gz", "https://example.com/a.gz", "https://data.ndovloket.nl.example.com/a.gz"])
async def test_downloads_only_from_ndov_loket(hass, aioclient_mock, tmp_path, url):
    aioclient_mock.get(url, content=b"x")
    with pytest.raises(ValueError):
        await get_api(hass).async_download(url, tmp_path / "a.gz")
    assert aioclient_mock.call_count == 0


async def test_a_redirect_is_not_followed(hass, aioclient_mock, tmp_path):
    aioclient_mock.get("https://data.ndovloket.nl/a.gz", status=302, headers={"Location": "http://192.168.1.1/"})
    aioclient_mock.get(PAGE, status=302, headers={"Location": "http://192.168.1.1/"})
    api = get_api(hass)
    with pytest.raises(ValueError):
        await api.async_download("https://data.ndovloket.nl/a.gz", tmp_path / "a.gz")
    with pytest.raises(ValueError):
        await api.async_page(PAGE)
    assert not (tmp_path / "a.gz").exists()


# ---------------------------------------------------------------- malformed files
@pytest.mark.parametrize("body", [b"<ServiceJourney id='1'>" + b"<a/>" * 15_000_000, b"<Name>" + b"x" * 60_000_000])
def test_a_malformed_timetable_is_refused_quickly(tmp_path, body):
    path = tmp_path / "t.gz"
    path.write_bytes(gzip.compress(b"<PublicationDelivery>" + body, 1))
    began = time.monotonic()
    with pytest.raises(ValueError, match="Unexpected data"):
        timetable.read_timetable(path)
    assert time.monotonic() - began < 8


def test_a_malformed_stop_file_is_refused(tmp_path):
    path = tmp_path / "s.gz"
    path.write_bytes(gzip.compress(b"<export><quay>" + b"x" * 60_000_000, 1))
    with pytest.raises(ValueError, match="Unexpected data"):
        list(chb._iter_xml(path, None))


# ---------------------------------------------------------------- operator messages
@pytest.mark.parametrize("text,shown", [
    ("Halte <img src=x onerror=alert(1)> dicht", "Halte ‹img src=x onerror=alert(1)› dicht"),
    ("[Kijk hier](https://example.com)", "[Kijk hier] (https://example.com)"),
    ("Regel 1\n\n# Regel\x002\u202e", "Regel 1 # Regel 2"),
    ("Lijn 74 rijdt anders. Zie u-ov.info", "Lijn 74 rijdt anders. Zie u-ov.info"),
])
def test_messages_are_only_text(text, shown):
    assert alerts._plain(text) == shown


# ---------------------------------------------------------------- the log and the diagnostics
def test_errors_do_not_hold_the_address(aioclient_mock):
    assert error_text(ClientError("https://api.example/?q=Voorbeeldlaan 1")) == "ClientError"
    typed = "Voorbeeldlaan 1"
    try:
        raise ValueError(typed)
    except ValueError as err:
        assert "Voorbeeldlaan" not in error_details(err, text=False) and "test_errors_do_not" in error_details(err)


async def test_a_failed_address_lookup_does_not_log_the_address(hass, aioclient_mock, caplog):
    caplog.set_level(logging.DEBUG)
    aioclient_mock.get("https://api.pdok.nl/bzk/locatieserver/search/v3_1/free", status=500)
    aioclient_mock.get("https://api.pdok.nl/bzk/locatieserver/search/v3_1/suggest", status=500)
    with pytest.raises((ClientError, HomeAssistantError, ValueError)):
        await get_api(hass).async_locate("Geheimelaan 12, Voorbeeldstad")
    ours = "\n".join(r.getMessage() for r in caplog.records if DOMAIN in r.name)
    assert "Geheim" not in ours


async def test_nothing_in_the_log_or_diagnostics_tells_which_stop(hass, aioclient_mock, caplog, freezer):
    freezer.move_to("2026-10-21 14:00:00+02:00")
    caplog.set_level(logging.DEBUG)
    answer = passes(CODE)
    aioclient_mock.get(URL.format(CODE), json=answer)
    stop = {
        "tpc_codes": [CODE], "name": "Geheimstad, Geheimelaan", "stop_code": "12345678", "lat": 52.51, "lon": 6.11,
        "origin": {"name": "Geheimelaan", "town": "Geheimstad"}, "lines": [], "area_id": "geheime_kamer",
    }
    e = entry([stop], persons=["person.alice"])
    await setup(hass, e)
    c = e.runtime_data.coordinators[CODE]
    aioclient_mock.clear_requests()
    aioclient_mock.get(URL.format(CODE), status=500)
    for _ in range(c.max_errors):
        await c.async_refresh()
    assert c.paused and "Paused stop 1" in caplog.text
    aioclient_mock.clear_requests()
    aioclient_mock.get(URL.format(CODE), json=answer)
    diag = await async_get_config_entry_diagnostics(hass, e)
    first = next(iter(answer[CODE]["Passes"].values()))
    assert first["DestinationName50"]
    log = "\n".join(r.getMessage() for r in caplog.records if r.name.startswith(f"custom_components.{DOMAIN}"))
    shown = json.dumps(diag, default=str)
    for secret in (CODE, "Geheim", "geheime", "12345678", "52.51", "6.11", "alice", first["DestinationName50"]):
        assert secret not in log and secret not in shown, secret
    stop = diag["stops"]["stop 1"]
    assert stop["first_departures"][0]["line"] == "line 1" and stop["raw_response"]["code 1"]["Passes"][0]["ExpectedDepartureTime"]
    assert all(set(t) == {"trigger", "result"} for t in stop["refresh"]["triggers"])
    # Home Assistant adds the repair issues to the diagnostics
    assert ir.async_get(hass).async_get_issue(DOMAIN, issue_id(CODE)) and CODE not in issue_id(CODE)
