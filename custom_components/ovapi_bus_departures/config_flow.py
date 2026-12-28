"""Config and options flow: general questions, search stops, how often to refresh, edit, remove, settings.

    Setup (questions, search, map, which stop) -> Stop -> Settings -> Finish

The same steps serve the first installation and *Configure*. Every screen fits without scrolling; what is rarely
needed is under *More options*. ``flow_view.py`` draws the progress line and the summary.
"""
from __future__ import annotations

import asyncio
import logging
import re
from collections import Counter
from collections.abc import Iterable, Sequence
from typing import TYPE_CHECKING, Any, cast

import voluptuous as vol
from homeassistant import config_entries
from homeassistant.const import ATTR_FRIENDLY_NAME, CONF_NAME, STATE_ON
from homeassistant.core import callback
from homeassistant.data_entry_flow import FlowResultType, section
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import selector, translation
from homeassistant.util import dt as dt_util

from . import flow_view as view
from .api import AddressNotFound, get_api, scaled
from .back import async_register_flow
from .chb import compass, split_platform
from .const import (
    ACTIVITIES,
    CONF_API_MAX_ERRORS,
    CONF_API_SPACING,
    CONF_DEFAULT_APPROACH_ONLY,
    CONF_DEFAULT_RADIUS,
    CONF_DEFAULT_REFRESH_ON_ZONE,
    CONF_DEFAULT_REFRESH_WHEN_EMPTY,
    CONF_DEFAULT_SCHEDULE,
    CONF_DEFAULT_ZONE_INTERVAL,
    CONF_DEFAULT_ZONE_STOP_AFTER,
    CONF_DELAY_EVENT_MIN,
    CONF_DESTINATIONS,
    CONF_FOLLOW,
    CONF_IGNORE_ACTIVITIES,
    CONF_LINE_SENSORS,
    CONF_LINES,
    CONF_LIVE_ONLY,
    CONF_LOCATION,
    CONF_MAP_LOGO,
    CONF_MARKER,
    CONF_MARKER_RESET,
    CONF_MAX_ERRORS,
    CONF_MINUTE_UPDATES,
    CONF_MODES,
    CONF_ORIGIN,
    CONF_PERSONS,
    CONF_REFRESH_NDOV,
    CONF_SECTION_PROTECTION,
    CONF_SETTINGS,
    CONF_STALE_HOURS,
    CONF_STOPS,
    CONF_WORKDAY_ENTITY,
    CONF_ZONE_COOLDOWN,
    DEFAULT_DELAY_EVENT_MIN,
    DEFAULT_IGNORE_ACTIVITIES,
    DEFAULT_LINE_SENSORS,
    DEFAULT_PROXIMITY_RADIUS,
    DEFAULT_RADIUS,
    DEFAULT_STALE_HOURS,
    DEFAULT_ZONE_COOLDOWN,
    DOMAIN,
    MAX_RADIUS,
    MAX_TPC_CODES,
    MIN_RADIUS,
    MODES,
    NAME,
    OBSOLETE_OPTIONS,
    OLD_NAMES,
    PLACE_RADIUS,
    PREVIEW_MAX_STOPS,
)
from .defaults import get_defaults, get_protection
from .directions import BUSY_LINES, NIGHT, SEVERAL, TOWARDS, Direction, compact, directions, is_night
from .groups import province_at
from .language import async_screen_language
from .names import async_forget_device_name
from .parser import clean_town, distance_m, parse_codes, parse_lines, sort_lines, sorted_lines
from .privacy import error_details
from .profiles import BOARD, CUSTOM, OCCASIONAL, ROUTINE, USES, settings_of, stop_defaults, use_of
from .proximity import in_home_zone
from .schedules import SCHEDULES, ZONE_INTERVALS, ZONE_STOP_AFTER
from .static_files import async_load_script
from .stops import get_stops, stop_key

_LOGGER = logging.getLogger(__name__)

# Fields that only exist in the flow
CONF_QUERY = "query"
CONF_MAP = "map"
CONF_MORE = "more"
CONF_STOP = "stop"
CONF_REMOVE = "remove"
CONF_USE = "use"
CONF_HIDDEN = "hidden"
CONF_NEXT = "next"
SEARCH_AGAIN, SKIP_UNUSED, ADD_ANYWAY = "search_again", "skip_unused", "add_anyway"
CONF_ZONE = "zone"
CONF_INTERVAL = "interval"
CONF_APPROACH = "approach"
CONF_STOP_AFTER = "stop_after"
CONF_EMPTY = "empty"
CONF_SCHEDULE = "schedule"
CONF_RADIUS = "radius"
CONF_PRESENCE = "presence"
CONF_WORKDAYS = "workdays"
CONF_DISPLAY = "display"

SHOWN_DIRECTIONS = 3  # of a busy stop in the list of found stops
EXAMPLE_ADDRESS = "Neude, Utrecht"  # shown when the home address is not known
EXAMPLE_PLACE = (52.0929, 5.1184)
MAX_PLACES = 12  # groups when choosing a stop, and stops when choosing lines; the translations have a title for each
# The position Home Assistant starts with before someone sets their home (onboarding map: Amsterdam)
UNSET_LOCATIONS = ((0.0, 0.0), (52.3731339, 4.8903147))
PROGRESS_AFTER_S = 1.0  # work that is done sooner gets no progress screen
PROGRESS_SETTLE_S = 1.0


def _select(
    options: list[dict[str, str]], multiple: bool = False, listing: bool = True, custom: bool = False
) -> selector.SelectSelector:
    """Tick boxes or radio buttons (``listing``), or a dropdown whose choices become chips."""
    return selector.SelectSelector(
        selector.SelectSelectorConfig(
            options=cast("list[selector.SelectOptionDict]", options),
            multiple=multiple,
            custom_value=custom,
            mode=selector.SelectSelectorMode.LIST if listing else selector.SelectSelectorMode.DROPDOWN,
        )
    )


def _chips(options: tuple[str, ...], key: str) -> selector.SelectSelector:
    """Several choices with translated names, shown as chips."""
    return selector.SelectSelector(
        selector.SelectSelectorConfig(
            options=list(options), multiple=True, mode=selector.SelectSelectorMode.DROPDOWN, translation_key=key
        )
    )


def _number(minimum: float, maximum: float, step: float = 1, unit: str | None = None) -> selector.NumberSelector:
    return selector.NumberSelector(
        selector.NumberSelectorConfig(
            min=minimum,
            max=maximum,
            step=step,
            mode=selector.NumberSelectorMode.BOX,
            **({"unit_of_measurement": unit, "translation_key": "unit"} if unit else {}),
        )
    )


EVERYONE = "everyone"  # a choice on the screens only: what is stored is an empty list


def _picked_persons(value: Iterable[str] | None) -> list[str]:
    """Without anyone in particular it is everyone; with someone next to 'Everyone', that one is what was meant."""
    return [person for person in value or [] if person != EVERYONE]


def _meters() -> selector.NumberSelector:
    return _number(MIN_RADIUS, MAX_RADIUS, 50, "m")


def _clamp_radius(value: Any, fallback: int) -> int:
    try:
        return int(min(max(float(value), MIN_RADIUS), MAX_RADIUS))
    except (TypeError, ValueError):
        return fallback


def _presence_fields(options: dict[str, Any]) -> dict[Any, Any]:
    """During which activities of the companion app someone does not count as near (general questions and settings)."""
    return {
        vol.Optional(
            CONF_IGNORE_ACTIVITIES, default=list(options.get(CONF_IGNORE_ACTIVITIES, DEFAULT_IGNORE_ACTIVITIES))
        ): _chips(ACTIVITIES, "activity"),
    }


def _protection_fields(values: dict[str, Any]) -> dict[Any, Any]:
    """Error protection: pause a stop / the API after repeated errors, spacing between API calls."""
    p = get_protection(values)
    return {
        vol.Optional(CONF_MAX_ERRORS, default=p[CONF_MAX_ERRORS]): _number(1, 50),
        vol.Optional(CONF_API_MAX_ERRORS, default=p[CONF_API_MAX_ERRORS]): _number(1, 100),
        vol.Optional(CONF_API_SPACING, default=p[CONF_API_SPACING]): _number(0, 60, 0.5, "s"),
    }


def _display_name(info: dict[str, Any] | None, fallback: str) -> str:
    """'Voorbeeldstad, Voorbeeldlaan' (the place is not repeated if the name already starts with it)."""
    if not info or not info.get("name"):
        return fallback
    name, town = info["name"], clean_town(info.get("town"))
    if town and not name.casefold().startswith(town.casefold()):
        return f"{town}, {name}"
    return name


_MARKDOWN_SPECIAL = re.compile(r"([\\`*_{}\[\]<>()#+!|~])")


def _md(text: Any) -> str:
    """Escape Markdown in names from OVapi/NDOV before they are shown in a flow description."""
    return _MARKDOWN_SPECIAL.sub(r"\\\1", str(text))


def _split_list(text: str | None) -> list[str]:
    return [x.strip() for x in (text or "").split(",") if x.strip()]


def _same_place(a: tuple[float, float], b: tuple[float, float]) -> bool:
    return abs(a[0] - b[0]) < 1e-4 and abs(a[1] - b[1]) < 1e-4


if TYPE_CHECKING:  # the mixins run inside a ConfigFlow/OptionsFlow; tell the type checker about hass, async_show_form, ...
    _FlowBase = config_entries.ConfigFlow
else:
    _FlowBase = object


# The screens for adding a stop (*custom* belongs to both adding and changing one)
ADDING = frozenset({"general", "search", "which_stop", "select_stop", "not_in_use", "lines", "refresh", "summary"})


class StopFlowMixin(_FlowBase):
    """Search, choose and set up stops: shared by the first installation and *Configure*."""

    _language: str | None = None
    _typed = False  # a TPC code was typed: no list to choose from
    _trail: list[tuple[int, str]] = []  # the screens shown so far: position on the progress line and step
    _task: asyncio.Task | None = None
    _last_progress: float = -1.0
    _texts: dict[str, str]
    # search
    _home: tuple[float, float, str] | None = None  # position and address of the Home Assistant home
    _home_known = False
    _query: str | None = None
    _radius: int = DEFAULT_RADIUS
    _modes: list[str]
    _open_map = False  # a whole town was typed: the map is needed to say where
    _shown_map: dict[str, float] = {}  # what the map showed, to see whether it was used
    _typed_places: list[tuple[float, float]] = []  # where our script put the pin for a typed address
    # What the search field said when our script last matched it with a moved pin; None = the script did nothing yet
    _pin_texts: frozenset[str] | None = None
    _pin: tuple[tuple[float, float], str] | None = None  # the last place of the pin with its street
    _follows = 0  # counts the lookups of our script: only the last one counts
    _force_download = False
    _next_after_index: str = "resolve"
    _error: str | None = None
    _note: str = ""
    _location: tuple[float, float]
    _platform = False  # a platform was typed: say which one a stop is
    _searched: str | None = None  # the query without a stop nearby: searching again keeps its location
    _places: list[dict[str, Any]]
    # results
    _candidates: list[dict[str, Any]]
    _skipped: Sequence[dict[str, Any]] = ()  # chosen before, but OVapi does not know them
    _unknown: Sequence[dict[str, Any]] = ()  # the same, in the last check
    _total: int = 0
    _picked: list[str]
    _offer: dict[str, list[str]] = {}  # busy stop -> the lines of the chosen directions; not there: all directions
    _line_choice: dict[str, list[str]] = {}  # stop -> the lines to show; empty or not there: all of them
    # the stops being set up, or the one being edited
    _new: list[dict[str, Any]]
    _refresh: dict[str, Any]  # the settings of the chosen use
    _follow: bool
    _persons: list[str] | None = None  # for the new stops; None: nothing chosen yet, so the general choice
    _use: str = ROUTINE

    # ------------------------------------------------------------ what the two flows fill in
    def _options(self) -> dict[str, Any]:  # pragma: no cover - overridden
        raise NotImplementedError

    def _existing(self) -> list[dict[str, Any]]:
        """Stops that are already there: they are not offered again."""
        return []

    async def _async_finish_stops(self, stops: list[dict[str, Any]]):  # pragma: no cover - overridden
        raise NotImplementedError

    @callback
    def async_remove(self) -> None:
        """The flow was closed or aborted: stop a running download/search so it does not continue in the background."""
        if self._task is not None and not self._task.done():
            self._task.cancel()
        self._task = None
        super().async_remove()  # type: ignore[misc]

    # ------------------------------------------------------------ texts
    async def _async_load_texts(self) -> None:
        """Load the texts filled in here (translations category ``exceptions``) in the language of the screen."""
        if self._language is not None:
            return
        self._language = language = await async_screen_language(self.hass)
        self._texts = {
            **await translation.async_get_translations(self.hass, language, "exceptions", [DOMAIN]),
            **await translation.async_get_translations(self.hass, language, "selector", [DOMAIN]),
            **await translation.async_get_translations(self.hass, language, "title", [DOMAIN]),
            **await translation.async_get_translations(self.hass, language, "options", [DOMAIN]),
        }

    def _t(self, key: str, **values: Any) -> str:
        template = getattr(self, "_texts", {}).get(f"component.{DOMAIN}.exceptions.{key}.message", key)
        try:
            return template.format(**values)
        except (KeyError, IndexError, ValueError):  # a broken translation must not break the flow
            return key

    def _title(self) -> str:
        return self._texts.get(f"component.{DOMAIN}.title", NAME)

    def _stepper(self, position: int, adding: bool) -> dict[str, str]:
        """The progress line is about adding a stop; changing something has no such steps."""
        flow_id = self.flow_id if position != view.DONE else ""
        back = len(self._trail) > 1
        return {"stepper": view.stepper(self._language or "en", position, flow_id, back=back, line=adding)}

    def _remember(self, step_id: str, position: int) -> None:
        """Keep the way through the screens; returning to a screen forgets what came after it."""
        steps = [step for _position, step in self._trail]
        self._trail = [*self._trail[: steps.index(step_id) if step_id in steps else None], (position, step_id)]
        async_register_flow(self.hass, self)

    def go_back(self, position: int) -> bool:
        """Point the flow to the screen of a clicked step; the dialog fetches it after this. False if there is none."""
        shown = (self.cur_step or {}).get("type")
        if shown not in (FlowResultType.FORM, FlowResultType.MENU) or len(self._trail) < 2:
            return False
        *earlier, (now, _step) = self._trail
        if not 0 <= position <= now:
            return False

        def part(place: int) -> int:  # the first station covers all its dots
            return 0 if place < view.STOP else place

        if part(position) == part(now):
            found = [i for i, (place, _s) in enumerate(earlier) if place <= position]
        else:
            found = [i for i, (place, _s) in enumerate(earlier) if part(place) <= part(position)]
        self._trail = self._trail[: (found[-1] if found else 0) + 1]
        self.cur_step = {**self.cur_step, "type": FlowResultType.FORM, "step_id": self._trail[-1][1], "data_schema": None}
        return True

    def _stop_name(self, candidate: dict[str, Any]) -> str:
        """'Voorbeeldstad, Markt naar Station' ('to' in English)."""
        base = _display_name(candidate, self._t("flow_stop_at", stop=candidate["tpc"]))
        destination = candidate.get("destination")
        return self._t("flow_stop_to", stop=base, destination=destination) if destination else base

    # ------------------------------------------------------------ a busy stop, with lines in several directions
    @staticmethod
    def _directions(c: dict[str, Any]) -> list[Direction]:
        """The lines per direction; empty for a stop with few lines, or when the way of the lines is not known."""
        return directions(c["via"], c["towards"]) if len(c["towards"]) >= BUSY_LINES else []

    def _parts(self, c: dict[str, Any]) -> list[tuple[str, Direction | None]]:
        """What can be chosen of a found stop: its directions when it is a busy one, otherwise just the stop."""
        ways = compact(self._directions(c))
        return [(f"{c['id']} {way.kind} {way.town}".strip(), way) for way in ways] if len(ways) > 1 else [(c["id"], None)]

    def _towards(self, c: dict[str, Any], way: Direction | None = None) -> str:
        """'towards Noordstad, Zuidstad': where the lines of a stop go, or those of one direction; '' if not known.

        First what the other stops with this name do not have: that shows which side of the street it is.
        """
        if way and way.kind in (TOWARDS, SEVERAL):
            names = way.town.split(", ")
        else:
            names = self._goes_to(c, way.lines if way else ()) or [x for x in (c.get("destination"),) if x and not way]
            twins = [x for x in self._candidates if x is not c and (x["name"], x["town"]) == (c["name"], c["town"])]
            elsewhere = {name for x in twins for name in (*x["towards"].values(), *self._goes_to(x))}
            names.sort(key=lambda name: name in elsewhere)
        text = ""
        if names:
            some = "flow_towards_some" if len(names) > SHOWN_DIRECTIONS else "flow_towards"
            text = self._t(some, destination=", ".join(names[:SHOWN_DIRECTIONS]))
        if way and way.kind == NIGHT:
            return f"{self._t('flow_night_lines')} {text}".strip()
        return text or (self._t("flow_other_lines") if way else "")

    def _titles(self) -> dict[str, tuple[str, str, str]]:
        """(name, where it goes, compass direction) of everything that can be chosen, the same on every screen.

        The compass direction is only there when the rest does not tell two of them apart.
        """
        towns = {c["town"] for c in self._candidates if c.get("town")}
        found = {}
        for c in self._candidates:
            name = c["name"] + (f" ({c['town']})" if len(towns) > 1 and c.get("town") else "")
            for value, way in self._parts(c):
                found[value] = name, self._towards(c, way), self._side(c.get("bearing"), arrow=True)
        same = Counter((name, towards) for name, towards, _side in found.values())
        return {
            value: (name, towards, side if same[name, towards] > 1 or not towards else "")
            for value, (name, towards, side) in found.items()
        }

    def _offered(self, c: dict[str, Any]) -> list[str]:
        """The lines of the chosen directions, or all lines."""
        offer = self._offer.get(c["id"])
        return [line for line in c["towards"] if offer is None or line in offer] or list(c["towards"])

    def _pick(self, chosen: list[str]) -> None:
        """Take the choice from the list: the stops, and of a busy stop only the lines of the chosen directions."""
        self._picked = []
        for c in self._candidates:
            parts = self._parts(c)
            ways = [way for value, way in parts if value in chosen]
            if not ways:
                continue
            self._picked.append(c["id"])
            before = self._offer.get(c["id"])
            lines = [line for way in ways if way for line in way.lines] if len(ways) < len(parts) else None
            self._offer = {k: v for k, v in self._offer.items() if k != c["id"]} | ({c["id"]: lines} if lines else {})
            if lines != before:  # other directions: their lines are all on again
                self._line_choice = {**self._line_choice, c["id"]: [x for x in c["towards"] if x in lines] if lines else []}

    def _ticked(self) -> list[str]:
        """What was chosen before in the list, after going back."""
        picked = getattr(self, "_picked", [])
        return [
            value
            for c in self._candidates
            if c["id"] in picked
            for value, way in self._parts(c)
            if not way or set(way.lines) & set(self._offered(c))
        ]

    def _goes_to(self, c: dict[str, Any], lines: Sequence[str] = ()) -> list[str]:
        """Where these lines (or all of them) go: the directions, then the final stops of the lines that stay in town.

        One name means that all of them go there. The night lines only count when there is nothing else.
        """
        lines = lines or list(c["towards"])
        lines = [line for line in lines if not is_night(line)] or list(lines)
        lines.sort(key=lambda line: c["busiest"].index(line) if line in c["busiest"] else len(c["busiest"]))
        if len(lines) == 1:
            return [to] if (to := c["towards"].get(lines[0])) else []
        ways = [(d, [line for line in d.lines if line in lines]) for d in self._directions(c)]
        ways = sorted((way for way in ways if way[1]), key=lambda way: (way[0].kind != TOWARDS, -len(way[1])))
        towns = [d.town for d, _lines in ways if d.kind == TOWARDS]
        rest = [line for line in lines if not any(line in own for d, own in ways if d.kind == TOWARDS)]
        ends = [to for line in rest if (to := c["towards"].get(line))]
        ends.sort(key=lambda to: to != c.get("destination"))  # the busiest one first
        return list(dict.fromkeys([*towns, *ends]))

    def _named(self, c: dict[str, Any]) -> dict[str, Any]:
        """The stop with the destination for its name, after choosing the lines."""
        lines = self._line_choice.get(c["id"], [])
        if len(c["towards"]) >= BUSY_LINES:
            first, *more = self._goes_to(c, lines) or [""]
            return {**c, "destination": self._t("flow_and_more", name=first) if more else first}
        towards = [c["towards"][line] for line in lines if c["towards"].get(line)]
        if c.get("destination") and towards and c["destination"] not in towards:
            return {**c, "destination": towards[0]}  # none of the chosen lines goes where the name says
        return c

    def _side(self, bearing: float | None, arrow: bool = False) -> str:
        """'ZW' or 'ZW ↙': the compass direction, to tell two sides of a street apart; empty if unknown."""
        if (found := compass(bearing)) is None:
            return ""
        name = self._t(f"flow_compass_{found[1]}")
        return f"{name} {found[0]}" if arrow else name

    def _schedule_name(self, schedule: str) -> str:
        """The name of a schedule on the device."""
        return self._texts.get(f"component.{DOMAIN}.selector.refresh_schedule.options.{schedule}", schedule)

    async def _async_form(
        self,
        step_id: str,
        position: int,
        fields: dict[Any, Any],
        errors: dict[str, str] | None = None,
        last_step: bool | None = None,
        **placeholders: str,
    ):
        """A form, with the progress line on top while adding a stop."""
        await self._async_load_texts()
        adding = step_id in ADDING or (step_id == "custom" and not hasattr(self, "_edit_key"))
        self._remember(step_id, position)
        return self.async_show_form(
            step_id=step_id,
            data_schema=vol.Schema(fields),
            errors=errors or {},
            description_placeholders={**self._stepper(position, adding), **placeholders},
            last_step=last_step,
        )

    # ------------------------------------------------------------ progress ring
    def _set_progress(self, fraction: float) -> None:
        """Update the progress ring (0-100 %) if the Home Assistant version supports it."""
        fraction = round(min(max(fraction, 0.0), 1.0), 2)
        if fraction - self._last_progress < 0.01 and fraction < 1.0:
            return
        self._last_progress = fraction
        if update := getattr(self, "async_update_progress", None):
            update(fraction)

    async def _async_phase(self, step_id: str, factory, next_step, fail_step: str = "load_failed"):
        """Run one phase as a background task with a progress ring; then continue to ``next_step``."""
        direct = False
        if self._task is None:
            self._last_progress = -1.0
            self._set_progress(0.0)
            shown = asyncio.Event()

            async def work() -> None:
                await factory()
                if shown.is_set():  # finishing in the instant the progress screen appears: the screen would miss it
                    await asyncio.sleep(PROGRESS_SETTLE_S)

            self._task = self.hass.async_create_task(work())
            await asyncio.wait({self._task}, timeout=PROGRESS_AFTER_S)
            direct = self._task.done()  # quick: straight to the next screen
            if not direct:
                shown.set()
        if not self._task.done():
            return self.async_show_progress(  # type: ignore[attr-defined]
                step_id=step_id, progress_action=step_id, progress_task=self._task
            )
        task, self._task = self._task, None
        try:
            task.result()
        except Exception as err:  # noqa: BLE001
            _LOGGER.error("Phase '%s' of the stop search failed: %s", step_id, error_details(err))
            next_step = fail_step
        else:
            if callable(next_step):
                next_step = next_step()
        if direct:
            return await getattr(self, f"async_step_{next_step}")()
        return self.async_show_progress_done(next_step_id=next_step)  # type: ignore[attr-defined]

    # ------------------------------------------------------------ the stop file
    async def async_step_download(self, user_input: dict[str, Any] | None = None):
        """Download the stop file of NDOV Loket and make the index, only when it is missing, outdated or asked for."""
        api = get_api(self.hass)
        if self._task is None:
            state = await api.async_chb_state()
            if state == "fresh" and not self._force_download:
                return await getattr(self, f"async_step_{self._next_after_index}")()
            self._force_download = False

        async def fetch() -> None:
            await api.async_download_chb(scaled(self._set_progress, 0.0, 0.4))
            await api.async_build_chb_index(scaled(self._set_progress, 0.4, 1.0))

        # Without a (new) stop file the flow goes on: an older index or a TPC code still works
        return await self._async_phase("download", fetch, self._next_after_index, self._next_after_index)

    # ------------------------------------------------------------ search
    async def _async_find_home(self) -> None:
        """The home position with its address, or None when it is not set, abroad or PDOK does not answer."""
        if self._home_known:
            return
        self._home_known = True
        here = (self.hass.config.latitude, self.hass.config.longitude)
        if any(_same_place(here, unset) for unset in UNSET_LOCATIONS):
            return
        address = await get_api(self.hass).async_address(*here)
        if not address and await self.hass.async_add_executor_job(province_at, *here):
            address = self._t("flow_home")  # in the Netherlands, only its street is not known now
        if address:
            self._home = (*here, address)

    async def async_step_search(self, user_input: dict[str, Any] | None = None):
        """One field for an address, stop name or TPC code; it starts with the home address."""
        if user_input is None:
            return await self._async_show_search()
        more = user_input.get(CONF_MORE) or {}
        self._query = (user_input.get(CONF_QUERY) or "").strip()
        self._radius = _clamp_radius(user_input.get(CONF_RADIUS), self._radius)
        self._modes = [m for m in more.get(CONF_MODES) or MODES if m in MODES] or list(MODES)
        self._force_download = bool(more.get(CONF_REFRESH_NDOV))
        self._picked, self._typed = [], False
        self._offer, self._line_choice = {}, {}
        self._next_after_index = "resolve"
        if self._took_map((user_input.get(CONF_MAP) or {}).get(CONF_LOCATION)):
            self._next_after_index = "find"
            # from here on the field says what is at the pin, never the address that was there before
            self._query = await self._async_pin_text(self._location)
            self._pin_texts = frozenset((self._query,))
        self._platform = split_platform(self._query)[1] is not None
        return await self.async_step_download()

    async def _async_pin_text(self, place: tuple[float, float]) -> str:
        """The street at the pin, or 'Place on the map' when there is none nearby."""
        if self._pin is None or self._pin[0] != place:
            self._pin = place, await get_api(self.hass).async_address(*place) or self._t("flow_pin")
        return self._pin[1]

    async def async_follow(self, query: str, place: tuple[float, float] | None = None) -> dict[str, Any] | None:
        """Keep the search field and the map the same while the search screen is open (called by our script).

        A typed address or stop name answers where the pin goes, a moved pin (``place``) what the field says.
        None when the search screen is not open.
        """
        if (self.cur_step or {}).get("type") != FlowResultType.FORM or self.cur_step["step_id"] != "search":
            return None
        self._follows = turn = self._follows + 1
        query = query.strip()
        if place is not None:
            self._pin_texts = None  # the pin was moved last: until its address is known it counts anyway
            text = await self._async_pin_text(place)
            if turn == self._follows:
                self._pin_texts = frozenset((query, text))
            return {"query": text}
        self._pin_texts = frozenset()  # the field was used last
        if not query or re.fullmatch(r"[\d\s,;]+", query):  # a TPC code is a stop, not a place to search around
            return {"message": self._t("flow_map_code") if query else ""}
        try:
            lat, lon, text = await self._async_place(query)
        except AddressNotFound:
            return {"message": self._t("flow_map_not_found", query=query)}
        except Exception as err:  # noqa: BLE001 - only the map stays behind; searching itself reports what is wrong
            _LOGGER.debug("Looking up the place for the map failed: %s", type(err).__name__)
            return {"message": self._t("flow_map_failed")}
        self._typed_places = [*self._typed_places, (lat, lon)]
        return {"latitude": lat, "longitude": lon, "message": f"📍 {text}"}

    async def _async_place(self, query: str) -> tuple[float, float, str]:
        """Where a typed text is, in the same order as the search itself: home, a stop name, an address."""
        if self._home and query.casefold() == self._home[2].casefold():
            return self._home
        home, api = (self.hass.config.latitude, self.hass.config.longitude), get_api(self.hass)
        if stops := await api.async_find_stops(query, *home, getattr(self, "_modes", list(MODES))):
            return stops[0]["lat"], stops[0]["lon"], ", ".join(filter(None, (stops[0]["name"], stops[0]["town"])))
        lat, lon, text, _kind = await api.async_locate(query)
        return lat, lon, text.strip()

    def _took_map(self, picked: dict[str, Any] | None) -> bool:
        """Was a place chosen on the map? Then that counts, not the address. A changed circle counts either way."""
        shown = self._shown_map
        if not picked or not shown:
            return False
        if (radius := picked.get("radius")) is not None and abs(float(radius) - shown["radius"]) >= 1:
            self._radius = _clamp_radius(radius, DEFAULT_RADIUS)
        place = (float(picked["latitude"]), float(picked["longitude"]))
        for lat, lon in ((shown["latitude"], shown["longitude"]), *self._typed_places):
            if max(abs(place[0] - lat), abs(place[1] - lon)) < 1e-6:
                return False
        if self._pin_texts is not None and self._query not in self._pin_texts:
            return False  # something else was typed after moving the pin
        self._location, self._radius = place, _clamp_radius(radius, self._radius)
        return True

    async def _async_show_search(self):
        await self._async_load_texts()
        await self._async_find_home()
        error, self._error = self._error, None
        note, self._note = self._note, ""
        query = self._query
        if query is None:
            query = self._home[2] if self._home else EXAMPLE_ADDRESS
        wider = error == "no_stops"
        if self._home and not wider:
            intro = self._t("flow_search_home", radius=self._radius)
        else:
            intro = self._t("flow_search_other")
        info = await get_api(self.hass).async_chb_info()
        more: dict[Any, Any] = {
            vol.Optional(CONF_MODES, default=getattr(self, "_modes", list(MODES))): _chips(MODES, "mode"),
        }
        fields: dict[Any, Any] = {
            vol.Optional(CONF_QUERY, description={"suggested_value": query}): str,
        }
        radius = min(self._radius * 2, MAX_RADIUS) if wider else self._radius
        if wider:  # no stop within this distance: offer to search again, twice as far
            fields[vol.Optional(CONF_RADIUS, default=radius)] = _meters()
        # otherwise the circle on the map is the distance
        start = EXAMPLE_PLACE if query == EXAMPLE_ADDRESS else (self.hass.config.latitude, self.hass.config.longitude)
        lat, lon = getattr(self, "_location", start)
        self._shown_map, self._typed_places = {"latitude": lat, "longitude": lon, "radius": radius}, []
        zone = selector.LocationSelector(selector.LocationSelectorConfig(radius=True, icon="mdi:bus-stop"))
        fields[vol.Required(CONF_MAP)] = section(
            vol.Schema({vol.Optional(CONF_LOCATION, default=dict(self._shown_map)): zone}),
            {"collapsed": not self._open_map},
        )
        self._open_map = False
        more[vol.Optional(CONF_REFRESH_NDOV, default=False)] = bool
        fields[vol.Required(CONF_MORE)] = section(vol.Schema(more), {"collapsed": True})
        return await self._async_form(
            "search",
            view.SEARCH,
            fields,
            {"base": error} if error else None,
            last_step=False,
            intro=note.strip() or intro,  # with a remark about what was typed, it is no longer about the home address
            query=_md(self._query or ""),
            radius=str(self._radius),
            ndov_days=str(info["file_age_days"]) if info else "?",
            unknown=self._unknown_names(),
        )

    async def _async_search_again(self, error: str):
        self._error = error
        return await self._async_show_search()

    async def async_step_resolve(self, user_input: dict[str, Any] | None = None):
        """Work out what was typed: TPC codes, the home address, a stop name, or an address/place."""
        await self._async_load_texts()
        query, api = self._query or "", get_api(self.hass)
        home = (self.hass.config.latitude, self.hass.config.longitude)
        searched, self._searched = self._searched, None
        # The same place, wider, or still the address of the pin: keep what was chosen on the map or in the list
        if query == searched or (query and query in (self._pin_texts or ()) and hasattr(self, "_location")):
            return await self.async_step_find()
        self._pin_texts = None
        if query and re.fullmatch(r"[\d\s,;]+", query):
            return await self._async_tpc(query)
        if not query or (self._home and query.casefold() == self._home[2].casefold()):
            self._location = home
        else:
            self._places = await api.async_find_stops(query, *home, self._modes)
            if len(self._places) > 1:
                return await self.async_step_which_stop()
            if self._places:
                self._location = (self._places[0]["lat"], self._places[0]["lon"])
            else:
                try:
                    lat, lon, found, kind = await api.async_locate(query)
                except AddressNotFound:
                    return await self._async_search_again("place_not_found")
                except Exception as err:  # noqa: BLE001
                    _LOGGER.error("Looking up the address failed: %s", error_details(err, text=False))  # it holds the address
                    return await self._async_search_again("cannot_connect")
                if found.strip().casefold() != query.casefold():
                    # A typo: show what PDOK made of it first, instead of searching somewhere unexpected
                    self._note = "\n\n" + self._t("place_corrected", typed=_md(query), found=_md(found.strip()))
                    self._query, self._location = found.strip(), (lat, lon)
                    return await self._async_show_search()
                self._location = (lat, lon)
                if kind == "woonplaats":  # a whole town has too many stops: point out where
                    self._open_map, self._searched = True, query
                    self._radius = max(self._radius, PLACE_RADIUS // 4)
                    self._note = "\n\n" + self._t("flow_whole_town", town=_md(found.strip()))
                    return await self._async_show_search()
        return await self.async_step_find()

    async def _async_tpc(self, query: str):
        """TPC codes typed in the search field: one stop, also when it has several codes."""
        codes = parse_codes(query)
        if not codes or len(codes) > MAX_TPC_CODES:
            return await self._async_search_again("invalid_tpc")
        if self._is_added(codes):
            return await self._async_search_again("already_added")
        candidate: dict[str, Any] = {
            "id": codes[0],
            "tpc": codes[0],
            "tpc_codes": codes,
            "quay": None,
            "name": "",  # OVapi knows the name and the position
            "town": "",
            "side": "",
            "bearing": None,
            "destination": "",
            "lines": {},
            "line_modes": {},
            "planned": {},
            "towards": {},
            "via": {},
            "busiest": [],
            "mode": "bus",
            "usual": False,
            "in_use": None,
            "checked": False,
            "lat": None,
            "lon": None,
        }
        self._candidates, self._picked = [candidate], [codes[0]]
        self._typed = True
        return await self.async_step_find()

    async def async_step_which_stop(self, user_input: dict[str, Any] | None = None):
        """Several stops with this name."""
        if user_input is not None:
            place = self._places[int(user_input[CONF_STOP])]
            self._location = (place["lat"], place["lon"])
            return await self.async_step_find()
        options = [
            {
                "value": str(i),
                "label": f"{view.MODE_ICONS.get(p['mode'], '')} {p['name']}{', ' + p['town'] if p['town'] else ''}",
            }
            for i, p in enumerate(self._places)
        ]
        return await self._async_form(
            "which_stop",
            view.WHICH,
            {vol.Required(CONF_STOP, default="0"): _select(options)},
            last_step=False,
            count=str(len(options)),
            query=_md(self._query),
        )

    async def async_step_find(self, user_input: dict[str, Any] | None = None):
        if self._typed:  # the stop is known already: only its lines, and then ask OVapi about it
            return await self._async_phase("find", self._async_prepare_typed, "check", "search_failed")
        return await self._async_phase(
            "find",
            self._async_prepare,
            lambda: "select_stop" if self._candidates else "nothing_found",
            "search_failed",
        )

    async def _async_prepare_typed(self) -> None:
        await get_api(self.hass).async_add_usual_lines(self._candidates, self._set_progress)

    async def async_step_check(self, user_input: dict[str, Any] | None = None):
        """Only now ask OVapi, and only about the chosen stops: searching itself does without."""
        return await self._async_phase("check", self._async_check, self._after_check, "check_failed")

    async def _async_check(self) -> None:
        chosen = [c for c in self._candidates if c["id"] in self._picked]
        self._unknown = await get_api(self.hass).async_check_stops(
            chosen, dt_util.DEFAULT_TIME_ZONE, dt_util.now(), self._set_progress
        )

    def _after_check(self) -> str:
        if self._unknown:
            return "unknown_stop"
        return "not_in_use" if self._unused() else "lines"

    async def async_step_unknown_stop(self, user_input: dict[str, Any] | None = None):
        """OVapi has no departure times for a chosen stop: it moves to the stops that cannot be chosen."""
        if self._typed:
            return await self._async_search_again("tpc_not_found")
        gone = {c["id"] for c in self._unknown}
        self._skipped = [*self._skipped, *self._unknown]
        self._candidates = [c for c in self._candidates if c["id"] not in gone]
        self._picked = [stop for stop in self._picked if stop not in gone]
        self._total -= len(gone)
        self._error = "stop_unknown"
        return await (self.async_step_select_stop() if self._candidates else self._async_show_search())

    def _unknown_names(self) -> str:
        return _md(", ".join(dict.fromkeys(c["name"] for c in self._unknown)))

    async def async_step_check_failed(self, user_input: dict[str, Any] | None = None):
        if self._typed:
            return await self._async_search_again("cannot_connect")
        self._error = "cannot_connect"
        return await self.async_step_select_stop()

    async def async_step_nothing_found(self, user_input: dict[str, Any] | None = None):
        self._searched = self._query
        return await self._async_search_again("no_stops" if self._radius < MAX_RADIUS else "no_stops_max")

    async def async_step_search_failed(self, user_input: dict[str, Any] | None = None):
        missing = await get_api(self.hass).async_chb_state() == "missing"
        return await self._async_search_again("chb_failed" if missing else "cannot_connect")

    def _is_added(self, codes: list[str]) -> bool:
        return any(stop_key(s) == codes[0] or set(codes) & set(s["tpc_codes"]) for s in self._existing())

    async def _async_prepare(self) -> None:
        """Find the stops in the zone with their lines, from the stop file and the timetable (not from OVapi)."""
        api = get_api(self.hass)
        found = await api.async_candidates(*self._location, self._radius, self._modes)
        self._skipped = []
        # asked for before someone went back: not again (a typed code can be more than the stop with that number)
        asked = {c["id"]: c for c in getattr(self, "_candidates", []) if c["checked"] and c["quay"]}
        found = [asked.get(c["id"], c) for c in found if not self._is_added(c["tpc_codes"])]
        await api.async_add_usual_lines([c for c in found if not c["checked"]], self._set_progress)
        found.sort(key=lambda c: c["in_use"] is False)  # the nearest first, but not where nothing stops
        self._total = len(found)
        self._candidates = found[:PREVIEW_MAX_STOPS]
        self._set_progress(1.0)

    # ------------------------------------------------------------ results
    def _labels(self) -> dict[str, str]:
        """'Neude, richting Utrecht CS · lijn 🚌 2 🚌 350' per stop, and per direction of a busy one."""
        titles = self._titles()

        def label(value: str, c: dict[str, Any], way: Direction | None) -> str:
            name, towards, side = titles[value]
            text = f"{name}, {towards}" if towards else name
            if side:
                text += f" · {side}"
            if c["side"] and self._platform:
                text += f" · {self._t('flow_platform', platform=c['side'])}"

            def own(lines: dict[str, str]) -> dict[str, str]:
                return {line: x for line, x in lines.items() if not way or line in way.lines}

            if c.get("usual"):  # from the timetable, per type of transport
                return f"{text} · {view.assigned(own(c['line_modes']), self._t)}"
            if c["lines"]:
                icons = " ".join(view.line_label(x, c["line_modes"].get(x) or c["mode"]) for x in own(c["lines"]))
                planned = view.assigned(own(c.get("planned") or {}), self._t)
                return text + (f" · {self._t('flow_line')} {icons}" if icons else "") + (f" · {planned}" if planned else "")
            if c["in_use"] is False:
                return f"{text} · {self._t('flow_unused')}"
            return f"{text} · {self._t('flow_no_departures' if c['checked'] else 'flow_lines_later')}"

        parts = {value: (c, way) for c in self._candidates for value, way in self._parts(c)}
        out = {value: label(value, *part) for value, part in parts.items()}
        taken = list(out.values())
        for value, (c, _way) in parts.items():
            if taken.count(out[value]) > 1:
                out[value] += f" · {self._t('flow_platform', platform=c['side']) if c['side'] else 'NDOV ' + c['id']}"
        return out

    def _hidden(self) -> str:
        """The chosen stops that OVapi does not know, the nearest first; a row for those with the same name."""
        towns = {c["town"] for c in self._skipped if c["town"]}
        same: dict[tuple[str, str], list[dict[str, Any]]] = {}
        for c in sorted(self._skipped, key=lambda c: c["distance_m"]):
            name = c["name"] + (f" ({c['town']})" if len(towns) > 1 and c["town"] else "")
            same.setdefault((c["mode"], name), []).append(c)
        text = [self._t("flow_hidden_unknown")]
        for (mode, name), stops in same.items():
            parts = [name, f"{round(stops[0]['distance_m'])} m"]
            if len(stops) > 1:
                parts[0] += f" ({self._count(len(stops))})"
            elif side := self._side(stops[0]["bearing"], arrow=True):
                parts.insert(1, side)
            text.append(f"{view.MODE_ICONS.get(mode, view.MODE_ICONS['bus'])} {' · '.join(parts)}")
        return "\n".join(text)

    async def async_step_select_stop(self, user_input: dict[str, Any] | None = None):
        error, self._error = self._error, None
        errors = {"base": error} if error else {}
        await self._async_load_texts()
        if user_input is not None:
            self._pick(user_input.get(CONF_STOPS, []))
            if self._picked:
                return await self.async_step_check()
            errors["base"] = "no_selection"
        labels = self._labels()
        ticked = self._ticked()
        if len(labels) == 1:
            ticked = list(labels)
        fields: dict[Any, Any] = {
            vol.Optional(CONF_STOPS, default=ticked): _select(
                [{"value": stop, "label": text} for stop, text in labels.items()], multiple=True
            )
        }
        notices = ""
        if self._total > len(self._candidates):
            notices += "\n\n" + self._t("list_truncated", shown=len(self._candidates), total=self._total)
        if self._skipped:  # only text: nothing to fill in
            fields[vol.Optional(CONF_HIDDEN)] = section(vol.Schema({}), {"collapsed": True})
        return await self._async_form(
            "select_stop",
            view.STOP,
            fields,
            errors,
            last_step=False,
            intro=view.info(self._t("flow_choose_stops")),
            notices=notices,
            hidden_count=str(len(self._skipped)),
            hidden=self._hidden(),
            unknown=self._unknown_names(),
        )

    # ------------------------------------------------------------ a stop where nothing stops
    def _unused(self) -> list[dict[str, Any]]:
        """The chosen stops without departures now and without a line in the timetable."""
        return [c for c in self._candidates if c["id"] in self._picked and c["in_use"] is False]

    async def async_step_not_in_use(self, user_input: dict[str, Any] | None = None):
        """Warn before adding a stop that is clearly not served, and offer to look for another one."""
        await self._async_load_texts()
        unused = self._unused()
        if user_input is not None:
            choice = user_input.get(CONF_NEXT)
            if choice == SEARCH_AGAIN:
                self._picked = []
                return await self._async_show_search()
            if choice == SKIP_UNUSED:
                dropped = {c["id"] for c in unused}
                self._picked = [stop for stop in self._picked if stop not in dropped]
            return await self.async_step_lines()
        one = len(unused) == 1
        names = self._stop_names(unused)
        choices = [SEARCH_AGAIN, *([SKIP_UNUSED] if len(unused) < len(self._picked) else []), ADD_ANYWAY]
        options = [
            {"value": key, "label": f"{self._t(f'flow_{key}')}: {self._t(f'flow_{key}_text')}"} for key in choices
        ]
        return await self._async_form(
            "not_in_use",
            view.STOP,
            {vol.Required(CONF_NEXT, default=SEARCH_AGAIN): _select(options)},
            last_step=False,
            warning=view.warning(
                self._t("flow_not_in_use_one" if one else "flow_not_in_use_more"),
                names,
                self._t("flow_not_in_use_text"),
            ),
        )

    # ------------------------------------------------------------ the lines to show
    async def async_step_lines(self, user_input: dict[str, Any] | None = None):
        """Which lines of the chosen stops and directions? All are ticked; where one line is left there is nothing to choose."""
        await self._async_load_texts()
        found = [c for c in self._chosen_stops()[0] if len(self._offered(c)) > 1]
        if not found:
            return await self.async_step_refresh()
        stops, errors = found[:MAX_PLACES], {}
        empty: set[str] = set()  # nothing chosen: that stays so, next to the message
        if user_input is not None:
            for n, c in enumerate(stops, 1):
                given = (user_input if len(stops) == 1 else user_input.get(f"stop_{n}") or {}).get(CONF_LINES) or []
                lines = [line for line in self._offered(c) if line in given]
                if not lines:
                    errors["base"] = "no_lines"
                    empty.add(c["id"])
                    continue
                # all of them is no filter: a line that comes later is then shown as well
                self._line_choice = {**self._line_choice, c["id"]: [] if len(lines) == len(c["towards"]) else lines}
            if not errors:
                return await self.async_step_refresh()
        titles = self._titles()

        def heading(value: str) -> str:
            name, towards, side = titles[value]
            name += f" ({side})" if side else ""
            return f"{name}, {towards}" if towards else name

        fields: dict[Any, Any] = {}
        for n, c in enumerate(stops, 1):
            offered = self._offered(c)
            options = [
                {"value": line, "label": f"{heading(value)}: {self._line_text(c, line)}"}
                for value, way in self._parts(c)
                for line in (way.lines if way else offered)
                if line in offered
            ]
            ticked = [line for line in self._line_choice.get(c["id"], []) if line in offered] or offered
            field = {vol.Optional(CONF_LINES, default=[] if c["id"] in empty else ticked): _select(options, multiple=True)}
            if len(stops) == 1:
                fields = field
            else:
                fields[vol.Required(f"stop_{n}")] = section(vol.Schema(field), {"collapsed": False})
        names = self._stop_names(stops)
        intro = self._t("flow_choose_lines")
        if len(found) > len(stops):
            intro += f" {self._t('flow_choose_lines_rest')}"
        return await self._async_form(
            "lines",
            view.STOP,
            fields,
            errors,
            last_step=False,
            intro=view.info(intro),  # the name of the stop is above its lines
            **{f"stop_{n}": name for n, name in enumerate(names, 1)},
        )

    def _line_text(self, c: dict[str, Any], line: str) -> str:
        """'🚌 74 → Station', and whether it is only in the timetable; our script makes a coloured label of the line."""
        text = view.line_label(line, c["line_modes"].get(line) or c["mode"])
        if c["towards"][line]:
            text += f" → {c['towards'][line]}"
        return text if line in c["lines"] and not c["usual"] else f"{text} · {self._t('flow_timetable')}"

    def _stop_names(self, stops: list[dict[str, Any]]) -> list[str]:
        """The names, with the compass direction where that tells two sides of a street apart."""
        names = [self._stop_name({**c, "destination": ""} if len(c["towards"]) >= BUSY_LINES else c) for c in stops]
        sides = [self._side(c.get("bearing"), arrow=True) for c in stops]
        return [f"{n} ({side})" if side and names.count(n) > 1 else n for n, side in zip(names, sides, strict=True)]

    # ------------------------------------------------------------ what the stop is used for
    def _use_fields(self, use: str) -> dict[Any, Any]:
        options = [
            {"value": key, "label": f"{self._t(f'flow_use_{key}')}: {self._t(f'flow_use_{key}_text')}"}
            for key in (ROUTINE, OCCASIONAL, BOARD, CUSTOM)
        ]
        return {vol.Required(CONF_USE, default=use): _select(options)}

    def _follow_fields(self, follow: bool, persons: list[str]) -> dict[Any, Any]:
        """Refresh when someone comes near this stop, and who that may be."""
        return {
            vol.Optional(CONF_FOLLOW, default=follow): bool,
            **self._persons_field(persons),
        }

    def _persons_field(self, persons: list[str]) -> dict[Any, Any]:
        """Whom to follow, as chips: 'Everyone', or the chosen persons and devices."""
        found = sorted(self.hass.states.async_all(("person", "device_tracker")), key=lambda s: (s.domain != "person", s.name.casefold()))
        names = {s.entity_id: s.name if s.domain == "person" else f"📱 {s.name}" for s in found}
        choices = {EVERYONE: self._names([]), **names, **{gone: gone for gone in persons if gone not in names}}
        options = [{"value": value, "label": label} for value, label in choices.items()]
        return {vol.Optional(CONF_PERSONS, default=persons or [EVERYONE]): _select(options, multiple=True, listing=False)}

    def _general_persons(self) -> list[str]:
        return list(self._options().get(CONF_PERSONS) or [])

    def _set_persons(self, stop: dict[str, Any], persons: list[str]) -> None:
        """Only a choice that differs is stored: the others follow the general settings, also when those change later."""
        if set(persons) == set(self._general_persons()):
            stop.pop(CONF_PERSONS, None)
        else:
            stop[CONF_PERSONS] = persons

    def _followed(self, own: list[str] | None = None) -> tuple[bool, str]:
        """(is anyone followed, the text with the tick box): the persons of the stop or of the general settings."""
        chosen = self._general_persons() if own is None else own
        known = set(self.hass.states.async_entity_ids("person"))
        if not (known & set(chosen) if chosen else known):
            return False, self._t("flow_following_nobody")
        return True, self._t("flow_following")

    def _names(self, persons: list[str]) -> str:
        if not persons:
            return self._t("flow_everyone").capitalize()
        states = [(entity, self.hass.states.get(entity)) for entity in persons]
        names = [str(st.attributes.get(ATTR_FRIENDLY_NAME, entity)) if st else entity for entity, st in states]
        return view.joined(names, self._t("flow_and"))

    async def async_step_refresh(self, user_input: dict[str, Any] | None = None):
        """What are the stops used for? That sets all their refresh settings; for all stops chosen together."""
        await self._async_load_texts()
        chosen, at_home = self._chosen_stops()
        followed, following = self._followed(self._persons)
        if user_input is not None:
            more = user_input.get(CONF_MORE) or {}
            self._use = user_input.get(CONF_USE) or ROUTINE
            self._persons = _picked_persons(more.get(CONF_PERSONS, self._general_persons()))
            followed = self._followed(self._persons)[0]
            self._follow = bool(more.get(CONF_FOLLOW, followed))
            if self._use == CUSTOM:
                return await self.async_step_custom()
            self._refresh = settings_of(self._use, zone=self._follow or not followed)
            return await self._async_new_stops(zone_at_home=False)
        intro = "flow_use" if not at_home else "flow_use_home" if at_home == chosen else "flow_use_mixed"
        shown = self._general_persons() if self._persons is None else self._persons
        more_fields = self._follow_fields(getattr(self, "_follow", followed), shown)
        fields = {
            **self._use_fields(self._use),  # chosen before, when someone comes back
            vol.Required(CONF_MORE): section(vol.Schema(more_fields), {"collapsed": True}),
        }
        return await self._async_form(
            "refresh", view.SETTINGS, fields, last_step=False, intro=self._t(intro), following=following
        )

    def _chosen_stops(self) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        """(the chosen stops, those in the home zone): there everyone at home would always be near the stop."""
        chosen = [c for c in self._candidates if c["id"] in self._picked]
        return chosen, [c for c in chosen if c["lat"] is not None and in_home_zone(self.hass, c["lat"], c["lon"])]

    async def _async_new_stops(self, *, zone_at_home: bool):
        chosen, at_home = self._chosen_stops()
        self._new = []
        self._new = [self._stop_from(c, zone_off=c in at_home and not zone_at_home) for c in chosen]
        return await self._async_finish_stops(self._new)

    async def async_step_custom(self, user_input: dict[str, Any] | None = None):
        """Every refresh setting of a stop, for who wants to decide that."""
        await self._async_load_texts()
        if user_input is not None:
            zone = user_input.get(CONF_ZONE) or {}
            values = {
                CONF_DEFAULT_SCHEDULE: user_input[CONF_SCHEDULE],
                CONF_DEFAULT_REFRESH_WHEN_EMPTY: bool(user_input.get(CONF_EMPTY)),
                CONF_DEFAULT_REFRESH_ON_ZONE: bool(zone.get(CONF_ZONE)),
                CONF_DEFAULT_ZONE_INTERVAL: zone[CONF_INTERVAL],
                CONF_DEFAULT_APPROACH_ONLY: bool(zone.get(CONF_APPROACH)),
                CONF_DEFAULT_ZONE_STOP_AFTER: zone[CONF_STOP_AFTER],
            }
            return await self._async_custom_done(values)
        now = self._custom_start()

        def one_of(options: Iterable[str], key: str) -> selector.SelectSelector:
            return selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=list(options), mode=selector.SelectSelectorMode.DROPDOWN, translation_key=key
                )
            )

        zone_fields = {
            vol.Optional(CONF_ZONE, default=now[CONF_DEFAULT_REFRESH_ON_ZONE]): bool,
            vol.Optional(CONF_APPROACH, default=now[CONF_DEFAULT_APPROACH_ONLY]): bool,
            vol.Optional(CONF_INTERVAL, default=now[CONF_DEFAULT_ZONE_INTERVAL]): one_of(ZONE_INTERVALS, "zone_refresh"),
            vol.Optional(CONF_STOP_AFTER, default=now[CONF_DEFAULT_ZONE_STOP_AFTER]): one_of(
                ZONE_STOP_AFTER, "zone_stop_after"
            ),
        }
        fields = {
            vol.Optional(CONF_SCHEDULE, default=now[CONF_DEFAULT_SCHEDULE]): one_of(SCHEDULES, "refresh_schedule"),
            vol.Optional(CONF_EMPTY, default=now[CONF_DEFAULT_REFRESH_WHEN_EMPTY]): bool,
            vol.Required(CONF_ZONE): section(vol.Schema(zone_fields), {"collapsed": False}),
        }
        return await self._async_form("custom", view.SETTINGS, fields, last_step=False)

    def _custom_start(self) -> dict[str, Any]:
        chosen, at_home = self._chosen_stops()
        return {**USES[ROUTINE], CONF_DEFAULT_REFRESH_ON_ZONE: at_home != chosen and self._follow}

    async def _async_custom_done(self, values: dict[str, Any]):
        if not self._follow and self._followed(self._persons)[0]:
            values[CONF_DEFAULT_REFRESH_ON_ZONE] = False  # nobody to come near
        self._refresh = values
        chosen, at_home = self._chosen_stops()
        return await self._async_new_stops(zone_at_home=at_home == chosen)  # ticked for just these: that is a choice

    def _stop_radius(self, stop: dict[str, Any]) -> int:
        own = (stop.get(CONF_SETTINGS) or {}).get(CONF_DEFAULT_RADIUS)
        return int(own or get_defaults(self._options())[CONF_DEFAULT_RADIUS])

    def _stop_from(self, c: dict[str, Any], *, zone_off: bool = False) -> dict[str, Any]:
        """The configuration of a new stop."""
        lines = self._line_choice.get(c["id"], [])
        c = self._named(c)
        destination = c.get("destination") or ""
        name = self._stop_name(c)
        taken = {s["name"] for s in [*self._existing(), *getattr(self, "_new", [])]}
        twins = [x for x in self._candidates if x["id"] in self._picked and self._stop_name(self._named(x)) == name]
        if len(twins) > 1 or name in taken:  # same name in both directions: tell them apart by compass or code
            name = f"{name} ({self._side(c.get('bearing')) or c['tpc']})"
        stop: dict[str, Any] = {
            "name": name,
            "tpc_codes": list(c["tpc_codes"]),
            "lines": list(lines),
            "destinations": [],
            "stop_code": c.get("quay") or c["tpc"],
            CONF_ORIGIN: {
                "name": c["name"] or self._t("flow_stop_at", stop=c["tpc"]),
                "town": c.get("town") or "",
                "destination": destination,
                "lines": {line: c["line_modes"].get(line) or c["mode"] for line in c["lines"]},
            },
            **({CONF_FOLLOW: False} if self._followed(self._persons)[0] and not self._follow else {}),
            CONF_SETTINGS: {
                **self._refresh,
                CONF_DEFAULT_REFRESH_ON_ZONE: self._refresh[CONF_DEFAULT_REFRESH_ON_ZONE] and not zone_off,
            },
        }
        if self._follow and self._persons is not None:
            self._set_persons(stop, self._persons)
        if c["lat"] is not None:
            stop["lat"], stop["lon"] = c["lat"], c["lon"]
            stop["distance_m"] = round(
                distance_m(c["lat"], c["lon"], self.hass.config.latitude, self.hass.config.longitude)
            )
        return stop

    # ------------------------------------------------------------ summary
    def _radius_row(self, radius: int) -> tuple[str, str]:
        return self._t("flow_zone_radius"), view.escape(self._t("flow_meters", radius=radius))

    def _persons_html(self, stop: dict[str, Any]) -> str:
        """A badge per followed person."""
        persons = stop.get(CONF_PERSONS)
        if persons is None:
            persons = self._options().get(CONF_PERSONS) or []
        names = [self._names([entity]) for entity in persons]
        return view.badges(names, "account") if names else view.badges([self._names([])], "account-group")

    def _count(self, stops: int) -> str:
        return self._t("flow_one_stop") if stops == 1 else self._t("flow_stops", count=stops)

    def _shown_lines(self, stop: dict[str, Any]) -> dict[str, tuple[str, bool]]:
        """``{line: (mode, only in the timetable)}``: the chosen lines, or all lines of the stop."""
        live = (stop.get(CONF_ORIGIN) or {}).get("lines") or {}
        found = get_api(self.hass).usual.known([stop.get("stop_code") or "", *stop["tpc_codes"]])
        usual = {x["line"]: x["mode"] for x in found}
        lines = {line: (mode, False) for line, mode in live.items()}
        lines |= {line: (usual[line], True) for line in sorted_lines(usual) if line not in live}
        mode = next(iter(lines.values()), ("bus", False))[0]
        return {line: lines.get(line, (mode, False)) for line in stop["lines"]} or lines

    async def _async_added(self, stops: list[dict[str, Any]]) -> str:
        """The green notice after adding: how many stops are followed now, in the province of the new one."""
        everything = [*self._existing(), *stops]

        running = {}
        for entry in self.hass.config_entries.async_loaded_entries(DOMAIN):
            running.update(entry.runtime_data.coordinators)
        places = [
            (s["lat"], s["lon"]) if s.get("lat") is not None
            else running[stop_key(s)].location if stop_key(s) in running  # known since the first refresh
            else None
            for s in everything
        ]

        def provinces() -> list[str | None]:
            return [province_at(place[0], place[1]) if place else None for place in places]

        found = await self.hass.async_add_executor_job(provinces)
        new = set(found[-len(stops) :])
        if len(new) == 1 and (province := next(iter(new))):
            text = self._t("flow_follow_in", stops=self._count(found.count(province)), province=province)
        else:
            text = self._t("flow_follow_now", stops=self._count(len(everything)))
        added = "flow_added_one" if len(stops) == 1 else "flow_added"
        return view.success(self._t(added, stops=self._count(len(stops))), text)

    def _heading(self, stops: list[dict[str, Any]], adding: bool = False) -> str:
        """The marker with the name of the stop; after changing a stop also which stop that is."""
        if adding:
            return view.stop_heading([s["name"] for s in stops], below_line=True)
        origin = stops[0].get(CONF_ORIGIN) or {}
        if not (name := origin.get("name")):
            return view.stop_heading([stops[0]["name"]], f"TPC {', '.join(stops[0]['tpc_codes'])}")
        town = clean_town(origin.get("town"))
        if town:
            name = re.sub(rf"^{re.escape(town)},\s*", "", name, flags=re.IGNORECASE)
        details = self._t("flow_stop_at", stop=f"{name}, {town}" if town else name)
        if destination := origin.get("destination"):
            details += f" · {self._t('flow_towards', destination=destination)}"
        return view.stop_heading([stops[0]["name"]], details)

    def _summary(self, stops: list[dict[str, Any]], radius: int | None = None) -> str:
        """The stop(s) just saved: lines, refreshing and persons."""
        rows: list[tuple[str, str]] = []
        first = stops[0]
        rows.append((self._t("flow_lines"), view.lines_text(self._t, [self._shown_lines(s) for s in stops])))
        settings = first.get(CONF_SETTINGS) or {}
        schedule = settings.get(CONF_DEFAULT_SCHEDULE)
        rows.append((self._t("flow_use_label"), view.escape(self._t(f"flow_use_{self._use}"))))
        name = "" if schedule in (None, "never") else self._schedule_name(schedule)
        zone = any((s.get(CONF_SETTINGS) or {}).get(CONF_DEFAULT_REFRESH_ON_ZONE) for s in stops)
        rows.append((self._t("flow_refreshing"), view.refresh_text(self._t, zone, name, bool(settings.get(CONF_DEFAULT_REFRESH_WHEN_EMPTY)))))
        if first.get(CONF_FOLLOW) is False:
            rows.append((self._t("flow_persons"), view.escape(self._t("flow_nobody"))))
        elif zone:
            rows.append((self._t("flow_persons"), self._persons_html(first)))
            ignored = self._options().get(CONF_IGNORE_ACTIVITIES, DEFAULT_IGNORE_ACTIVITIES)
            if ignored:  # what someone may be doing to count as near the stop
                counted = [self._t(f"flow_activity_{a}") for a in ACTIVITIES if a not in ignored]
                rows.append((self._t("flow_activity"), view.badges(counted) or view.escape(self._t("none"))))
            rows.append(self._radius_row(radius or self._stop_radius(first)))
        return view.rows(rows)

    def _done(self, adding: bool = False, **placeholders: str) -> dict[str, str]:
        return {**self._stepper(view.DONE, adding), **placeholders}


def _marker_override(current: dict[str, Any], user_input: dict[str, Any]) -> dict[str, float] | None:
    """New map-marker override: None when reset or unchanged from the real stop position."""
    if user_input.get(CONF_MARKER_RESET):
        return None
    picked = user_input.get(CONF_MARKER)
    if not isinstance(picked, dict):
        return current.get("marker")
    lat, lon = float(picked["latitude"]), float(picked["longitude"])
    base = current.get("marker") or {"lat": current.get("lat"), "lon": current.get("lon")}
    if base.get("lat") is not None and abs(base["lat"] - lat) < 1e-7 and abs(base["lon"] - lon) < 1e-7:
        return current.get("marker")  # not moved
    if current.get("lat") is not None and abs(current["lat"] - lat) < 1e-7 and abs(current["lon"] - lon) < 1e-7:
        return None  # moved back onto the stop
    return {"lat": lat, "lon": lon}


class EditStopsMixin(StopFlowMixin):
    """Change existing stops (*Configure* and *Reconfigure*).

    Saving updates the entry and closes with our own summary (an abort with a text), because the last screen of an
    options flow only says 'Options successfully saved'. The update listener of the integration does the rest.
    """

    _edit_key: str
    _edit_next: str = "edit_details"
    _changes: dict[str, Any]
    _offered_lines: set[str] = set()  # the lines filled in beforehand: every line of the stop
    _draft: dict[str, Any] = {}  # what was filled in on the edit screen, for coming back from the next one

    def _entry(self) -> config_entries.ConfigEntry:  # pragma: no cover - overridden
        raise NotImplementedError

    def _options(self) -> dict[str, Any]:
        return dict(self._entry().options)

    def _existing(self) -> list[dict[str, Any]]:
        return get_stops(self._entry())

    def _save(self, reason: str, summary: str, notice: str = "", heading: str = "", /, **changes: Any):
        options = {**self._entry().options, **changes}
        for key in OBSOLETE_OPTIONS:
            options.pop(key, None)
        # An entry that still has the name from before 2.0.0 gets the new one; a name of your own stays
        title = self._title() if self._entry().title in OLD_NAMES else self._entry().title
        self.hass.config_entries.async_update_entry(self._entry(), title=title, options=options)
        notice = notice or view.success(self._t("flow_saved"), self._t("flow_saved_text"))
        placeholders = self._done(reason == "stops_added", heading=heading, success=notice, summary=summary)
        return self.async_abort(reason=reason, description_placeholders=placeholders)

    def _save_stop(self, updated: dict[str, Any], reason: str, summary: str = ""):
        stops = [updated if stop_key(s) == self._edit_key else s for s in self._existing()]
        return self._save(reason, summary, "", self._heading([updated]), **{CONF_STOPS: stops})

    def _current(self) -> dict[str, Any]:
        return next(s for s in self._existing() if stop_key(s) == self._edit_key)

    # ------------------------------------------------------------ which stop
    async def async_step_edit_stop(self, user_input: dict[str, Any] | None = None):
        stops = self._existing()
        errors: dict[str, str] = {}
        if user_input is not None:
            chosen = self._picked_in_places(user_input, CONF_STOP)
            if len(chosen) != 1:
                errors["base"] = "one_stop" if chosen else "choose_stop"
            else:
                self._edit_key, self._draft = chosen[0], {}
            if errors:
                return await self._async_choose_stop(errors)
        elif not stops:
            return self.async_abort(reason="no_stops_configured", description_placeholders=self._done())
        elif len(stops) == 1:  # nothing to choose
            self._edit_key = stop_key(stops[0])
        else:
            return await self._async_choose_stop({})
        return await getattr(self, f"async_step_{self._edit_next}")()

    async def _async_choose_stop(self, errors: dict[str, str]):
        places = await self._async_places()
        if len(places) > 1:
            fields, names = self._place_fields(places, CONF_STOP, multiple=False)
        else:
            stops = [s for group in places.values() for s in group]
            options = [{"label": s["name"], "value": stop_key(s)} for s in stops]
            fields, names = {vol.Required(CONF_STOP, default=options[0]["value"]): _select(options)}, {}
        return await self._async_form("edit_stop", view.STOP, fields, errors, last_step=False, **names)

    async def _async_places(self) -> dict[str, list[dict[str, Any]]]:
        """The stops per town, in alphabetical order; what has no known town comes last."""
        await self._async_load_texts()
        stops = self._existing()
        placed = [s for s in stops if s.get("lat") is not None]
        towns = await get_api(self.hass).async_towns([(s["lat"], s["lon"]) for s in placed])
        known = {stop_key(s): town for s, town in zip(placed, towns, strict=True)}
        places: dict[str, list[dict[str, Any]]] = {}
        for stop in stops:
            town = known.get(stop_key(stop)) or (stop.get(CONF_ORIGIN) or {}).get("town") or ""
            places.setdefault(town, []).append(stop)
        ordered = sorted(places.items(), key=lambda item: (not item[0], item[0].casefold()))
        rest = [s for _town, group in ordered[MAX_PLACES - 1 :] for s in group]
        if len(ordered) > MAX_PLACES:
            ordered = [*ordered[: MAX_PLACES - 1], ("", rest)]
        return {town or self._t("flow_other_places"): group for town, group in ordered}

    def _place_fields(
        self, places: dict[str, list[dict[str, Any]]], key: str, *, multiple: bool
    ) -> tuple[dict[Any, Any], dict[str, str]]:
        """A group per town that folds open, and the titles of those groups ('Voorbeeldstad (3)')."""
        fields: dict[Any, Any] = {}
        names = {}
        for n, (town, stops) in enumerate(places.items(), 1):
            options = [{"label": s["name"], "value": stop_key(s)} for s in sorted(stops, key=lambda s: s["name"])]
            choice = vol.Optional(key, default=[]) if multiple else vol.Optional(key)
            fields[vol.Required(f"place_{n}")] = section(
                vol.Schema({choice: _select(options, multiple=multiple)}), {"collapsed": True}
            )
            names[f"place_{n}"] = f"{town} ({len(stops)})"
        return fields, names

    @staticmethod
    def _picked_in_places(user_input: dict[str, Any], key: str) -> list[str]:
        """The chosen stops, from one list or from the groups per town."""
        parts = [user_input, *(v for k, v in user_input.items() if k.startswith("place_"))]
        found = [part[key] for part in parts if part.get(key)]
        return [x for value in found for x in (value if isinstance(value, list) else [value])]

    # ------------------------------------------------------------ edit
    def _state(self, platform: str, key: str) -> str | None:
        """The current value of one of the stop's settings entities."""
        entity_id = er.async_get(self.hass).async_get_entity_id(platform, DOMAIN, f"{self._edit_key}_{key}")
        state = self.hass.states.get(entity_id) if entity_id else None
        return state.state if state else None

    def _current_settings(self) -> dict[str, Any]:
        """The refresh settings as they are on the device now."""
        start = stop_defaults(self._options(), self._current())
        values = {}
        for setting, (platform, key) in SETTING_ENTITIES.items():
            if setting == CONF_DEFAULT_RADIUS:
                continue
            state = self._state(platform, key)
            values[setting] = start[setting] if state is None else state == STATE_ON if platform == "switch" else state
        return values

    def _current_use(self, stop: dict[str, Any]) -> tuple[str, bool]:
        """(what the stop is used for, does it follow persons)."""
        follow = stop.get(CONF_FOLLOW, True) and self._followed(stop.get(CONF_PERSONS))[0]
        without_zone = stop.get(CONF_FOLLOW) is False or self._at_home(stop)
        return use_of(self._current_settings(), without_zone=without_zone), follow

    def _at_home(self, stop: dict[str, Any]) -> bool:
        return stop.get("lat") is not None and in_home_zone(self.hass, stop["lat"], stop["lon"])

    async def async_step_edit_details(self, user_input: dict[str, Any] | None = None):
        await self._async_load_texts()
        current = self._current()
        use, follow = self._current_use(current)
        if user_input is not None:
            self._draft = user_input
            return await self._async_edited(current, (use, follow), user_input, user_input.get(CONF_MORE) or {})
        given = self._draft
        filled = given.get(CONF_MORE) or {}
        lines = await self._async_line_options(current)
        self._offered_lines = set(lines)
        own = current.get(CONF_PERSONS)
        persons = _picked_persons(filled.get(CONF_PERSONS, self._general_persons() if own is None else own))
        more_fields = self._follow_fields(filled.get(CONF_FOLLOW, follow), persons)
        if destinations := ", ".join(current.get("destinations", [])):  # from an earlier version: only to take it away
            suggested = {"suggested_value": filled.get(CONF_DESTINATIONS, destinations)}
            more_fields[vol.Optional(CONF_DESTINATIONS, description=suggested)] = str
        fields: dict[Any, Any] = {
            vol.Optional(CONF_NAME, default=given.get(CONF_NAME, current["name"])): str,  # emptied: the name stays
            vol.Optional(CONF_LINES, default=given.get(CONF_LINES, current["lines"] or list(lines))): _select(
                [{"label": label, "value": line} for line, label in lines.items()],
                multiple=True, listing=False, custom=True,
            ),
            **self._use_fields(given.get(CONF_USE, use)),
            vol.Required(CONF_MORE): section(vol.Schema(more_fields), {"collapsed": True}),
        }
        return await self._async_form(
            "edit_details",
            view.SETTINGS,
            fields,
            following=self._followed(own)[1],
            lines_count=str(len(lines)),
        )

    async def _async_line_options(self, stop: dict[str, Any]) -> dict[str, str]:
        """Lines at the stop, live and from the timetable, + the lines already chosen."""
        try:
            live = await get_api(self.hass).async_line_options(
                stop["tpc_codes"], dt_util.DEFAULT_TIME_ZONE, stop.get("stop_code")
            )
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("Fetching the lines failed: %s", error_details(err))
            live = {}
        return sort_lines({**live, **{c: c for c in stop["lines"] if c not in live}})

    async def _async_edited(
        self,
        current: dict[str, Any],
        now: tuple[str, bool],
        user_input: dict[str, Any],
        more: dict[str, Any],
    ):
        own = current.get(CONF_PERSONS)
        persons = _picked_persons(more.get(CONF_PERSONS, self._general_persons() if own is None else own))
        lines = parse_lines(user_input.get(CONF_LINES) or [])
        followed = self._followed(persons)[0]
        self._use, self._follow = user_input.get(CONF_USE) or now[0], bool(more.get(CONF_FOLLOW, now[1]))
        updated = {
            **current,
            "name": (user_input.get(CONF_NAME) or "").strip() or current["name"],
            "key": self._edit_key,
            # all of them is no filter: a line that comes later is then shown as well
            "lines": [] if set(lines) >= self._offered_lines else lines,
            "destinations": _split_list(more.get(CONF_DESTINATIONS)),
        }
        self._new = [updated]
        if self._follow:
            updated.pop(CONF_FOLLOW, None)
            self._set_persons(updated, persons)
        elif followed:
            updated[CONF_FOLLOW] = False
            updated.pop(CONF_PERSONS, None)
        if self._use == CUSTOM:
            return await self.async_step_custom()
        settings = self._current_settings()
        if (self._use, self._follow) != now:
            settings.update(settings_of(self._use, zone=(self._follow or not followed) and not self._at_home(updated)))
        return await self._async_store_edited(settings)

    def _custom_start(self) -> dict[str, Any]:
        return self._current_settings() if hasattr(self, "_edit_key") else super()._custom_start()

    async def _async_custom_done(self, values: dict[str, Any]):
        if not hasattr(self, "_edit_key"):
            return await super()._async_custom_done(values)
        if self._new[0].get(CONF_FOLLOW) is False:
            values[CONF_DEFAULT_REFRESH_ON_ZONE] = False  # nobody to come near
        return await self._async_store_edited(values)

    async def _async_store_edited(self, settings: dict[str, Any]):
        """The settings live in the stop's entities; only what is different now is set there."""
        now = self._current_settings()
        self._changes = {key: value for key, value in settings.items() if value != now[key]}
        updated = self._new[0]
        updated[CONF_SETTINGS] = {**(updated.get(CONF_SETTINGS) or {}), **settings}
        await _async_apply_stop_settings(self.hass, [updated], self._changes)
        radius = _clamp_radius(self._state("number", "proximity_radius"), 0)
        if updated["name"] != self._current()["name"]:
            async_forget_device_name(self.hass, self._entry(), self._edit_key)
        return self._save_stop(updated, "stop_saved", self._summary([updated], radius or None))

    # ------------------------------------------------------------ marker
    async def async_step_marker(self, user_input: dict[str, Any] | None = None):
        """Move the marker on the Home Assistant map; distances and zones keep using the real stop."""
        if user_input is None and not hasattr(self, "_edit_key"):
            self._edit_next = "marker"
            return await self.async_step_edit_stop()
        await self._async_load_texts()
        current = self._current()
        if user_input is not None:
            updated = {**current, "marker": _marker_override(current, user_input)}
            return self._save_stop(updated, "marker_saved")
        shown = current.get("marker") or {"lat": current.get("lat"), "lon": current.get("lon")}
        if shown.get("lat") is None:
            shown = {"lat": self.hass.config.latitude, "lon": self.hass.config.longitude}
        fields = {
            vol.Required(
                CONF_MARKER, default={"latitude": shown["lat"], "longitude": shown["lon"]}
            ): selector.LocationSelector(selector.LocationSelectorConfig(radius=False, icon="mdi:bus-stop")),
            vol.Optional(CONF_MARKER_RESET, default=False): bool,
        }
        return await self._async_form("marker", view.SETTINGS, fields, name=_md(current["name"]))


# How the settings chosen in the flow reach the entities of a stop
SETTING_ENTITIES = {
    CONF_DEFAULT_SCHEDULE: ("select", "refresh_schedule"),
    CONF_DEFAULT_REFRESH_ON_ZONE: ("switch", "refresh_on_approach"),
    CONF_DEFAULT_ZONE_INTERVAL: ("select", "zone_refresh"),
    CONF_DEFAULT_APPROACH_ONLY: ("switch", "approach_only"),
    CONF_DEFAULT_ZONE_STOP_AFTER: ("select", "zone_stop_after"),
    CONF_DEFAULT_REFRESH_WHEN_EMPTY: ("switch", "refresh_when_empty"),
    CONF_DEFAULT_RADIUS: ("number", "proximity_radius"),
}


async def _async_apply_stop_settings(hass: Any, stops: list[dict[str, Any]], values: dict[str, Any]) -> None:
    """Set these settings on existing stops, through the services of their entities."""
    ent_reg = er.async_get(hass)
    for stop in stops:
        for setting, value in values.items():
            platform, key = SETTING_ENTITIES[setting]
            entity_id = ent_reg.async_get_entity_id(platform, DOMAIN, f"{stop_key(stop)}_{key}")
            if not entity_id:
                continue
            service, data = {
                "select": ("select_option", {"option": value}),
                "switch": ("turn_on" if value else "turn_off", {}),
                "number": ("set_value", {"value": value}),
            }[platform]
            try:
                await hass.services.async_call(platform, service, {"entity_id": entity_id, **data}, blocking=True)
            except Exception as err:  # noqa: BLE001
                _LOGGER.debug("Applying the setting %s failed: %s", setting, error_details(err))


SETTINGS_PARTS = (CONF_FOLLOW, CONF_PRESENCE, CONF_WORKDAYS, CONF_DISPLAY, CONF_SECTION_PROTECTION)
# Setting -> the part of the screen it is in (where its name comes from) and its unit
OTHER_SETTINGS = {
    CONF_ZONE_COOLDOWN: (CONF_PRESENCE, "min"),
    CONF_WORKDAY_ENTITY: (CONF_WORKDAYS, ""),
    CONF_STALE_HOURS: (CONF_DISPLAY, "h"),
    CONF_DELAY_EVENT_MIN: (CONF_DISPLAY, "min"),
    CONF_MINUTE_UPDATES: (CONF_DISPLAY, ""),
    CONF_LIVE_ONLY: (CONF_DISPLAY, ""),
    CONF_LINE_SENSORS: (CONF_DISPLAY, ""),
    CONF_MAP_LOGO: (CONF_DISPLAY, ""),
    CONF_MAX_ERRORS: (CONF_SECTION_PROTECTION, ""),
    CONF_API_MAX_ERRORS: (CONF_SECTION_PROTECTION, ""),
    CONF_API_SPACING: (CONF_SECTION_PROTECTION, "s"),
}


def _general_settings(options: dict[str, Any]) -> dict[str, Any]:
    """The general settings in one form, with the defaults for what is missing: so old and new can be compared."""
    return {
        CONF_PERSONS: sorted(options.get(CONF_PERSONS) or []),
        CONF_IGNORE_ACTIVITIES: sorted(options.get(CONF_IGNORE_ACTIVITIES, DEFAULT_IGNORE_ACTIVITIES)),
        CONF_DEFAULT_RADIUS: get_defaults(options)[CONF_DEFAULT_RADIUS],
        CONF_WORKDAY_ENTITY: options.get(CONF_WORKDAY_ENTITY) or None,
        CONF_ZONE_COOLDOWN: int(options.get(CONF_ZONE_COOLDOWN, DEFAULT_ZONE_COOLDOWN)),
        CONF_STALE_HOURS: int(options.get(CONF_STALE_HOURS, DEFAULT_STALE_HOURS)),
        CONF_DELAY_EVENT_MIN: int(options.get(CONF_DELAY_EVENT_MIN, DEFAULT_DELAY_EVENT_MIN)),
        CONF_MINUTE_UPDATES: bool(options.get(CONF_MINUTE_UPDATES, True)),
        CONF_LIVE_ONLY: bool(options.get(CONF_LIVE_ONLY, False)),
        CONF_LINE_SENSORS: bool(options.get(CONF_LINE_SENSORS, DEFAULT_LINE_SENSORS)),
        CONF_MAP_LOGO: bool(options.get(CONF_MAP_LOGO, True)),
        **get_protection(options),
    }


class DutchBusConfigFlow(EditStopsMixin, config_entries.ConfigFlow, domain=DOMAIN):
    VERSION = 1
    MINOR_VERSION = 2  # 1.2: line sensors are off by default for new entries

    _general: dict[str, Any]

    # ------------------------------------------------------------ first installation
    def _options(self) -> dict[str, Any]:
        if self.source == config_entries.SOURCE_RECONFIGURE:
            return super()._options()
        return getattr(self, "_general", {})

    def _existing(self) -> list[dict[str, Any]]:
        return super()._existing() if self.source == config_entries.SOURCE_RECONFIGURE else []

    async def async_step_user(self, user_input: dict[str, Any] | None = None):
        """Get the stop file first (the first time only), then ask.

        Right after the installation this opens in a page that does not have our script yet, so the screens would miss
        their layout. Then it only gets the stop file, and asks to refresh the page and start again.
        """
        self._next_after_index = "refresh_page" if await async_load_script(self.hass) else "general"
        return await self.async_step_download()

    async def async_step_refresh_page(self, user_input: dict[str, Any] | None = None):
        """The button opens the page again, now with our script, and starts this flow."""
        await self._async_load_texts()
        text = self._t("flow_installed_refresh")
        if await get_api(self.hass).async_chb_state() != "missing":  # not when the download failed
            text += f" {self._t('flow_installed_file')}"
        texts = self._t("flow_installed"), text, self._t("flow_refresh_after")
        return self.async_abort(
            reason="refresh_page",
            description_placeholders={"message": view.refresh_page(self._language or "en", *texts)},
        )

    async def async_step_general(self, user_input: dict[str, Any] | None = None):
        """Asked once, before the first stop; every stop uses the answers. Later under *Configure -> Settings*."""
        if user_input is not None:
            more = user_input.get(CONF_MORE) or {}
            self._general = {
                CONF_PERSONS: _picked_persons(user_input.get(CONF_PERSONS)),
                CONF_DEFAULT_RADIUS: _clamp_radius(more.get(CONF_RADIUS), DEFAULT_PROXIMITY_RADIUS),
                CONF_IGNORE_ACTIVITIES: list(more.get(CONF_IGNORE_ACTIVITIES, DEFAULT_IGNORE_ACTIVITIES)),
            }
            return await self.async_step_search()
        await self._async_load_texts()
        given = getattr(self, "_general", {})  # filled in before, when someone comes back to this screen
        more_fields = {
            vol.Optional(CONF_RADIUS, default=given.get(CONF_DEFAULT_RADIUS, DEFAULT_PROXIMITY_RADIUS)): _meters(),
            **_presence_fields(given),
        }
        fields = {
            **self._persons_field(given.get(CONF_PERSONS, [])),
            vol.Required(CONF_MORE): section(vol.Schema(more_fields), {"collapsed": True}),
        }
        return await self._async_form("general", view.SETUP, fields, last_step=False)

    async def _async_finish_stops(self, stops: list[dict[str, Any]]):
        """First the summary: Home Assistant puts the names and areas of the devices on the last screen itself."""
        await self.async_set_unique_id(DOMAIN)
        self._abort_if_unique_id_configured()
        return await self.async_step_summary()

    async def async_step_summary(self, user_input: dict[str, Any] | None = None):
        await self._async_load_texts()
        stops = self._new
        if user_input is None:
            return await self._async_form(
                "summary", view.FINISH, {}, heading=self._heading(stops, adding=True) + view.SPACE, summary=self._summary(stops)
            )
        self._abort_if_unique_id_configured()  # added in another window in the meantime
        return self.async_create_entry(
            title=self._title(),
            data={CONF_STOPS: stops},
            # not every minute: that is most of what ends up in the history (entries without the option keep doing it)
            options={**self._general, CONF_STALE_HOURS: DEFAULT_STALE_HOURS, CONF_MINUTE_UPDATES: False},
            description_placeholders=self._done(adding=True, success=await self._async_added(stops)),
        )

    # ------------------------------------------------------------ reconfigure
    def _entry(self) -> config_entries.ConfigEntry:
        return self._get_reconfigure_entry()

    async def async_step_reconfigure(self, user_input: dict[str, Any] | None = None):
        return await self.async_step_edit_stop()

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: config_entries.ConfigEntry):
        return DutchBusOptionsFlow()


class DutchBusOptionsFlow(EditStopsMixin, config_entries.OptionsFlow):
    def _entry(self) -> config_entries.ConfigEntry:
        return self.config_entry

    async def async_step_init(self, user_input: dict[str, Any] | None = None):
        if not self._existing():
            return await self.async_step_search()  # there is only one thing to do
        await self._async_load_texts()
        self._remember("init", view.SETUP)
        self._edit_next, self._draft = "edit_details", {}
        self.__dict__.pop("_edit_key", None)
        return self.async_show_menu(
            step_id="init",
            menu_options=["search", "edit_stop", "marker", "remove_stops", "settings"],
            description_placeholders=self._stepper(view.SETUP, adding=False),
        )

    async def _async_finish_stops(self, stops: list[dict[str, Any]]):
        notice = await self._async_added(stops)
        everything = [*self._existing(), *stops]
        return self._save("stops_added", self._summary(stops), notice, self._heading(stops, adding=True), **{CONF_STOPS: everything})

    async def async_step_remove_stops(self, user_input: dict[str, Any] | None = None):
        await self._async_load_texts()
        stops = self._existing()
        errors: dict[str, str] = {}
        if user_input is not None:
            chosen = set(self._picked_in_places(user_input, CONF_REMOVE))
            gone = [s for s in stops if stop_key(s) in chosen]
            kept = [s for s in stops if stop_key(s) not in chosen]
            if gone:
                notice = view.removed(
                    self._t("flow_removed", stops=self._count(len(gone))), [s["name"] for s in gone]
                )
                title = self._t("flow_still_active", stops=self._count(len(kept))) if kept else self._t("flow_none_left")
                summary = view.kept(title, [s["name"] for s in kept])
                return self._save("stops_removed", summary, notice, **{CONF_STOPS: kept})
            errors["base"] = "nothing_selected"
        places = await self._async_places()
        names: dict[str, str] = {}
        if len(places) > 1:
            fields, names = self._place_fields(places, CONF_REMOVE, multiple=True)
        else:
            options = [{"label": s["name"], "value": stop_key(s)} for s in stops]
            fields = {vol.Optional(CONF_REMOVE, default=[]): _select(options, multiple=True)}
        return await self._async_form("remove_stops", view.STOP, fields, errors, **names)

    # ------------------------------------------------------------ settings
    def _settings_fields(self, opts: dict[str, Any]) -> dict[Any, Any]:
        def group(fields: dict[Any, Any]) -> section:
            return section(vol.Schema(fields), {"collapsed": True})

        return {
            vol.Required(CONF_FOLLOW): group(
                {
                    **self._persons_field(opts.get(CONF_PERSONS) or []),
                    **_presence_fields(opts),
                }
            ),
            vol.Required(CONF_PRESENCE): group(
                {
                    vol.Optional(CONF_RADIUS, default=get_defaults(opts)[CONF_DEFAULT_RADIUS]): _meters(),
                    vol.Optional(
                        CONF_ZONE_COOLDOWN, default=int(opts.get(CONF_ZONE_COOLDOWN, DEFAULT_ZONE_COOLDOWN))
                    ): _number(1, 240, 1, "min"),
                }
            ),
            vol.Required(CONF_WORKDAYS): group(
                {
                    vol.Optional(
                        CONF_WORKDAY_ENTITY, description={"suggested_value": opts.get(CONF_WORKDAY_ENTITY)}
                    ): selector.EntitySelector(selector.EntitySelectorConfig(domain=["binary_sensor", "calendar"])),
                }
            ),
            vol.Required(CONF_DISPLAY): group(
                {
                    vol.Optional(
                        CONF_STALE_HOURS, default=int(opts.get(CONF_STALE_HOURS, DEFAULT_STALE_HOURS))
                    ): _number(1, 168, 1, "h"),
                    vol.Optional(
                        CONF_DELAY_EVENT_MIN, default=int(opts.get(CONF_DELAY_EVENT_MIN, DEFAULT_DELAY_EVENT_MIN))
                    ): _number(1, 60, 1, "min"),
                    vol.Optional(CONF_MINUTE_UPDATES, default=bool(opts.get(CONF_MINUTE_UPDATES, True))): bool,
                    vol.Optional(CONF_LIVE_ONLY, default=bool(opts.get(CONF_LIVE_ONLY, False))): bool,
                    vol.Optional(
                        CONF_LINE_SENSORS, default=bool(opts.get(CONF_LINE_SENSORS, DEFAULT_LINE_SENSORS))
                    ): bool,
                    vol.Optional(CONF_MAP_LOGO, default=bool(opts.get(CONF_MAP_LOGO, True))): bool,
                }
            ),
            vol.Required(CONF_SECTION_PROTECTION): group(_protection_fields(opts)),
        }

    async def async_step_settings(self, user_input: dict[str, Any] | None = None):
        await self._async_load_texts()
        opts = self._options()
        if user_input is None:
            return await self._async_form("settings", view.SETTINGS, self._settings_fields(opts))
        parts = {part: user_input.get(part) or {} for part in SETTINGS_PARTS}
        given = {
            **parts[CONF_DISPLAY],
            **parts[CONF_SECTION_PROTECTION],
            CONF_WORKDAY_ENTITY: parts[CONF_WORKDAYS].get(CONF_WORKDAY_ENTITY),
            CONF_PERSONS: _picked_persons(parts[CONF_FOLLOW].get(CONF_PERSONS)),
            CONF_IGNORE_ACTIVITIES: parts[CONF_FOLLOW].get(CONF_IGNORE_ACTIVITIES, DEFAULT_IGNORE_ACTIVITIES),
            CONF_DEFAULT_RADIUS: parts[CONF_PRESENCE].get(CONF_RADIUS, get_defaults(opts)[CONF_DEFAULT_RADIUS]),
            CONF_ZONE_COOLDOWN: parts[CONF_PRESENCE].get(CONF_ZONE_COOLDOWN, DEFAULT_ZONE_COOLDOWN),
        }
        old, new = _general_settings(opts), _general_settings(given)
        changed = {key for key, value in new.items() if value != old[key]}
        followers = await self._async_apply_radius(old[CONF_DEFAULT_RADIUS], new[CONF_DEFAULT_RADIUS])
        notice = "" if changed else view.info(self._t("flow_nothing_changed"))
        return self._save("settings_saved", self._settings_summary(new, changed, followers), notice, **new)

    async def _async_apply_radius(self, old: int, new: int) -> set[str]:
        """Stops that still have the general radius follow it; a stop with its own radius keeps that."""
        followers = []
        for stop in self._existing():
            self._edit_key = stop_key(stop)
            if _clamp_radius(self._state("number", "proximity_radius"), old) == old:
                followers.append(stop)
        if new != old:
            await _async_apply_stop_settings(self.hass, followers, {CONF_DEFAULT_RADIUS: new})
        return {stop_key(stop) for stop in followers}

    def _settings_summary(self, new: dict[str, Any], changed: set[str], radius_followers: set[str]) -> str:
        """Only what has changed, in the order of the screen."""
        rows = []
        if CONF_PERSONS in changed:
            rows.append((self._t("flow_persons"), self._persons_html({CONF_PERSONS: new[CONF_PERSONS]})))
        if CONF_IGNORE_ACTIVITIES in changed:
            names = [self._t(f"flow_activity_{a}") for a in new[CONF_IGNORE_ACTIVITIES] if a in ACTIVITIES]
            rows.append((self._t("flow_not_during"), view.badges(names) or view.escape(self._t("none"))))
        if CONF_DEFAULT_RADIUS in changed:
            rows.append(self._radius_row(new[CONF_DEFAULT_RADIUS]))
        for key, (part, unit) in OTHER_SETTINGS.items():
            if key not in changed:
                continue
            value = new[key]
            if key == CONF_WORKDAY_ENTITY:
                rows.append((self._t("flow_workdays"), view.escape(self._names([value]) if value else self._t("none"))))
                continue
            if isinstance(value, bool):
                text = self._t("flow_on" if value else "flow_off")
            else:
                text = f"{value:g} {self._texts.get(f'component.{DOMAIN}.selector.unit.unit_of_measurement.{unit}', unit)}".strip()
            label = self._texts.get(f"component.{DOMAIN}.options.step.settings.sections.{part}.data.{key}", key)
            rows.append((label, view.escape(text)))
        if stops := [
            stop for stop in self._existing()
            if CONF_IGNORE_ACTIVITIES in changed  # those are the same for every stop
            or (CONF_PERSONS in changed and CONF_PERSONS not in stop)
            or (CONF_DEFAULT_RADIUS in changed and stop_key(stop) in radius_followers)
        ]:
            rows.append((self._t("flow_applies_to"), view.escape(self._count(len(stops)))))
        return view.rows(rows)
