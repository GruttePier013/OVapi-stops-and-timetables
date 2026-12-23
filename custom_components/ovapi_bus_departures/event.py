"""Event entities per stop: a bus is cancelled, gets a delay or starts driving, and messages of the operator."""
from __future__ import annotations

from datetime import datetime
from typing import Any

from homeassistant.components.event import EventEntity
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from .const import DOMAIN
from .coordinator import DutchBusConfigEntry, StopCoordinator
from .sensor import DutchBusEntity

NONE = "none"  # nothing to report (yet), instead of an unknown state
EVENT_TYPES = ["cancelled", "delayed", "live", NONE]
NOTIFICATION_TYPES = ["new", "ended", NONE]


async def async_setup_entry(
    hass: HomeAssistant, entry: DutchBusConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    groups, registry = entry.runtime_data.groups, er.async_get(hass)
    for c in entry.runtime_data.coordinators.values():
        if old := registry.async_get_entity_id("event", DOMAIN, f"{c.key}_messages"):
            registry.async_remove(old)  # its name in a test version of 2.0.0
        async_add_entities([DepartureEvents(c), Notifications(c)], config_subentry_id=groups.get(c.key))


class DepartureEvents(DutchBusEntity, EventEntity):
    """Fires ``cancelled``, ``delayed`` and ``live`` with the line, destination, times and delay as attributes.

    ``none`` once, for a new stop. After a restart Home Assistant brings back the last event.
    """

    _attr_event_types = EVENT_TYPES

    def __init__(self, coordinator: StopCoordinator) -> None:
        super().__init__(coordinator, "departure_events")

    @property
    def available(self) -> bool:
        return True

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        if self.state is None:
            self._trigger_event(NONE)
        self.async_on_remove(self.coordinator.async_add_event_listener(self._handle_event))

    @callback
    def _handle_event(self, event_type: str, attributes: dict[str, Any]) -> None:
        self._trigger_event(event_type, attributes)
        self.async_write_ha_state()


def _shown(message: dict[str, Any]) -> dict[str, Any]:
    def moment(seconds: float | None) -> str | None:
        return dt_util.as_local(dt_util.utc_from_timestamp(seconds)).isoformat() if seconds else None

    return {"message": message["message"], "from": moment(message["from"]), "until": moment(message["until"])}


class Notifications(DutchBusEntity, EventEntity):
    """Fires ``new`` and ``ended`` for a message of the operator; ``other_messages`` has the others that apply now.

    ``none`` when there is no message (left).
    """

    _attr_event_types = NOTIFICATION_TYPES
    _fetched: datetime | None = None
    _texts: list[str]  # what the attributes were last written with

    def __init__(self, coordinator: StopCoordinator) -> None:
        super().__init__(coordinator, "notifications")
        self._texts = []

    @property
    def available(self) -> bool:
        return True  # they do not come with the departures

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        c = self.coordinator
        if self.state is None:
            self._trigger_event(NONE)
        self.async_on_remove(c.api.alerts.async_follow(c.key, c.quay_codes, self._compare))
        self.async_on_remove(c.async_add_tick_listener(self._handle_tick))

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        current = [m["message"] for m in self.coordinator.alerts()]
        shown = self.state_attributes.get("message")  # the message of the last event
        others = [m for m in current if m != shown]
        # plain texts: Home Assistant shows a list with fields as raw code
        return {"count": len(current), **({"other_messages": others} if others else {})}

    @callback
    def _handle_tick(self) -> None:
        self.coordinator.api.alerts.async_check()
        self._compare()  # a message starts and ends at its own time

    @callback
    def _handle_coordinator_update(self) -> None:
        data = self.coordinator.data
        if data and data["fetched"] != self._fetched:
            self._fetched = data["fetched"]
            self.coordinator.api.alerts.async_check(refreshed=True)

    @callback
    def _compare(self) -> None:
        c = self.coordinator
        if not c.api.alerts.loaded:
            return
        current = c.alerts()
        ended, new = c.api.alerts.async_changes(c.key, current)
        if self.state_attributes["event_type"] == NONE and not ended:
            new = current  # told before, but Home Assistant lost the state of this entity
        for kind, messages in (("ended", ended), ("new", new)):
            for message in messages:
                self._trigger_event(kind, _shown(message))
                self.async_write_ha_state()
        if not current and self.state_attributes["event_type"] != NONE:
            self._trigger_event(NONE)
            self.async_write_ha_state()
        if (texts := [m["message"] for m in current]) != self._texts:  # also without an event, such as after a restart
            self._texts = texts
            self.async_write_ha_state()
            c.async_update_listeners()  # Departures and the departure board card show them too
