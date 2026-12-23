<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/GruttePier013/OVapi-stops-and-timetables/prepare-1.3.0/custom_components/ovapi_bus_departures/brand/dark_logo@2x.png">
    <img src="https://raw.githubusercontent.com/GruttePier013/OVapi-stops-and-timetables/prepare-1.3.0/custom_components/ovapi_bus_departures/brand/logo@2x.png" width="280" alt="OV Timetables">
  </picture>
</p>

<h1 align="center">OV Timetables</h1>

<h3 align="center">🇳🇱 Dutch buses, trams, metros and ferries on your Home Assistant map,<br>with live departure times and timetables.</h3>

<p align="center">Openbaar vervoer (OV) in Nederland: actuele vertrektijden van bus, tram, metro en veerboot bij jouw haltes, op de kaart van Home Assistant.</p>

<p align="center">
  <a href="https://github.com/GruttePier013/OVapi-stops-and-timetables/releases"><img src="https://img.shields.io/github/v/release/GruttePier013/OVapi-stops-and-timetables" alt="Release"></a>
  <a href="https://my.home-assistant.io/redirect/marketplace_repository/?owner=GruttePier013&amp;repository=OVapi-stops-and-timetables&amp;category=integration"><img src="https://img.shields.io/badge/HA%20Marketplace-available-18BCF2.svg" alt="Available in the Home Assistant Marketplace"></a>
  <img src="https://img.shields.io/badge/Home%20Assistant-2026.3%2B-blue.svg" alt="Home Assistant 2026.3+">
  <img src="https://img.shields.io/badge/IoT%20class-cloud%20polling-orange.svg" alt="Cloud polling">
  <a href="https://analytics.home-assistant.io/custom_integrations.json"><img src="https://img.shields.io/badge/dynamic/json?url=https://analytics.home-assistant.io/custom_integrations.json&query=$.ovapi_bus_departures.total&label=Usage&suffix=%20installs&cacheSeconds=15600" alt="Installs"></a>
  <a href="https://github.com/GruttePier013/OVapi-stops-and-timetables/blob/main/LICENSE"><img src="https://img.shields.io/github/license/GruttePier013/OVapi-stops-and-timetables" alt="MIT"></a>
</p>

<p align="center">
  <a href="https://github.com/GruttePier013/OVapi-stops-and-timetables/blob/main/docs/DOCUMENTATION.md"><b>All details</b></a> ·
  <a href="https://github.com/GruttePier013/OVapi-stops-and-timetables/blob/main/CHANGELOG.md">Changelog</a> ·
  🇳🇱 <a href="https://github.com/GruttePier013/OVapi-stops-and-timetables/blob/main/docs/HANDLEIDING.md"><b>Nederlandse handleiding</b></a>
</p>

## What you get

- 🕐 **Departures** with delay, cancellations and the reason; the timetable takes over when there is no live time.
- 📍 **Refreshes when you need it:** when you walk to the stop, on a schedule or with a button. No constant polling.
- 💬 **Messages** of the operator, such as a closed stop or a holiday timetable.
- 🪧 **A departure board** for your dashboard, and *"When does the bus leave?"* for Assist.
- 🔔 **Automations:** events, actions and a ready-made blueprint.

## OV stops supported

**Supported country:** 🇳🇱 Netherlands only.<br>
Whether a line has live times depends on its operator.<br>
Configured stops are devices grouped per province within this integration, including an automatic marker on your map in Home Assistant.

| | Vehicle | Stop |
|:---:|---|---|
| 🚌 | **Bus**, also trolleybus and long-distance bus | bus stop, or a platform of a bus station |
| 🚋 | **Tram** | tram stop |
| 🚇 | **Metro** | platform of a metro station |
| ⛴️ | **Ferry** | ferry landing |
| 🚆 | **Train** | not supported yet |

## Your stops on the map

The marker of a stop shows how it is doing:

<table>
  <tr>
    <td width="50%" valign="top"><img src="https://raw.githubusercontent.com/GruttePier013/OVapi-stops-and-timetables/prepare-1.3.0/docs/images/map_live.png" alt="Green marker"><br>🟢 <b>Live</b> · <code>Line 10 at 14:07 (+2 min)</code><br>We have the GPS location and updates of the driving vehicle. The departure times are up to date.</td>
    <td width="50%" valign="top"><img src="https://raw.githubusercontent.com/GruttePier013/OVapi-stops-and-timetables/prepare-1.3.0/docs/images/map_timetable.png" alt="Blue marker"><br>🔵 <b>Timetable</b> · <code>05:53 (Line 10, timetable)</code><br>Classic mode. You only know the schedule.</td>
  </tr>
  <tr>
    <td width="50%" valign="top"><img src="https://raw.githubusercontent.com/GruttePier013/OVapi-stops-and-timetables/prepare-1.3.0/docs/images/map_no_info.png" alt="Orange marker"><br>🟠 <b>No information</b> · <code>Unknown</code><br>Unclear issue: an API failure for this stop, or something else.</td>
    <td width="50%" valign="top"><img src="https://raw.githubusercontent.com/GruttePier013/OVapi-stops-and-timetables/prepare-1.3.0/docs/images/map_closed.png" alt="Red marker"><br>🔴 <b>Closed</b> · <code>Closed until 1 Apr</code><br>The operator has closed this stop for a period.</td>
  </tr>
</table>

<sub>A general problem at OVapi does not turn all your markers orange or red.</sub>

ℹ️ **Your stops are on the HA map right away.** Want them on a dashboard too? Add a [map card](https://github.com/GruttePier013/OVapi-stops-and-timetables/blob/main/docs/DOCUMENTATION.md#stop-on-the-map) and pick your stops.

## Filter on relevant destinations

You select and can filter on destinations relevant to you. Stops are split by direction to make this easier, and you can directly see if we have live data or only fixed timetables.

<table>
  <tr>
    <td width="50%" valign="top"><img src="https://raw.githubusercontent.com/GruttePier013/OVapi-stops-and-timetables/prepare-1.3.0/docs/images/choose_metro.png" alt="Metro stop with lines 51, 53 and 54"><br>🚇 <b>Metro</b> · <code>51</code> <code>53</code> <code>54</code><br>Line 51 has live data. Lines 53 and 54 only have a frame: fixed timetable.</td>
    <td width="50%" valign="top"><img src="https://raw.githubusercontent.com/GruttePier013/OVapi-stops-and-timetables/prepare-1.3.0/docs/images/choose_tram.png" alt="Tram stop with lines 4 and 14"><br>🚋 <b>Tram</b> · <code>4</code> <code>14</code><br>Filled lines: live data, vehicles with GPS.</td>
  </tr>
  <tr>
    <td width="50%" valign="top"><img src="https://raw.githubusercontent.com/GruttePier013/OVapi-stops-and-timetables/prepare-1.3.0/docs/images/choose_ferry.png" alt="Ferry landing with line F3"><br>⛴️ <b>Ferry</b> · <code>F3</code><br>Every type of transport has its own colour.</td>
    <td width="50%" valign="top"><img src="https://raw.githubusercontent.com/GruttePier013/OVapi-stops-and-timetables/prepare-1.3.0/docs/images/choose_bus.png" alt="Bus stop with lines 22, 305 and 314"><br>🚌 <b>Bus</b> · <code>22</code> <code>305</code> <code>314</code><br>Line 22 has live data. Lines 305 and 314 only have a frame: fixed timetable.</td>
  </tr>
</table>

<!-- ha-marketplace:exclude-start -->

## Install

[![Open OV Timetables in the Marketplace of your Home Assistant.](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=GruttePier013&repository=OVapi-stops-and-timetables&category=integration)

1. Use the button, or go to **Settings → Marketplace** and search for **OV Timetables**.
2. Select **Install**. The setup opens by itself.
3. Type an address or stop name, choose your stops and say what you use them for. Done.

The Marketplace is in Home Assistant 2026.11 and newer; for an older version, see
[other ways to install](https://github.com/GruttePier013/OVapi-stops-and-timetables/blob/main/docs/DOCUMENTATION.md#step-1-install).

<!-- ha-marketplace:exclude-end -->

## Good to know

- **Unofficial.** OVapi is a free community service without any guarantee. Use it for yourself, not commercially, and
  don't store its data for more than 30 minutes: [disclaimer](https://github.com/GruttePier013/OVapi-stops-and-timetables/blob/main/docs/DOCUMENTATION.md#disclaimer-and-use-of-the-ovapi-data) and
  [how to exclude it from your history](https://github.com/GruttePier013/OVapi-stops-and-timetables/blob/main/docs/DOCUMENTATION.md#history-recorder).
- **Private.** No telemetry; who you follow never leaves Home Assistant: [privacy and security](https://github.com/GruttePier013/OVapi-stops-and-timetables/blob/main/docs/DOCUMENTATION.md#privacy-and-security).

## More information

| I want to … | |
|---|---|
| know what every setting and screen does | [Add stops](https://github.com/GruttePier013/OVapi-stops-and-timetables/blob/main/docs/DOCUMENTATION.md#step-2-add-stops) · [Entities](https://github.com/GruttePier013/OVapi-stops-and-timetables/blob/main/docs/DOCUMENTATION.md#entities) |
| refresh at the right moment | [Refreshing](https://github.com/GruttePier013/OVapi-stops-and-timetables/blob/main/docs/DOCUMENTATION.md#refreshing) · [Why did a stop refresh?](https://github.com/GruttePier013/OVapi-stops-and-timetables/blob/main/docs/DOCUMENTATION.md#why-did-a-stop-refresh) |
| build a dashboard | [Departure board card](https://github.com/GruttePier013/OVapi-stops-and-timetables/blob/main/docs/DOCUMENTATION.md#departure-board-card) · [Examples](https://github.com/GruttePier013/OVapi-stops-and-timetables/blob/main/docs/DOCUMENTATION.md#examples) |
| automate | [Events](https://github.com/GruttePier013/OVapi-stops-and-timetables/blob/main/docs/DOCUMENTATION.md#events) · [get_departures](https://github.com/GruttePier013/OVapi-stops-and-timetables/blob/main/docs/DOCUMENTATION.md#action-get_departures) · [Assist](https://github.com/GruttePier013/OVapi-stops-and-timetables/blob/main/docs/DOCUMENTATION.md#assist) |
| solve a problem | [Troubleshooting](https://github.com/GruttePier013/OVapi-stops-and-timetables/blob/main/docs/DOCUMENTATION.md#troubleshooting) · [FAQ](https://github.com/GruttePier013/OVapi-stops-and-timetables/blob/main/docs/DOCUMENTATION.md#faq) · [Report an issue](https://github.com/GruttePier013/OVapi-stops-and-timetables/issues) |
| help or look inside | [How it works](https://github.com/GruttePier013/OVapi-stops-and-timetables/blob/main/docs/DOCUMENTATION.md#how-it-works) · [Development](https://github.com/GruttePier013/OVapi-stops-and-timetables/blob/main/docs/DOCUMENTATION.md#development) |

⭐ **Is this useful to you?** Give it a [star on GitHub](https://github.com/GruttePier013/OVapi-stops-and-timetables): it helps others find it in the Marketplace.

[MIT License](https://github.com/GruttePier013/OVapi-stops-and-timetables/blob/main/LICENSE), for the code only: not for the data of OVapi, NDOV Loket or PDOK, nor for any name or logo.
