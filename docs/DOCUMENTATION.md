# OV Timetables: all details

Everything the [README](../README.md) leaves out. 🇳🇱 Liever Nederlands? Zie de [handleiding](HANDLEIDING.md).

## Contents

- [Features](#features)
- [Stop on the map](#stop-on-the-map)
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

## Features

- 🗺️ **Stops on the map:** each stop is a marker (*Stop on map* sensor) with the next bus as its state; the
  marker changes when the data is stale (see [Stop on the map](#stop-on-the-map)).
- 🔍 **Search stops** by address, stop name, TPC code or on a map, one stop per direction of travel. Typos are
  corrected.
- 🚌 **Per stop:** departures with delay and line, next departure, lines, an optional sensor per line, and a
  *Driving vehicle* indicator.
- ♿ **Per departure:** transport type, wheelchair accessibility and the OVapi journey id, when the operator
  sends them.
- 📍 **In-time refreshing instead of constant polling:** nothing is polled by default; refresh by button,
  schedule, or automatically when a person or device enters the stop's zone.
- 🪧 **Departure board card** for your dashboard, with countdown, delays, live vehicles and cancellations
  (see [Departure board card](#departure-board-card)).
- 🧭 **Refreshing that fits the stop:** choose what you use a stop for (daily routine, now and then,
  departure board) or set everything yourself. Driving or cycling past does not count (companion app).
- 🔔 **Events** for cancelled, delayed and live buses, with the operator's reason.
- 🗣️ **Assist:** "When does the bus leave?" (see [Assist](#assist)).
- ⚙️ **Actions** `refresh` (answers per stop) and `get_departures` (with a response, no extra OVapi call).
- 🛡️ **Gentle on OVapi:** stops are combined into few requests, automatic calls are spaced out, with
  back-off per stop, a global pause on repeated errors, and full respect for HTTP 429 rate limits.
- 🩺 **Repairs and diagnostics** (without your stops, locations and persons).
- 🌍 English interface with a complete Dutch translation.
- ✅ Test suite, including a contract test against the OVapi format.

## Stop on the map

| Marker | `status` | When |
|:---:|---|---|
| <img src="../custom_components/ovapi_bus_departures/static/stop_live.png" width="44" alt="Live"> | `live` | there is a GPS location and there are updates of the driving vehicle; the times are up to date |
| <img src="../custom_components/ovapi_bus_departures/static/stop_timetable.png" width="44" alt="Timetable"> | `timetable` | only the schedule is known |
| <img src="../custom_components/ovapi_bus_departures/static/stop_no_info.png" width="44" alt="No info"> | `no_info` | unclear issue: no live times and no timetable, by an API failure for this stop or something else |
| <img src="../custom_components/ovapi_bus_departures/static/stop_closed.png" width="44" alt="Closed"> | `closed` | the operator has closed this stop for a period |

- The state is readable text such as `Line 10 at 14:07 (+2 min)`. A closed stop shows `Closed until 1 Apr`, or only
  `Closed` when the operator does not say until when. `Refresh data`: press *Refresh*. *Unknown*: there is nothing, and
  the reason is unclear.
- A general problem at OVapi does not change the colours: the markers stay as they were (blue, as nothing is known to drive).
- The pictures come with the integration and are served by your own Home Assistant: nothing is loaded from
  the internet. Don't want the green and blue ones? Turn off the map logo under *Configure → Settings*.
- **Moving the marker:** *Configure → Move the marker*, drag the pin (tick *Reset the marker* to undo). Only the
  marker moves; distances and zones keep using the real position.

The markers are on the **Map** in the sidebar by themselves: Home Assistant shows everything there that has a position. For
a map on your own dashboard, add a *Map* card and pick the stops, or in YAML:

```yaml
type: map
entities:
  - sensor.ovapi_example_town_market
default_zoom: 16
```

## Which stops are supported?

**Bus, tram, metro and ferry stops in the Netherlands that OVapi has realtime data for.** The search
looks for all four; under *More options* you can leave types out. Trolleybuses and long-distance buses count as bus.

- **Trains are not supported yet.** OVapi has no realtime data for trains.
- **Live status depends on the operator.** The integration shows what OVapi receives. A departure without a
  driving vehicle is a timetable time only (`live: false`); the bus may not run.
- **Stop file:** the search uses the national stop file of [NDOV Loket](https://data.ndovloket.nl/haltes/)
  (downloaded once, about 13 MB). Searching itself does not use OVapi; only the stops
  you choose are checked there. A stop that OVapi does not know cannot be added; it then moves to *Not shown*.
- **Usual lines:** when nothing departs, the lines that normally stop there come from the timetables of the
  [operators at NDOV Loket](https://data.ndovloket.nl/netex/), usually 0.4–5 MB per file (Arriva: 13 MB). Only the
  operators of your stops are downloaded; a new timetable is looked for once a month, on the day an announced
  one starts, and when OVapi has planned times that are not in it (at most once a day). The times of your own stops are
  kept 60 days ahead. Lines that run less than once a week are left out.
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
    NDOV[(NDOV Loket stop file)] -->|once, ~13 MB| S[Search stops]
    S --> ST[Stop devices]
    B[Refresh button / action] --> API
    SCH[Refresh frequency] --> API
    P[Person / device in zone] -->|visit| API[(OVapi)]
    API --> ST
    ST --> E[Departures, next bus, events, map marker]
    ST --> G[get_departures response]
```

By default the refresh frequency is **Never**. Between refreshes, departed buses disappear by
themselves and the card counts down the minutes. The attribute `minutes_until` only follows every minute when you
switch on *Update the minutes until departure every minute* under **Configure → Settings**; since 2.0.1 it is off for a new
installation.

## Requirements

- Home Assistant **2026.3** or newer.
- No API key: OVapi is open.
- For zone refreshing: **person** or **device_tracker** entities with a location.

## Step 1: Install

### Home Assistant Marketplace (2026.11 and newer)

[![Open OV Timetables in the Marketplace of your Home Assistant.](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=GruttePier013&repository=OVapi-stops-and-timetables&category=integration)

1. Use the button, or go to **Settings → Marketplace** and search for **OV Timetables**.
2. Select **Install**. The setup opens by itself, gets the stop file and asks you to refresh the page once: Home
   Assistant only loads the script for the screens together with a page. Not now? Later you find it under **Settings → Devices & services →
   Add integration → OV Timetables**.

The Marketplace is the successor of HACS and took over what you had installed with HACS.

### Home Assistant 2026.3 to 2026.10

These versions have no Marketplace. If you use HACS, search for **OV Timetables** there, download it and restart Home
Assistant. Otherwise install it by hand.

### Manual

Download `ovapi_bus_departures.zip` from the [latest release](https://github.com/GruttePier013/OVapi-stops-and-timetables/releases/latest),
unpack it into `<config>/custom_components/ovapi_bus_departures/` and restart Home Assistant.
Every release also has `ovapi_bus_departures.zip.sha256`; check the download with
`sha256sum -c ovapi_bus_departures.zip.sha256`.

> **Upgrading from 0.9.x (`ovapi_bustijden`)?** Remove the old integration and add your stops again;
> entity IDs and attributes are now English.

## Step 2: Add stops

While you add a stop, a progress line shows where you are: *Setup → Stop → Settings → Finish*.

1. The first time, the stop file from [NDOV Loket](https://data.ndovloket.nl/haltes/) is downloaded (about 13 MB).
2. **General questions**, asked once: whom to follow (*Everyone* by default), and under *More options* the radius that
   counts as near and the [activity](#refreshing) from the companion app. Change them later under
   *Configure → Settings*.
3. **Add a stop.** The field holds the address of your Home Assistant home; just search, or type another address,
   a stop name (`Neude, Utrecht`), a station with its platform (`Utrecht Centraal perron C`) or a TPC code. *Choose on the map*: the pin follows the
   address you type, and moving the pin fills in its address. Drag the edge of the circle to search closer or further. *More options*: transport, get the stop file again.
4. **Choose your stops.** Every direction is its own stop. At most 25 are listed.
   A **busy stop** (5 lines or more) is listed per direction, with the night lines apart: *Voorbeeldlaan, towards Noordstad*.
   Tick the directions you need; together they become one stop, and the next screen only has their lines. Lines go the same
   way when they stop in a town where one of the lines of the stop ends. Directions with one line are together. Lines that
   stay in town are listed by where they end. The name follows
   from what you choose: *Voorbeeldlaan to Noordstad*, or *Voorbeeldlaan to Noordstad + more* for several directions. Searching covers 500 m by
   default (the circle on the map). No stop found? The screen offers to search again twice as far; you can change that
   distance.
   No lines in the timetable and no live departures? Then you get a warning that the stop seems not in use, with the
   choice to search for another one, continue without it or add it anyway.
   Every type of transport has its own colour. The lines come from the timetable, so the first search in a new area takes
   longer. OVapi is only asked about the stops you choose, in one request. Does it not know a stop? Then you can choose
   another one, and that stop moves to *Not shown* at the bottom.
5. **Which lines do you want to see?** One label per line, with its destination, for the stops and directions you chose. All lines are on;
   click away the ones you do not want. A filled label has live times now, one with only a frame comes from the timetable
   (*Legend*). A stop with one line skips this. With all lines on, a line that is added later shows up by itself.
6. **What do you use this stop for?** One choice sets all its refresh settings:

   | Use | Refreshes |
   |---|---|
   | *Daily routine* | every 30 min in rush hours (06–09 and 16–19), and every 2 min while someone walks to the stop |
   | *Now and then* | only by the *Refresh* button or your own automation |
   | *Departure board* | every hour, and when no departures are left |
   | *Set it up myself* | you choose every setting on the next screen |

   A stop in your home zone does not look at who is near, because everyone at home would always count.
   *More options → Use the zone approach*: choose for whom this stop refreshes (it starts with the persons of *Settings*;
   *Everyone* unless you choose someone), or turn it off and this stop follows nobody.
7. A **summary** shows what was made. The first time you can also change the name and area there.

Use *Back*, or click an earlier step on the progress line, to go back (not during the very first installation).

Everything can be changed under **Configure**, with your stops grouped by town: *Add a stop*, *Edit a stop* (name, lines, use and
persons), *Move the marker*, *Remove stops* and *Settings*. All lines of the stop are filled in under *Edit a stop*: click
one away to hide it. The number in *Select specific timetables (12)* is the number of lines of the stop. Finer settings, and the area, are on the stop's device.

The integration page shows your stops **per province**, with the number of stops: *Utrecht (3)*. The province follows
from the position of the stop, on your own system; areas and labels are not used. You can rename a group. **Deleting a
group also deletes its stops.** This needs a recent Home Assistant (tested with 2026.10 and 2026.12); older ones show one list.

## Entities

Entity IDs start with `ovapi_<stop>_`, for example `sensor.ovapi_example_town_market_departures`.

You can rename a stop under *Edit a stop* or by renaming its device; both do the same. The entity IDs stay as they are,
until you choose *Recreate entity IDs* on the device page.

### Per stop

| Entity | Content |
|---|---|
| **Departures** | `14:05 (Line 10)`, `No departures` or `Refresh data`; attribute `departures` lists every upcoming bus, `cancelled` the cancelled ones (with `reason` and `advice`), `stale` is true while the data is out of date |
| **Schedule** | the timetable of the whole day, `05:53–00:41`; attribute `departures` has the planned times in the same form as *Departures* (without `minutes_until`), also of what has left. Changes once a day at 04:00 and with a new timetable. *Unknown* until the timetable has been read. |
| **Next departure** | timestamp of the next bus, in whole minutes; icon follows the transport type (bus, tram, metro, ferry). Attributes: `summary` (`26 → IJburg (+3 min)`), line, destination, delay, `live` |
| **Lines** / **Line 34**, … | lines in the data; next departure per line (optional, off by default since 1.2.0), also with `summary`. *Lines* and *Departures* have `usual_lines`: the lines that normally stop here; *Departures* also has them per type of transport (`usual_lines_by_type`) |
| **Driving vehicle** | *GPS* (`on`) when the bus of *Next departure* is really driving (`DRIVING` / `ARRIVED`), otherwise *Unknown* (`off`). Entity id: `binary_sensor.ovapi_<stop>_live_departure` |
| **Departure events** | event entity: `cancelled`, `delayed`, `live`; `none` until the first one |
| **Notifications** | event entity: messages of the operator for this stop, such as a closed stop or a holiday timetable; `new`, `ended`, `none`. The attribute `other_messages` has the others that apply now |
| **Stop on map** | map marker, see [Stop on the map](#stop-on-the-map) |
| **Persons nearby** | who is in the stop's zone |
| **Refresh** | button |

Every item in the `departures` attribute has `time`, `planned`, `minutes_until`, `delay_min`, `line`,
`destination`, `summary`, `status`, `live`, `line_name`, `direction`, `tpc`, and (new in 1.1.2) `transport_type`
(`bus`, `tram`, `metro`, `boat`), `wheelchair_accessible` (`true`, `false`, or `null` when the operator
does not say) and `journey_id` (OVapi's id of the journey, the same at every stop it calls at), and `date`.

**Nothing runs any more?** Then the same list holds the first departures of the next service from the operator's
timetable, with `status: TIMETABLE` and `live: false`; the state reads `05:53 (Line 350, timetable)`.

- They are never next to departures of OVapi and go away as soon as OVapi has something again.
- At most 10, plus the first one of every other line, of the first day with service (up to 7 days ahead).
- A planned time stays until the bus leaves, also when OVapi does not have that bus or the data is old. Such a bus can be
  cancelled: for certainty, refresh. What OVapi reported as cancelled is left out.
- A **sensor per line** switches to the next day as soon as its own line is done, also when other lines still run.
- *Next departure* uses them too. For real times only, check `status` in your automation.

### Settings per stop (on the device)

| Entity | Default |
|---|---|
| **Refresh frequency** | *Never* · Daily (06:00) · Hourly · Every 30 min (06–09) · Every 30 min (16–19) · Every 30 min (06–09 and 16–19) · Hourly, every 30 min in rush hours · Every 5 min · Every 5 min (06–09 and 16–19) |
| **Refresh when departures are empty** | switch, *off* for new stops: on = refresh once (06–22) when the last departure is gone, also with nobody near; off = the refresh frequency is the limit (during a zone visit an empty stop always refreshes once) |
| **Refresh when in zone** | switch |
| **Refresh only when approaching** | switch |
| **Zone radius** | 500 m |
| **Refresh frequency in zone** | 2 min (On entry (once), 2, 5, 10, 15 min) |
| **Stop refreshing in zone after** | 30 min (10, 30, 60, 120 min, Unlimited) |
| **Walking time from home** | minutes from the Home Assistant location to the stop at 5 km/h (0 for stops more than 2.5 km away); 0 = not a stop you walk to. Used in the answers of Assist |

The **Refresh frequency** entity shows `requests_per_day` and an explanation; schedules of 100 requests a day
or more get a warning (OVapi is a free service).

### Diagnostics

Paused, Distance to person, Departures updated, and (disabled by default) Departures fetched (of OVapi only), Departures remaining (still to come today: OVapi plus the rest of the timetable; attributes `ovapi`, `timetable` and `total_today`), Consecutive errors,
Distance to home, Stop code OVapi (timing point code), Stop code NDOV (quay).

### Global

The **OVapi** device has **Refresh all stops**.

*Live departures first* (*Configure → Settings*): as long as there is a live departure, one without a live vehicle does not
count as the next. Without live departures the planned times count.

**Travel day sensor** (*Configure → Settings*, optional): a binary sensor that is on when you travel, or a calendar. On other
days the rush hours are skipped. In a calendar, any appointment today counts, also an all-day one, so use a calendar for only
your travel days; what the appointment is about is not used. With a sensor of the
[Workday](https://www.home-assistant.io/integrations/workday/) integration, the rush-hour schedules skip weekends
and holidays; *Hourly, every 30 min in rush hours* then refreshes hourly. Other schedules run every day.

## Refreshing

Many transit integrations ask their API for every stop every 30 to 60 seconds, day and night. This one does not poll by
default: it asks OVapi only when the data is going to be used. Between refreshes the minutes until departure count down
by themselves, without a call.

- 📍 **When you come near the stop:** one refresh on entry, then every 2 to 15 minutes while someone is there, stopping
  after the time you choose; optionally only while someone is getting closer.
- 🗓️ **On a schedule you pick per stop**, for example every 30 minutes between 06:00 and 09:00.
- 👆 **On demand:** the *Refresh* button, or the action in your own automation:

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
  presence too. Not with *On entry (once)*, and not after the visit window. *Departures updated* shows `departure_refresh_at`.
- **Zone edge:** someone inside only leaves beyond the radius plus 50 m (or plus their GPS accuracy), so a
  phone at the edge does not flap in and out. A fix whose accuracy is worse than the radius (and 100 m) does
  not start a visit, and neither does a GPS glitch (a jump of more than 1 km, faster than 250 km/h, until a
  next fix confirms it).
- Under *Configure → Settings* you choose which persons or devices (`person` or `device_tracker`) count;
  empty means all persons (`person` entities, not device trackers). A stop can have its own choice (*Edit a
  stop*). To let nobody refresh a stop, untick *Zone approach* or turn off its switch *Refresh when in zone*.
- **Activity:** when the companion app reports it, someone who is in a vehicle or cycling (your
  choice) does not count as near a stop; as soon as the phone reports something else, they arrive. It uses the
  sensor *Detected activity* (Android) or *Activity* (iOS) of the phone behind the person; the app has
  this sensor off until you switch it on; without it, or when it is unknown, someone counts as usual. Android updates this sensor every 15 minutes unless you set the app to
  update faster (*Companion app → Manage sensors → Sensor update frequency*), so an arrival can be noticed late.
- A person without GPS counts at the position of the zone they are in (`home` or a named zone);
  `unavailable` and `unknown` never count as nearby.
- **Presence by zone only** (router, Bluetooth, or the app's zone-only location): someone counts as near when
  the centre of their zone lies within the stop's radius, and `not_home` without coordinates means gone. Such a
  position does not move, so *approaching* cannot be measured: with *Refresh only when approaching* on,
  these persons get the refresh on arrival only. Presence that flaps (Wi-Fi asleep) refreshes once, not per
  flap. *Distance to person* shows `position: zone` or `gps`. Tip: a small zone of your own around the stop
  (or on the way to it) gives zone-only users a clear arrival.

### Why did a stop refresh?

The diagnostic sensor **Departures updated** has two attributes: `trigger` (why the last data was fetched; kept in the
history, so you can look back per refresh) and `recent_triggers`, the last 10 attempts, newest first, for
example `14:05:12 ZENT ok` or `14:00:00 SCHD gap`. The diagnostics download holds the last 20 (without the times), and debug
logging writes every one.

| Code | Trigger |
|---|---|
| `STRT` | Home Assistant started: stops with a schedule or *Refresh when departures are empty*, with someone near, or added just now |
| `SCHD` | refresh schedule |
| `RTRY` | a paused stop tries again (06:00, 12:00 or 18:00) |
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
  line: "10, 34"        # optional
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
| `none` | once, for a new stop: nothing has happened yet |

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

`event.ovapi_<stop>_notifications` fires for messages of the operator: `new`, `ended`, and `none` when no message is left. Attributes: `message`, `from` and
`until`, and `count`: how many apply now. With more than one, `other_messages` has the texts of the others. They come from OVapi's file with messages for the whole
country, read once an hour and at most every 15 minutes while your stops refresh. The state stays until the next message,
also after a restart. Messages about a whole line, without
stops, are left out. Disable the entity for all stops to stop reading the file.

```yaml
triggers:
  - trigger: state
    entity_id: event.ovapi_example_town_market_notifications
conditions:
  - "{{ trigger.to_state.attributes.event_type == 'new' }}"
actions:
  - action: notify.mobile_app_phone
    data:
      message: "{{ trigger.to_state.attributes.message }}"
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

- **Which stops:** the stop you name (*"wanneer gaat de bus bij Voorbeeldlaan"* in your own sentences), the
  stops in the area you name or in the area of the voice satellite, otherwise the stops close to home; at most
  three. Set the area of a stop on its device page.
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

- **Per stop:** after an error the stop waits longer each time (up to 15 min). After 2 errors in a row the
  stop **pauses**. It tries again by itself at 06:00, 12:00 or 18:00, whichever comes first (attribute `retry_at` of
  *Paused*); *Refresh* does it right away. On success the stop resumes.
- **Whole API:** after 5 errors in a row all automatic calls pause temporarily, with a longer pause each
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
| **Recorder: exclude departure times from your database** | with six stops or more: how to [exclude them from the recorder](#history-recorder); you can ignore it |
| **NDOV stop file is outdated** | the downloaded stop file is old |

## History (recorder)

The integration never writes the departure lists to the recorder: all attributes of its entities are left
out of the history database. The **states** of some entities do end up there, as with any entity: *Departures*,
*Next departure*, *Stop on map*, the line sensors, *Driving vehicle* and *Departure events*. Home Assistant
keeps them for 10 days by default.

OVapi says its data may not be stored for more than 30 minutes (see the
[disclaimer](#disclaimer-and-use-of-the-ovapi-data)). To keep the realtime data out of your history,
exclude the integration's entities from the recorder in `configuration.yaml` and restart Home Assistant. An
integration cannot do this for you. With six stops or more, a notice under *Repairs* reminds you; you can ignore it.

```yaml
recorder:
  exclude:
    entity_globs:
      - "*.ovapi_*"
```

This leaves out everything of this integration. If you renamed entity IDs, list those as well. The dashboards,
automations and the `get_departures` action keep working: they use the current state, not the history.

## Troubleshooting

| Symptom | Check |
|---|---|
| Nothing refreshes | The refresh frequency is *Never* by default: such a stop also waits after a restart. Use the button, a schedule, or *Refresh when in zone*. |
| Nothing refreshes when you arrive by bike or bus | The activity of the phone still says cycling or in a vehicle. Let the companion app update its sensors faster, or change *Do not refresh during* under *Configure → Settings*. |
| *Refresh data* as state | The data is out of date and there is no timetable for this stop (yet). Press *Refresh*. |
| Refresh button does nothing | An OVapi rate limit may be active (see *Repairs*); it ends by itself, after at most 30 minutes. |
| The stop search works, but choosing a stop gives an error | OVapi may be rate limiting or down. Try again later. |
| A stop is not on the map | Check on the device of the stop that the entity with the name of the stop is enabled. |
| A train station has no departures | Trains are not supported yet: OVapi has no realtime data for them. |
| Stop paused | See *Repairs*. The stop tries again at 06:00, 12:00 and 18:00; press *Refresh* to do it now. |

Download the **diagnostics** of the integration (without names, codes and lines of your stops) and open an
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
Not yet. OVapi has no realtime data for trains.

**Trams, metros and ferries?**
Yes, they are included when searching stops. The name of the integration says "bus" for historical reasons.

**Can I follow a device instead of a person?**
Yes: `device_tracker` entities can be selected next to persons.

**Where does my data go?**
Only to OVapi (the stop codes you follow), NDOV Loket (download of the stop file and timetables) and, when you add a stop,
PDOK (what you type, and the position of your home or of the pin on the map to fill in its address). No telemetry. See [Privacy and security](#privacy-and-security).

## Development

```bash
pip install -r requirements_test.txt
ruff check .
pytest
```

The tests (pytest) and the linter (ruff) run in GitHub Actions on every push and pull request, together
with the validation of the Marketplace (HACS action) and hassfest.

`scripts/capture_ovapi_fixture.py` stores a real OVapi answer as a test fixture; every
`tests/fixtures/ovapi_*.json` is tested automatically.

Keep your own location out of the repository: put words that must never be published (home town,
street, coordinates) one per line in `tests/personal_needles.txt`. That file is ignored by git, and
the repository test fails when one of those words appears in a published file.

### Releasing

1. Raise `version` in `manifest.json`, the versions in `const.py` and the one in `ovapi-departure-board.js`.
2. Rename `## [Unreleased]` in `CHANGELOG.md` to `## [<version>]`.
3. Push to `main`, then run **Actions → Make release → Run workflow**.

The workflow runs ruff and the tests, creates tag `v<version>` and a release with the changelog
section as text, `ovapi_bus_departures.zip` (what the Marketplace installs) and its `.sha256` checksum.

Repository layout:

```
custom_components/ovapi_bus_departures/   the integration
blueprints/automation/                    "bus leaves soon" blueprint
tests/                                    pytest suite (incl. OVapi contract test)
scripts/                                  fixture capture, images of the setup flow and the README
docs/                                     all details, Dutch guide, pictures
.github/workflows/                        tests, Marketplace/hassfest validation, one-click release
SECURITY.md                               how to report a security problem
```

## Privacy and security

- **No telemetry.** The integration contacts only three services:
  - **OVapi** (`v0.ovapi.nl`) for departures. It receives the TPC codes of the stops you follow, and while
    you add stops the codes of the stops you choose, not of the other stops around the pin. Your location and the positions of your tracked
    persons are never sent; zones and distances are calculated inside Home Assistant. The messages come from
    `gtfs.ovapi.nl` (http, it has no https): a file for the whole country, so your stops are not sent.
  - **NDOV Loket** (`data.ndovloket.nl`) to download the stop file, the first time and when it is old, and
    the timetables of the operators of your stops; it looks for a new one once a month, or when there seems to be one. It can see which operators
    you ask for; nothing else about you is sent.
  - **PDOK Locatieserver** (`api.pdok.nl`, the Dutch government's address service), only while you add a stop:
    to turn the address you type into coordinates, and the position of your Home Assistant home into the street
    the search field starts with (without the house number). With the map open it also gets where you put the pin.
- **Verified connection to OVapi.** The certificate chain, signature and validity are checked as usual. The
  host name check is widened to the operator's own domains (`ovapi.nl`, `1313.nl`), because `v0.ovapi.nl`
  presents the operator's `1313.nl` certificate. There is no fallback without verification; why is explained
  in the [changelog of 1.1.1](../CHANGELOG.md).
- **Persons and coordinates** stay inside Home Assistant. The log and the diagnostics leave out the
  names, codes and lines of your stops, all coordinates, the address you type and when somebody arrived; a stop is
  *stop 1*, *stop 2* and so on.
- **Sharing logs or diagnostics?** Check them first. The departure times of your stops are in the diagnostics, and
  Home Assistant itself can put entity names in the log. Use the download of the integration, not the one of a
  single device: Home Assistant puts the name of the stop in that file name.
- **Files from the internet.** Stops and timetables only come from `data.ndovloket.nl` over a verified connection.
  The operator messages of `gtfs.ovapi.nl` have no https: they are only shown as plain text, never as HTML or a link
  with a hidden address. Files that are too big or malformed are refused.
- **Security problems:** please report them privately, see [SECURITY.md](../SECURITY.md).

## Disclaimer and use of the OVapi data

**Not affiliated.** This is an unofficial, community-made integration. It is not affiliated with, endorsed
by or supported by OVapi, openOV, NDOV Loket, PDOK, NS or any transport operator whose departures it shows.
Their names are used here only to say where the data comes from.

**Where the data comes from.**

- **Departures:** [OVapi](https://v0.ovapi.nl), a free community service (openOV) that passes on the
  realtime data (KV78Turbo) of the Dutch operators.
- **Stops:** the national stop file (CHB) of [NDOV Loket](https://data.ndovloket.nl/haltes/).
- **Usual lines:** the timetables (NeTEx) of the operators at [NDOV Loket](https://data.ndovloket.nl/netex/).
- **Messages:** the GTFS Realtime alerts and the stop list of [OVapi](http://gtfs.ovapi.nl/nl/).
- **Address search and spelling:** the [PDOK Locatieserver](https://www.pdok.nl).
- **Province borders** (`provinces.json`, simplified): CBS and Kadaster, CC BY 4.0, through [cartomap/nl](https://github.com/cartomap/nl).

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
