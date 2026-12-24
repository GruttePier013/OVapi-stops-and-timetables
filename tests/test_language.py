"""Every text in the language of the person at the screen, and no text that is missing or left in English."""
import json
import re
from types import SimpleNamespace

import pytest
from homeassistant.components.frontend.storage import async_user_store
from homeassistant.helpers.http import current_request

from custom_components.ovapi_bus_departures.language import async_screen_language

from .test_flow import (  # noqa: F401
    HOME,
    INTEGRATION,
    MAIN,
    OTHER,
    _tz,
    configure,
    entry,
    install,
    more,
    ready,
    settings_input,
    setup,
)

NL, EN = (json.loads((INTEGRATION / "translations" / f"{x}.json").read_text(encoding="utf-8")) for x in ("nl", "en"))
# Dutch texts that are the same in English
SAME = {"📏 Zone", "Interval", "GPS", "10 min", "30 min", "60 min", "120 min", "Live", "Zone", "Maximum", "🚌 Bus", "🚋 Tram", "🚇 Metro", "N", "W", "NW", "m", "min"}


def flat(tree, path=""):
    for key, value in tree.items():
        if isinstance(value, dict):
            yield from flat(value, f"{path}{key}.")
        else:
            yield path + key, value


class Request(dict):
    def __init__(self, user=None, accept=""):
        super().__init__({"hass_user": SimpleNamespace(id=user)} if user else {})
        self.headers = {"Accept-Language": accept}


@pytest.fixture
def screen():
    """Act as the browser of a user (each test runs in its own context, so nothing has to be undone)."""
    return lambda **kwargs: current_request.set(Request(**kwargs))


def test_both_languages_have_the_same_texts():
    nl, en = dict(flat(NL)), dict(flat(EN))
    assert nl.keys() == en.keys()
    for key, text in nl.items():
        holes = re.findall(r"\{\w+\}", text)
        assert sorted(set(holes)) == sorted(set(re.findall(r"\{\w+\}", en[key]))), key
        if re.sub(r"\{\w+\}|\s", "", text):  # not only placeholders
            assert text != en[key] or text in SAME, f"{key} is not translated: {text}"


def test_every_text_the_flow_asks_for_exists():
    code = "".join((INTEGRATION / f"{x}.py").read_text(encoding="utf-8") for x in ("config_flow", "flow_view"))
    keys = set(re.findall(r"""(?:_t|\bt)\(\s*["'](\w+)["']""", code)) | set(re.findall(r'"(flow_\w+)"', code))
    assert len(keys) > 30 and not keys - NL["exceptions"].keys()


def test_the_card_has_every_text_in_both_languages():
    script = (INTEGRATION / "static" / "ovapi-departure-board.js").read_text(encoding="utf-8")
    en, nl = (re.findall(r"^    (\w+): ", part, re.M) for part in re.search(r"  en: \{(.*?)\n  \},\n  nl: \{(.*?)\n  \},", script, re.S).groups())
    assert en == nl
    assert NL["entity"]["sensor"]["departures"]["name"] in script  # the card names the sensor as it is called


@pytest.mark.parametrize(
    ("system", "profile", "accept", "expected"),
    [
        ("en", "nl", "en-US,en;q=0.9", "nl"),  # the profile decides
        ("nl", "en-GB", "nl", "en"),
        ("nl", "de", "nl", "en"),  # Home Assistant shows our English texts as well
        ("en", None, "fr;q=1, nl-BE;q=0.8", "nl"),  # no choice made: the browser
        ("nl", None, "", "nl"),
        ("nl-BE", None, "", "nl"),
        ("fr", None, "", "en"),
    ],
)
async def test_language_of_the_screen(hass, screen, system, profile, accept, expected):
    hass.config.language = system
    if profile:
        await (await async_user_store(hass, "someone")).async_set_item("language", {"language": profile})
    screen(user="someone", accept=accept)
    assert await async_screen_language(hass) == expected


async def test_without_a_browser_the_system_language(hass):
    hass.config.language = "nl"
    assert await async_screen_language(hass) == "nl"


ENGLISH = re.compile(r"\b(stops?|settings|added|removed|saved|lines?|persons?|everyone|towards|to|within|and|now|all|day)\b", re.I)


async def test_dutch_user_on_an_english_system_sees_only_dutch(hass, ready, screen):  # noqa: F811
    hass.config.language = "en"
    await (await async_user_store(hass, "someone")).async_set_item("language", {"language": "nl"})
    screen(user="someone")

    def check(result):
        shown = {**(result["description_placeholders"] or {})}
        assert "/nl_" in shown["stepper"] or "step=nl_" in shown["stepper"]
        for text in shown.values():
            assert not ENGLISH.search(re.sub(r"<[^>]+>", " ", text)), text

    f = await install(hass)
    check(f.r)
    await f.send(query=HOME, more=more())
    check(f.r)
    labels = " ".join(o["label"] for o in f.fields()["stops"].config["options"])
    assert "lijn" in labels and not ENGLISH.search(labels)
    await f.send(stops=[MAIN, OTHER])
    check(f.r)
    r = await f.send(use="custom", more={})
    check(r)
    r = await f.send(empty=True, zone={})
    check(r)
    assert [s["name"] for s in r["data"]["stops"]][1] == "Voorbeeldstad, Voorbeeldlaan naar Noordstad"
    await hass.async_block_till_done()

    e = hass.config_entries.async_entries("ovapi_bus_departures")[0]
    f = await configure(hass, e, "edit_stop")
    check(f.r)
    f = await configure(hass, e, "remove_stops")
    r = await f.send(remove=[OTHER])
    check(r)
    assert "1 halte verwijderd" in r["description_placeholders"]["success"]
    f = await configure(hass, e, "marker")
    r = await f.send(marker={"latitude": 52.1, "longitude": 4.3})
    check(r)
    await hass.async_block_till_done()  # the entry reloads after a change


async def test_two_sides_with_the_same_name_get_a_translated_direction(hass, ready, screen):  # noqa: F811
    screen(accept="nl")
    f = await install(hass)
    flow = hass.config_entries.flow._progress[f.r["flow_id"]]
    assert flow._side(225, arrow=True) == "ZW ↙" and flow._side(135) == "ZO" and flow._side(None) == ""
    assert flow._stop_name({"tpc": "123", "name": "", "town": ""}) == "Halte 123"


@pytest.mark.parametrize(("title", "expected"), [
    ("OVapi bus departures", NL["title"]),
    ("OV-Tijden. Vertrektijden Bus, Tram, Metro (OV-api)", NL["title"]),
    ("OV-Timetables. Departures Bus, Tram, Metro (OV-api)", NL["title"]),
    ("Mijn bussen", "Mijn bussen"),
])
async def test_an_old_title_is_renewed_and_your_own_stays(hass, ready, screen, title, expected):  # noqa: F811
    screen(accept="nl")
    e = entry([{"tpc_codes": [MAIN], "name": "K", "lat": 52.0801, "lon": 4.2501}])
    await setup(hass, e)
    hass.config_entries.async_update_entry(e, title=title)
    f = await configure(hass, e, "settings")
    await f.send(**settings_input())
    assert e.title == expected
