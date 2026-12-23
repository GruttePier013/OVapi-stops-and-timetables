"""What the script of the integration does in the configuration screens: going back, and one search field for the map.

Home Assistant has no 'back' of its own. The script of the integration (static/ovapi-departure-board.js, loaded on
every page) sends the clicked position here; the flow then points to that earlier screen, and the dialog fetches it
the normal way. Without the script, such as during the first installation, the progress line is just a picture.

On the search screen the script also sends what is typed, or where the pin of the map was put; the answer says where
the pin goes, or which address belongs in the search field.
"""
from __future__ import annotations

from http import HTTPStatus
from typing import Any
from weakref import WeakValueDictionary

from aiohttp import web
from homeassistant.components.http import HomeAssistantView
from homeassistant.config_entries import OptionsFlow
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import Unauthorized
from homeassistant.util.hass_dict import HassKey

from .const import DOMAIN

FLOWS: HassKey[WeakValueDictionary[str, Any]] = HassKey(f"{DOMAIN}_flows")


@callback
def async_register_flow(hass: HomeAssistant, flow: Any) -> None:
    """Make an open flow known, so a click on its progress line can find it."""
    if FLOWS not in hass.data:
        hass.data[FLOWS] = WeakValueDictionary()
        if getattr(hass, "http", None) is not None:
            hass.http.register_view(FlowBackView())
            hass.http.register_view(FlowFollowView())
    hass.data[FLOWS][flow.flow_id] = flow


class FlowBackView(HomeAssistantView):
    url = f"/api/{DOMAIN}/flow/{{flow_id}}/back"
    name = f"api:{DOMAIN}:flow:back"

    async def post(self, request: web.Request, flow_id: str) -> web.Response:
        """Point the flow to the clicked step; answers where to fetch that screen."""
        if not request["hass_user"].is_admin:  # as for the configuration screens themselves
            raise Unauthorized
        flow = request.app["hass"].data[FLOWS].get(flow_id)
        try:
            position = int((await request.json())["position"])
        except (ValueError, KeyError, TypeError):
            return self.json_message("Invalid position", HTTPStatus.BAD_REQUEST)
        if flow is None or not flow.go_back(position):
            return self.json_message("There is no earlier step", HTTPStatus.NOT_FOUND)
        kind = "options/" if isinstance(flow, OptionsFlow) else ""
        return self.json({"path": f"config/config_entries/{kind}flow/{flow_id}"})


class FlowFollowView(HomeAssistantView):
    url = f"/api/{DOMAIN}/flow/{{flow_id}}/follow"
    name = f"api:{DOMAIN}:flow:follow"

    async def post(self, request: web.Request, flow_id: str) -> web.Response:
        """Match the search field and the map of the search screen."""
        if not request["hass_user"].is_admin:
            raise Unauthorized
        flow = request.app["hass"].data[FLOWS].get(flow_id)
        try:
            data = await request.json()
            query, place = str(data["query"])[:200], None
            if "latitude" in data:
                place = (float(data["latitude"]), float(data["longitude"]))
                if not (abs(place[0]) <= 90 and abs(place[1]) <= 180):
                    raise ValueError
        except (ValueError, KeyError, TypeError):
            return self.json_message("Invalid place", HTTPStatus.BAD_REQUEST)
        if flow is None or (answer := await flow.async_follow(query, place)) is None:
            return self.json_message("The search screen is not open", HTTPStatus.NOT_FOUND)
        return self.json(answer)
