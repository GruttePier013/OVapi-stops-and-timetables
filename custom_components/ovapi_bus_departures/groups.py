"""The stops per province: every province is a group of its own in the list of stops.

Home Assistant groups devices by the subentries of a config entry, so every province with stops is a subentry. The
province follows from the position of the stop and the borders in provinces.json, without asking anyone. Areas and
labels are the user's own and are never touched.
"""
from __future__ import annotations

import inspect
import json
import re
from collections.abc import Iterable, Mapping
from functools import lru_cache
from math import cos, hypot, radians
from pathlib import Path
from types import MappingProxyType

from homeassistant.config_entries import ConfigEntry, ConfigSubentry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

from .const import DOMAIN

PROVINCE = "province"  # the type of the subentries
NEAR_KM = 3  # just outside the borders, such as on a jetty: still the nearest province
_COUNTER = re.compile(r"\s*\(\d+\)\s*$")

type Ring = list[list[float]]


@lru_cache(maxsize=1)
def _borders() -> dict[str, list[Ring]]:
    return json.loads((Path(__file__).parent / "provinces.json").read_text(encoding="utf-8"))


def _inside(ring: Ring, lon: float, lat: float) -> bool:
    found = False
    for (x1, y1), (x2, y2) in zip(ring, ring[1:], strict=False):
        if (y1 > lat) != (y2 > lat) and lon < (x2 - x1) * (lat - y1) / (y2 - y1) + x1:
            found = not found
    return found


def _distance_km(ring: Ring, lon: float, lat: float) -> float:
    """To the nearest point of the border."""
    kx, ky = 111.32 * cos(radians(lat)), 110.57
    best = float("inf")
    for (x1, y1), (x2, y2) in zip(ring, ring[1:], strict=False):
        ax, ay, bx, by = (x1 - lon) * kx, (y1 - lat) * ky, (x2 - lon) * kx, (y2 - lat) * ky
        dx, dy = bx - ax, by - ay
        length = dx * dx + dy * dy
        t = max(0.0, min(1.0, -(ax * dx + ay * dy) / length)) if length else 0.0
        best = min(best, hypot(ax + t * dx, ay + t * dy))
    return best


def province_at(lat: float, lon: float) -> str | None:
    """The province of a position; None abroad. Reads a file the first time: not on the event loop."""
    borders = _borders()
    for name, rings in borders.items():
        if any(_inside(ring, lon, lat) for ring in rings):
            return name
    distance, name = min((_distance_km(ring, lon, lat), name) for name, rings in borders.items() for ring in rings)
    return name if distance <= NEAR_KM else None


def _title(name: str, stops: int) -> str:
    """'Utrecht (3)'; a name the user gave the group stays, only the counter follows."""
    return f"{_COUNTER.sub('', name)} ({stops})"


@callback
def async_update_titles(hass: HomeAssistant, entry: ConfigEntry, groups: Mapping[str, str]) -> None:
    """Keep the number of stops behind the name of every group right."""
    members = list(groups.values())
    for subentry_id, subentry in list(entry.subentries.items()):
        if subentry.subentry_type == PROVINCE:
            title = _title(subentry.title, members.count(subentry_id))
            hass.config_entries.async_update_subentry(entry, subentry, title=title)


async def async_group_stops(
    hass: HomeAssistant, entry: ConfigEntry, places: Mapping[str, tuple[float, float] | None]
) -> dict[str, str]:
    """Give every stop its province; returns the group (subentry id) per stop key.

    To be called before the entities are added and before the update listener listens. Moves what is already there:
    first the entities, then the device. The other way round Home Assistant removes the entities with the old group.
    A Home Assistant that cannot move a device to a group yet simply shows one list, as before.
    """
    devices, entities = dr.async_get(hass), er.async_get(hass)
    if "new_config_subentry_id" not in inspect.signature(devices.async_update_device).parameters:
        return {}

    def find() -> dict[str, str | None]:
        return {key: province_at(*place) if place else None for key, place in places.items()}

    provinces = await hass.async_add_executor_job(find)
    names = {s.subentry_id: s.unique_id for s in entry.subentries.values() if s.subentry_type == PROVINCE}
    found = {
        key: device
        for device in dr.async_entries_for_config_entry(devices, entry.entry_id)
        if (key := next((i[1] for i in device.identifiers if i[0] == DOMAIN), "")) in provinces
    }
    for key, device in found.items():
        if places[key] is None:  # the position is not known (yet): the stop stays where it is
            provinces[key] = names.get(device.config_subentry_id)
    wanted = {name for name in provinces.values() if name}
    ids = {name: subentry_id for subentry_id, name in names.items()}
    for name in sorted(wanted - set(ids)):
        subentry = ConfigSubentry(data=MappingProxyType({}), subentry_type=PROVINCE, title=name, unique_id=name)
        hass.config_entries.async_add_subentry(entry, subentry)
        ids[name] = subentry.subentry_id
    groups = {key: ids[name] for key, name in provinces.items() if name}

    for key, device in found.items():
        group = groups.get(key)
        for entity in er.async_entries_for_device(entities, device.id, include_disabled_entities=True):
            if entity.config_entry_id == entry.entry_id and entity.config_subentry_id != group:
                entities.async_update_entity(entity.entity_id, config_subentry_id=group)
        if device.config_subentry_id != group:
            devices.async_update_device(device.id, new_config_subentry_id=group)

    for name, subentry_id in ids.items():
        if name not in wanted:  # the last stop of this province is gone
            hass.config_entries.async_remove_subentry(entry, subentry_id)
    async_update_titles(hass, entry, groups)
    return groups


def stops_of_removed_groups(entry: ConfigEntry, groups: Mapping[str, str]) -> Iterable[str]:
    """The keys of the stops whose province the user deleted in Home Assistant."""
    return [key for key, group in groups.items() if group not in entry.subentries]
