<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="custom_components/ovapi_bus_departures/brand/dark_logo@2x.png">
    <img src="custom_components/ovapi_bus_departures/brand/logo@2x.png" width="280" alt="OVapi bus departures">
  </picture>
</p>

<h1 align="center">OVapi bus departures for Home Assistant</h1>

<h3 align="center">🇳🇱 Map bus, tram and metro stops on your HA map and get all departure times: when you are nearby, or based on triggers and your own automations.</h3>

<p align="center">
  Live departure times of <b>Dutch buses</b> (optionally trams, metros and ferries) in Home Assistant, via <a href="https://v0.ovapi.nl">OVapi</a>.<br>
  Find stops on a map, see delays and cancellations, and refresh only when you are on your way.
</p>

<p align="center">
  <a href="https://github.com/GruttePier013/OVapi-stops-and-timetables/releases"><img src="https://img.shields.io/github/v/release/GruttePier013/OVapi-stops-and-timetables" alt="Release"></a>
  <a href="https://github.com/hacs/integration"><img src="https://img.shields.io/badge/HACS-Custom-41BDF5.svg" alt="HACS Custom"></a>
  <img src="https://img.shields.io/badge/Home%20Assistant-2026.3%2B-blue.svg" alt="Home Assistant 2026.3+">
  <img src="https://img.shields.io/badge/IoT%20class-cloud%20polling-orange.svg" alt="Cloud polling">
  <a href="https://analytics.home-assistant.io/custom_integrations.json"><img src="https://img.shields.io/badge/dynamic/json?url=https://analytics.home-assistant.io/custom_integrations.json&query=$.ovapi_bus_departures.total&label=Usage&suffix=%20installs&cacheSeconds=15600" alt="Installs"></a>
  <a href="LICENSE"><img src="https://img.shields.io/github/license/GruttePier013/OVapi-stops-and-timetables" alt="MIT"></a>
</p>

<p align="center">
  <a href="#step-1-install"><b>Install</b></a> ·
  <a href="#stop-on-the-map"><b>Stop on the map</b></a> ·
  <a href="#disclaimer-and-use-of-the-ovapi-data"><b>Disclaimer</b></a> ·
  📋 <a href="CHANGELOG.md">Changelog</a> ·
  🧩 <a href="blueprints/automation/ovapi_bus_departures/bus_leaves_soon.yaml">Blueprint</a> |
  🇳🇱 <a href="docs/HANDLEIDING.md"><b>Nederlandstalige handleiding</b></a>
</p>

> [!IMPORTANT]
> **Unofficial integration.** It reads the free, community-run OVapi service. OVapi offers it without any guarantee, asks every client to keep the load low, and says that the GOVI licence applies to the data and that you may not store it for more than 30 minutes. Use it for personal, non-commercial purposes and at your own risk. Read the [disclaimer](#disclaimer-and-use-of-the-ovapi-data) before you install.

<br>

> [!TIP]
> **Fresh data when you need it, not polling every 30 seconds.** Many transit integrations ask their API for every stop every 30 to 60 seconds, day and night. This one does not poll by default (*Never*). It asks OVapi only at the moment the data is going to be used:
>
> - 📍 **When you come near the stop:** a person or device enters the stop's zone (one refresh on entry, then every 2 to 15 minutes while someone is there, stopping after the time you choose), optionally **only while someone is getting closer**.
> - 🗓️ **On a schedule you pick per stop**, for example every 30 minutes between 06:00 and 09:00 on your commute.
> - 👆 **On demand:** the *Refresh* button, or the `refresh` action from your own automation (alarm clock, leaving work, opening a dashboard, …).
>
> Between refreshes the minutes until departure count down by themselves, without a call. Stops are combined into as few requests as possible. See [Refreshing](#refreshing).


---

## Features

- 🗺️ **Stops on the map:** each stop is a marker (*Stop on map* sensor) with the next bus as its state; the
  marker changes when the data is stale (see [Stop on the map](#stop-on-the-map)).
- 🔍 **Search stops** by place or street on a map, one stop per direction of travel. Typos are corrected.
- 🚌 **Per stop:** departures with delay and line, next departure, lines, an optional sensor per line, and a
  *Live departure* indicator.
- ♿ **Per departure:** transport type, wheelchair accessibility and the OVapi journey id, when the operator
  sends them.
- 📍 **In-time refreshing instead of constant polling:** nothing is polled by default; refresh by button,
  schedule, or automatically when a person or device enters the stop's zone.
- 🪧 **Departure board card** for your dashboard, with countdown, delays, live vehicles and cancellations
  (see [Departure board card](#departure-board-card)).
- 🧭 **Profiles:** one choice per stop (*Stop near home*, *Commute*, *Departure board*, *Now and then*) sets
  its refresh settings.
- 🔔 **Events** for cancelled, delayed and live buses, with the operator's reason.
- 🗣️ **Assist:** "When does the bus leave?" (see [Assist](#assist)).
- ⚙️ **Actions** `refresh` (answers per stop) and `get_departures` (with a response, no extra OVapi call).
- 🛡️ **Gentle on OVapi:** stops are combined into few requests, automatic calls are spaced out, with
  back-off per stop, a global pause on repeated errors, and full respect for HTTP 429 rate limits.
- 🩺 **Repairs and diagnostics** (locations redacted).
- 🌍 English interface with a complete Dutch translation.
- ✅ Test suite, including a contract test against the OVapi format.

## Stop on the map

The *Stop on map* sensor has a position and a picture, so it shows as a marker:

<div align="center">
<table>
  <tr>
    <td align="left"><img src="custom_components/ovapi_bus_departures/static/stop_marker.png" width="64" alt="Stop marker"></td>
    <td align="left"><img src="custom_components/ovapi_bus_departures/static/stop_unknown.png" width="64" alt="Stop with question mark"></td>
  </tr>
  <tr>
    <td align="left"><b>Current bus data</b><br>available</td>
    <td align="left"><b>Refresh data:</b> stale, or no bus left;<br>press <i>Refresh</i></td>
  </tr>
</table>
</div>

- The state is readable text such as `Line 74 at 14:07 (+2 min)`.
- The pictures come with the integration and are served by your own Home Assistant: nothing is loaded from
  the internet. Don't want them? Turn off the map logo under *Configure → Settings*.
- **Moving the marker:** *Configure → Edit stop*, drag the pin (tick *Reset marker* to undo). Only the
  marker moves; distances and zones keep using the real position.

Add it to a map card in YAML (the visual editor only lists persons and zones; the sidebar **Map** panel only
shows persons, zones and trackers):

```yaml
type: map
entities:
  - sensor.ovapi_example_town_market
default_zoom: 16
```

---

## Contents

- [Which stops are supported?](#which-stops-are-supported)
- [How it works](#how-it-works)
- [Requirements](#requirements)
- [Step 1: Install](#step-1-install)
- [Step 2: Add stops](#step-2-add-stops)
- [Entities](#entities)
- [Refreshing](#refreshing)
- [Action: get_departures](#action-get_departures)
- [Events](#events)
- [Departure board card](#departure-board-card)
- [Assist](#assist)
- [Examples](#examples)
- [Error protection and repairs](#error-protection-and-repairs)
- [History (recorder)](#history-recorder)
- [Troubleshooting](#troubleshooting)
- [FAQ](#faq)
- [Development](#development)
- [Privacy and security](#privacy-and-security)
- [Disclaimer and use of the OVapi data](#disclaimer-and-use-of-the-ovapi-data)
- [License](#license)

---

## Which stops are supported?

**Bus, tram, metro and ferry stops in the Netherlands that OVapi has realtime data for.** Buses are searched
by default; tick tram, metro or ferry in the search to include them.

- **No trains.** OVapi has no realtime NS train data. For trains, use Home Assistant's own
  [Nederlandse Spoorwegen (NS)](https://www.home-assistant.io/integrations/nederlandse_spoorwegen/)
  integration (free NS API key).
- **Live status depends on the operator.** The integration shows what OVapi receives. A departure without a
  driving vehicle is a timetable time only (`live: false`); the bus may not run.
- **Stop file:** the search uses the national stop file of [NDOV Loket](https://data.ndovloket.nl/haltes/)
  (downloaded once, about 13 MB). A stop that OVapi does not know is left out of the results.
- **Address search is Dutch.** It uses the Dutch PDOK service. If you know the OVapi code, use *Add stop by
  TPC code*.
- **Terms used:** a *stop* is one direction of travel at a place (one device in Home Assistant); a *TPC code*
  (timing point code) is OVapi's id of a stop.

## How it works

Timetable apps tell you when the bus *should* leave. OVapi tells you where it really is. This integration
brings that realtime data into Home Assistant, so you can show the next buses on a wall panel, get a
notification before you have to leave, or hear that your bus is cancelled. It only calls OVapi when it
matters: on a button press, on a schedule you choose, or when someone is near the stop.

```mermaid
flowchart LR
    NDOV[(NDOV Loket stop file)] -->|once, ~13 MB| S[Search stops on a map]
    S --> ST[Stop devices]
    B[Refresh button / action] --> API
    SCH[Refresh frequency] --> API
    P[Person / device in zone] -->|visit| API[(OVapi)]
    API --> ST
    ST --> E[Departures, next bus, events, map marker]
    ST --> G[get_departures response]
```

By default the refresh frequency is **Never**. Minutes until departure count down by themselves between
refreshes; departed buses disappear.

## Requirements

- Home Assistant **2026.3** or newer.
- No API key: OVapi is open.
- For zone refreshing: **person** or **device_tracker** entities with a location.

## Step 1: Install

### HACS (custom repository)

[![Open your Home Assistant instance and open this repository in HACS.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=GruttePier013&repository=OVapi-stops-and-timetables&category=integration)

1. HACS → ⋮ → **Custom repositories** → add `https://github.com/GruttePier013/OVapi-stops-and-timetables`, category *Integration*.
2. Search for **OVapi bus departures** → *Download*.
3. Restart Home Assistant.
4. **Settings → Devices & services → Add integration → OVapi bus departures**.

### Manual

Download `ovapi_bus_departures.zip` from the [latest release](https://github.com/GruttePier013/OVapi-stops-and-timetables/releases/latest),
unpack it into `<config>/custom_components/ovapi_bus_departures/` and restart Home Assistant.
Every release also has `ovapi_bus_departures.zip.sha256`; check the download with
`sha256sum -c ovapi_bus_departures.zip.sha256`.

> **Upgrading from 0.9.x (`ovapi_bustijden`)?** Remove the old integration and add your stops again;
> entity IDs and attributes are now English.

## Step 2: Add stops

1. Choose **Search stops in a zone on the map** (or **Add stop by TPC code** if you know the OVapi code).
2. Type a place (`Example town`) or street + place and press Enter. Typos are corrected: the field then
   shows the corrected spelling. Move the pin and resize the circle (50–5000 m). Optionally include
   tram, metro or ferry.
3. Tick the stops. The first time, the stop file from [NDOV Loket](https://data.ndovloket.nl/haltes/)
   is downloaded (about 13 MB). At most 25 directions are listed; reduce the radius to see the rest.
4. Per stop: a name, the lines you want (empty = all), optionally only certain destinations, a
   **profile** and an **area**:

   | Profile | Sets |
   |---|---|
   | *General defaults* | the defaults of *Configure → Settings* |
   | *Stop near home* | no schedule; refresh when you walk to it |
   | *Commute, morning* | every 30 min 06–09 + when you walk to it |
   | *Commute, evening* | every 30 min 16–19 + when you walk to it |
   | *Departure board* | hourly and when the board runs empty (06–22), for a wall panel |
   | *Now and then* | only the *Refresh* button or your own automation |

   Every setting can be changed on the stop's device afterwards. *Edit stop* can set a profile again
   (*Keep the current settings* changes nothing) and move the device to another area.

Change anything later under **Configure**: *Search stops*, *Add stop by TPC code*, *Edit stop*,
*Remove stops*, *Settings*.

## Entities

Entity IDs start with `ovapi_<stop>_`, for example `sensor.ovapi_example_town_market_departures`.

### Per stop

| Entity | Content |
|---|---|
| **Departures** | `14:05 (Line 74)`, `No departures` or `Refresh data`; attribute `departures` lists every upcoming bus, `cancelled` the cancelled ones (with `reason` and `advice`), `stale` is true while the data is out of date |
| **Next departure** | timestamp of the next bus, in whole minutes; icon follows the transport type (bus, tram, metro, ferry). Attributes: `summary` (`26 → IJburg (+3 min)`), line, destination, delay, `live` |
| **Leave home** | when to leave home for the first departure you can still catch on foot (see *Walking time from home*); attributes `summary`, `departure`, `minutes_until_leave` |
| **Lines** / **Line 34**, … | lines in the data; next departure per line (optional, off by default since 1.2.0), also with `summary` |
| **Live departure** | on while a bus is really driving (`DRIVING` / `ARRIVED`) |
| **Departure events** | event entity: `cancelled`, `delayed`, `live` |
| **Stop on map** | map marker, see [Stop on the map](#stop-on-the-map) |
| **Persons nearby** | who is in the stop's zone |
| **Refresh** | button |

Every item in the `departures` attribute has `time`, `planned`, `minutes_until`, `delay_min`, `line`,
`destination`, `summary`, `status`, `live`, `line_name`, `direction`, `tpc`, and (new in 1.1.2) `transport_type`
(`bus`, `tram`, `metro`, `boat`), `wheelchair_accessible` (`true`, `false`, or `null` when the operator
does not say) and `journey_id` (OVapi's id of the journey, the same at every stop it calls at).

### Settings per stop (on the device)

| Entity | Default |
|---|---|
| **Refresh frequency** | *Never* · Daily (06:00) · Hourly · Every 30 min (06–09) · Every 30 min (16–19) · Every 5 min · Every 5 min (06–09 and 16–19) |
| **Refresh when departures are empty** | switch, *off* for new stops: on = refresh once (06–22) when the last departure is gone, also with nobody near; off = the refresh frequency is the limit (during a zone visit an empty stop always refreshes once) |
| **Refresh when in zone** | switch |
| **Refresh only when approaching** | switch |
| **Zone radius** | 500 m |
| **Refresh frequency in zone** | 2 min (On entry (once), 2, 5, 10, 15 min) |
| **Stop refreshing in zone after** | 30 min (10, 30, 60, 120 min, Unlimited) |
| **Walking time from home** | minutes from the Home Assistant location to the stop at 5 km/h (0 for stops more than 2.5 km away); 0 = no *Leave home* time |

The **Refresh frequency** entity shows `requests_per_day` and an explanation; schedules of 100 requests a day
or more get a warning (OVapi is a free service).

### Diagnostics

Paused, Distance to person, Fetched departures, Updated, and (disabled by default) Consecutive errors,
Distance to home, OVapi timing point code, NDOV stop code (quay).

### Global

The **OVapi** device has **Refresh all stops**.

*Only live departures count as next departure* (*Configure → Settings*) ignores timetable-only buses.

**Workday sensor** (*Configure → Settings*, optional): with a binary sensor of the
[Workday](https://www.home-assistant.io/integrations/workday/) integration, the commute schedules (every 30 min
06–09 or 16–19, every 5 min in rush hours) skip weekends and holidays. Other schedules run every day.

## Refreshing

```yaml
action: ovapi_bus_departures.refresh
target:
  entity_id: all      # or specific stops, devices or areas
response_variable: result   # optional: what happened per stop
```

With a `response_variable` the action answers per stop with `stop`, `stop_key`, `result` (`ok`, `part`,
`fail`, or skipped: `rate`, `gap`, `busy`), `fetched` and `error`.

- A stop ignores a second manual refresh within 10 seconds.
- Scheduled refreshes of one installation start at a fixed offset of up to 90 seconds after the clock time.
- **Zone visit:** one refresh on entry, then the chosen interval until the stop time. Persons in the zone
  share a visit, but **another person who arrives** refreshes too and restarts the visit window. The same
  person coming back within the cool-down does not.
- **Only when approaching:** only persons inside the *approach zone* count: the zone radius, but at least
  300 m (an invisible circle; no Home Assistant zone is created). The distance must shrink by at least 25 m and
  by more than the GPS accuracy of both fixes. Fixes less accurate than 100 m and zone positions never count.
  Someone kilometers away who travels towards the stop never makes it refresh.
- **Just before you go** (`TDEP`): once per visit (every arriving person gets one), the stop refreshes at
  *next departure − walking time − 2 minutes*. Walking time is the distance of the nearest person in the zone at
  5 km/h, and it follows them as they move. A bus you can no longer catch is skipped. Works for zone-only
  presence too. Not with *On entry (once)*, and not after the visit window. *Updated* shows `departure_refresh_at`.
- **Zone edge:** someone inside only leaves beyond the radius plus 50 m (or plus their GPS accuracy), so a
  phone at the edge does not flap in and out. A fix whose accuracy is worse than the radius (and 100 m) does
  not start a visit, and neither does a GPS glitch (a jump of more than 1 km, faster than 250 km/h, until a
  next fix confirms it).
- Under *Configure → Settings* you choose which persons or devices (`person` or `device_tracker`) count;
  empty means all persons (`person` entities, not device trackers). To let nobody refresh a stop, turn off
  its switch *Refresh when in zone*.
- A person without GPS counts at the position of the zone they are in (`home` or a named zone);
  `unavailable` and `unknown` never count as nearby.
- **Presence by zone only** (router, Bluetooth, or the app's zone-only location): someone counts as near when
  the centre of their zone lies within the stop's radius, and `not_home` without coordinates means gone. Such a
  position does not move, so *approaching* cannot be measured: with *Refresh only when approaching* on,
  these persons get the refresh on arrival only. Presence that flaps (Wi-Fi asleep) refreshes once, not per
  flap. *Distance to person* shows `position: zone` or `gps`. Tip: a small zone of your own around the stop
  (or on the way to it) gives zone-only users a clear arrival.

### Why did a stop refresh?

The diagnostic sensor **Updated** has two attributes: `trigger` (why the last data was fetched; kept in the
history, so you can look back per refresh) and `recent_triggers`, the last 10 attempts, newest first, for
example `14:05:12 ZENT ok` or `14:00:00 SCHD gap`. The diagnostics download holds the last 20, and debug
logging writes every one.

| Code | Trigger |
|---|---|
| `STRT` | Home Assistant started: stops with a schedule or *Refresh when departures are empty*, with someone near, or added just now |
| `SCHD` | refresh schedule |
| `ZENT` | the first followed person entered the zone radius (start of a visit) |
| `ZNEW` | another followed person arrived during a visit; the visit window restarts |
| `ZINT` | interval refresh during a visit (*Refresh only when approaching* off) |
| `ZAPR` | interval refresh during a visit because someone got closer (*Refresh only when approaching* on) |
| `TDEP` | once per visit, just before you would have to walk to the next departure you can still catch |
| `EMPT` | the last departure left (daytime): with the switch *Refresh when departures are empty* on, or during a zone visit |
| `BTN` / `BALL` | *Refresh* button of the stop / *Refresh all stops* |
| `ACT` | action `ovapi_bus_departures.refresh` |
| `ASST` | Assist was asked when the bus leaves and the data was older than 2 minutes |

Result: `ok`, `part` (some TPC codes failed), `fail`; or skipped: `gap` (too soon after the previous one),
`busy` (a refresh was running), `paus` (stop paused), `boff` (waiting after errors), `blk` (OVapi paused),
`rate` (OVapi rate limit), `wday` (commute schedule on a day off). The triggers are kept across restarts.

## Action: get_departures

Returns upcoming departures from the stops' current data (no OVapi call; refresh first if needed)
for a stop (device or entity), an area, `entity_id: all`, or all stops inside a `zone`.

```yaml
action: ovapi_bus_departures.get_departures
target:
  device_id: 0123456789abcdef
data:
  zone: zone.home       # optional
  line: "74, 34"        # optional
  limit: 5              # 1-100, default 10
  live_only: false      # optional
response_variable: bus
```

The response has `departures` (sorted by time) and `stops`. A departure has `stop`, `line`,
`destination`, `summary`, `time`, `planned`, `expected`, `minutes_until`, `delay_min`, `status`, `live`,
`transport_type`, `wheelchair_accessible` and `journey_id`. Each item of `stops` also has `cancelled`: the
stop's cancelled departures with `planned`, `line`, `destination`, `reason` and `advice`.

## Events

`event.ovapi_<stop>_departure_events` fires after a refresh shows a change:

| Type | When |
|---|---|
| `cancelled` | the journey is now cancelled |
| `delayed` | the delay grew by at least the set minutes (*Configure → Settings*, default 5) |
| `live` | the journey got a driving bus |

Attributes: `line`, `destination`, `planned`, `time`, `delay_min`, `minutes_until`, `status`, `journey_id`,
`transport_type`, `reason` and `advice` (the operator's text, when it sends one), `tpc` and `stop`.

```yaml
triggers:
  - trigger: state
    entity_id: event.ovapi_example_town_market_departure_events
conditions:
  - "{{ trigger.to_state.attributes.event_type == 'cancelled' }}"
actions:
  - action: notify.mobile_app_phone
    data:
      message: >
        Line {{ trigger.to_state.attributes.line }} of {{ trigger.to_state.attributes.planned }} is cancelled.
        {{ trigger.to_state.attributes.reason }}
```

## Departure board card

The integration brings its own dashboard card; it is loaded automatically. *Edit dashboard → + Add card →
OVapi departure board*, then pick the stop's **Departures** sensor. Or in YAML:

```yaml
type: custom:ovapi-departure-board
entity: sensor.ovapi_example_town_market_departures
title: Bus stop             # optional, default: the stop name
max: 6                      # rows, 1-20
show_cancelled: true        # cancelled departures, struck through, with the operator's reason
show_accessibility: false   # wheelchair icon
show_refresh: true          # refresh button (calls ovapi_bus_departures.refresh)
```

Per departure: line (with a bus, tram, metro or ferry icon), destination, minutes until departure (counting down
in the browser, without asking OVapi), expected time and delay, and a pulsing dot for a live vehicle or a
clock for a timetable-only departure. Passenger messages show above the list. Out-of-date data shows
*refresh to see departures*. The texts follow the language of your Home Assistant profile (Dutch or English).

## Assist

Ask your voice assistant or chat agent **when the bus leaves**: *"Wanneer gaat de bus?"*, *"When does the next
bus leave?"*. The answer gives per stop the line, destination, time, minutes until departure and delay, and
when to leave home when the stop has a walking time.

- **Which stops:** the stop you name (*"wanneer gaat de bus bij Kromme-Rijnlaan"* in your own sentences), the
  stops in the area you name or in the area of the voice satellite, otherwise the stops close to home; at most
  three. Set the area of a stop when you add or edit it.
- **Fresh data:** data older than 2 minutes is refreshed first (trigger `ASST`).
- **Agents:** LLM-based agents use the intent `OvapiNextDeparture` as a tool (expose the stops' sensors to Assist).
  Home Assistant's own agent understands Dutch and English sentences out of the box. In your own
  [custom sentences](https://www.home-assistant.io/voice_control/custom_sentences/) you can call the intent with
  the slots `name` (part of the stop name) or `area`.

## Examples

**Tile card** without templates: the time until the next bus plus its line, destination and delay
(`in 4 minutes · 26 → IJburg (+2 min)`):

```yaml
type: tile
entity: sensor.ovapi_example_town_market_next_departure
state_content:
  - state
  - summary
```

**Time to leave:** a notification 8 minutes before the next bus, straight from the *Next departure* timestamp.
It follows the latest data, so combine it with a refresh frequency or zone visit for that stop:

```yaml
triggers:
  - trigger: time
    at:
      entity_id: sensor.ovapi_example_town_market_next_departure
      offset: "-00:08:00"
actions:
  - action: notify.mobile_app_phone
    data:
      message: "Time to leave: {{ state_attr('sensor.ovapi_example_town_market_next_departure', 'summary') }}"
```

**Markdown card** with the next five departures (♿ when the bus is wheelchair accessible):

```yaml
type: markdown
title: Bus
content: >
  {% set d = state_attr('sensor.ovapi_example_town_market_departures', 'departures') or [] %}
  {% for x in d[:5] %}
  **{{ x.time }}**{% if x.delay_min > 0 %} (+{{ x.delay_min }}){% endif %} line {{ x.line }} to {{ x.destination }}{{ "" if x.live else " ⏲" }}{{ " ♿" if x.wheelchair_accessible else "" }}
  {% else %}
  No departures
  {% endfor %}
```

**Blueprint "bus leaves soon"** (notification when the next bus is within N minutes):

[![Import blueprint](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2FGruttePier013%2FOVapi-stops-and-timetables%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Fovapi_bus_departures%2Fbus_leaves_soon.yaml)

Or copy `blueprints/automation/ovapi_bus_departures/bus_leaves_soon.yaml` to
`config/blueprints/automation/ovapi_bus_departures/`. Combine it with a refresh frequency or zone
visit: a stop only updates when it refreshes.

## Error protection and repairs

- **Per stop:** after an error the stop waits longer each time (up to 15 min). After 5 errors in a row the
  stop **pauses** (*Refresh* resumes it).
- **Whole API:** after 10 errors in a row all automatic calls pause temporarily, with a longer pause each
  time it happens again.
- **Rate limit (HTTP 429):** no calls at all, **also not manual ones**, until OVapi's `Retry-After` has
  passed (seconds or a date; 5 minutes when missing, at most 30 minutes). A reload does not lift it.
- **Combined requests:** stops that refresh at the same moment share one OVapi request (up to 40 codes),
  as OVapi asks. A code that OVapi rejects is found with a few extra requests and left out for an hour.
- **Spreading:** automatic calls wait at least 3 seconds after the previous one.
- The *Refresh* button and the `ovapi_bus_departures.refresh` action bypass a stop's pause and back-off and
  the API pause after errors, but not an OVapi rate limit.
- Failed refreshes keep the last data and set `last_error`.

Thresholds and spreading: *Configure → Settings → Error protection*. Please keep them modest: OVapi is a free
service (see the [disclaimer](#disclaimer-and-use-of-the-ovapi-data)).

| Repair | When |
|---|---|
| **Stop … is paused** | a stop hit the error limit |
| **OVapi is paused for a while** | too many errors, or HTTP 429 |
| **OVapi certificate not accepted** | the OVapi certificate failed the check (see [Privacy and security](#privacy-and-security)) |
| **No departures at stop …** | no departure at all for 7 days (the code may no longer exist) |
| **NDOV stop file is outdated** | the downloaded stop file is old |

## History (recorder)

The integration never writes the departure lists to the recorder: all attributes of its entities are left
out of the history database. The **states** of some entities do end up there, as with any entity: *Departures*,
*Next departure*, *Stop on map*, the line sensors, *Live departure* and *Departure events*. Home Assistant
keeps them for 10 days by default.

OVapi says its data may not be stored for more than 30 minutes (see the
[disclaimer](#disclaimer-and-use-of-the-ovapi-data)). To keep the realtime data out of your history,
exclude the integration's entities from the recorder in `configuration.yaml`:

```yaml
recorder:
  exclude:
    entity_globs:
      - sensor.ovapi_*
      - binary_sensor.ovapi_*
      - event.ovapi_*
```

This also leaves out the diagnostic sensors. If you renamed entity IDs, list those as well. The dashboards,
automations and the `get_departures` action keep working: they use the current state, not the history.

## Troubleshooting

| Symptom | Check |
|---|---|
| Nothing refreshes | The refresh frequency is *Never* by default: such a stop also waits after a restart. Use the button, a schedule, a profile, or *Refresh when in zone* with a person selected. |
| *Refresh data* as state | Data is stale or no bus is left today. Press *Refresh*. |
| Refresh button does nothing | An OVapi rate limit may be active (see *Repairs*); it ends by itself, after at most 30 minutes. |
| Stop search finds stops but none with live data | OVapi may be rate limiting or down. Try again later. |
| Marker not on the sidebar map | That panel only shows persons, zones and trackers. Use a map card. |
| A train station has no departures | OVapi has no realtime data for trains. Use the [NS integration](https://www.home-assistant.io/integrations/nederlandse_spoorwegen/). |
| Stop paused | See *Repairs*; press *Refresh* after the cause is fixed. |

Download the **diagnostics** (locations are redacted) and open an
[issue](https://github.com/GruttePier013/OVapi-stops-and-timetables/issues).

Debug logging:

```yaml
logger:
  logs:
    custom_components.ovapi_bus_departures: debug
```

## FAQ

**Is this an official OVapi, NS or operator integration?**
No, see the [disclaimer](#disclaimer-and-use-of-the-ovapi-data).

**Do I need an API key?**
No. OVapi is open; the integration identifies itself with a user agent and keeps the load low.

**Is OVapi free to use?**
You don't pay for it, but it is a community service without any guarantee, and its own rules apply: keep the
load low, the GOVI licence applies to the data, and don't store it for more than 30 minutes. Details in the
[disclaimer](#disclaimer-and-use-of-the-ovapi-data).

**Why is the default refresh frequency "Never"?**
To avoid polling for nothing. A zone visit or a schedule around your commute is usually enough.

**Does it show trains?**
No. Use Home Assistant's [NS integration](https://www.home-assistant.io/integrations/nederlandse_spoorwegen/)
for trains, next to this one for buses.

**Trams, metros and ferries?**
Yes, optional when searching stops. The name of the integration says "bus" for historical reasons.

**Can I follow a device instead of a person?**
Yes: `device_tracker` entities can be selected next to persons.

**Where does my data go?**
Only to OVapi (the stop codes you follow), NDOV Loket (download of the stop file) and, when you search by
address, PDOK. No telemetry. See [Privacy and security](#privacy-and-security).

## Development

```bash
pip install -r requirements_test.txt
ruff check .
pytest
```

The tests (pytest) and the linter (ruff) run in GitHub Actions on every push and pull request, together
with HACS validation and hassfest.

`scripts/capture_ovapi_fixture.py` stores a real OVapi answer as a test fixture; every
`tests/fixtures/ovapi_*.json` is tested automatically.

Keep your own location out of the repository: put words that must never be published (home town,
street, coordinates) one per line in `tests/personal_needles.txt`. That file is ignored by git, and
the repository test fails when one of those words appears in a published file.

### Releasing

1. Raise `version` in `manifest.json` and the version in `USER_AGENT` (`const.py`).
2. Rename `## [Unreleased]` in `CHANGELOG.md` to `## [<version>]`.
3. Push to `main`, then run **Actions → Make release → Run workflow**.

The workflow runs ruff and the tests, creates tag `v<version>` and a release with the changelog
section as text, `ovapi_bus_departures.zip` (what HACS installs) and its `.sha256` checksum.

Repository layout:

```
custom_components/ovapi_bus_departures/   the integration
blueprints/automation/                    "bus leaves soon" blueprint
tests/                                    pytest suite (incl. OVapi contract test)
scripts/                                  fixture capture
docs/HANDLEIDING.md                       Dutch guide
.github/workflows/                        tests, HACS/hassfest validation, one-click release
SECURITY.md                               how to report a security problem
```

## Privacy and security

- **No telemetry.** The integration contacts only three services:
  - **OVapi** (`v0.ovapi.nl`) for departures. It receives the TPC codes of the stops you follow, and during
    a stop search the codes of the stops around the pin. Your location and the positions of your tracked
    persons are never sent; zones and distances are calculated inside Home Assistant.
  - **NDOV Loket** (`data.ndovloket.nl`) to download the stop file, the first time and when it is old.
    Nothing about you is sent.
  - **PDOK Locatieserver** (`api.pdok.nl`) to turn the place or address you type into coordinates, only
    while you search.
- **Verified connection to OVapi.** The certificate chain, signature and validity are checked as usual. The
  host name check is widened to the operator's own domains (`ovapi.nl`, `1313.nl`), because `v0.ovapi.nl`
  presents the operator's `1313.nl` certificate. There is no fallback without verification; why is explained
  in the [changelog of 1.1.1](CHANGELOG.md).
- **Persons and coordinates** stay inside Home Assistant. The diagnostics redact all coordinates and
  locations.
- **Sharing logs or diagnostics?** Check them first.
- **Security problems:** please report them privately, see [SECURITY.md](SECURITY.md).

## Disclaimer and use of the OVapi data

**Not affiliated.** This is an unofficial, community-made integration. It is not affiliated with, endorsed
by or supported by OVapi, openOV, NDOV Loket, PDOK, NS or any transport operator whose departures it shows.
Their names are used here only to say where the data comes from.

**Where the data comes from.**

- **Departures:** [OVapi](https://v0.ovapi.nl), a free community service (openOV) that passes on the
  realtime data (KV78Turbo) of the Dutch operators.
- **Stops:** the national stop file (CHB) of [NDOV Loket](https://data.ndovloket.nl/haltes/).
- **Address search and spelling:** the [PDOK Locatieserver](https://www.pdok.nl).

**OVapi's rules.** The [OVapi documentation](https://github.com/skywave/KV78Turbo-OVAPI/wiki) asks every
client to:

- request several stops in one request (comma-separated) instead of one by one;
- use gzip compression;
- set a user agent, so misuse can be traced;
- not request too much data, including frequent automatic requests for the same stops. For heavy use it
  advises asking openOV for a KV78Turbo licence and running the software yourself.

The integration follows the first three rules by itself. The fourth depends on how you set it up.

**The GOVI licence.** The same documentation says, except for the data of GVB, HTM and Veolia Haaglanden:

- the GOVI licence (`GOVI-1.0-TravelInfo`) applies to the data;
- the data may **not be stored for more than 30 minutes**;
- the data is **not suitable for analysing how punctual the operators are**.

GOVI is the national system through which the Dutch operators share their realtime travel information. The licence was published at `openov.nl/license/GOVI-1.0-TravelInfo`.
When this was checked (December 2026), that page could not be reached, so its full text could not be read
and is not summarised here. Other sources report that openOV now lists the realtime data as CC0. That
has not been confirmed for OVapi, and the OVapi documentation has not been updated. So this integration
follows the strictest reading: the rules above apply.

**What that means for you**

- Use it for **personal, non-commercial purposes** only. Don't resell, publish or redistribute the data
  (for example on a public display or in a product), and don't use it to judge operators' punctuality.
- **Keep your history short:** exclude the integration's entities from the recorder
  (see [History (recorder)](#history-recorder)), so the realtime data is not kept longer than 30 minutes.
- **Keep the load low.** The defaults (frequency *Never*, combined requests, spreading, back-off, respect for
  HTTP 429) are there for that reason; please don't turn them down to poll aggressively. If you need more,
  ask openOV for your own licence.
- OVapi can change, limit or stop the service at any moment, without notice. The integration can then stop
  working, and may have to be changed or removed.
- The data can be wrong, late or missing; a bus shown as driving can still be cancelled, and a planned time
  is no promise. Don't rely on it for anything time-critical.
- The address search and the stop file come from public Dutch services (PDOK, NDOV Loket). Check their own
  terms if you use their data outside this integration.
- This is not legal advice.

The integration comes **without any warranty** and the author accepts no liability for its use.

## License

**MIT** (see [LICENSE](LICENSE)). The licence covers the code of this integration only, not the OVapi,
NDOV Loket or PDOK data, nor any name or logo.
