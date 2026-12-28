"""A busy stop: its lines per direction, and what it is called."""
from __future__ import annotations

import pytest

from custom_components.ovapi_bus_departures import flow_view, timetable, usual_lines
from custom_components.ovapi_bus_departures.directions import compact, directions
from custom_components.ovapi_bus_departures.parser import sort_lines, sorted_lines

from .test_flow import MAIN, OTHER, Flow, _tz, install, more, ready  # noqa: F401
from .test_timetable import BACK, QUAY, netex

# The shape of a real stop: all lines out of town pass Tussendorp, where none of them ends
VIA = {
    "2": [], "5": [], "73": ["Tussendorp", "Ooststad"], "74": ["Tussendorp", "Ooststad", "Bosrand"],
    "77": ["Tussendorp", "Noorddorp"], "350": ["Tussendorp", "Ooststad", "Bosrand", "Verweg"], "55": ["Heide", "Duinen"],
    "N8": ["Tussendorp", "Ooststad", "Verweg"], "N20": ["Westhaven"],
}
TOWARDS = {
    "2": "Museum", "5": "Oostwijk", "55": "Duinen", "73": "Ooststad", "74": "Bosrand Station", "77": "Noorddorp",
    "350": "Verweg", "N8": "Verweg", "N20": "Westhaven",
}


def shape(found):
    return [(d.kind, d.town, d.lines) for d in found]


def test_lines_that_go_the_same_way():
    assert shape(directions(VIA, TOWARDS)) == [
        ("towards", "Ooststad", ["73", "74", "350"]),  # 77 passes Tussendorp as well, but goes somewhere else
        ("towards", "Duinen", ["55"]),
        ("towards", "Noorddorp", ["77"]),
        ("within", "", ["2", "5"]),
        ("night", "", ["N8", "N20"]),
    ]
    # without line 73 none ends in Ooststad: the others go to Bosrand together
    assert shape(directions(VIA, ["74", "350"])) == [("towards", "Bosrand", ["74", "350"])]
    # an express that does not stop in Ooststad does not go towards Ooststad
    express = {**VIA, "400": ["Bosrand", "Verweg"]}
    assert shape(directions(express, ["73", "74", "400"])) == [
        ("towards", "Ooststad", ["73", "74"]), ("towards", "Bosrand", ["400"]),
    ]
    assert shape(directions(VIA, ["2", "9"])) == [("within", "", ["2"]), ("other", "", ["9"])]
    assert directions({}, TOWARDS) == [] and directions(VIA, []) == []


def test_directions_with_one_line_together():
    assert shape(compact(directions(VIA, TOWARDS)))[:3] == [
        ("towards", "Ooststad", ["73", "74", "350"]), ("several", "Duinen, Noorddorp", ["55", "77"]), ("within", "", ["2", "5"]),
    ]
    one = directions(VIA, ["73", "74", "77", "2", "5"])
    assert compact(one) == one  # just one of them: that one keeps its own name


def test_night_lines_in_order():
    lines = ["N50", "N7", "350", "N20", "A", "5", "N8", "73"]
    assert sorted_lines(lines) == ["5", "73", "350", "A", "N7", "N8", "N20", "N50"]
    assert list(sort_lines(dict.fromkeys(lines, ""))) == sorted_lines(lines)


# ---------------------------------------------------------------- from the timetable
def test_the_towns_on_the_way(tmp_path):
    path = tmp_path / "t.gz"
    path.write_bytes(netex())
    towns = {QUAY: "Voorbeeldstad", BACK: "Voorbeeldstad", "99900777": "Noordstad"}
    lines = timetable.read_timetable(path, towns=towns)[0]
    assert lines == {
        QUAY: [["74", "bus", "Noordstad", ["Noordstad"]], ["8", "tram", "Via & West", ["Noordstad"]]],
        BACK: [["74", "bus", "Noordstad", ["Noordstad"]], ["9", "boat", "", ["Noordstad"]]],
    }
    numbered = usual_lines._number_towns(lines)
    assert numbered == ["Noordstad"] and lines[QUAY][0] == ["74", "bus", "Noordstad", [0]]
    assert usual_lines._with_towns({"towns": numbered}, lines[QUAY])[0][3] == ["Noordstad"]
    # the town of this stop is not known: no way, so no direction either
    assert timetable.read_timetable(path, towns={"99900777": "Noordstad"})[0][QUAY][0] == ["74", "bus", "Noordstad"]


def test_the_way_leaves_out_the_town_of_the_stop_and_double_ones():
    points = [("a", "Stad"), ("b", "Dorp"), ("c", "Stad"), ("d", ""), ("e", "Dorp"), ("f", "Eind")]
    # one more where you can only get on: that does not count
    assert dict(timetable._ways([*((*p, True) for p in points[:-1]), ("x", "Instap", False), ("f", "Eind", True)]))["a"] == ("Dorp", "Eind")
    assert dict(timetable._ways([(*p, True) for p in points])) == {
        "a": ("Dorp", "Eind"), "b": ("Stad", "Eind"), "c": ("Dorp", "Eind"), "d": None, "e": ("Eind",), "f": (),
    }


# ---------------------------------------------------------------- the screens
def busy(c, towards=TOWARDS, via=VIA):
    c.update(
        towards=dict(towards), via=dict(via), line_modes=dict.fromkeys(towards, "bus"), usual=True, checked=True, in_use=True,
        lines={line: f"{line} → {to}" for line, to in towards.items()}, destination=next(iter(towards.values())),
    )


@pytest.fixture
async def choose(hass, ready, monkeypatch):  # noqa: F811
    """The list of found stops, with a busy stop and the one across the street."""
    hass.config.language = "nl"
    back = {"73": "Westhaven", "74": "Zuidstad", "77": "Zuidstad", "350": "Voorbeeldstad CS", "55": "Voorbeeldstad CS", "5": "Westwijk"}
    way = {"73": ["Westhaven"], "74": ["Zuidstad"], "77": ["Zuidstad"], "350": [], "55": [], "5": []}
    add = ready.async_add_usual_lines

    async def usual(candidates, progress=None):
        await add(candidates, progress)
        for c in candidates:
            if c["id"] == MAIN:
                busy(c)
            elif c["id"] == OTHER:
                busy(c, back, way)

    monkeypatch.setattr(ready, "async_add_usual_lines", usual)
    f = await install(hass)
    f.stop_at_lines = True
    await f.send(query="", more=more())
    assert f.r["step_id"] == "select_stop"
    return f


def labels(f, name="lines", part=None):
    return {o["value"]: o["label"] for o in f.fields(part)[name].config["options"]}


OOSTSTAD, SINGLE, WITHIN, NIGHT = (f"{MAIN} {x}" for x in ("towards Ooststad", "several Duinen, Noorddorp", "within", "night"))


async def test_a_busy_stop_is_listed_per_direction(choose):
    found = labels(choose, "stops")
    main = {value: label for value, label in found.items() if value.startswith(MAIN)}
    assert list(main) == [OOSTSTAD, SINGLE, WITHIN, NIGHT]
    assert main[OOSTSTAD] == "Voorbeeldlaan, richting Ooststad · 🚌 toegewezen buslijnen 73, 74, 350"
    assert main[SINGLE] == "Voorbeeldlaan, richting Duinen, Noorddorp · 🚌 toegewezen buslijnen 55, 77"
    # lines that stay in town: where they end tells both sides of the street apart, without a compass direction
    assert main[WITHIN] == "Voorbeeldlaan, richting Museum, Oostwijk · 🚌 toegewezen buslijnen 2, 5"
    assert "Voorbeeldlaan, richting Voorbeeldstad CS, Westwijk · 🚌 toegewezen buslijnen 5, 55, 350" in found.values()
    assert main[NIGHT] == "Voorbeeldlaan, nachtlijnen richting Verweg, Westhaven · 🚌 toegewezen buslijnen N8, N20"
    assert found[f"{OTHER} towards Zuidstad"].endswith("buslijnen 74, 77")
    assert choose.default("stops") == []


async def _chosen(f: Flow, *stops):
    await f.send(stops=list(stops))
    assert f.r["step_id"] == "lines"
    return f


async def _back(f: Flow, position):
    assert f.manager._progress[f.r["flow_id"]].go_back(position)
    f.r = await f.manager.async_configure(f.r["flow_id"])


async def test_only_the_lines_of_the_chosen_direction(choose):
    f = await _chosen(choose, OOSTSTAD)
    options = labels(f)
    assert list(options) == ["73", "74", "350"] == f.default("lines")
    assert options["74"] == "Voorbeeldlaan, richting Ooststad: 🚌\u00a074 → Bosrand Station · dienstregeling"
    intro = f.r["description_placeholders"]["intro"]
    assert "Selecteer welke lijnen je wilt volgen." in intro and "**" not in intro  # the direction has the name already
    await f.send(lines=[])
    assert f.r["errors"] == {"base": "no_lines"} and f.default("lines") == []  # not all of them on again
    await f.send(lines=["73", "350"])

    await _back(f, flow_view.SETTINGS)
    assert f.r["step_id"] == "lines" and f.default("lines") == ["73", "350"]  # still the same choice
    await _back(f, flow_view.STOP)
    assert f.r["step_id"] == "select_stop" and f.default("stops") == [OOSTSTAD]
    await _chosen(f, OOSTSTAD, NIGHT)  # another choice of directions: all their lines are on
    assert f.default("lines") == ["73", "74", "350", "N8", "N20"]
    await f.send(lines=["73", "74", "350", "N8"])
    r = await f.send(use="routine", more={})
    stop = r["data"]["stops"][0]
    assert stop["name"] == "Voorbeeldstad, Voorbeeldlaan naar Ooststad"  # the night bus does not count for the name
    assert stop["lines"] == ["73", "74", "350", "N8"] and len(r["data"]["stops"]) == 1


@pytest.mark.parametrize(("parts", "lines", "name", "saved"), [
    ([OOSTSTAD], ["73", "74", "350"], "Ooststad", ["73", "74", "350"]),
    ([OOSTSTAD], ["74"], "Bosrand Station", ["74"]),  # one line: where that one ends
    ([OOSTSTAD, SINGLE], ["55", "73", "74"], "Ooststad e.a.", ["55", "73", "74"]),
    ([WITHIN], ["2", "5"], "Museum e.a.", ["2", "5"]),
    ([NIGHT], ["N20"], "Westhaven", ["N20"]),
    ([OOSTSTAD, SINGLE, WITHIN, NIGHT], list(TOWARDS), "Ooststad e.a.", []),  # all of them: no filter
])
async def test_the_name_follows_the_choice(choose, parts, lines, name, saved):
    f = await _chosen(choose, *parts)
    await f.send(lines=lines)
    r = await f.send(use="routine", more={})
    stop = r["data"]["stops"][0]
    assert stop["name"] == f"Voorbeeldstad, Voorbeeldlaan naar {name}" and sorted(stop["lines"]) == sorted(saved)


async def test_a_direction_with_one_line_has_nothing_to_choose(choose):
    await choose.send(stops=[f"{OTHER} towards Westhaven"])
    assert choose.r["step_id"] == "refresh"
    r = await choose.send(use="routine", more={})
    assert r["data"]["stops"][0]["lines"] == ["73"]
    assert r["data"]["stops"][0]["name"] == "Voorbeeldstad, Voorbeeldlaan naar Westhaven"


async def test_both_sides_of_a_busy_stop(choose):
    f = await _chosen(choose, OOSTSTAD, f"{OTHER} towards Zuidstad")
    names = [f.r["description_placeholders"][f"stop_{n}"] for n in (1, 2)]
    assert len(set(names)) == 2 and all(name.startswith("Voorbeeldstad, Voorbeeldlaan (") for name in names)  # the compass
    shown = {tuple(labels(f, part=f"stop_{n}")) for n in (1, 2)}
    assert shown == {("73", "74", "350"), ("74", "77")}


async def test_a_busy_stop_without_known_ways(hass, ready, monkeypatch):  # noqa: F811
    """No stop file when the timetable was read, for example: one stop, with where its lines end."""
    async def usual(candidates, progress=None):
        for c in candidates:
            busy(c, via={})

    hass.config.language = "nl"
    monkeypatch.setattr(ready, "async_add_usual_lines", usual)
    f = await install(hass)
    f.stop_at_lines = True
    await f.send(query="", more=more())
    assert labels(f, "stops")[MAIN].startswith("Voorbeeldlaan, richting o.a. Museum, Oostwijk, Duinen · ZW ↙ · ")  # the same on both sides
    await _chosen(f, MAIN)
    assert labels(f)["2"].startswith("Voorbeeldlaan (ZW ↙), richting o.a. Museum, Oostwijk, Duinen: 🚌")
    assert list(labels(f)) == list(TOWARDS)
    await f.send(lines=["73", "74"])
    r = await f.send(use="routine", more={})
    assert r["data"]["stops"][0]["name"] == "Voorbeeldstad, Voorbeeldlaan naar Ooststad e.a."
