"""Under Repairs: how to keep many stops out of the history."""
from __future__ import annotations

from types import SimpleNamespace

import pytest
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import issue_registry as ir

from custom_components.ovapi_bus_departures.const import DOMAIN

from .test_integration import _tz, entry, setup  # noqa: F401


def _stops(number):
    return [{"tpc_codes": [f"9990042{n}"], "name": f"Halte {n}", "lat": 52.08, "lon": 4.25} for n in range(number)]


def _hint(hass):
    return ir.async_get(hass).async_get_issue(DOMAIN, "recorder")


@pytest.mark.parametrize(
    ("number", "keeps", "shown"),
    [
        (6, None, True),  # everything is kept
        (6, lambda e: not e.startswith("light."), True),
        (6, lambda e: not e.startswith(("sensor.ovapi_", "event.ovapi_")), False),  # what the manual said before
        (5, None, False),
    ],
)
async def test_hint(hass, aioclient_mock, number, keeps, shown):
    hass.data["recorder_instance"] = SimpleNamespace(entity_filter=keeps)
    await setup(hass, entry(_stops(number)))
    hint = _hint(hass)
    assert bool(hint) is shown
    if hint:
        assert '- "*.ovapi_*"' in hint.translation_placeholders["yaml"] and hint.translation_placeholders["stops"] == "6"
        on = [e for e in er.async_get(hass).entities.values() if e.platform == DOMAIN and not e.disabled]
        assert hint.translation_placeholders["entities"] == str(len(on))


async def test_no_hint_without_recorder(hass, aioclient_mock):
    await setup(hass, entry(_stops(6)))
    assert _hint(hass) is None


async def test_counters_are_off_and_have_no_statistics(hass, aioclient_mock):
    await setup(hass, entry(_stops(1)))
    registry = er.async_get(hass)
    for key in ("fetched_departures", "departures_remaining_today"):
        found = registry.async_get(registry.async_get_entity_id("sensor", DOMAIN, f"99900420_{key}"))
        assert found.disabled_by is er.RegistryEntryDisabler.INTEGRATION and "state_class" not in (found.capabilities or {})
