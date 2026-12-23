"""The lines that normally serve a stop, from the timetables of the operators."""
import gzip
import json
from datetime import date, datetime, timedelta

import pytest
from homeassistant.util import dt as dt_util

from custom_components.ovapi_bus_departures import timetable, usual_lines

from .chb_data import gz, links_xml, listing_html
from .test_flow import (  # noqa: F401
    HOME,
    MAIN,
    OTHER,
    _tz,
    configure,
    entry,
    install,
    more,
    ready,
    setup,
)

QUAY, BACK = "99900411", "99900412"
FOLDER = "https://data.ndovloket.nl/netex/arr/"


def files_in_use(usual) -> list[str]:
    assert usual.info()[0]["in_use"] == 1 and "ARR" not in str(usual.info())  # the diagnostics do not tell the region
    return [a["file"] for a in usual._data["operators"]["ARR"]["areas"].values() if a["lines"] is not None]
FILE = "NeTEx_ARR_NL_20261213_20261213_1403.xml.gz"


def netex(prefix: str = "", daily: str = "1" * 28) -> bytes:
    """Line 74 (bus, all day), 8 (tram), X1 (once in four weeks) and a train, from QUAY to BACK to the end."""
    def stop(n, quay):
        return (
            f'<PassengerStopAssignment id="psa{n}"><ScheduledStopPointRef ref="s{n}"/>'
            f'<QuayRef version="any" ref="NL:CHB:Quay:{quay}"/></PassengerStopAssignment>'
        )

    def line(n, number, mode):
        return f'<Line id="l{n}"><Name>x</Name><TransportMode>{mode}</TransportMode><PublicCode>{number}</PublicCode></Line>'

    def pattern(n, display, *stops):
        points = "".join(
            f'<StopPointInJourneyPattern id="p{n}-{i}"><ScheduledStopPointRef ref="{s}"/>{extra}</StopPointInJourneyPattern>'
            for i, (s, extra) in enumerate(stops)
        )
        return (
            f'<ServiceJourneyPattern id="jp{n}"><RouteRef ref="r{n}"/><DestinationDisplayRef ref="{display}"/>'
            f"<pointsInSequence>{points}</pointsInSequence></ServiceJourneyPattern>"
        )

    def journeys(n, count, calendar="c1"):
        condition = f'<validityConditions><AvailabilityConditionRef ref="{calendar}"/></validityConditions>' if calendar else ""
        return "".join(
            f'<ServiceJourney id="j{n}-{i}">{condition}<ServiceJourneyPatternRef version="1" ref="jp{n}"/></ServiceJourney>'
            for i in range(count)
        )

    once = "1" + "0" * 27
    xml = (
        "<PublicationDelivery{ns}><dataObjects><CompositeFrame><frames>"
        "<TimetableFrame><vehicleJourneys>"
        + journeys(1, 300) + journeys(2, 40) + journeys(3, 1, "c2") + journeys(4, 50) + journeys(5, 10, None)
        + '<DeadRun id="d"><x/></DeadRun></vehicleJourneys></TimetableFrame>'
        "<ServiceFrame><lines>"
        + line(1, "74", "bus") + line(2, "8", "tram") + line(3, "X1", "bus") + line(4, "RS1", "rail") + line(5, "9", "water")
        + "</lines><routes>" + "".join(f'<Route id="r{n}"><LineRef ref="l{n}"/></Route>' for n in range(1, 6)) + "</routes>"
        '<destinationDisplays><DestinationDisplay id="north"><Name>Noordstad</Name></DestinationDisplay>'
        '<DestinationDisplay id="via"><FrontText>Via &amp; West</FrontText></DestinationDisplay></destinationDisplays>'
        "<stopAssignments>" + stop(1, QUAY) + stop(2, BACK) + stop(3, "99900777") + "</stopAssignments><journeyPatterns>"
        + pattern(1, "north", ("s1", ""), ("s2", ""), ("s3", ""))
        + pattern(2, "north", ("s1", '<DestinationDisplayRef ref="via"/>'), ("s2", "<ForBoarding>false</ForBoarding>"), ("s3", ""))
        + pattern(3, "north", ("s1", ""), ("s3", "")) + pattern(4, "north", ("s1", ""), ("s3", ""))
        + pattern(5, "gone", ("s2", ""), ("s3", ""))
        + "</journeyPatterns></ServiceFrame><ServiceCalendarFrame>"
        f'<AvailabilityCondition id="c1"><ValidDayBits>{daily}</ValidDayBits></AvailabilityCondition>'
        f'<AvailabilityCondition id="c2"><ValidDayBits>{once}</ValidDayBits></AvailabilityCondition>'
        "</ServiceCalendarFrame></frames></CompositeFrame></dataObjects></PublicationDelivery>"
    )
    name = f":{prefix}" if prefix else ""
    text = xml.replace("{ns}", f' xmlns{name}="http://www.netex.org.uk/netex"', 1)
    if prefix:
        text = text.replace("</", "\0").replace("<", f"<{prefix}:").replace("\0", f"</{prefix}:")
    return gz(text)


# ---------------------------------------------------------------------- reading
@pytest.mark.parametrize("prefix", ["", "ns1"])
@pytest.mark.parametrize("chunk", [97, 1 << 18])
def test_lines_and_destinations_per_stop(tmp_path, monkeypatch, prefix, chunk):
    monkeypatch.setattr(timetable, "CHUNK", chunk)  # also with journeys cut in pieces
    path = tmp_path / "t.gz"
    path.write_bytes(netex(prefix))
    seen = []
    found = timetable.parse_timetable(path, seen.append)
    assert found == {
        QUAY: [["74", "bus", "Noordstad"], ["8", "tram", "Via & West"]],  # not X1 (rare) and RS1 (train)
        BACK: [["74", "bus", "Noordstad"], ["9", "boat", ""]],  # nobody boards line 8 here
    }  # and nothing for the last stop
    assert seen[-1] == 1.0 and seen == sorted(seen)
    assert timetable.quays_in(path) == {QUAY, BACK, "99900777"}


def test_a_gzip_bomb_is_refused(tmp_path, monkeypatch):
    path = tmp_path / "t.gz"
    path.write_bytes(netex())
    monkeypatch.setattr(timetable, "MAX_TIMETABLE_BYTES", 1000)
    with pytest.raises(ValueError, match="more than expected"):
        timetable.quays_in(path)


def test_the_file_that_applies_today():
    names = [
        "NeTEx_CXX_GOOI_20261202_2026-12-13_202700012_9.3.0.xml.gz",
        "NeTEx_CXX_GOOI_20261219_2026-12-20_202700021_9.3.0.xml.gz",
        "NeTEx_CXX_GOOI_20261222_2026-12-27_202700022_9.3.0.xml.gz",  # not yet
        "NeTEx_CXX_HLM-IJM_20261202_2026-12-13_202700015_9.3.0.xml.gz",
        "NeTEx_CXX_vehicles_20261220_2027002.xml.gz",
        "NeTEx_GVB_GVB_20261216T171700_20261221_prod_prodexpl.xml.gz",
        "NeTEx_QBUZZ_NEW_20261218_20270104.xml.gz",  # only a future one
        "NeTEx_QBUZZ_NEW_20261218_20270201.xml.gz",
    ]
    html = "".join(f'<a href="{n}">{n}</a>' for n in names)
    found = timetable.current_files(html, FOLDER, date(2026, 12, 22))
    assert {area: name for area, (name, _url) in found.items()} == {
        "CXX_GOOI": names[1], "CXX_HLM-IJM": names[3], "GVB_GVB": names[5], "QBUZZ_NEW": names[6],
    }
    assert found["GVB_GVB"][1] == FOLDER + names[5]
    assert timetable.current_files(html, FOLDER, date(2026, 12, 27))["CXX_GOOI"][0] == names[2]


def test_operators_of_a_stop(tmp_path):
    path = tmp_path / "p.gz"
    path.write_bytes(gz(links_xml()))
    links = timetable.parse_links(path, {QUAY, BACK, "99900451", "123"})
    assert links == {
        QUAY: [(QUAY, "ARR"), (QUAY, "QBZ")], BACK: [(BACK, "ARR")],
        "99900451": [(QUAY, "QBZ")],  # a TPC code that is no quay
        "123": [],
    }


# ---------------------------------------------------------------------- in Home Assistant
@pytest.fixture
def ndov(aioclient_mock):
    """NDOV Loket with a timetable for one of the two operators."""
    def use(file=FILE, content=None):
        aioclient_mock.get("https://data.ndovloket.nl/haltes/", text=listing_html())
        aioclient_mock.get(
            "https://data.ndovloket.nl/haltes/PassengerStopAssignmentExportCHB_2026-10-22.xml.gz", content=gz(links_xml())
        )
        aioclient_mock.get(FOLDER, text=f'<a href="{file}">x</a>')
        aioclient_mock.get(FOLDER + file, content=content or netex())
        aioclient_mock.get("https://data.ndovloket.nl/netex/qbz/", status=404)

    return use


def gets(mock, text):
    return sum(text in str(call[1]) for call in mock.mock_calls)


async def test_fetched_once_and_kept(hass, ready, ndov, aioclient_mock):  # noqa: F811
    ndov()
    usual, seen = ready.usual, []
    assert usual.known([QUAY]) == []
    await usual.async_update([f"NL:Q:{QUAY}"], seen.append)
    assert [x["line"] for x in usual.known([QUAY])] == ["74", "8"] and seen[-1] == 1.0
    assert [x["line"] for x in usual.known(["99900451"])] == []  # not asked about yet
    assert not usual._work.exists() and files_in_use(usual) == [FILE]
    await usual.async_update([BACK])  # another stop in the same file: only looked up in the table on disk
    assert [x["line"] for x in usual.known([BACK])] == ["74", "9"]
    assert gets(aioclient_mock, FILE) == 1 and gets(aioclient_mock, "PassengerStop") == 1

    again = usual_lines.UsualLines(hass, ready)  # after a restart
    await again._async_load()
    assert [x["line"] for x in again.known([QUAY])] == ["74", "8"] and not again._due({QUAY})


async def test_a_newer_file_after_a_week(hass, ready, ndov, aioclient_mock):  # noqa: F811
    ndov()
    await ready.usual.async_update([QUAY])
    for operator in ready.usual._data["operators"].values():
        operator["checked"] -= usual_lines.CHECK_S + 1
        for area in operator["areas"].values():
            area["read"] -= usual_lines.MAX_AGE_S + 1
    aioclient_mock.clear_requests()
    newer = FILE.replace("1403", "1404")
    ndov(newer, netex().replace(b"", b""))
    assert ready.usual._due({QUAY})
    await ready.usual.async_update([QUAY])
    assert files_in_use(ready.usual) == [newer] and gets(aioclient_mock, newer) == 1


def test_the_next_timetable_that_was_announced():
    html = "".join(f'<a href="NeTEx_CXX_ANF_20261220_{d}_2027_9.3.0.xml.gz">x</a>' for d in ("2026-12-21", "2027-01-17", "2027-01-04"))
    assert timetable.next_start(html, date(2026, 12, 23)) == "2027-01-04"
    assert timetable.next_start(html, date(2027, 1, 17)) == "" == timetable.next_start("", date(2027, 1, 17))


def test_is_a_departure_in_the_timetable():
    parts = [("2026-10-20", [[600, "74", "bus", "X", 0b10], [1480, "N7", "bus", "X", 0b10]])]  # 10:00 and 24:40 on the 21st
    tz = dt_util.get_time_zone("Europe/Amsterdam")

    def planned(line, *at):
        return timetable.is_planned(parts, line, datetime(2026, 10, *at, tzinfo=tz))

    assert planned("74", 21, 10, 0) and planned("74", 21, 10, 2) and planned("N7", 22, 0, 40)
    assert not planned("74", 21, 10, 5) and not planned("8", 21, 10, 0) and not planned("74", 22, 10, 0)


async def test_when_is_a_new_timetable_looked_for(hass, ready, ndov, monkeypatch):  # noqa: F811
    ndov()
    usual = ready.usual
    await usual.async_update([QUAY])
    operators = usual._data["operators"]
    assert not usual._due({QUAY})
    operators["ARR"]["next"] = date.today().isoformat()  # an announced one starts today
    assert usual._due({QUAY})
    operators["ARR"]["next"] = "2999-01-01"
    assert not usual._due({QUAY})

    monkeypatch.setattr(usual, "_times", lambda codes: [(date.today().isoformat(), [[600, "74", "bus", "X", 1]])])
    ten = dt_util.now().replace(hour=10, minute=0, second=0, microsecond=0)
    usual.async_compare([QUAY], [{"line": "74", "planned": ten}])
    assert not usual._changed
    usual.async_compare([QUAY], [{"line": "74", "planned": ten + timedelta(minutes=30)}])
    assert "ARR" in usual._changed and not usual._due({QUAY})  # looked a moment ago
    for operator in operators.values():
        operator["checked"] -= usual_lines.CHANGED_S + 1
    assert usual._due({QUAY})
    await usual.async_update([QUAY])
    assert not usual._changed and not usual._due({QUAY})


async def test_one_bad_file_does_not_stop_the_others(hass, ready, ndov, aioclient_mock, caplog):  # noqa: F811
    bad = FILE.replace("ARR_NL", "ARR_BAD")
    assert bad != FILE
    aioclient_mock.get(FOLDER, text=f'<a href="{bad}">x</a><a href="{FILE}">x</a>')
    aioclient_mock.get(FOLDER + bad, content=b"no gzip")
    ndov()
    seen = []
    ready.usual._listeners.add(lambda: seen.append(1))
    await ready.usual.async_update([QUAY])
    assert [x["line"] for x in ready.usual.known([QUAY])] == ["74", "8"] and seen
    assert bad in caplog.text and "trying again in 6 hours" in caplog.text
    assert ready.usual._data["operators"]["ARR"]["checked"] == 0  # not finished: the bad one is tried again


async def test_what_version_1_kept_is_not_used(hass, ready):  # noqa: F811
    ready.usual._path.parent.mkdir(parents=True, exist_ok=True)
    ready.usual._path.write_text(json.dumps({"version": 1, "links": {QUAY: []}, "linked": 9e9, "operators": {}}))
    assert (await ready.usual._async_load())["links"] == {} and ready.usual._due({QUAY})


async def test_without_ndov_everything_works_as_before(hass, ready, aioclient_mock):  # noqa: F811
    aioclient_mock.get("https://data.ndovloket.nl/haltes/", status=503)
    await ready.usual.async_update([QUAY])
    assert ready.usual.known([QUAY]) == [] and not ready.usual._due({QUAY})  # and not again right away
    ready.usual._path.parent.mkdir(parents=True, exist_ok=True)
    ready.usual._path.write_text("{broken")
    ready.usual._data = None
    assert (await ready.usual._async_load())["operators"] == {}


async def test_lines_that_do_not_run_now_are_shown_next_to_the_live_ones(hass, ready, ndov):  # noqa: F811
    ndov()
    hass.config.language = "nl"

    async def labels():
        f = await install(hass)
        await f.send(query=HOME, more=more())
        return {o["value"]: o["label"] for o in f.fields()["stops"].config["options"]}

    assert "toegewezen" not in (await labels())[MAIN]  # nothing known, and not worth waiting for
    await ready.usual.async_update([QUAY])
    assert (await labels())[MAIN].endswith("· lijn 🚌\u00a034 🚌\u00a073 🚌\u00a074 · 🚋 toegewezen tramlijnen 8")


async def test_search_edit_and_sensor_at_night(hass, ready, ndov, monkeypatch):  # noqa: F811
    ndov()
    hass.config.language = "nl"

    async def silent(*args, **kwargs):  # no departures anywhere
        found, skipped = await real(*args, **kwargs)
        return [{**c, "lines": {}, "line_modes": {}, "destination": "", "preview": "", "departures": []} for c in found], skipped

    real = ready.async_candidates
    monkeypatch.setattr(ready, "async_candidates", silent)
    f = await install(hass)
    await f.send(query=HOME, more=more())
    labels = {o["value"]: o["label"] for o in f.fields()["stops"].config["options"]}
    assert f"→ Via & West" not in labels[MAIN]  # noqa: F541 - the busiest line decides
    assert labels[MAIN].endswith("→ Noordstad · 🚌 toegewezen buslijnen 74 · 🚋 toegewezen tramlijnen 8")
    await f.send(stops=[MAIN])
    r = await f.send(use="routine", more={})
    stop = r["data"]["stops"][0]
    assert stop["origin"]["lines"] == {"8": "tram", "74": "bus"} and stop["name"].endswith("naar Noordstad")
    await hass.async_block_till_done()

    e = hass.config_entries.async_entries("ovapi_bus_departures")[0]
    c = next(iter(e.runtime_data.coordinators.values()))
    assert c.usual_lines() == ["8", "74"]
    assert c.usual_lines_by_type() == {"bus": ["74"], "tram": ["8"]}
    c.lines = ["74"]
    assert c.usual_lines() == ["74"] and c.usual_lines_by_type() == {"bus": ["74"]}
    f = await configure(hass, e, "edit_stop")
    assert "8 → Via & West" in [o["label"] for o in f.fields()["lines"].config["options"]]


async def test_stops_you_already_have_get_their_lines(hass, ready, ndov, monkeypatch):  # noqa: F811
    ndov()
    monkeypatch.setattr(usual_lines, "START_DELAY_S", 0)
    e = entry([{"tpc_codes": [MAIN], "name": "K", "lat": 52.0801, "lon": 4.2501}])  # added by code, long ago
    await setup(hass, e)
    await ready.usual._task
    await hass.async_block_till_done()
    states = [s.attributes["usual_lines"] for s in hass.states.async_all("sensor") if "usual_lines" in s.attributes]
    assert len(states) == 2 and all(lines == ["8", "74"] for lines in states)
    assert json.loads(ready.usual._path.read_text())["links"][MAIN] == [[QUAY, "ARR"], [QUAY, "QBZ"]]


# ---------------------------------------------------------------------- a stop where nothing stops
@pytest.fixture
def silent(ready, monkeypatch):  # noqa: F811
    """Nothing departs anywhere now."""
    real = ready.async_candidates

    async def candidates(*args, **kwargs):
        found, skipped = await real(*args, **kwargs)
        return [{**c, "lines": {}, "line_modes": {}, "destination": "", "preview": "", "departures": []} for c in found], skipped

    monkeypatch.setattr(ready, "async_candidates", candidates)


def only_first_quay():
    """The timetable without the stop on the other side of the road."""
    return gzip.compress(gzip.decompress(netex()).replace(f"NL:CHB:Quay:{BACK}".encode(), b"NL:CHB:Quay:11111111"))


async def test_warning_for_a_stop_that_is_not_in_use(hass, ready, ndov, silent):  # noqa: F811
    ndov(content=only_first_quay())
    hass.config.language = "nl"
    f = await install(hass)
    await f.send(query=HOME, more=more())
    labels = {o["value"]: o["label"] for o in f.fields()["stops"].config["options"]}
    assert "lijkt niet in gebruik" in labels[BACK] and "buslijnen 74" in labels[MAIN]
    await f.send(stops=[MAIN, BACK])
    assert f.r["step_id"] == "not_in_use" and f.default("next") == "search_again"
    warning = f.r["description_placeholders"]["warning"]
    assert "Deze halte lijkt niet in gebruik" in warning and warning.count("•") == 1
    assert [o["value"] for o in f.fields()["next"].config["options"]] == ["search_again", "skip_unused", "add_anyway"]
    r = await f.send(next="search_again")
    assert r["step_id"] == "search"

    await f.send(query=HOME, more=more())
    await f.send(stops=[MAIN, BACK])
    assert (await f.send(next="skip_unused"))["step_id"] == "refresh"
    r = await f.send(use="occasional", more={})
    assert [s["tpc_codes"] for s in r["data"]["stops"]] == [[MAIN, "99900451"]]


async def test_add_it_anyway(hass, ready, ndov, silent):  # noqa: F811
    ndov(content=only_first_quay())
    f = await install(hass)
    await f.send(query=HOME, more=more())
    await f.send(stops=[BACK])
    assert [o["value"] for o in f.fields()["next"].config["options"]] == ["search_again", "add_anyway"]
    await f.send(next="add_anyway")
    r = await f.send(use="occasional", more={})
    assert [s["tpc_codes"] for s in r["data"]["stops"]] == [[BACK]]


async def test_no_warning_when_the_timetable_could_not_be_read(hass, ready, silent, aioclient_mock):  # noqa: F811
    aioclient_mock.get("https://data.ndovloket.nl/haltes/", status=503)
    f = await install(hass)
    await f.send(query=HOME, more=more())
    labels = {o["value"]: o["label"] for o in f.fields()["stops"].config["options"]}
    assert labels[BACK].endswith("no departures now")
    assert (await f.send(stops=[BACK]))["step_id"] == "refresh"


async def test_a_typed_code_is_checked_too(hass, ready, ndov, monkeypatch):  # noqa: F811
    ndov(content=only_first_quay())
    live = {"answer": {}}

    async def group(codes):
        return {c: live["answer"] for c in codes}

    monkeypatch.setattr(ready, "async_fetch_group", group)
    f = await install(hass)
    assert (await f.send(query=BACK, more=more()))["step_id"] == "not_in_use"
    await f.send(next="search_again")
    assert (await f.send(query=MAIN, more=more()))["step_id"] == "refresh"  # in the timetable
    assert await ready.async_check_in_use([BACK], None) is False
    live["answer"] = TimeoutError()
    assert await ready.async_check_in_use([BACK], None) is None  # OVapi did not answer: no conclusion


async def test_when_the_timetable_says_nothing_about_use(hass, ready, ndov):  # noqa: F811
    ndov()
    usual = ready.usual
    assert usual.in_use([f"NL:Q:{QUAY}"]) is None  # not looked up yet
    await usual.async_update([QUAY, "77777777"])
    assert usual.in_use([QUAY]) is True
    assert usual.in_use(["NL:Q:77777777"]) is False and usual.in_use(["77777777"]) is None  # no operator there
    usual._data["links"]["1"] = [["1", "QBZ"]]
    usual._data["operators"]["QBZ"] = {"checked": 1, "areas": {}}
    assert usual.in_use(["1"]) is None  # an operator without a timetable
    usual._data["links"]["2"] = [["2", "ARR"]]
    assert usual.in_use(["2"]) is False
    usual._data["operators"]["ARR"]["checked"] = 0
    assert usual.in_use(["2"]) is None  # not everything was read

