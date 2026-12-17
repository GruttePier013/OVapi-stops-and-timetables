"""Numbers per stop: zone radius and walking time from home (restored after a restart)."""
from __future__ import annotations

import math

from homeassistant.components.number import NumberMode, RestoreNumber
from homeassistant.const import EntityCategory, UnitOfLength, UnitOfTime
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import (
    CONF_DEFAULT_RADIUS,
    DEFAULT_PROXIMITY_RADIUS,
    MAX_RADIUS,
    MIN_RADIUS,
    WALK_DEFAULT_MAX_M,
    WALK_MAX_MIN,
    WALK_SPEED_MS,
)
from .coordinator import DutchBusConfigEntry, StopCoordinator
from .parser import distance_m
from .profiles import stop_defaults
from .sensor import DutchBusEntity


async def async_setup_entry(
    hass: HomeAssistant, entry: DutchBusConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    coordinators = entry.runtime_data.coordinators.values()
    async_add_entities([*(ProximityRadius(c) for c in coordinators), *(WalkingTime(c) for c in coordinators)])


class ProximityRadius(DutchBusEntity, RestoreNumber):
    _attr_entity_category = EntityCategory.CONFIG
    _attr_native_min_value = MIN_RADIUS
    _attr_native_max_value = MAX_RADIUS
    _attr_native_step = 50
    _attr_mode = NumberMode.BOX
    _attr_native_unit_of_measurement = UnitOfLength.METERS

    def __init__(self, coordinator: StopCoordinator) -> None:
        super().__init__(coordinator, "proximity_radius")
        self._attr_native_value = stop_defaults(coordinator.entry.options, coordinator.stop)[CONF_DEFAULT_RADIUS]

    @property
    def available(self) -> bool:
        return True

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        last = await self.async_get_last_number_data()
        if last and last.native_value is not None:
            self._attr_native_value = int(last.native_value)
        self.coordinator.proximity_radius = int(self._attr_native_value or DEFAULT_PROXIMITY_RADIUS)

    async def async_set_native_value(self, value: float) -> None:
        self._attr_native_value = int(value)
        self.coordinator.proximity_radius = int(value)
        self.async_write_ha_state()
        tracker = self.coordinator.entry.runtime_data.tracker
        if tracker:
            tracker.evaluate(self.coordinator, trigger=False)


def default_walking_time(hass: HomeAssistant, coordinator: StopCoordinator) -> int:
    """Minutes to walk from home (the Home Assistant location) to the stop at about 5 km/h; 0 when far away."""
    loc = coordinator.location
    if loc is None:
        return 0
    meters = distance_m(loc[0], loc[1], hass.config.latitude, hass.config.longitude)
    if meters > WALK_DEFAULT_MAX_M:
        return 0  # not a stop you walk to from home
    return max(1, math.ceil(meters / WALK_SPEED_MS / 60))


class WalkingTime(DutchBusEntity, RestoreNumber):
    """Walking time from home to the stop; 0 = not a stop you walk to (no 'Leave home' time)."""

    _attr_entity_category = EntityCategory.CONFIG
    _attr_native_min_value = 0
    _attr_native_max_value = WALK_MAX_MIN
    _attr_native_step = 1
    _attr_mode = NumberMode.BOX
    _attr_native_unit_of_measurement = UnitOfTime.MINUTES
    _attr_icon = "mdi:walk"

    def __init__(self, coordinator: StopCoordinator) -> None:
        super().__init__(coordinator, "walking_time")
        self._attr_native_value = 0

    @property
    def available(self) -> bool:
        return True

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        last = await self.async_get_last_number_data()
        if last and last.native_value is not None:
            self._attr_native_value = int(last.native_value)
        else:
            self._attr_native_value = default_walking_time(self.hass, self.coordinator)
        self.coordinator.walking_time_min = int(self._attr_native_value or 0)
        if self.coordinator.walking_time_min:
            self.coordinator.async_update_listeners()  # 'Leave home' was written before this value was known

    async def async_set_native_value(self, value: float) -> None:
        self._attr_native_value = int(value)
        self.coordinator.walking_time_min = int(value)
        self.async_write_ha_state()
        self.coordinator.async_update_listeners()  # 'Leave home' follows right away
