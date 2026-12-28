"""When OVapi has nothing left: the first departures of the timetable, in the same list with their own status."""
import re
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from custom_components.ovapi_bus_departures import assist, timetable, usual_lines
from custom_components.ovapi_bus_departures import coordinator as coord_mod
from custom_components.ovapi_bus_departures.api import get_api
from custom_components.ovapi_bus_departures.const import DOMAIN

from .chb_data import gz
from .test_integration import _tz, entry, passes, setup  # noqa: F401 - _tz is a fixture

CODE = "99900421"
TZ = ZoneInfo("Europe/Amsterdam")
TUE, EVERY = date(2026, 10, 20), (1 << timetable.DAYS) - 1  # 'today' in these tests is Wednesday 21 October
SUNDAYS = sum(1 << n for n in range(timetable.DAYS) if (TUE + timedelta(days=n)).weekday() == 6)


def row(clock, line="74", to="Station Centraal", days=EVERY, mode="bus"):
    hours, minutes = map(int, clock.split(":"))
    return [hours * 60 + minutes, line, mode, to, days]


def night(clock="23:30"):
    return f"2026-10-21 {clock}:00+02:00"


@pytest.fixture
def plan(hass, aioclient_mock):
    """Set the timetable of the stop and the answer of OVapi."""

    def use(rows, answer=None):
        payload = answer or {CODE: {"Stop": {"TimingPointName": "K", "Latitude": 52.08, "Longitude": 4.25}, "Passes": {}}}
        aioclient_mock.clear_requests()
        aioclient_mock.get(re.compile(r"https://v0\.ovapi\.nl/tpc/.*"), json=payload)
        aioclient_mock.get(re.compile(r"https?://data\.ndovloket\.nl/.*"), status=503)
        usual = get_api(hass).usual
        area = {"file": "f", "quays": [CODE], "lines": {CODE: [[line, mode, to] for line, mode, to in dict.fromkeys((r[1], r[2], r[3]) for r in rows)]}, "times": {CODE: rows}, "from": TUE.isoformat(), "read": 0, "towns": []}
        usual._data = {
            "version": 1, "links": {CODE: [[CODE, "ARR"]]}, "linked": 9e9, "operators": {"ARR": {"checked": 9e9, "areas": {"A": area}}},
        }
        usual._notify()
        return usual

    return use


def coordinator(e):
    return next(iter(e.runtime_data.coordinators.values()))


def times(view):
    return [(d["date"][8:], d["time"], d["line"], d["status"]) for d in view]


# ---------------------------------------------------------------------- choosing
def upcoming(rows, at, **more):
    found = timetable.upcoming([(TUE.isoformat(), rows)], datetime.fromisoformat(at).replace(tzinfo=TZ), **more)
    return [(x["at"].strftime("%d %H:%M"), x["line"]) for x in found]


def test_the_next_morning_and_a_night_bus():
    rows = [row("05:53"), row("06:23"), row("24:40", "N7"), row("25:40", "N7")]
    # after midnight the last night buses still belong to the day before
    assert upcoming(rows, "2026-10-22T00:50")[:3] == [("22 01:40", "N7"), ("22 05:53", "74"), ("22 06:23", "74")]
    assert upcoming(rows, "2026-10-21T23:30")[:2] == [("22 00:40", "N7"), ("22 01:40", "N7")]


def test_a_day_without_service_is_skipped_and_a_week_is_the_limit():
    assert upcoming([row("09:00", days=SUNDAYS)], "2026-10-21T23:30") == [("25 09:00", "74")]
    assert upcoming([row("09:00", days=SUNDAYS)], "2026-10-25T09:00") == [("01 09:00", "74")]
    far = 1 << 20
    assert upcoming([row("09:00", days=far)], "2026-10-21T23:30") == []
    assert upcoming([row("09:00")], "2027-03-01T10:00") == []  # after what is kept


def test_at_most_ten_plus_the_first_of_every_other_line():
    rows = [row(f"{h:02}:{m:02}") for h in range(6, 24) for m in (0, 30)] + [row("11:15", "34"), row("12:15", "34")]
    found = upcoming(rows, "2026-10-21T23:45")
    assert len(found) == 11 and found[-1] == ("22 11:15", "34") and found[9] == ("22 10:30", "74")


def test_the_clock_change_keeps_the_time_on_the_clock():
    assert upcoming([row("06:00")], "2026-10-24T23:30")[0] == ("25 06:00", "74")


def test_the_mask_of_a_calendar():
    assert timetable._mask("2026-10-19T00:00:00", "0110", TUE) == 0b011
    assert timetable._mask("2026-10-22T00:00:00", "101", TUE) == 0b10100
    assert timetable._mask("", "111", TUE) == 0


# ---------------------------------------------------------------------- reading
def test_the_time_at_a_later_stop(tmp_path):
    def ref(name, value):
        return f'<{name}Ref ref="{value}"/>'

    def point(n, onward):
        return (
            f'<StopPointInJourneyPattern id="p{n}">{ref("ScheduledStopPoint", f"s{n}")}'
            f"{ref('OnwardTimingLink', onward) if onward else ''}</StopPointInJourneyPattern>"
        )

    def journey(n, clock, offset, demand="t"):
        return (
            f'<ServiceJourney id="j{n}"><validityConditions>{ref("AvailabilityCondition", "c")}</validityConditions>'
            f"<DepartureTime>{clock}</DepartureTime><DepartureDayOffset>{offset}</DepartureDayOffset>"
            f"{ref('ServiceJourneyPattern', 'jp')}{ref('TimeDemandType', demand)}</ServiceJourney>"
        )

    def runs(*links):
        return "".join(f'<JourneyRunTime id="{i}">{ref("TimingLink", k)}<RunTime>{v}</RunTime></JourneyRunTime>' for i, (k, v) in enumerate(links))

    def assigned(n):
        return f'<PassengerStopAssignment id="a{n}">{ref("ScheduledStopPoint", f"s{n}")}{ref("Quay", f"NL:CHB:Quay:9990000{n}")}</PassengerStopAssignment>'

    xml = (
        "<PublicationDelivery><dataObjects><CompositeFrame><frames><ServiceFrame><lines>"
        '<Line id="l"><TransportMode>bus</TransportMode><PublicCode>350</PublicCode></Line></lines>'
        f'<routes><Route id="r">{ref("Line", "l")}</Route></routes>'
        '<destinationDisplays><DestinationDisplay id="d"><Name>Eind</Name></DestinationDisplay></destinationDisplays>'
        f'<stopAssignments>{"".join(map(assigned, range(1, 5)))}</stopAssignments>'
        f'<journeyPatterns><ServiceJourneyPattern id="jp">{ref("Route", "r")}{ref("DestinationDisplay", "d")}'
        f'<pointsInSequence>{point(1, "a")}{point(2, "b")}{point(3, "c")}{point(4, "")}</pointsInSequence>'
        "</ServiceJourneyPattern></journeyPatterns></ServiceFrame><TimetableFrame><vehicleJourneys>"
        + journey(1, "05:50:00", 0) + journey(2, "00:10:00", 1) + journey(3, "09:00:00", 0, "gone")
        + "</vehicleJourneys><timeDemandTypes>"
        f'<TimeDemandType id="t"><runTimes>{runs(("a", "PT2M30S"), ("b", "PT1H0.6S"), ("c", "PT60S"))}</runTimes>'
        f'<waitTimes><JourneyWaitTime id="w">{ref("ScheduledStopPoint", "s3")}<WaitTime>PT45S</WaitTime></JourneyWaitTime></waitTimes>'
        "</TimeDemandType></timeDemandTypes></TimetableFrame><ServiceCalendarFrame>"
        '<AvailabilityCondition id="c"><FromDate>2026-10-21T00:00:00</FromDate><ValidDayBits>1010</ValidDayBits></AvailabilityCondition>'
        "</ServiceCalendarFrame></frames></CompositeFrame></dataObjects></PublicationDelivery>"
    )
    path = tmp_path / "t.gz"
    path.write_bytes(gz(xml))
    _lines, found = timetable.read_timetable(path, None, {"99900001", "99900003", "99900004", "99900009"}, TUE)
    days = 0b1010
    assert found["99900001"] == [[350, "350", "bus", "Eind", days], [540, "350", "bus", "Eind", days], [1450, "350", "bus", "Eind", days]]
    # 5:50 + 2:30 + 1:00:00.6 + a wait of 45 s; without run times a later stop is unknown
    assert found["99900003"] == [[413, "350", "bus", "Eind", days], [1513, "350", "bus", "Eind", days]]
    assert found["99900004"] == [] and found["99900009"] == []  # the last stop, and an unknown one
    with pytest.raises(ValueError, match="duration"):
        timetable._seconds("P1D")


def test_a_cancelled_journey_is_not_in_the_timetable(tmp_path):
    """A closed stop as Connexxion delivers it: the same journey twice, once without the stop and once 'not available'."""

    def calendar(key, bits, available=None):
        flag = f"<IsAvailable>{available}</IsAvailable>" if available else ""
        return (f'<AvailabilityCondition id="{key}"><FromDate>2026-10-20T00:00:00</FromDate>{flag}'
                f"<ValidDayBits>{bits}</ValidDayBits></AvailabilityCondition>")

    def pattern(key, *stops):
        points = "".join(f'<StopPointInJourneyPattern id="{key}{n}"><ScheduledStopPointRef ref="s{n}"/></StopPointInJourneyPattern>' for n in stops)
        return f'<ServiceJourneyPattern id="{key}"><RouteRef ref="r"/><pointsInSequence>{points}</pointsInSequence></ServiceJourneyPattern>'

    def journey(key, jp, clock, *calendars):
        refs = "".join(f'<AvailabilityConditionRef ref="{c}"/>' for c in calendars)
        return (f'<ServiceJourney id="{key}"><validityConditions>{refs}</validityConditions><DepartureTime>{clock}</DepartureTime>'
                f'<ServiceJourneyPatternRef ref="{jp}"/></ServiceJourney>')

    xml = (
        '<P><dataObjects><CompositeFrame><frames><ServiceFrame><lines><Line id="l"><TransportMode>bus</TransportMode><PublicCode>3</PublicCode></Line></lines>'
        '<routes><Route id="r"><LineRef ref="l"/></Route></routes><stopAssignments>'
        + "".join(f'<PassengerStopAssignment id="a{n}"><ScheduledStopPointRef ref="s{n}"/><QuayRef ref="NL:CHB:Quay:9990000{n}"/></PassengerStopAssignment>' for n in (1, 2, 3))
        + f'</stopAssignments><journeyPatterns>{pattern("usual", 1, 2, 3)}{pattern("skips", 2, 3)}</journeyPatterns><vehicleJourneys>'
        + journey("j1", "usual", "09:00:00", "off") + journey("j2", "skips", "09:00:00", "on") + journey("j3", "skips", "10:00:00", "on", "off")
        + f'</vehicleJourneys><calendars>{calendar("on", "1111111", "true")}{calendar("off", "1110000", "false")}</calendars></ServiceFrame></frames></CompositeFrame></dataObjects></P>'
    )
    path = tmp_path / "t.gz"
    path.write_bytes(gz(xml))
    usual, found = timetable.read_timetable(path, None, {"99900001", "99900002"}, TUE)
    assert found["99900001"] == [] and "99900001" not in usual  # closed: no times and no lines
    assert [(row[0], row[4]) for row in found["99900002"]] == [(540, 0b1111111), (600, 0b1111000)]


# ---------------------------------------------------------------------- in the sensors
async def test_tomorrow_in_the_same_list(hass, plan, freezer):
    freezer.move_to(night())
    plan([row("05:53"), row("06:23", "34", "Voorbeeldstad")])
    e = entry([{"tpc_codes": [CODE], "name": "K"}])
    await setup(hass, e)
    state = hass.states.get("sensor.ovapi_k_departures")
    assert state.state == "05:53 (Line 74, timetable)" and state.attributes["stale"] is False
    first = state.attributes["departures"][0]
    assert (first["status"], first["live"], first["date"], first["time"]) == ("TIMETABLE", False, "2026-10-22", "05:53")
    assert (first["delay_min"], first["transport_type"], first["summary"]) == (0, "bus", "74 → Station Centraal")
    assert state.attributes["live_count"] == 0
    following = hass.states.get("sensor.ovapi_k_next_departure")
    assert following.state == "2026-10-22T03:53:00+00:00" and following.attributes["status"] == "TIMETABLE"
    assert hass.states.get("sensor.ovapi_k").state == "05:53 (Line 74, timetable)"
    assert coordinator(e).known_lines() == []  # what OVapi has: nothing
    answer = await hass.services.async_call(
        DOMAIN, "get_departures", {"entity_id": "all"}, blocking=True, return_response=True
    )
    assert [(d["date"], d["time"], d["status"]) for d in answer["departures"]] == [
        ("2026-10-22", "05:53", "TIMETABLE"), ("2026-10-22", "06:23", "TIMETABLE"),
    ]
    assert "volgens de dienstregeling gaat lijn 74 naar station centraal morgen om 05:53" in (
        await assist.async_answer(hass, language="nl")
    ).casefold()


async def test_never_next_to_real_departures(hass, plan, freezer):
    plan([row("05:53"), row("14:10"), row("16:00")], passes(CODE))  # OVapi: 14:07 and 14:20
    e = entry([{"tpc_codes": [CODE], "name": "K"}])
    await setup(hass, e)
    c = coordinator(e)
    assert times(c.view()) == [("21", "14:07", "74", "DRIVING"), ("21", "14:20", "34", "PLANNED")]
    freezer.move_to("2026-10-21 14:30:00+02:00")  # both gone, the answer is half an hour old
    assert times(c.view())[:2] == [("21", "16:00", "74", "TIMETABLE"), ("22", "05:53", "74", "TIMETABLE")]


async def test_a_cancelled_last_bus_does_not_come_back(hass, plan, freezer):
    freezer.move_to(night("21:30"))
    last = {"j9": {"LinePublicNumber": "74", "DestinationName50": "Station Centraal", "TripStopStatus": "CANCEL",
                   "TargetDepartureTime": "2026-10-21T23:10:00", "ExpectedDepartureTime": "2026-10-21T23:10:00"}}
    answer = {CODE: {"Stop": {"TimingPointName": "K"}, "Passes": last}}
    plan([row("22:10"), row("23:10"), row("05:53")], answer)
    e = entry([{"tpc_codes": [CODE], "name": "K"}])
    await setup(hass, e)
    c = coordinator(e)
    assert times(c.view())[0] == ("22", "05:53", "74", "TIMETABLE")  # nor 22:10, which OVapi would have known
    assert [d["planned"] for d in c.cancelled()] == ["23:10"]


async def test_a_planned_time_stays_until_the_bus_leaves(hass, plan, freezer):
    freezer.move_to(night("20:00"))
    plan([row("22:30"), row("23:50"), row("05:53")], passes(CODE))
    e = entry([{"tpc_codes": [CODE], "name": "K"}], stale_hours=1)
    await setup(hass, e)
    c = coordinator(e)
    freezer.move_to(night("22:00"))
    assert not c.is_stale() and not c.needs_refresh() and times(c.view())[0] == ("21", "22:30", "74", "TIMETABLE")
    freezer.move_to(night("22:29"))  # also in the last minutes
    assert times(c.view())[0] == ("21", "22:30", "74", "TIMETABLE")
    freezer.move_to(night("22:31"))
    assert times(c.view())[0] == ("21", "23:50", "74", "TIMETABLE")
    freezer.move_to("2026-10-22 00:30:00+02:00")
    assert not c.is_stale() and not c.needs_refresh() and times(c.view())[0] == ("22", "05:53", "74", "TIMETABLE")
    freezer.move_to("2026-10-22 05:10:00+02:00")
    assert not c.is_stale() and times(c.view())[0] == ("22", "05:53", "74", "TIMETABLE")


async def test_an_empty_answer_leaves_the_planned_times(hass, plan, freezer, entity_registry_enabled_by_default):
    """OVapi does not have a bus until shortly before it leaves, and sometimes not at all."""
    plan([row("14:48", "150"), row("16:48", "150")])  # 14:00, with an answer without departures
    e = entry([{"tpc_codes": [CODE], "name": "K"}], line_sensors=True, live_only=True)
    await setup(hass, e)
    c = coordinator(e)
    assert c.data is not None and c.ovapi_view() == []
    assert times(c.view())[:2] == [("21", "14:48", "150", "TIMETABLE"), ("21", "16:48", "150", "TIMETABLE")]
    assert hass.states.get("sensor.ovapi_k_next_departure").state == "2026-10-21T12:48:00+00:00"
    assert hass.states.get("sensor.ovapi_k_line_150").state == "2026-10-21T12:48:00+00:00"
    count = hass.states.get("sensor.ovapi_k_fetched_departures")
    assert count.state == "0"  # OVapi has nothing
    left = hass.states.get("sensor.ovapi_k_departures_remaining_today")
    assert (left.state, left.attributes["timetable"], left.attributes["ovapi"]) == ("2", 2, 0)


async def test_old_departures_make_way_for_the_timetable(hass, plan, freezer):
    freezer.move_to(night("20:00"))
    late = {
        f"j{n}": {"LinePublicNumber": "74", "DestinationName50": "Station Centraal", "TripStopStatus": status,
                  "TargetDepartureTime": f"2026-10-21T{at}:00", "ExpectedDepartureTime": f"2026-10-21T{at}:00"}
        for n, (at, status) in enumerate([("21:20", "DRIVING"), ("21:40", "CANCEL"), ("22:00", "PLANNED")])
    }
    usual = plan([row("21:20"), row("21:40"), row("22:00")], {CODE: {"Stop": {"TimingPointName": "K"}, "Passes": late}})
    e = entry([{"tpc_codes": [CODE], "name": "K"}], stale_hours=1)
    await setup(hass, e)
    c = coordinator(e)
    assert times(c.view())[0] == ("21", "21:20", "74", "DRIVING")
    freezer.move_to(night("21:10"))  # nobody knows whether that bus still drives; the cancelled one does not come back
    assert not c.is_stale()
    assert times(c.view())[:2] == [("21", "21:20", "74", "TIMETABLE"), ("21", "22:00", "74", "TIMETABLE")]
    assert times(c.line_view("74"))[0] == ("21", "21:20", "74", "TIMETABLE")
    usual._data["operators"]["ARR"]["areas"]["A"]["times"] = {}
    usual._notify()
    assert c.is_stale() and c.line_view("74") == []  # without a timetable: ask for a refresh, as before


async def test_the_filters_and_live_only_count_here_too(hass, plan, freezer):
    freezer.move_to(night())
    plan([row("05:53"), row("06:23", "34", "Voorbeeldstad"), row("07:00", "34", "Noord")])
    e = entry([{"tpc_codes": [CODE], "name": "K", "lines": ["34"], "destinations": ["noord"]}])
    await setup(hass, e)
    assert times(coordinator(e).view())[0] == ("22", "07:00", "34", "TIMETABLE")
    e2 = coordinator(e)
    hass.config_entries.async_update_entry(e, options={"live_only": True})
    assert e2.state_view() == e2.view() != []  # nothing is live: the timetable counts
    await hass.async_block_till_done()  # the entry reloads


async def test_further_away_shows_the_date(hass, plan, freezer):
    freezer.move_to(night())
    plan([row("09:00", days=SUNDAYS)])
    await setup(hass, entry([{"tpc_codes": [CODE], "name": "K"}]))
    assert hass.states.get("sensor.ovapi_k_departures").state == "25/10 09:00 (Line 74, timetable)"
    assert "op 25-10 om 09:00" in await assist.async_answer(hass, language="nl")


async def test_when_a_file_is_read_again(hass, plan, freezer):
    freezer.move_to(night())
    usual = plan([row("05:53")])
    usual._asked = {CODE}
    area = usual._data["operators"]["ARR"]["areas"]["A"]
    assert not usual._unread({CODE})
    del area["times"]  # made by an earlier version, or a stop added later
    assert usual._unread({CODE})
    usual._asked = set()
    assert not usual._unread({CODE})  # searching needs no times
    usual._asked, area["times"], area["from"] = {CODE}, {CODE: []}, "2026-08-25"
    assert usual._unread({CODE})  # the days run out
    area["from"] = TUE.isoformat()
    assert not usual._unread({CODE})
    del area["towns"]  # made by an earlier version: the times stay in use until the file was read again
    assert usual._unread({CODE}) and usual.known([CODE])
    area["file"], area["read"] = "NeTEx_ARR_A_20261213_20261213_1.xml.gz", usual_lines.time.time()
    assert usual_lines._is_newer_file(area, "NeTEx_ARR_A_20261220_20261227_1.xml.gz")  # another timetable
    assert not usual_lines._is_newer_file(area, "NeTEx_ARR_A_20261214_20261213_2.xml.gz")  # the same one again


def lines(hass):
    return {
        line: (s.state[:16], s.attributes["status"]) if (s := hass.states.get(f"sensor.ovapi_k_line_{line}")) else None
        for line in ("74", "34", "n7")
    }


async def test_a_line_that_is_done_goes_to_the_next_day(hass, plan, freezer):
    plan([row("05:53"), row("06:23", "34", "Voorbeeldstad"), row("17:00", "34", "Voorbeeldstad"), row("24:40", "N7")], passes(CODE))
    e = entry([{"tpc_codes": [CODE], "name": "K"}], line_sensors=True)
    await setup(hass, e)
    assert lines(hass) == {
        "74": ("2026-10-21T12:07", "DRIVING"), "34": ("2026-10-21T12:20", "PLANNED"),
        "n7": ("2026-10-21T22:40", "TIMETABLE"),  # OVapi did not mention the night bus
    }
    freezer.move_to("2026-10-21 14:10:00+02:00")  # 74 is done, 34 still comes
    c = coordinator(e)
    c.async_update_listeners()
    await hass.async_block_till_done()
    assert lines(hass)["74"] == ("2026-10-22T03:53", "TIMETABLE") and lines(hass)["34"] == ("2026-10-21T12:20", "PLANNED")
    assert hass.states.get("sensor.ovapi_k_line_74").attributes["date"] == "2026-10-22"
    assert times(c.view()) == [("21", "14:20", "34", "PLANNED")]  # the list of the stop does not mix


async def test_a_line_shows_the_planned_bus_ovapi_did_not_list(hass, plan, freezer):
    plan([row("14:40"), row("16:00")], passes(CODE))  # answer of 14:00: line 74 at 14:07 only
    e = entry([{"tpc_codes": [CODE], "name": "K"}], line_sensors=True)
    await setup(hass, e)
    c = coordinator(e)
    freezer.move_to("2026-10-21 14:30:00+02:00")
    assert times(c.line_view("74"))[0] == ("21", "14:40", "74", "TIMETABLE")
    freezer.move_to("2026-10-21 14:41:00+02:00")
    assert times(c.line_view("74"))[0] == ("21", "16:00", "74", "TIMETABLE")


async def test_at_night_right_after_a_restart(hass, plan, freezer, aioclient_mock):
    freezer.move_to(night())
    plan([row("05:53"), row("06:23", "34", "Noord")])
    aioclient_mock.clear_requests()
    aioclient_mock.get(re.compile(r"https?://.*"), status=503)  # nothing answers, so there is no data
    e = entry([{"tpc_codes": [CODE], "name": "K", "destinations": ["centraal"]}], line_sensors=True)
    await setup(hass, e)
    c = coordinator(e)
    c.last_update_success = True  # not asked yet, as after a restart
    c.async_update_listeners()
    await hass.async_block_till_done()
    assert c.data is None and lines(hass) == {"74": ("2026-10-22T03:53", "TIMETABLE"), "34": None, "n7": None}
    assert hass.states.get("sensor.ovapi_k_departures").state == "05:53 (Line 74, timetable)" and not c.needs_refresh()
    freezer.move_to("2026-10-22 05:10:00+02:00")
    c.async_update_listeners()
    assert hass.states.get("sensor.ovapi_k_departures").state == "05:53 (Line 74, timetable)" and not c.needs_refresh()


# ---------------------------------------------------------------------- the whole day
def schedule(hass):
    return hass.states.get("sensor.ovapi_k_schedule")


async def test_the_schedule_of_the_whole_day(hass, plan, freezer):
    freezer.move_to(night("14:00"))
    usual = plan([row("05:53"), row("24:40", "N7"), row("09:00", "34", "Noord"), row("10:00", days=SUNDAYS)], passes(CODE))
    e = entry([{"tpc_codes": [CODE], "name": "K"}])
    await setup(hass, e)
    st = schedule(hass)
    assert st.state == "05:53–00:40" and st.name.endswith("Schedule")
    assert (st.attributes["date"], st.attributes["count"], st.attributes["lines"]) == ("2026-10-21", 3, ["34", "74", "N7"])
    first, *_, last = st.attributes["departures"]
    live = hass.states.get("sensor.ovapi_k_departures").attributes["departures"][0]
    assert set(first) < set(live) and "minutes_until" not in first  # the same fields, only not what changes every minute
    assert (first["time"], first["status"], first["live"]) == ("05:53", "TIMETABLE", False)  # also what has left
    assert (last["date"], last["time"], last["summary"]) == ("2026-10-22", "00:40", "N7 → Station Centraal")

    c = coordinator(e)
    freezer.move_to("2026-10-22 03:59:00+02:00")  # the night bus still belongs to this day
    c.async_update_listeners()
    assert schedule(hass) is st  # nothing written
    freezer.move_to("2026-10-22 04:01:00+02:00")
    c.async_update_listeners()
    assert schedule(hass).attributes["date"] == "2026-10-22"

    usual._data["operators"]["ARR"]["areas"]["A"]["times"][CODE] = [row("08:00", days=SUNDAYS)]
    usual._notify()  # a new timetable, with service on Sunday only
    assert (schedule(hass).state, schedule(hass).attributes["date"]) == ("08:00–08:00", "2026-10-25")
    usual._data["operators"]["ARR"]["areas"]["A"]["times"][CODE] = [row("08:00", days=1)]
    usual._notify()
    assert schedule(hass).state == "unknown" and schedule(hass).attributes["departures"] == []  # nobody says why


async def test_the_schedule_follows_the_filters_and_can_be_unknown(hass, plan, freezer):
    freezer.move_to(night("14:00"))
    usual = plan([row("05:53"), row("09:00", "34", "Noord")], passes(CODE))
    e = entry([{"tpc_codes": [CODE], "name": "K", "lines": ["34"]}])
    await setup(hass, e)
    assert schedule(hass).attributes["lines"] == ["34"]
    del usual._data["operators"]["ARR"]["areas"]["A"]["times"]
    usual._notify()
    assert schedule(hass).state == "unknown" and schedule(hass).attributes["count"] == 0



def say(c, *messages):
    """Give the stop these messages of the operator: text, end, text, end, …"""
    ends = [datetime.fromisoformat(end).timestamp() if end else 0 for end in messages[1::2]]
    c.api.alerts._data = {"alerts": [
        {"id": str(n), "quays": [CODE], "periods": [[1, end]], "texts": {"nl": text}}
        for n, (text, end) in enumerate(zip(messages[::2], ends, strict=True))
    ], "told": {}}


def schedule_state(hass):
    for state in hass.states.async_all("sensor"):
        if state.entity_id.endswith("_schedule"):
            return state.state


@pytest.mark.parametrize("messages,shown", [
    (("Halte vervallen t/m 26 februari.", "2027-02-26T16:00+01:00", "Halte vervallen t/m 1 april.", "2027-04-01T16:00+02:00"), "Closed until 1 Apr"),
    (("Halte vervalt tot nader bericht; vervangende halte Plein.", "2026-12-25T02:00+01:00"), "Closed"),
    (("Deze halte vervalt tijdelijk", ""), "Closed"),
    (("Deze halte vervalt tijdelijk", "2027-01-04T02:30+01:00"), "Closed until 3 Jan"),  # the end of that service day
    (("Halte vervallen", "2027-12-10T16:00+01:00"), "Closed until 10 Dec 2027"),
    (("Halte vervallen", "2037-12-10T16:00+01:00"), "Closed"),
    (("Lijn 95 stopt niet bij deze halte i.v.m. werkzaamheden.", "2027-01-23T05:00+01:00"), "Closed until 23 Jan"),
    (("Bus 18 stopt hier niet. Oorzaak: Route versperd.", ""), "Closed"),
    (("In de kerstvakantie geldt een aangepaste dienstregeling.", "2027-01-03T23:59+01:00"), "unknown"),
])
async def test_a_closed_stop_says_so(hass, plan, freezer, messages, shown):
    plan([], {CODE: {"Stop": {"TimingPointName": "K"}, "Passes": {}}})
    e = entry([{"tpc_codes": [CODE], "name": "K", "lat": 52.08, "lon": 4.25}])
    await setup(hass, e)
    c = coordinator(e)
    say(c, *messages)
    c.async_update_listeners()
    assert hass.states.get("sensor.ovapi_k").state == shown
    assert hass.states.get("sensor.ovapi_k").attributes["status"] == ("no_info" if shown == "unknown" else "closed")


async def test_a_message_does_not_close_a_stop_where_something_stops(hass, plan, freezer):
    plan([row("14:48", "150")], passes(CODE))
    e = entry([{"tpc_codes": [CODE], "name": "K", "lat": 52.08, "lon": 4.25}])
    await setup(hass, e)
    c = coordinator(e)
    say(c, "Lijn 562: halte vervallen t/m 24 december", "2026-12-24T23:59+01:00")
    c.async_update_listeners()
    assert hass.states.get("sensor.ovapi_k").attributes["status"] == "live"


@pytest.mark.parametrize("answer", [
    {"status": 503}, {"status": 429}, {"exc": TimeoutError()}, {"text": "<html>"}, {"json": {}}, {"json": {CODE: {"Passes": {}}}},
])
async def test_a_problem_at_ovapi_does_not_change_the_markers(hass, aioclient_mock, freezer, answer):
    """Two stops without a timetable, so there is nothing else to go by."""
    other = "99900422"
    url = re.compile(r"https://v0\.ovapi\.nl/tpc/.*")
    aioclient_mock.get(url, json={**passes(CODE), **passes(other)})
    stops = [{"tpc_codes": [code], "name": name, "lat": 52.08, "lon": 4.25} for code, name in ((CODE, "K"), (other, "L"))]
    e = entry(stops, stale_hours=1)
    await setup(hass, e)
    both = list(e.runtime_data.coordinators.values())

    def markers():
        for c in both:
            c.async_update_listeners()
        return [hass.states.get(f"sensor.ovapi_{name}").attributes["status"] for name in "kl"]

    assert markers() == ["live", "live"]
    aioclient_mock.clear_requests()
    aioclient_mock.get(url, **answer)
    for clock in ("16:30", "17:00", "18:30"):  # what was known has left; the last time the answer is old too
        freezer.move_to(f"2026-10-21 {clock}:00+02:00")
        if clock != "18:30":
            for c in both:
                await c.async_refresh()
        assert markers() == ["timetable", "timetable"], clock
    assert hass.states.get("sensor.ovapi_k").state == ("Refresh data" if "json" in answer else "unknown")


async def test_one_stop_with_a_problem_does_show_it(hass, aioclient_mock, freezer):
    aioclient_mock.get(re.compile(r"https://v0\.ovapi\.nl/tpc/.*"), json=passes(CODE))
    e = entry([{"tpc_codes": [CODE], "name": "K", "lat": 52.08, "lon": 4.25}], stale_hours=1)
    await setup(hass, e)
    freezer.move_to("2026-10-21 18:30:00+02:00")  # OVapi is fine, this stop just was not refreshed
    c = coordinator(e)
    c.async_update_listeners()
    assert hass.states.get("sensor.ovapi_k").state == "Refresh data"
    assert hass.states.get("sensor.ovapi_k").attributes["status"] == "no_info"


async def test_the_marker_on_the_map(hass, plan, freezer, monkeypatch):
    usual = plan([row("14:48", "150")], passes(CODE))
    e = entry([{"tpc_codes": [CODE], "name": "K", "lat": 52.08, "lon": 4.25}])
    await setup(hass, e)
    c = coordinator(e)

    def marker():
        c.async_update_listeners()
        state = hass.states.get("sensor.ovapi_k")
        assert state.attributes["entity_picture"].split("?")[0].endswith(f"/stop_{state.attributes['status']}.png")
        return state.attributes["status"]

    assert marker() == "live"
    freezer.move_to("2026-10-21 14:12:00+02:00")  # only the planned 14:20 is left
    assert marker() == "timetable"
    freezer.move_to("2026-10-21 14:30:00+02:00")
    assert marker() == "timetable"
    area = usual._data["operators"]["ARR"]["areas"]["A"]
    area["times"][CODE] = []
    usual._notify()
    # nothing in the timetable and no message that says why: unknown, and the colour does not change at once
    assert marker() == "timetable" and not c.needs_refresh() and hass.states.get("sensor.ovapi_k").state == "unknown"
    monkeypatch.setattr(coord_mod, "KEEP_MARKER_S", 0)
    assert marker() == "no_info" and hass.states.get("sensor.ovapi_k_departures").state == "unknown"
    say(c, "Halte vervallen t/m 1 april 2027 16:00.", "2027-04-01T16:00:00+02:00")
    assert marker() == "closed" and not c.needs_refresh()
    freezer.move_to("2026-10-21 20:30:00+02:00")  # with old data too
    assert marker() == "closed" and hass.states.get("sensor.ovapi_k_departures").state == "Closed until 1 Apr"
    assert hass.states.get("sensor.ovapi_k").state == schedule_state(hass) == "Closed until 1 Apr"
    del area["times"]  # nothing is known: no reason to call it closed
    usual._notify()
    assert marker() == "no_info" and hass.states.get("sensor.ovapi_k_departures").state == "Refresh data"


async def test_how_many_still_come_today(hass, plan, freezer, entity_registry_enabled_by_default):
    freezer.move_to("2026-10-21 15:33:00+02:00")
    clocks = ["09:48", "11:48", "14:48", "16:48", "18:48", "20:48", "24:48"]
    bus = {
        f"j{n}": {"LinePublicNumber": "150", "DestinationName50": "Z", "TripStopStatus": status,
                  "TargetDepartureTime": f"2026-10-21T{at}:00", "ExpectedDepartureTime": f"2026-10-21T{late}:00"}
        for n, (at, late, status) in enumerate([("16:50", "16:55", "DRIVING"), ("18:48", "18:48", "CANCEL")])
    }
    usual = plan([row(at, "150") for at in clocks], {CODE: {"Stop": {"TimingPointName": "K"}, "Passes": bus}})
    e = entry([{"tpc_codes": [CODE], "name": "K"}], stale_hours=1)
    await setup(hass, e)
    c = coordinator(e)
    # 16:48 is the 16:50 of OVapi, 18:48 is cancelled; 20:48 and the night bus are left
    assert c.remaining_today() == {"ovapi": 1, "timetable": 2, "total_today": 7}
    assert hass.states.get("sensor.ovapi_k_departures_remaining_today").state == "3"
    assert hass.states.get("sensor.ovapi_k_fetched_departures").state == "1"
    freezer.move_to("2026-10-21 16:52:00+02:00")  # late: still to come; the data is old, so the timetable decides
    assert c.remaining_today() == {"ovapi": 0, "timetable": 2, "total_today": 7}
    freezer.move_to("2026-10-22 00:30:00+02:00")
    assert c.remaining_today()["timetable"] == 1  # the night bus belongs to this day
    freezer.move_to("2026-10-22 00:50:00+02:00")
    assert c.remaining_today()["timetable"] == 0
    freezer.move_to("2026-10-22 04:30:00+02:00")
    assert c.remaining_today()["timetable"] == 7
    del usual._data["operators"]["ARR"]["areas"]["A"]["times"]
    usual._notify()
    assert c.remaining_today() is None  # neither is known
