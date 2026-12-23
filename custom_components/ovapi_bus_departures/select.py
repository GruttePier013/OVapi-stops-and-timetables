"""Selects per stop: refresh schedule, zone refresh frequency, zone stop-after (restored after a restart)."""
from __future__ import annotations

from typing import Any

from homeassistant.components.select import SelectEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity

from .const import (
    CONF_DEFAULT_SCHEDULE,
    CONF_DEFAULT_ZONE_INTERVAL,
    CONF_DEFAULT_ZONE_STOP_AFTER,
)
from .coordinator import DutchBusConfigEntry, StopCoordinator
from .profiles import stop_defaults
from .schedules import (
    DEFAULT_SCHEDULE,
    DEFAULT_ZONE_INTERVAL,
    DEFAULT_ZONE_STOP_AFTER,
    HEAVY_REQUESTS_PER_DAY,
    SCHEDULES,
    ZONE_INTERVALS,
    ZONE_STOP_AFTER,
    requests_per_day,
)
from .sensor import DutchBusEntity


async def async_setup_entry(
    hass: HomeAssistant, entry: DutchBusConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    groups = entry.runtime_data.groups
    for c in entry.runtime_data.coordinators.values():
        async_add_entities([RefreshSchedule(c), ZoneRefreshFrequency(c), ZoneStopAfter(c)], config_subentry_id=groups.get(c.key))


class RefreshSchedule(DutchBusEntity, SelectEntity, RestoreEntity):
    """How often this stop refreshes itself (besides the Refresh button)."""

    _attr_entity_category = EntityCategory.CONFIG
    _attr_options = list(SCHEDULES)

    def __init__(self, coordinator: StopCoordinator) -> None:
        super().__init__(coordinator, "refresh_schedule")
        self._attr_current_option = stop_defaults(coordinator.entry.options, coordinator.stop)[CONF_DEFAULT_SCHEDULE]

    @property
    def available(self) -> bool:
        return True  # the schedule can be set even when OVapi does not answer

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        per_day = requests_per_day(self._attr_current_option or "never")
        key = "explain_refresh_schedule_heavy" if per_day >= HEAVY_REQUESTS_PER_DAY else "explain_refresh_schedule"
        return {"requests_per_day": per_day, "explanation": self.coordinator.t(key, count=per_day)}

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        last = await self.async_get_last_state()
        if last and last.state in SCHEDULES:
            self._attr_current_option = last.state
        self.coordinator.set_schedule(self._attr_current_option or DEFAULT_SCHEDULE)

    async def async_select_option(self, option: str) -> None:
        self._attr_current_option = option
        self.coordinator.set_schedule(option)
        self.async_write_ha_state()


class _ZoneSelect(DutchBusEntity, SelectEntity, RestoreEntity):
    """Base of the two zone selects: restore the last value and apply it to the coordinator."""

    _attr_entity_category = EntityCategory.CONFIG
    _options_map: dict[str, Any]

    @property
    def available(self) -> bool:
        return True

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        last = await self.async_get_last_state()
        if last and last.state in self._options_map:
            self._attr_current_option = last.state
        self._apply()

    def _apply(self) -> None:  # pragma: no cover - overridden
        raise NotImplementedError

    async def async_select_option(self, option: str) -> None:
        self._attr_current_option = option
        self._apply()
        self.async_write_ha_state()


class ZoneRefreshFrequency(_ZoneSelect):
    """How often the stop refreshes while someone is in the zone (only when 'refresh in zone' is on).

    'on_entry' refreshes only at the moment someone enters the zone.
    """

    _attr_options = list(ZONE_INTERVALS)
    _options_map = ZONE_INTERVALS

    def __init__(self, coordinator: StopCoordinator) -> None:
        super().__init__(coordinator, "zone_refresh")
        self._attr_current_option = stop_defaults(coordinator.entry.options, coordinator.stop)[CONF_DEFAULT_ZONE_INTERVAL]

    def _apply(self) -> None:
        self.coordinator.zone_interval_min = ZONE_INTERVALS[self._attr_current_option or DEFAULT_ZONE_INTERVAL]
        self.coordinator.apply_zone_settings()


class ZoneStopAfter(_ZoneSelect):
    """After how many minutes per visit refreshing in the zone stops (even if you are still there)."""

    _attr_options = list(ZONE_STOP_AFTER)
    _options_map = ZONE_STOP_AFTER

    def __init__(self, coordinator: StopCoordinator) -> None:
        super().__init__(coordinator, "zone_stop_after")
        self._attr_current_option = stop_defaults(coordinator.entry.options, coordinator.stop)[CONF_DEFAULT_ZONE_STOP_AFTER]

    def _apply(self) -> None:
        self.coordinator.zone_stop_after_min = ZONE_STOP_AFTER[self._attr_current_option or DEFAULT_ZONE_STOP_AFTER]
        self.coordinator.apply_zone_settings()
