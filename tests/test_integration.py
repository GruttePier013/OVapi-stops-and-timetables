"""Integratietests: setup, sensoren, flows (OVapi gemockt)."""
import re
from datetime import timedelta

import pytest
from homeassistant.core import HomeAssistant, State
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
    mock_restore_cache,
)

from custom_components.ovapi_bus_departures import chb
from custom_components.ovapi_bus_departures.api import get_api
from custom_components.ovapi_bus_departures.const import DOMAIN

from .chb_data import chb_xml, gz, listing_html, psa_xml
from .helpers import find_device

URL = "https://v0.ovapi.nl/tpc/{}"


def passes(code, extra=None):
    p = {
        "j1": {"LinePublicNumber": "74", "DestinationName50": "Station Centraal",
               "TargetDepartureTime": "2026-10-21T14:05:00", "ExpectedDepartureTime": "2026-10-21T14:07:00",
               "TripStopStatus": "DRIVING"},
        "j2": {"LinePublicNumber": "34", "DestinationName50": "Voorbeeldstad",
               "TargetDepartureTime": "2026-10-21T14:20:00", "ExpectedDepartureTime": "2026-10-21T14:20:00",
               "TripStopStatus": "PLANNED"},
    }
    p.update(extra or {})
    return {code: {"Stop": {"TimingPointName": "Voorbeeldlaan", "TimingPointTown": "Voorbeeldstad",
                            "Latitude": 52.08, "Longitude": 4.25}, "Passes": p}}


@pytest.fixture(autouse=True)
async def _tz(hass: HomeAssistant, freezer):
    await hass.config.async_set_time_zone("Europe/Amsterdam")
    freezer.move_to("2026-10-21 14:00:00+02:00")


def entry(stops, **options):
    e = MockConfigEntry(domain=DOMAIN, data={"stops": stops}, options=options)
    return e


async def setup(hass, e):
    e.add_to_hass(hass)
    assert await hass.config_entries.async_setup(e.entry_id)
    await hass.async_block_till_done()


async def test_legacy_stop_format_and_states(hass, aioclient_mock):
    aioclient_mock.get(URL.format("99900421"), json=passes("99900421"))
    # 0.1.x-formaat (tpc_code) moet blijven werken
    await setup(hass, entry([{"tpc_code": "99900421", "stop_name": "Voorbeeldlaan"}]))
    reg = er.async_get(hass)
    eid = reg.async_get_entity_id("sensor", DOMAIN, "99900421_departures")
    st = hass.states.get(eid)
    assert st.state == "14:07 (Line 74)"
    v = st.attributes["departures"]
    assert [d["time"] for d in v] == ["14:07", "14:20"]
    assert v[0]["planned"] == "14:05" and v[0]["delay_min"] == 2 and v[0]["minutes_until"] == 7
    assert st.attributes["data_age_min"] == 0 and "updated" in st.attributes
    nxt = hass.states.get(reg.async_get_entity_id("sensor", DOMAIN, "99900421_next_departure"))
    assert nxt.state == "2026-10-21T12:07:00+00:00" and nxt.attributes["line"] == "74"


async def test_minute_ticker_updates_without_refetch(hass, aioclient_mock, freezer):
    aioclient_mock.get(URL.format("99900421"), json=passes("99900421"))
    await setup(hass, entry([{"tpc_codes": ["99900421"], "name": "K"}]))
    eid = er.async_get(hass).async_get_entity_id("sensor", DOMAIN, "99900421_departures")
    n = aioclient_mock.call_count
    freezer.move_to("2026-10-21 14:08:00+02:00")
    async_fire_time_changed(hass, dt_util.utcnow())
    await hass.async_block_till_done()
    assert aioclient_mock.call_count == n  # geen nieuwe aanvraag (buiten verversvenster)
    assert hass.states.get(eid).state == "14:20 (Line 34)"


async def test_combined_stops_line_filter_and_partial_failure(hass, aioclient_mock):
    aioclient_mock.get(URL.format("90000123"), json=passes("90000123"))
    aioclient_mock.get(URL.format("90003330"), status=500)
    await setup(hass, entry([{"tpc_codes": ["90000123", "90003330"], "name": "Station CS", "lines": ["34"]}]))
    eid = er.async_get(hass).async_get_entity_id("sensor", DOMAIN, "90000123_departures")
    st = hass.states.get(eid)
    assert st.state == "14:20 (Line 34)"  # filter op lijn 34
    assert st.attributes["partial"] is True


async def test_all_sources_fail_is_unavailable_and_button_retries(hass, aioclient_mock):
    aioclient_mock.get(URL.format("99900421"), status=500)
    await setup(hass, entry([{"tpc_codes": ["99900421"], "name": "K"}]))
    reg = er.async_get(hass)
    eid = reg.async_get_entity_id("sensor", DOMAIN, "99900421_departures")
    assert hass.states.get(eid).state == "unavailable"
    aioclient_mock.clear_requests()
    aioclient_mock.get(URL.format("99900421"), json=passes("99900421"))
    btn = reg.async_get_entity_id("button", DOMAIN, "99900421_refresh")
    await hass.services.async_call("button", "press", {"entity_id": btn}, blocking=True)
    await hass.async_block_till_done()
    assert hass.states.get(eid).state == "14:07 (Line 74)"


SETTINGS_SECTIONS = {
    "follow": {"persons": [], "ignore_activities": ["in_vehicle", "on_bicycle"]},
    "presence": {"radius": 500, "zone_cooldown": 15},
    "workdays": {},
    "display": {"stale_hours": 12, "delay_event_minutes": 5},
    "protection": {"max_errors": 2, "api_max_errors": 5, "api_spacing": 3},
}


def settings_input(**over):
    """Input of the Settings step; ``over`` holds changes per section."""
    return {name: {**fields, **over.get(name, {})} for name, fields in SETTINGS_SECTIONS.items()}


async def test_options_settings_and_remove(hass, aioclient_mock):
    aioclient_mock.get(URL.format("99900421"), json=passes("99900421"))
    e = entry([{"tpc_codes": ["99900421"], "name": "K"}])
    await setup(hass, e)
    r = await hass.config_entries.options.async_init(e.entry_id)
    r = await hass.config_entries.options.async_configure(r["flow_id"], {"next_step_id": "settings"})
    r = await hass.config_entries.options.async_configure(r["flow_id"], settings_input(display={"stale_hours": 6}))
    assert r["type"] is FlowResultType.ABORT and r["reason"] == "settings_saved"
    await hass.async_block_till_done()
    assert e.options["stale_hours"] == 6
    r = await hass.config_entries.options.async_init(e.entry_id)
    r = await hass.config_entries.options.async_configure(r["flow_id"], {"next_step_id": "remove_stops"})
    r = await hass.config_entries.options.async_configure(r["flow_id"], {"remove": ["99900421"]})
    await hass.async_block_till_done()
    assert e.options["stops"] == []
    assert er.async_get(hass).async_get_entity_id("sensor", DOMAIN, "99900421_departures") is None
    assert not dr.async_entries_for_config_entry(dr.async_get(hass), e.entry_id)




async def _select(hass, eid, option):
    await hass.services.async_call("select", "select_option", {"entity_id": eid, "option": option}, blocking=True)
    await hass.async_block_till_done()


async def test_schedule_select_controls_refreshes(hass, aioclient_mock, freezer):
    aioclient_mock.get(URL.format("99900421"), json=passes("99900421"))
    await setup(hass, entry([{"tpc_codes": ["99900421"], "name": "K"}]))
    sel = er.async_get(hass).async_get_entity_id("select", DOMAIN, "99900421_refresh_schedule")
    assert hass.states.get(sel).state == "never"  # standaard: alleen knop/nabijheid
    n = aioclient_mock.call_count
    freezer.move_to("2026-10-21 16:05:00+02:00")
    async_fire_time_changed(hass, dt_util.utcnow()); await hass.async_block_till_done()
    assert aioclient_mock.call_count == n  # nooit
    await _select(hass, sel, "every_5_min_rush")

    freezer.move_to("2026-10-21 14:30:00+02:00")  # buiten spits: geen refresh
    async_fire_time_changed(hass, dt_util.utcnow()); await hass.async_block_till_done()
    assert aioclient_mock.call_count == n
    freezer.move_to("2026-10-21 16:35:00+02:00")  # in spits: wel
    async_fire_time_changed(hass, dt_util.utcnow()); await hass.async_block_till_done()
    assert aioclient_mock.call_count == n + 1

    await _select(hass, sel, "never")
    freezer.move_to("2026-10-21 16:40:00+02:00")
    async_fire_time_changed(hass, dt_util.utcnow()); await hass.async_block_till_done()
    assert aioclient_mock.call_count == n + 1  # nooit

    await _select(hass, sel, "hourly")
    freezer.move_to("2026-10-21 17:00:00+02:00")
    async_fire_time_changed(hass, dt_util.utcnow()); await hass.async_block_till_done()
    assert aioclient_mock.call_count == n + 2


async def test_schedule_restored_after_restart(hass, aioclient_mock):
    aioclient_mock.get(URL.format("99900421"), json=passes("99900421"))
    mock_restore_cache(hass, [State("select.ovapi_k_refresh_frequency", "hourly")])
    await setup(hass, entry([{"tpc_codes": ["99900421"], "name": "K"}]))
    assert hass.states.get("select.ovapi_k_refresh_frequency").state == "hourly"


async def test_diagnostic_count_map_url_and_location(hass, aioclient_mock, entity_registry_enabled_by_default):
    extra = {"j3": {"LinePublicNumber": "74", "DestinationName50": "X", "TargetDepartureTime": "2026-10-21T14:30:00",
                    "ExpectedDepartureTime": "2026-10-21T14:30:00", "TripStopStatus": "CANCEL"},
             "j4": {"LinePublicNumber": "73", "DestinationName50": "Eind", "ExpectedArrivalTime": "2026-10-21T14:31:00"}}
    aioclient_mock.get(URL.format("99900421"), json=passes("99900421", extra))
    e = entry([{"tpc_codes": ["99900421"], "name": "K"}])
    await setup(hass, e)
    reg = er.async_get(hass)
    cnt = hass.states.get(reg.async_get_entity_id("sensor", DOMAIN, "99900421_fetched_departures"))
    assert cnt.state == "2" and cnt.attributes["fetched"] == 3  # nog in de toekomst: j1, j2 (j3 geannuleerd, j4 = aankomst)
    assert cnt.attributes["passes_in_response"] == 4 and cnt.attributes["cancelled"] == 1
    # kaart: apparaat-link en device_tracker (positie uit live OVapi-antwoord)
    dev = find_device(hass, "99900421")
    assert dev.configuration_url.startswith("https://www.openstreetmap.org/?mlat=52.08")
    trk = hass.states.get(reg.async_get_entity_id("sensor", DOMAIN, "99900421_location"))
    assert trk.attributes["latitude"] == 52.08 and trk.attributes["longitude"] == 4.25


async def test_zero_departures_counts_zero(hass, aioclient_mock, entity_registry_enabled_by_default):
    aioclient_mock.get(URL.format("99900421"), json={"99900421": {"Stop": {}, "Passes": {}}})
    await setup(hass, entry([{"tpc_codes": ["99900421"], "name": "K"}]))
    eid = er.async_get(hass).async_get_entity_id("sensor", DOMAIN, "99900421_fetched_departures")
    assert hass.states.get(eid).state == "0"


async def test_proximity_names_zone_timer_and_refresh(hass, aioclient_mock, freezer):
    aioclient_mock.get(URL.format("99900421"), json=passes("99900421"))
    await setup(hass, entry([{"tpc_codes": ["99900421"], "name": "K"}]))
    reg = er.async_get(hass)
    sw = reg.async_get_entity_id("switch", DOMAIN, "99900421_refresh_on_approach")
    num = reg.async_get_entity_id("number", DOMAIN, "99900421_proximity_radius")
    who = reg.async_get_entity_id("sensor", DOMAIN, "99900421_nearby_count")
    assert reg.async_get_entity_id("binary_sensor", DOMAIN, "99900421_nearby") is None  # 'Persoon nabij' bestaat niet meer
    assert float(hass.states.get(num).state) == 500
    assert hass.states.get(who).state == "None" and hass.states.get(who).attributes["persons"] == []
    assert "zone radius" in hass.states.get(sw).attributes["explanation"]
    n = aioclient_mock.call_count

    freezer.tick(timedelta(minutes=5))
    hass.states.async_set("person.jan", "not_home", {"latitude": 52.50, "longitude": 4.25, "friendly_name": "Jan"})
    await hass.async_block_till_done()
    assert hass.states.get(who).state == "None" and aioclient_mock.call_count == n  # ver weg
    assert hass.states.get(who).attributes["nearest_m"] > 40000

    # in de zone: de status toont de naam (geen aantal) en er wordt direct ververst
    hass.states.async_set("person.jan", "not_home", {"latitude": 52.0815, "longitude": 4.2505, "friendly_name": "Jan"})  # ~170 m
    await hass.async_block_till_done()
    assert hass.states.get(who).state == "Jan"
    assert hass.states.get(who).attributes["persons"] == ["Jan"] and hass.states.get(who).attributes["count"] == 1
    assert hass.states.get(who).attributes["person_entities"] == ["person.jan"]
    assert aioclient_mock.call_count == n + 1

    # zolang Jan in de zone blijft loopt er een bezoek met een timer (alleen dan)
    coord = hass.config_entries.async_entries(DOMAIN)[0].runtime_data.coordinators["99900421"]
    assert coord._unsub_zone is not None and coord.refresh_on_approach is True
    before = aioclient_mock.call_count
    await coord._async_zone_tick(dt_util.utcnow())  # 'alleen bij naderen' staat aan en Jan beweegt niet: geen verversing
    assert aioclient_mock.call_count == before
    coord.approach_only = False
    await coord._async_zone_tick(dt_util.utcnow())  # wat de timer elke X minuten doet
    assert aioclient_mock.call_count == before + 1
    # schakelaar uit: timer weg; weer aan (iemand is nog in de zone): timer terug
    await hass.services.async_call("switch", "turn_off", {"entity_id": sw}, blocking=True)
    assert coord._unsub_zone is None and hass.states.get(who).state == "Jan"
    await hass.services.async_call("switch", "turn_on", {"entity_id": sw}, blocking=True)
    assert coord._unsub_zone is not None
    # twee personen: namen gesorteerd en gescheiden door een komma
    hass.states.async_set("person.anna", "not_home", {"latitude": 52.0815, "longitude": 4.2505, "friendly_name": "Anna"})
    await hass.async_block_till_done()
    assert hass.states.get(who).state == "Anna, Jan"
    # straal verkleinen: 170 m valt er dan buiten; de timer ververst niet meer
    await hass.services.async_call("number", "set_value", {"entity_id": num, "value": 100}, blocking=True)
    await hass.async_block_till_done()
    assert hass.states.get(who).state == "None"
    calls = aioclient_mock.call_count
    await coord._async_zone_tick(dt_util.utcnow())
    assert aioclient_mock.call_count == calls  # niemand meer in de zone: geen verversing


async def test_zone_timer_default_is_every_two_minutes(hass, aioclient_mock, monkeypatch):
    from datetime import timedelta as td  # noqa: PLC0415

    from custom_components.ovapi_bus_departures import coordinator as coord_mod  # noqa: PLC0415
    seen = []
    real = coord_mod.async_track_time_interval

    def spy(hass_, action, interval, **kw):
        seen.append(interval)
        return real(hass_, action, interval, **kw)

    monkeypatch.setattr(coord_mod, "async_track_time_interval", spy)
    aioclient_mock.get(URL.format("99900421"), json=passes("99900421"))
    await setup(hass, entry([{"tpc_codes": ["99900421"], "name": "K"}]))
    hass.states.async_set("person.jan", "not_home", {"latitude": 52.0801, "longitude": 4.2501})
    await hass.async_block_till_done()
    assert seen == [td(minutes=2)]  # one timer, every 2 minutes by default (walking to the stop)


async def test_old_binary_sensor_is_removed_from_registry(hass, aioclient_mock):
    aioclient_mock.get(URL.format("99900421"), json=passes("99900421"))
    e = entry([{"tpc_codes": ["99900421"], "name": "K"}])
    e.add_to_hass(hass)
    reg = er.async_get(hass)
    old = reg.async_get_or_create("binary_sensor", DOMAIN, "99900421_nearby", config_entry=e)
    await hass.config_entries.async_setup(e.entry_id)
    await hass.async_block_till_done()
    assert reg.async_get(old.entity_id) is None


async def test_combined_tpc_request_single_call_and_messages(hass, aioclient_mock):
    p = passes("90000123")["90000123"]
    p["GeneralMessages"] = {"m1": {"MessageContent": "Omleiding door wegwerkzaamheden"}}
    other = passes("90003330")["90003330"]
    other["Passes"] = {f"{k}_b": v for k, v in other["Passes"].items()}  # other journeys at the second code
    aioclient_mock.get(URL.format("90000123,90003330"), json={"90000123": p, "90003330": other})
    await setup(hass, entry([{"tpc_codes": ["90000123", "90003330"], "name": "Station CS"}]))
    assert aioclient_mock.call_count == 1  # één verzoek voor beide codes
    reg = er.async_get(hass)
    st = hass.states.get(reg.async_get_entity_id("sensor", DOMAIN, "90000123_departures"))
    assert st.attributes["messages"] == ["Omleiding door wegwerkzaamheden"]
    assert "latitude" not in st.attributes and len(st.attributes["departures"]) == 4  # 2 bussen x 2 codes
    assert {d["tpc"] for d in st.attributes["departures"]} == {"90000123", "90003330"}
    from homeassistant.const import MATCH_ALL  # noqa: PLC0415

    from custom_components.ovapi_bus_departures.sensor import Departures, NextDeparture
    assert MATCH_ALL in Departures._unrecorded_attributes  # attributen niet in de recorder
    assert MATCH_ALL in NextDeparture._unrecorded_attributes




async def test_dutch_names_and_single_location_entity(hass, aioclient_mock):
    assert hass.config.language == "en"  # ook met Engelse Home Assistant-taal Nederlandse namen
    aioclient_mock.get(URL.format("99900421"), json=passes("99900421"))
    e = entry([{"tpc_codes": ["99900421"], "name": "Voorbeeldstad, Voorbeeldlaan"}])
    await setup(hass, e)
    ids = {st.entity_id: st for st in hass.states.async_all() if st.entity_id.split(".")[0] in ("sensor", "select", "number", "switch", "button", "binary_sensor", "device_tracker")}
    for expected in ("sensor.ovapi_voorbeeldstad_voorbeeldlaan_departures", "sensor.ovapi_voorbeeldstad_voorbeeldlaan_next_departure",
                     "select.ovapi_voorbeeldstad_voorbeeldlaan_refresh_frequency", "button.ovapi_voorbeeldstad_voorbeeldlaan_refresh",
                     "number.ovapi_voorbeeldstad_voorbeeldlaan_zone_radius", "switch.ovapi_voorbeeldstad_voorbeeldlaan_refresh_when_in_zone",
                     "sensor.ovapi_voorbeeldstad_voorbeeldlaan_lines", "sensor.ovapi_voorbeeldstad_voorbeeldlaan_persons_nearby",
                     "sensor.ovapi_voorbeeldstad_voorbeeldlaan",
                     "select.ovapi_voorbeeldstad_voorbeeldlaan_stop_refreshing_in_zone_after",
                     "select.ovapi_voorbeeldstad_voorbeeldlaan_refresh_frequency_in_zone",
                     "switch.ovapi_voorbeeldstad_voorbeeldlaan_refresh_only_when_approaching",
                     "binary_sensor.ovapi_voorbeeldstad_voorbeeldlaan_paused",
                     "sensor.ovapi_voorbeeldstad_voorbeeldlaan_distance_to_person"):
        assert expected in ids, expected
    # precies één entiteit met een positie => één marker op de kaart, met het OVapi bussen en haltelogo i.p.v. initialen
    with_pos = [x for x in ids.values() if "latitude" in x.attributes]
    assert [x.entity_id for x in with_pos] == ["sensor.ovapi_voorbeeldstad_voorbeeldlaan"]
    assert with_pos[0].attributes["entity_picture"].split("?")[0] == "/ovapi_bus_departures_static/stop_live.png"
    from pathlib import Path  # noqa: PLC0415
    assert (Path(__file__).parent.parent / "custom_components/ovapi_bus_departures/static/stop_live.png").is_file()
    # device info: what it is and who makes it
    dev = find_device(hass, "99900421")
    assert dev.manufacturer == "GruttePier013" and dev.model == "Public Transport timetables (OV-api)"
    assert dev.sw_version == "2.0.1"


async def test_map_logo_can_be_switched_off(hass, aioclient_mock):
    aioclient_mock.get(URL.format("99900421"), json=passes("99900421"))
    e = entry([{"tpc_codes": ["99900421"], "name": "K"}])
    e.add_to_hass(hass)
    hass.config_entries.async_update_entry(e, options={"map_logo": False})
    await hass.config_entries.async_setup(e.entry_id)
    await hass.async_block_till_done()
    trk = hass.states.get(er.async_get(hass).async_get_entity_id("sensor", DOMAIN, "99900421_location"))
    assert "entity_picture" not in trk.attributes and trk.attributes["icon"] == "mdi:bus-stop"


async def test_lines_sensor_sorted_with_list_attribute(hass, aioclient_mock):
    extra = {"x1": {"LinePublicNumber": "350", "DestinationName50": "A", "TargetDepartureTime": "2026-10-21T14:30:00",
                    "ExpectedDepartureTime": "2026-10-21T14:30:00", "TripStopStatus": "PLANNED"},
             "x2": {"LinePublicNumber": "73", "DestinationName50": "B", "TargetDepartureTime": "2026-10-21T14:20:00",
                    "ExpectedDepartureTime": "2026-10-21T14:20:00", "TripStopStatus": "PLANNED"}}
    aioclient_mock.get(URL.format("99900421"), json=passes("99900421", extra))
    await setup(hass, entry([{"tpc_codes": ["99900421"], "name": "K"}]))
    eid = er.async_get(hass).async_get_entity_id("sensor", DOMAIN, "99900421_lines")
    st = hass.states.get(eid)
    assert st.state == "34, 73, 74, 350"  # numeriek gesorteerd, als string
    assert st.attributes["lines"] == ["34", "73", "74", "350"] and st.attributes["count"] == 4  # lijst voor code


async def test_lines_sensor_says_geen_without_departures(hass, aioclient_mock):
    aioclient_mock.get(URL.format("99900421"), json={"99900421": {"Stop": {}, "Passes": {}}})
    await setup(hass, entry([{"tpc_codes": ["99900421"], "name": "K"}]))
    st = hass.states.get(er.async_get(hass).async_get_entity_id("sensor", DOMAIN, "99900421_lines"))
    assert st.state == "None" and st.attributes["lines"] == []


def test_display_name_dedupes_town():
    from custom_components.ovapi_bus_departures.config_flow import _display_name
    assert _display_name({"name": "Voorbeeldstad, Voorbeeldlaan", "town": "Voorbeeldstad"}, "x") == "Voorbeeldstad, Voorbeeldlaan"
    assert _display_name({"name": "Voorbeeldlaan", "town": "Voorbeeldstad"}, "x") == "Voorbeeldstad, Voorbeeldlaan"
    assert _display_name(None, "Halte 1") == "Halte 1"










# ------------------------------------------------------------------ configflow: NDOV-haltebestand, voortgang, checkboxes

NDOV = "https://data.ndovloket.nl/haltes"


def _isolate_cache(hass, tmp_path):
    api = get_api(hass)
    api.cache_dir = tmp_path
    api.chb_gz, api.psa_gz = tmp_path / "chb.xml.gz", tmp_path / "chb-psa.xml.gz"
    api.index_path = tmp_path / "chb_index.json"
    return api


def _mock_ndov(aioclient_mock, psa=True):
    chb_bytes, psa_bytes = gz(chb_xml()), gz(psa_xml())
    aioclient_mock.get("https://data.ndovloket.nl/haltes/", text=listing_html())
    aioclient_mock.get(f"{NDOV}/ExportCHB_2026-10-22.xml.gz", content=chb_bytes,
                       headers={"Content-Length": str(len(chb_bytes))})
    if psa:
        aioclient_mock.get(f"{NDOV}/PassengerStopAssignmentExportCHB_2026-10-22.xml.gz", content=psa_bytes,
                           headers={"Content-Length": str(len(psa_bytes))})
    else:
        aioclient_mock.get(f"{NDOV}/PassengerStopAssignmentExportCHB_2026-10-22.xml.gz", status=404)


def _tpc(name, lat, lon, passes_):
    return {"Stop": {"TimingPointName": name, "TimingPointTown": "Voorbeeldstad", "Latitude": lat, "Longitude": lon},
            "Passes": passes_}


def _pass(line, dest, hhmm):
    return {"LinePublicNumber": line, "DestinationName50": dest, "TripStopStatus": "PLANNED",
            "TargetDepartureTime": f"2026-10-21T{hhmm}:00", "ExpectedDepartureTime": f"2026-10-21T{hhmm}:00"}


def _mock_live(aioclient_mock):
    """OVapi kent 99900411/99900451 (één paal, twee vervoerders), 99900412 en 82000101; 99900777 niet."""
    live = {
        "99900411": passes("99900411")["99900411"],  # lijn 74 -> Station Centraal, lijn 34 -> Voorbeeldstad
        "99900451": _tpc("Voorbeeldlaan", 52.0801, 4.2501, {"k": _pass("73", "Voorbeeldstad Centrum", "14:09")}),
        "99900412": _tpc("Voorbeeldlaan", 52.0793, 4.2488, {"m": _pass("74", "Noordstad", "14:12")}),
        "82000101": _tpc("Voorbeeldweg", 52.0804, 4.2507, {"n": _pass("350", "Station Noord", "14:15")}),
    }
    aioclient_mock.get(re.compile(r"https://v0\.ovapi\.nl/tpc/.*"), json=live)




async def test_candidates_come_from_the_stop_file_and_only_chosen_stops_are_checked_live(hass, aioclient_mock, tmp_path):
    api = _isolate_cache(hass, tmp_path)
    (tmp_path / "c.gz").write_bytes(gz(chb_xml()))
    (tmp_path / "p.gz").write_bytes(gz(psa_xml()))
    chb.build_index(tmp_path / "c.gz", tmp_path / "p.gz", api.index_path)
    _mock_live(aioclient_mock)
    found = await api.async_candidates(52.08, 4.25, 60)
    # in de zone: 411 en 777; de overkant (412) gaat mee
    assert {c["quay"] for c in found} == {"NL:Q:99900411", "NL:Q:99900412", "NL:Q:99900777"}
    assert aioclient_mock.call_count == 0  # searching asks OVapi nothing
    first, other, unknown = sorted(found, key=lambda c: c["quay"])
    assert await api.async_check_stops([first, other], dt_util.DEFAULT_TIME_ZONE, dt_util.now()) == []
    assert aioclient_mock.call_count == 1
    assert first["tpc_codes"] == ["99900411", "99900451"] and set(first["lines"]) == {"34", "73", "74"}
    assert first["destination"] == "Station Centraal" and other["destination"] == "Noordstad"
    assert other["distance_m"] > 60 and first["bearing"] == 225
    assert await api.async_check_stops([unknown], dt_util.DEFAULT_TIME_ZONE, dt_util.now()) == [unknown]


async def test_download_and_unpack_report_real_progress(hass, aioclient_mock, tmp_path, monkeypatch):
    monkeypatch.setattr(chb, "CHUNK", 256)
    api = _isolate_cache(hass, tmp_path)
    _mock_ndov(aioclient_mock)
    down, unpack = [], []
    await api.async_download_chb(down.append)
    assert down[-1] == 1.0 and down == sorted(down) and any(0 < x < 1 for x in down)
    assert api.chb_gz.exists() and api.psa_gz.exists() and await api.async_chb_state() == "missing"
    assert await api.async_build_chb_index(unpack.append) == 6
    await hass.async_block_till_done()
    assert unpack[-1] == 1.0 and any(0.05 < x < 0.99 for x in unpack)
    assert not api.chb_gz.exists() and not api.psa_gz.exists()  # 13 MB-download opgeruimd
    assert await api.async_chb_state() == "fresh"
    quays = await api.async_quays_near(52.08, 4.25, 250)
    assert {q["quay"] for q in quays} >= {"NL:Q:99900411", "NL:Q:82000101"}


async def test_missing_assignment_table_falls_back_to_quay_number(hass, aioclient_mock, tmp_path):
    api = _isolate_cache(hass, tmp_path)
    _mock_ndov(aioclient_mock, psa=False)
    await api.async_download_chb()
    assert not api.psa_gz.exists()
    await api.async_build_chb_index()
    quays = {q["quay"]: q for q in await api.async_quays_near(52.08, 4.25, 250)}
    assert quays["NL:Q:99900411"]["tpc_candidates"] == ["99900411"]  # zonder verwijstabel: het quaynummer


def test_brand_logos_are_transparent_with_rounded_corners():
    from pathlib import Path  # noqa: PLC0415

    from PIL import Image  # noqa: PLC0415
    brand = Path(__file__).parent.parent / "custom_components/ovapi_bus_departures/brand"
    for name in ("icon", "icon@2x", "dark_icon", "dark_icon@2x", "logo", "logo@2x", "dark_logo", "dark_logo@2x"):
        im = Image.open(brand / f"{name}.png").convert("RGBA")
        assert im.getpixel((0, 0))[3] == 0 and im.getpixel((im.width - 1, im.height - 1))[3] == 0
        assert im.getpixel((im.width // 2, im.height // 2))[3] > 0 or im.getpixel((im.width // 2, im.height // 3))[3] > 0
        assert min(im.size) in (256, 512) and ("icon" not in name or im.width == im.height)
        assert (min(im.size) == 512) == name.endswith("@2x")


async def test_stale_data_service_and_zone_stop(hass, aioclient_mock, freezer):
    from datetime import timedelta  # noqa: PLC0415

    from homeassistant.util import dt as dt_util  # noqa: PLC0415
    from pytest_homeassistant_custom_component.common import async_fire_time_changed  # noqa: PLC0415
    aioclient_mock.get(URL.format("99900421"), json=passes("99900421"))
    await setup(hass, entry([{"tpc_codes": ["99900421"], "name": "K"}]))
    reg = er.async_get(hass)
    ids = {k: reg.async_get_entity_id("sensor", DOMAIN, f"99900421_{k}") for k in ("location", "departures", "lines")}
    assert hass.states.get(ids["location"]).state.startswith("Line ")
    assert hass.states.get(ids["departures"]).attributes["icon"] == "mdi:bus-clock"
    # standaardwaarden van de nieuwe instellingen
    sel = reg.async_get_entity_id("select", DOMAIN, "99900421_zone_stop_after")
    assert hass.states.get(sel).state == "30_min"
    assert hass.states.get(reg.async_get_entity_id("select", DOMAIN, "99900421_refresh_schedule")).state == "never"
    assert hass.states.get(reg.async_get_entity_id("switch", DOMAIN, "99900421_refresh_on_approach")).state == "on"
    # ouder dan 12 uur => 'Data vernieuwen' met doorgestreept icoon, zonder marker-plaatje
    freezer.tick(timedelta(hours=12, minutes=1))
    async_fire_time_changed(hass, dt_util.utcnow())
    await hass.async_block_till_done()
    for k, icon in (("location", "mdi:map-marker-off"), ("departures", "mdi:sync-off"), ("lines", "mdi:sync-off")):
        st = hass.states.get(ids[k])
        assert st.state == "Refresh data" and st.attributes["icon"] == icon
    assert hass.states.get(ids["location"]).attributes["entity_picture"].split("?")[0].endswith("/stop_no_info.png")
    # service zonder doel vernieuwt alles en haalt de gegevens weer op
    await hass.services.async_call(DOMAIN, "refresh", {}, blocking=True)
    assert hass.states.get(ids["departures"]).state != "Refresh data"
    # service met doel: alleen die halte
    n = aioclient_mock.call_count
    await hass.services.async_call(DOMAIN, "refresh", {"entity_id": ids["lines"]}, blocking=True)
    assert aioclient_mock.call_count > n
    n = aioclient_mock.call_count
    await hass.services.async_call(DOMAIN, "refresh", {"entity_id": "sensor.bestaat_niet"}, blocking=True)
    assert aioclient_mock.call_count == n


async def test_stale_timeout_is_configurable(hass, aioclient_mock, freezer):
    from datetime import timedelta  # noqa: PLC0415

    from homeassistant.util import dt as dt_util  # noqa: PLC0415
    from pytest_homeassistant_custom_component.common import async_fire_time_changed  # noqa: PLC0415
    aioclient_mock.get(URL.format("99900421"), json=passes("99900421"))
    e = entry([{"tpc_codes": ["99900421"], "name": "K"}])
    e.add_to_hass(hass)
    hass.config_entries.async_update_entry(e, options={"stale_hours": 2})
    await hass.config_entries.async_setup(e.entry_id)
    await hass.async_block_till_done()
    eid = er.async_get(hass).async_get_entity_id("sensor", DOMAIN, "99900421_location")
    assert hass.states.get(eid).attributes["entity_picture"].split("?")[0].endswith("/stop_live.png")
    freezer.tick(timedelta(hours=2, minutes=1))
    async_fire_time_changed(hass, dt_util.utcnow())
    await hass.async_block_till_done()
    assert hass.states.get(eid).state == "Refresh data"


async def test_next_departure_whole_minute_summary_and_tram_icon(hass, aioclient_mock):
    extra = {"j1": {"LinePublicNumber": "2", "DestinationName50": "Centrum", "TransportType": "TRAM",
                    "TargetDepartureTime": "2026-10-21T14:05:00", "ExpectedDepartureTime": "2026-10-21T14:06:42",
                    "TripStopStatus": "DRIVING"}}
    aioclient_mock.get(URL.format("99900421"), json=passes("99900421", extra))
    await setup(hass, entry([{"tpc_code": "99900421", "stop_name": "Voorbeeldlaan"}], line_sensors=True))
    reg = er.async_get(hass)
    nxt = hass.states.get(reg.async_get_entity_id("sensor", DOMAIN, "99900421_next_departure"))
    assert nxt.state == "2026-10-21T12:06:00+00:00"  # 14:06:42 rounded down to the minute
    assert nxt.attributes["summary"] == "2 → Centrum (+2 min)"
    assert nxt.attributes["icon"] == "mdi:tram"
    line = hass.states.get(reg.async_get_entity_id("sensor", DOMAIN, "99900421_line_34"))
    assert line.attributes["summary"] == "34 → Voorbeeldstad" and line.attributes["icon"] == "mdi:bus"
