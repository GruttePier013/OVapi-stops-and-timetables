"""One name per stop: renaming its device in Home Assistant renames the stop, as under Edit a stop."""
from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import CALLBACK_TYPE, Event, HomeAssistant, callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.util import slugify

from .const import DOMAIN, ENTITY_ID_PREFIX, ID_SUFFIX
from .stops import CONF_STOPS, get_stops, stop_key


def object_id(name: str, key: str) -> str:
    """The part of the entity id after the dot, also what 'Recreate entity IDs' gives: ``ovapi_<stop>_<suffix>``."""
    suffix = ID_SUFFIX.get(key, key)  # line sensors: line_<number>
    # slugify the whole id: a line number such as "N74" must not give an invalid (upper case) entity id
    return slugify("_".join(p for p in (ENTITY_ID_PREFIX, name, suffix) if p))


def _devices(hass: HomeAssistant, entry: ConfigEntry) -> dict[str, dr.DeviceEntry]:
    """The device of every stop, by the key of the stop."""
    devices = dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id)
    return {i[1]: device for device in devices for i in device.identifiers if i[0] == DOMAIN}


@callback
def async_take_device_names(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """A stop whose device the user renamed gets that name, without a reload: that would lose the departures."""
    devices, stops, renamed = _devices(hass, entry), [], {}
    for stop in get_stops(entry):
        device = devices.get(key := stop_key(stop))
        if device and device.name_by_user and device.name_by_user != stop["name"]:
            stop = renamed[key] = {**stop, "name": device.name_by_user}
            dr.async_get(hass).async_update_device(device.id, name=stop["name"])
            for entity in er.async_entries_for_device(er.async_get(hass), device.id, include_disabled_entities=True):
                async_suggest_entity_id(hass, entity, key, stop["name"])
        stops.append(stop)
    if not renamed:
        return
    if data := getattr(entry, "runtime_data", None):
        data.options = {**data.options, CONF_STOPS: stops}  # applied here, so this change does not reload the entry
        for key, stop in renamed.items():
            if key in data.coordinators:
                data.coordinators[key].stop = stop
    hass.config_entries.async_update_entry(entry, options={**entry.options, CONF_STOPS: stops})


@callback
def async_suggest_entity_id(hass: HomeAssistant, entity: er.RegistryEntry, key: str, name: str) -> None:
    """What 'Recreate entity IDs' gives for this entity from now on. The entity id itself stays."""
    if entity.platform != DOMAIN or not entity.unique_id.startswith(f"{key}_"):
        return
    suggested = object_id(name, entity.unique_id.removeprefix(f"{key}_"))
    if entity.suggested_object_id != suggested:
        er.async_get(hass).async_get_or_create(
            entity.domain,
            DOMAIN,
            entity.unique_id,
            suggested_object_id=suggested,
            supported_features=entity.supported_features,
        )


@callback
def async_follow_device_names(hass: HomeAssistant, entry: ConfigEntry) -> CALLBACK_TYPE:
    """Take over the name when the user renames a device, and what was renamed while the entry was loading."""

    @callback
    def updated(event: Event[dr.EventDeviceRegistryUpdatedData]) -> None:
        if event.data["action"] == "update" and "name_by_user" in event.data["changes"]:
            async_take_device_names(hass, entry)

    unsubscribe = hass.bus.async_listen(dr.EVENT_DEVICE_REGISTRY_UPDATED, updated)
    async_take_device_names(hass, entry)
    return unsubscribe


@callback
def async_forget_device_name(hass: HomeAssistant, entry: ConfigEntry, key: str) -> None:
    """The stop got a new name under Edit a stop: that one counts now, not the name the device was given before."""
    if (device := _devices(hass, entry).get(key)) and device.name_by_user:
        dr.async_get(hass).async_update_device(device.id, name_by_user=None)
