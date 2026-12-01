<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="custom_components/ovapi_bus_departures/brand/dark_logo@2x.png">
    <img src="custom_components/ovapi_bus_departures/brand/logo@2x.png" width="280" alt="OVapi bus departures">
  </picture>
</p>

<h1 align="center">OVapi bus departures for Home Assistant</h1>

<p align="center">
  Live departure times of <b>Dutch buses</b> (optionally trams, metros and ferries) in Home Assistant, via <a href="https://v0.ovapi.nl">OVapi</a>.<br>
  Stops on the map, delays and cancellations, and refreshing only when you are on your way.
</p>

<p align="center">
  <a href="https://github.com/GruttePier013/OVapi-stops-and-timetables/releases"><img src="https://img.shields.io/github/v/release/GruttePier013/OVapi-stops-and-timetables" alt="Release"></a>
  <a href="https://github.com/hacs/integration"><img src="https://img.shields.io/badge/HACS-Custom-41BDF5.svg" alt="HACS Custom"></a>
  <img src="https://img.shields.io/badge/Home%20Assistant-2026.2%2B-blue.svg" alt="Home Assistant 2026.2+">
  <img src="https://img.shields.io/badge/IoT%20class-cloud%20polling-orange.svg" alt="Cloud polling">
  <a href="LICENSE"><img src="https://img.shields.io/github/license/GruttePier013/OVapi-stops-and-timetables" alt="MIT"></a>
</p>

<p align="center">
  🇳🇱 <a href="docs/HANDLEIDING.md"><b>Nederlandstalige handleiding</b></a> ·
  📋 <a href="CHANGELOG.md">Changelog</a> ·
  🧩 <a href="blueprints/automation/ovapi_bus_departures/bus_leaves_soon.yaml">Blueprint</a>
</p>

---

## Contents

- [Why this integration](#why-this-integration)
- [Features](#features)
- [How it works](#how-it-works)
- [Requirements](#requirements)
- [Step 1: Install](#step-1-install)
- [Step 2: Add stops](#step-2-add-stops)
- [Stop on the map](#stop-on-the-map)
- [Entities](#entities)
- [Refreshing](#refreshing)
- [Action: get_departures](#action-get_departures)
- [Events](#events)
- [Examples](#examples)
- [Error protection and repairs](#error-protection-and-repairs)
- [Troubleshooting](#troubleshooting)
- [FAQ](#faq)
- [Development](#development)
- [Data sources](#data-sources)
- [License](#license)

---

## Why this integration

Timetable apps tell you when the bus *should* leave. OVapi tells you where it really is. This
integration brings that realtime data into Home Assistant, so you can show the next buses on a
wall panel, get a notification before you have to leave, or hear that your bus is cancelled.
It only calls OVapi when it matters: on a button press, on a schedule you choose, or when you
are near the stop.

## Features

- 🗺️ **Stops on the map:** each stop is a marker (*Stop on map* sensor) with the next bus as its state; the marker changes when data is stale.
- 🔍 **Search stops** by place or street on a map, one stop per direction of travel. Typos are corrected.
- 🚌 **Per stop:** departures with delay and line, next departure, lines, an optional sensor per line, and a *Live departure* indicator.
- 📍 **Smart refreshing:** nothing is polled by default; refresh by button, schedule, or automatically when a person or device enters the stop's zone.
- 🔔 **Events** for cancelled, delayed and live buses.
- ⚙️ **Actions** `refresh` and `get_departures` (with a response, no extra OVapi call).
- 🛡️ **Error protection:** backs off and pauses by itself instead of hammering OVapi.
- 🩺 **Repairs and diagnostics** (locations redacted).
- 🌍 English interface with a complete Dutch translation.
- ✅ Test suite, including a contract test against the OVapi format.

## How it works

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

Minutes until departure count down by themselves between refreshes; departed buses disappear.

## Requirements

- Home Assistant **2026.2** or newer.
- For zone refreshing: **person** or **device_tracker** entities with a location.
- No API key: OVapi is open.

## Step 1: Install

### HACS (custom repository)

[![Open your Home Assistant instance and open this repository in HACS.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=GruttePier013&repository=OVapi-stops-and-timetables&category=integration)

1. HACS → ⋮ → **Custom repositories** → add `https://github.com/GruttePier013/OVapi-stops-and-timetables`, category *Integration*.
2. Search for **OVapi bus departures** → *Download*.
3. Restart Home Assistant.
4. **Settings → Devices & services → Add integration → OVapi bus departures**.

### Manual

Copy `custom_components/ovapi_bus_departures` into `<config>/custom_components/` and restart Home Assistant.

> **Upgrading from 0.9.x (`ovapi_bustijden`)?** Remove the old integration and add your stops again;
> entity IDs and attributes are now English.

## Step 2: Add stops

1. Choose **Search stops in a zone on the map** (or **Add stop by TPC code** if you know the OVapi code).
2. Type a place (`Example town`) or street + place and press Enter. Typos are corrected: the field then
   shows the corrected spelling. Move the pin and resize the circle (50–5000 m). Optionally include
   tram, metro or ferry.
3. Tick the stops. The first time, the stop file from [NDOV Loket](https://data.ndovloket.nl/haltes/)
   is downloaded (about 13 MB). At most 25 directions are listed; reduce the radius to see the rest.
4. Per stop: a name, the lines you want (empty = all) and optionally only certain destinations.

Change anything later under **Configure**: *Search stops*, *Add stop by TPC code*, *Edit stop*,
*Remove stops*, *Settings*.

## Stop on the map

The *Stop on map* sensor has a position and a logo, so it shows as a marker:

| Marker | When |
|:---:|---|
| <img src="custom_components/ovapi_bus_departures/static/stop_marker.png" width="48" alt="Stop marker"> | current bus data available |
| <img src="custom_components/ovapi_bus_departures/static/stop_unknown.png" width="48" alt="Stop with question mark"> | *Refresh data*: stale or no bus left; press *Refresh* |

Add it to a map card in YAML (the visual editor only lists persons and zones):

```yaml
type: map
entities:
  - sensor.ovapi_example_town_market
default_zoom: 16
```

**Moving the marker:** *Configure → Edit stop*, drag the pin (tick *Reset marker* to undo). Only the
marker moves; distances and zones keep using the real position. The sidebar **Map** panel only
shows persons, zones and trackers, so use a map card.

## Entities

### Per stop

| Entity | Content |
|---|---|
| **Departures** | `14:05 (Line 74)`, `No departures` or `Refresh data`; attribute `departures` lists every upcoming bus |
| **Next departure** | timestamp of the next bus (attributes: line, destination, delay, `live`) |
| **Lines** / **Line 34**, … | lines in the data; next departure per line (optional) |
| **Live departure** | on while a bus is really driving (`DRIVING` / `ARRIVED`) |
| **Departure events** | event entity: `cancelled`, `delayed`, `live` |
| **Stop on map** | map marker, see above |
| **Persons nearby** | who is in the stop's zone |
| **Refresh** | button |

### Settings per stop (on the device)

| Entity | Default |
|---|---|
| **Refresh frequency** | *Never* · Daily (06:00) · Hourly · Every 30 min (06–09) · Every 30 min (16–19) · Every 5 min · Every 5 min (06–09 and 16–19) |
| **Refresh when in zone** | switch |
| **Refresh only when approaching** | switch |
| **Zone radius** | 500 m |
| **Refresh frequency in zone** | 5 min (On entry (once), 2, 5, 10, 15 min) |
| **Stop refreshing in zone after** | 30 min (10, 30, 60, 120 min, Unlimited) |

### Diagnostics

Paused, Distance to person, Fetched departures, Updated, and (disabled by default) Consecutive errors,
Distance to home, OVapi timing point code, NDOV stop code (quay).

### Global

The **OVapi** device has **Refresh all stops**.

*Only live departures count as next departure* (*Configure → Settings*) ignores timetable-only buses.

## Refreshing

```yaml
action: ovapi_bus_departures.refresh
target:
  entity_id: all      # or specific stops, devices or areas
```

- A stop ignores a second manual refresh within 10 seconds.
- **Zone visit:** one refresh on entry, then the chosen interval until the stop time. Persons sharing a visit count once.
- Under *Configure → Settings* you choose which persons or devices (`person` or `device_tracker`) count;
  empty means all persons.
- A person without GPS counts at the position of the zone they are in (`home` or a named zone);
  `unavailable` and `unknown` never count as nearby.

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
`destination`, `time`, `planned`, `expected`, `minutes_until`, `delay_min`, `status` and `live`.

## Events

`event.ovapi_<stop>_departure_events` fires after a refresh shows a change:

| Type | When |
|---|---|
| `cancelled` | the journey is now cancelled |
| `delayed` | the delay grew by at least the set minutes (*Configure → Settings*, default 5) |
| `live` | the journey got a driving bus |

Attributes: `line`, `destination`, `planned`, `time`, `delay_min`, `minutes_until`, `status`.

```yaml
triggers:
  - trigger: state
    entity_id: event.ovapi_example_town_market_departure_events
conditions:
  - "{{ trigger.to_state.attributes.event_type == 'cancelled' }}"
actions:
  - action: notify.mobile_app_phone
    data:
      message: "Line {{ trigger.to_state.attributes.line }} of {{ trigger.to_state.attributes.planned }} is cancelled"
```

## Examples

**Markdown card** with the next five departures:

```yaml
type: markdown
title: Bus
content: >
  {% set d = state_attr('sensor.ovapi_example_town_market_departures', 'departures') or [] %}
  {% for x in d[:5] %}
  **{{ x.time }}**{% if x.delay_min > 0 %} (+{{ x.delay_min }}){% endif %} line {{ x.line }} to {{ x.destination }}{{ "" if x.live else " ⏲" }}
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

- After 5 consecutive errors a stop **pauses** (*Refresh* resumes it). After 10 errors or HTTP 429,
  all automatic calls pause temporarily. Thresholds: *Configure → Settings → Error protection*.
- Failed refreshes keep the last data and set `last_error`.
- Realtime departures are not stored in the recorder database.

| Repair | When |
|---|---|
| **Stop … is paused** | a stop hit the error limit |
| **OVapi is paused for a while** | too many errors or HTTP 429 |
| **No departures at stop …** | no departure at all for 7 days (the code may no longer exist) |
| **NDOV stop file is outdated** | the downloaded stop file is old |

## Troubleshooting

| Symptom | Check |
|---|---|
| Nothing refreshes | The refresh frequency is *Never* by default. Use the button, a schedule, or *Refresh when in zone* with a person selected. |
| *Refresh data* as state | Data is stale or no bus is left today. Press *Refresh*. |
| Marker not on the sidebar map | That panel only shows persons, zones and trackers. Use a map card. |
| A train station has no departures | OVapi has no realtime data for trains; not supported. |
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

**Do I need an API key?**
No. OVapi is open; the integration identifies itself with a user agent and keeps the load low.

**Why is the default refresh frequency "Never"?**
To avoid polling for nothing. A zone visit or a schedule around your commute is usually enough.

**Can I follow a device instead of a person?**
Yes: `device_tracker` entities can be selected next to persons.

**Trams, metros and ferries?**
Optional when searching stops.

## Development

```bash
pip install -r requirements_test.txt
pytest
```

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
Pushes and pull requests are also checked by the HACS action and hassfest.

Repository layout:

```
custom_components/ovapi_bus_departures/   the integration
blueprints/automation/                    "bus leaves soon" blueprint
tests/                                    pytest suite (incl. OVapi contract test)
scripts/                                  fixture capture
docs/HANDLEIDING.md                       Dutch guide
.github/workflows/                        tests, HACS/hassfest validation, one-click release
```

## Data sources

[OVapi](https://v0.ovapi.nl) (realtime departures), [NDOV Loket](https://data.ndovloket.nl/haltes/)
(stop file), [PDOK](https://www.pdok.nl) (address search and spell check).

Not affiliated with OVapi, NDOV Loket or PDOK.

## License

**MIT** (see [LICENSE](LICENSE)).
