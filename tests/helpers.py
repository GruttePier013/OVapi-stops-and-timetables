"""Small helpers shared by the tests."""
from __future__ import annotations

from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr

from custom_components.ovapi_bus_departures.const import DOMAIN


def find_device(hass: HomeAssistant, key: str) -> dr.DeviceEntry | None:
    """The device of a stop; works on every supported Home Assistant version.

    `DeviceRegistry.async_get_device` is deprecated since identifiers are only unique per config entry.
    """
    registry = dr.async_get(hass)
    for entry in hass.config_entries.async_entries(DOMAIN):
        for device in dr.async_entries_for_config_entry(registry, entry.entry_id):
            if (DOMAIN, key) in device.identifiers:
                return device
    return None
