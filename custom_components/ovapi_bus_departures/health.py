"""Persistent bookkeeping per stop: since when does OVapi return nothing at all, and its recent refresh triggers."""
from __future__ import annotations

from datetime import datetime
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import DOMAIN, TRIGGER_HISTORY

STORE_VERSION = 1
SAVE_DELAY = 30  # seconds: changes are rare, so one delayed write is enough


class StopHealth:
    """Used for the 'stop without departures' repair issue; survives restarts."""

    def __init__(self, hass: HomeAssistant) -> None:
        self._store: Store[dict[str, str]] = Store(hass, STORE_VERSION, f"{DOMAIN}.stop_health")
        self._empty_since: dict[str, str] = {}

    async def async_load(self) -> None:
        data = await self._store.async_load()
        if isinstance(data, dict):
            self._empty_since = {k: v for k, v in data.items() if isinstance(k, str) and isinstance(v, str)}

    def empty_since(self, key: str) -> datetime | None:
        raw = self._empty_since.get(key)
        return dt_util.parse_datetime(raw) if raw else None

    def set_empty_since(self, key: str, when: datetime | None) -> None:
        if when is None:
            if self._empty_since.pop(key, None) is None:
                return
        elif key in self._empty_since:
            return  # keep the first moment
        else:
            self._empty_since[key] = when.isoformat()
        self._store.async_delay_save(lambda: dict(self._empty_since), SAVE_DELAY)


def get_health(hass: HomeAssistant) -> StopHealth:
    """One bookkeeping object per Home Assistant (shared by all entries and reloads)."""
    store = hass.data.setdefault(DOMAIN, {})
    if "health" not in store:
        store["health"] = StopHealth(hass)
    return store["health"]


TRIGGER_SAVE_DELAY = 60  # seconds: triggers can come in bursts; one write a minute (and on shutdown) is enough


class TriggerLog:
    """The recent refresh triggers per stop, so they can still be looked back after a restart."""

    def __init__(self, hass: HomeAssistant) -> None:
        self._store: Store[dict[str, list[dict[str, str]]]] = Store(hass, STORE_VERSION, f"{DOMAIN}.refresh_triggers")
        self._triggers: dict[str, list[dict[str, str]]] = {}
        self._loaded = False

    async def async_load(self) -> None:
        if self._loaded:
            return
        self._loaded = True
        data = await self._store.async_load()
        if isinstance(data, dict):
            self._triggers = {
                key: [_clean(t) for t in items if isinstance(t, dict)][:TRIGGER_HISTORY]
                for key, items in data.items()
                if isinstance(key, str) and isinstance(items, list)
            }

    def get(self, key: str) -> list[dict[str, str]]:
        """Newest first."""
        return list(self._triggers.get(key, []))

    def set(self, key: str, triggers: list[dict[str, str]]) -> None:
        self._triggers[key] = triggers[:TRIGGER_HISTORY]
        self._store.async_delay_save(lambda: dict(self._triggers), TRIGGER_SAVE_DELAY)

    def remove(self, key: str) -> None:
        if self._triggers.pop(key, None) is not None:
            self._store.async_delay_save(lambda: dict(self._triggers), TRIGGER_SAVE_DELAY)


def _clean(item: dict[str, Any]) -> dict[str, str]:
    return {k: str(item.get(k, "")) for k in ("at", "trigger", "result")}


def get_trigger_log(hass: HomeAssistant) -> TriggerLog:
    store = hass.data.setdefault(DOMAIN, {})
    if "trigger_log" not in store:
        store["trigger_log"] = TriggerLog(hass)
    return store["trigger_log"]
