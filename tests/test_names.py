"""A stop has one name: renaming its device counts everywhere, just as the name under 'Edit a stop'."""
from __future__ import annotations

import pytest
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component

from custom_components.ovapi_bus_departures.const import DOMAIN

from .helpers import find_device
from .test_integration import URL, _tz, entry, passes, setup  # noqa: F401

CODE, OTHER = "99900421", "99900422"


@pytest.fixture
async def stops(hass, aioclient_mock):
    for code in (CODE, OTHER):
        aioclient_mock.get(URL.format(code), json=passes(code))
    e = entry([{"tpc_codes": [CODE], "name": "Oud"}, {"tpc_codes": [OTHER], "name": "Blijft"}], line_sensors=True)
    await setup(hass, e)
    return e


def rename(hass, name, code=CODE):
    dr.async_get(hass).async_update_device(find_device(hass, code).id, name_by_user=name)


def ours(hass, code=CODE):
    return er.async_entries_for_device(er.async_get(hass), find_device(hass, code).id, include_disabled_entities=True)


async def recreate(hass, hass_ws_client):
    """What 'Recreate entity IDs' on the device page does."""
    assert await async_setup_component(hass, "config", {})
    client = await hass_ws_client(hass)
    ids = [x.entity_id for x in ours(hass)]
    await client.send_json_auto_id({"type": "config/entity_registry/get_automatic_entity_ids", "entity_ids": ids})
    answer = (await client.receive_json())["result"]
    for old, new in answer.items():
        if new != old:
            er.async_get(hass).async_update_entity(old, new_entity_id=new)
    return answer


async def test_recreate_entity_ids_follows_the_name_of_the_device(hass, stops, hass_ws_client, aioclient_mock):
    data = {"entity_id": "select.ovapi_oud_refresh_frequency", "option": "never"}
    await hass.services.async_call("select", "select_option", data, blocking=True)
    calls = aioclient_mock.call_count
    before = {x.unique_id: x for x in ours(hass)}
    assert any(x.disabled_by for x in before.values()) and f"{CODE}_line_74" in before
    rename(hass, "Dorpsplein to Noordstad")
    # nothing changes by itself, but the answer is right at once
    assert {x.entity_id for x in ours(hass)} == {x.entity_id for x in before.values()}
    answer = await recreate(hass, hass_ws_client)
    assert set(answer) == {x.entity_id for x in before.values()}
    assert all(new == old.replace(".ovapi_oud", ".ovapi_dorpsplein_to_noordstad") for old, new in answer.items())
    await hass.async_block_till_done()
    assert hass.states.get("sensor.ovapi_dorpsplein_to_noordstad_departures").state == "14:07 (Line 74)"
    assert hass.states.get("sensor.ovapi_oud_departures") is None
    assert hass.states.get("select.ovapi_dorpsplein_to_noordstad_refresh_frequency").state == "never"  # settings stay as well
    assert aioclient_mock.call_count == calls  # not reloaded, no request to OVapi
    assert all(new == old for old, new in (await recreate(hass, hass_ws_client)).items())  # and it stays that way

    for entity in ours(hass):  # only the ids are different
        old = before[entity.unique_id]
        for field in ("config_entry_id", "config_subentry_id", "device_id", "disabled_by", "entity_category",
                      "supported_features", "translation_key", "original_name", "has_entity_name"):
            assert getattr(entity, field) == getattr(old, field), (entity.entity_id, field)
    assert {x.entity_id.split(".")[1][:12] for x in ours(hass, OTHER)} == {"ovapi_blijft"}


async def test_the_name_of_the_device_is_the_name_of_the_stop(hass, stops):
    rename(hass, "Dorpsplein to Noordstad")
    await hass.async_block_till_done()
    assert [s["name"] for s in stops.options["stops"]] == ["Dorpsplein to Noordstad", "Blijft"]
    answer = await hass.services.async_call(DOMAIN, "get_departures", {"entity_id": "all"}, blocking=True, return_response=True)
    assert sorted(s["stop"] for s in answer["stops"]) == ["Blijft", "Dorpsplein to Noordstad"]

    flow = await stops.start_reconfigure_flow(hass)
    options = flow["data_schema"].schema["stop"].config["options"]
    assert [o["label"] for o in options] == ["Dorpsplein to Noordstad", "Blijft"]
    rename(hass, None)  # the name of the integration again: that is the same one now
    await hass.async_block_till_done()
    assert find_device(hass, CODE).name == "Dorpsplein to Noordstad"


async def test_a_name_under_edit_a_stop_replaces_that_of_the_device(hass, stops):
    async def edit(name):
        flow = await stops.start_reconfigure_flow(hass)
        manager = hass.config_entries.flow
        flow = await manager.async_configure(flow["flow_id"], {"stop": CODE})
        flow = await manager.async_configure(flow["flow_id"], {"name": name, "use": "routine", "more": {}})
        assert flow["reason"] == "stop_saved"
        await hass.async_block_till_done()
        device = find_device(hass, CODE)
        return device.name, device.name_by_user, stops.options["stops"][0]["name"]

    rename(hass, "Dorpsplein to Noordstad")
    await hass.async_block_till_done()
    assert await edit("Dorpsplein to Noordstad") == ("Dorpsplein to Noordstad", "Dorpsplein to Noordstad", "Dorpsplein to Noordstad")  # not touched
    assert await edit("Dorpsplein") == ("Dorpsplein", None, "Dorpsplein")


async def test_renamed_while_not_loaded(hass, stops):
    assert await hass.config_entries.async_unload(stops.entry_id)
    rename(hass, "Dorpsplein to Noordstad")
    await hass.async_block_till_done()
    assert stops.options.get("stops") is None
    assert await hass.config_entries.async_setup(stops.entry_id)
    await hass.async_block_till_done()
    assert stops.options["stops"][0]["name"] == "Dorpsplein to Noordstad"
    suggested = {x.suggested_object_id for x in ours(hass)}
    assert "ovapi_dorpsplein_to_noordstad_departures" in suggested and all(x.startswith("ovapi_dorpsplein_to_noordstad") for x in suggested)
