"""OV Timetables: departure times of buses (and trams, metro, ferries) via OVapi."""
from __future__ import annotations

import asyncio
import hashlib
import logging
from datetime import timedelta
from pathlib import Path
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers import restore_state, translation
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.typing import ConfigType

from .api import TLS_FAILED, get_api
from .assist import async_setup_assist
from .const import (
    CONF_API_MAX_ERRORS,
    CONF_API_SPACING,
    CONF_LINE_SENSORS,
    CONF_PERSONS,
    CONF_STOPS,
    DEFAULT_LINE_SENSORS,
    DOMAIN,
    FIRST_REFRESH_TIMEOUT,
    INTEGRATION_VERSION,
    NDOV_OUTDATED_DAYS,
    PLATFORMS,
    STATIC_URL,
    TRIG_STARTUP,
)
from .coordinator import DutchBusConfigEntry, DutchBusData, StopCoordinator, dead_issue_id, issue_id
from .defaults import get_protection
from .groups import async_group_stops, async_update_titles, stops_of_removed_groups
from .health import get_health, get_trigger_log
from .proximity import ProximityTracker
from .services import async_register_services
from .static_files import async_register_static
from .stops import get_stops, stop_key
from .texts import Texts

_LOGGER = logging.getLogger(__name__)
ISSUE_NDOV_OUTDATED = "ndov_outdated"
ISSUE_API_PAUSED = "api_paused"
ISSUE_OVAPI_INSECURE = "ovapi_insecure"  # up to 1.1.0 (unverified fallback); only deleted, never created now
ISSUE_OVAPI_TLS_FAILED = "ovapi_tls_failed"  # OVapi certificate not accepted (see tls.py)
STARTUP_PARALLEL = 5  # at most this many stops fetch at the same time during the first refresh
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)
CARD = "ovapi-departure-board.js"


def card_url() -> str:
    """The address of our script; it changes with the content, so a browser or phone never keeps an old one."""
    content = (Path(__file__).parent / "static" / CARD).read_bytes()
    return f"{STATIC_URL}/{CARD}?v={INTEGRATION_VERSION}-{hashlib.sha256(content).hexdigest()[:8]}"


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    if await async_register_static(hass) and "frontend" in hass.config.components:  # the departure board card, in every dashboard
        from homeassistant.components.frontend import add_extra_js_url  # noqa: PLC0415

        add_extra_js_url(hass, await hass.async_add_executor_job(card_url))

    async_register_services(hass)
    return True


def _make_outage_handler(hass: HomeAssistant, api):
    """Create/delete a repair issue when the API pauses automatic refreshes after repeated errors."""

    def handler(outage: bool) -> None:
        if outage:
            ir.async_create_issue(
                hass,
                DOMAIN,
                ISSUE_API_PAUSED,
                is_fixable=False,
                severity=ir.IssueSeverity.WARNING,
                translation_key=ISSUE_API_PAUSED,
                translation_placeholders={"errors": str(api.consecutive_errors)},
            )
        else:
            ir.async_delete_issue(hass, DOMAIN, ISSUE_API_PAUSED)

    return handler


def _make_tls_handler(hass: HomeAssistant):
    """Repair issue while OVapi cannot be reached because its certificate is not accepted."""

    def handler(state: str) -> None:
        if state == TLS_FAILED:
            ir.async_create_issue(
                hass,
                DOMAIN,
                ISSUE_OVAPI_TLS_FAILED,
                is_fixable=False,
                severity=ir.IssueSeverity.WARNING,
                translation_key=ISSUE_OVAPI_TLS_FAILED,
            )
        else:
            ir.async_delete_issue(hass, DOMAIN, ISSUE_OVAPI_TLS_FAILED)

    return handler


async def async_migrate_entry(hass: HomeAssistant, entry: DutchBusConfigEntry) -> bool:
    """1.1 -> 1.2: line sensors became optional (off for new entries); entries made before keep them."""
    if entry.version > 1:
        return False  # a newer version of the integration made this entry
    if entry.minor_version < 2:
        options = dict(entry.options)
        options.setdefault(CONF_LINE_SENSORS, True)
        hass.config_entries.async_update_entry(entry, options=options, minor_version=2)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: DutchBusConfigEntry) -> bool:
    protection = get_protection(entry.options)
    api = get_api(hass)
    api.configure(
        spacing=protection[CONF_API_SPACING],
        max_errors=protection[CONF_API_MAX_ERRORS],
    )
    api.on_outage_change = _make_outage_handler(hass, api)
    api.on_tls_change = _make_tls_handler(hass)
    for issue in (ISSUE_API_PAUSED, ISSUE_OVAPI_INSECURE, ISSUE_OVAPI_TLS_FAILED):
        ir.async_delete_issue(hass, DOMAIN, issue)  # fresh state after a reload
    stops = get_stops(entry)
    texts = Texts(await translation.async_get_translations(hass, hass.config.language, "exceptions", [DOMAIN]))

    health = get_health(hass)
    await health.async_load()
    trigger_log = get_trigger_log(hass)
    await trigger_log.async_load()
    coordinators: dict[str, StopCoordinator] = {}
    for stop in stops:
        coordinator = StopCoordinator(hass, entry, api, stop, texts, health, trigger_log)
        coordinators[coordinator.key] = coordinator

    # First refresh, only for stops in use (a schedule, 'refresh when empty', or a stop added just now): in the
    # background, at most STARTUP_PARALLEL stops at a time and combined into few OVapi requests, so a slow OVapi
    # does not hold up Home Assistant. We wait at most FIRST_REFRESH_TIMEOUT seconds so those entities have a value.
    in_use = [c for c in coordinators.values() if _refreshes_by_itself(hass, c)]
    first = entry.async_create_background_task(hass, _async_first_refresh(in_use), f"{DOMAIN} first refresh")
    await asyncio.wait({first}, timeout=FIRST_REFRESH_TIMEOUT)

    entry.runtime_data = DutchBusData(api=api, coordinators=coordinators, options=dict(entry.options))

    # Removed stops: clean up the device
    dev_reg = dr.async_get(hass)
    current = set(coordinators)
    for device in dr.async_entries_for_config_entry(dev_reg, entry.entry_id):
        ids = {i[1] for i in device.identifiers if i[0] == DOMAIN}
        if ids and not ids & current:
            dev_reg.async_remove_device(device.id)  # a device belongs to a single config entry
            for key in ids:
                ir.async_delete_issue(hass, DOMAIN, dead_issue_id(key))
                health.set_empty_since(key, None)
                trigger_log.remove(key)

    registry = er.async_get(hass)
    for old in er.async_entries_for_config_entry(registry, entry.entry_id):
        unique_id = old.unique_id or ""
        if old.domain == "sensor" and "_line_" in unique_id and not entry.options.get(CONF_LINE_SENSORS, DEFAULT_LINE_SENSORS):
            registry.async_remove(old.entity_id)  # line sensors are switched off
        if old.domain == "device_tracker":  # a sensor since 0.8
            registry.async_remove(old.entity_id)
        if old.domain == "binary_sensor" and not unique_id.endswith("_paused"):  # the old 'person nearby' sensor
            registry.async_remove(old.entity_id)
    entry.runtime_data.groups = await async_group_stops(hass, entry, {k: c.location for k, c in coordinators.items()})
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    # Start proximity only after the entities restored their settings (radius, on/off)
    tracker = ProximityTracker(hass, coordinators, list(entry.options.get(CONF_PERSONS, [])))
    entry.runtime_data.tracker = tracker
    entry.async_on_unload(tracker.async_start())
    entry.async_on_unload(entry.add_update_listener(_async_options_updated))
    entry.async_on_unload(async_setup_assist(hass))  # 'when does the bus leave?' (one entry per installation)
    # Someone already near a stop that did not refresh above: refresh it now, as if they just arrived
    near = [c for c in coordinators.values() if c not in in_use and c.refresh_on_approach and c.nearby]
    if near:
        entry.async_create_background_task(hass, _async_first_refresh(near), f"{DOMAIN} refresh near")

    # Repair issue when the NDOV stop file is too old (now and then daily)
    async def _check(_now: object = None) -> None:
        await _async_check_ndov_age(hass, api)

    entry.async_create_background_task(hass, _check(), f"{DOMAIN} stop file age")
    entry.async_on_unload(async_track_time_interval(hass, _check, timedelta(days=1)))
    return True


def _refreshes_by_itself(hass: HomeAssistant, coordinator: StopCoordinator) -> bool:
    """Should this stop refresh when Home Assistant starts or the entry reloads?

    Only when it refreshes by itself anyway: a schedule other than 'never', or 'refresh when empty' on. A stop on
    'never' waits for its own triggers (button, action, zone): the chosen schedule is the limit, also at a restart.
    A stop added just now (no saved settings yet) refreshes once, so it shows that it works. The entities restore
    their settings only later, so this reads what they saved.
    """
    try:
        ent_reg = er.async_get(hass)
        saved = restore_state.async_get(hass)

        def last(platform: str, key: str) -> str | None:
            entity_id = ent_reg.async_get_entity_id(platform, DOMAIN, f"{coordinator.key}_{key}")
            stored = _stored_state(saved, entity_id) if entity_id else None
            return stored.state.state if stored else None

        schedule = last("select", "refresh_schedule")
        if schedule is None:
            return True
        return schedule != "never" or last("switch", "refresh_when_empty") == "on"
    except Exception:  # noqa: BLE001 - never let this check stop the integration from loading
        _LOGGER.debug("Could not read the saved settings of %s, refreshing it once", coordinator.log_name, exc_info=True)
        return True


def _stored_state(saved: Any, entity_id: str) -> Any:
    """The state an entity saved before the restart, on old and new Home Assistant versions.

    Home Assistant 2026.11 replaced the dict 'last_states' with the method 'async_get_stored_state'.
    """
    if (getter := getattr(saved, "async_get_stored_state", None)) is not None:
        return getter(entity_id)
    return getattr(saved, "last_states", {}).get(entity_id)


async def _async_first_refresh(coordinators: list[StopCoordinator]) -> None:
    limit = asyncio.Semaphore(STARTUP_PARALLEL)

    async def one(coordinator: StopCoordinator) -> None:
        async with limit:
            await coordinator.async_auto_refresh(TRIG_STARTUP)

    await asyncio.gather(*(one(c) for c in coordinators))


async def _async_check_ndov_age(hass: HomeAssistant, api) -> None:
    """Raise a repair issue when the stop file is older than NDOV_OUTDATED_DAYS; remove it when the file is fresh again."""
    try:
        info = await api.async_chb_info()
    except Exception:  # noqa: BLE001
        _LOGGER.debug("Determining the age of the stop file failed", exc_info=True)
        return
    if info and info["file_age_days"] > NDOV_OUTDATED_DAYS:
        ir.async_create_issue(
            hass,
            DOMAIN,
            ISSUE_NDOV_OUTDATED,
            is_fixable=False,
            severity=ir.IssueSeverity.WARNING,
            translation_key=ISSUE_NDOV_OUTDATED,
            translation_placeholders={"days": str(info["file_age_days"]), "limit": str(NDOV_OUTDATED_DAYS)},
        )
    else:
        ir.async_delete_issue(hass, DOMAIN, ISSUE_NDOV_OUTDATED)


async def async_unload_entry(hass: HomeAssistant, entry: DutchBusConfigEntry) -> bool:
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded:
        api = get_api(hass)
        api.on_outage_change = api.on_tls_change = None  # no callback into an unloaded entry
        for issue in (ISSUE_API_PAUSED, ISSUE_OVAPI_INSECURE, ISSUE_OVAPI_TLS_FAILED):
            ir.async_delete_issue(hass, DOMAIN, issue)
        for key in entry.runtime_data.coordinators:  # no stale 'stop paused' repair issues
            ir.async_delete_issue(hass, DOMAIN, issue_id(key))
    return unloaded


async def async_remove_config_entry_device(
    hass: HomeAssistant, entry: DutchBusConfigEntry, device: dr.DeviceEntry
) -> bool:
    """Deleting a stop's device removes that stop from the configuration (same as Configure -> remove)."""
    ids = {i[1] for i in device.identifiers if i[0] == DOMAIN}
    stops = get_stops(entry)
    remaining = [s for s in stops if stop_key(s) not in ids]
    if len(remaining) != len(stops):
        # the update listener reloads the entry, which also cleans up the stop's entities and issues
        hass.config_entries.async_update_entry(entry, options={**entry.options, CONF_STOPS: remaining})
    return True


# Options that change which entities exist: these need a reload. Everything else is applied live.
RELOAD_OPTIONS = (CONF_STOPS, CONF_LINE_SENSORS)


async def _async_options_updated(hass: HomeAssistant, entry: DutchBusConfigEntry) -> None:
    data = entry.runtime_data
    old, new = data.options, dict(entry.options)
    if gone := set(stops_of_removed_groups(entry, data.groups)):  # a whole province was deleted: its stops go too
        kept = [s for s in get_stops(entry) if stop_key(s) not in gone]
        if len(kept) != len(get_stops(entry)):
            hass.config_entries.async_update_entry(entry, options={**new, CONF_STOPS: kept})  # calls this again
            return
    if any(old.get(key) != new.get(key) for key in RELOAD_OPTIONS):
        await hass.config_entries.async_reload(entry.entry_id)
        return
    data.options = new
    async_update_titles(hass, entry, data.groups)  # after renaming a group
    protection = get_protection(new)
    data.api.configure(spacing=protection[CONF_API_SPACING], max_errors=protection[CONF_API_MAX_ERRORS])
    for coordinator in data.coordinators.values():
        coordinator.apply_options(new)
    if data.tracker is not None:
        data.tracker.persons = set(new.get(CONF_PERSONS, []))
        for coordinator in data.coordinators.values():
            data.tracker.evaluate(coordinator, trigger=False)
