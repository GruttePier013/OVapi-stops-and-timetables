# Changelog

## [Unreleased]

- Small fixes to the device creation flow in Home Assistant.
- Searching for stops no longer asks OVapi about every stop nearby, only about the stops you choose.
- New step while adding a stop: choose which lines you want to see, with a label per line.
- Searching for a station or platform (`Utrecht Centraal perron C`) finds its stops and no longer ends up in another town.
- Renaming the device of a stop now renames the stop everywhere, and *Recreate entity IDs* uses that name.
- Every stop is listed once with where its lines go. After that you choose its lines, per direction at a busy stop (5 lines or more), and the name of the stop follows from them.

## [2.0.1]

- Small enhancements to the first launch of the config flow after installation.
- Added a repair notice, and fewer entities are enabled by default, so less historic data is written. From 6 stops on, you get a notice if the entities are not excluded from the recorder yet.

## [2.0.0]

# 🚌 Meet the new 'OV-vertrektijden'

Getting public transport data into Home Assistant just got a whole lot easier! v2.0 has a redesigned config-flow, smarter departure information, operator notifications and plenty of improvements.

### 🚀 What's new?

🎨 **Adding stops is easier than ever** – a redesigned config flow with a single search field and fewer steps.

🗓️ **No live data? No problem!** – scheduled departures now fill the gap, including the first buses of the next service day.

💬 **Stay informed** – receive operator messages about closed stops, holiday timetables and other service updates.

🗺️ **A clearer overview** – stops are now neatly organised by province. Existing stops are moved automatically, with all their entities intact.

🚴 **Smarter nearby detection** – driving or cycling past a stop no longer counts as being nearby, provided your phone reports its activity.

---

> [!WARNING]
> **Several sensors and settings have changed, so your automations may need an update. Read the list below before you update.**

### ⚠️ Check before updating

Some changes may affect your existing dashboards and automations:

- **Removed – `Leave home`:** Use `Next departure` minus your walking time in an automation instead.
- **Changed – `Next departure`, `Departures` and line sensors:** These now show scheduled times (`status: TIMETABLE`, `live: false`) when no live departures are available, instead of `unknown`. Check the `live` attribute if you specifically need a real-time departure.
- **Renamed – `Live departure` → `Driving vehicle`:** Now reports `GPS` or `Unknown` and only checks the next departure. The entity ID remains unchanged.
- **Renamed – `Only live departures count` → `Live departures first`:** When no live departure is available, a scheduled departure now counts.
- **Changed – `Distance to person` and `Distance to home`:** Distances are now displayed in kilometres above 2 km. The new `distance_m` attribute always provides the distance in metres.
- **Changed – `Departure events`:** Fires `none` once when a new stop is added, instead of starting as `unknown`.
- **Renamed – `Fetched departures` → `Departures fetched` and `Updated` → `Departures updated`:** The entity IDs remain unchanged. `Departures fetched` is now `0` instead of `unknown` before the first refresh. It counts the departures of OVapi only.
- **Renamed – `NDOV stop code (quay)` → `Stop code NDOV` and `OVapi timing point code` → `Stop code OVapi`:** The entity IDs remain unchanged.
- **Changed – `No departures`:** A stop without any departures now shows `Closed until …` when the operator says so, and otherwise `unknown`.
- **Changed – `Refresh data`:** Only appears when the data is outdated and no timetable is available for the stop.

### ✨ Features

**Smarter departure information**
- Show the first departures of the next service day, up to 7 days ahead, when no more buses are running.
- Keep scheduled departure times available until the bus is due to leave.
- Exclude departures reported as cancelled by OVapi.
- Add a new `Schedule` sensor containing the complete timetable for the day.
- Add a new diagnostic sensor `Departures remaining` that counts the live and scheduled departures still to come today.
- Add a `Notifications` event entity with operator messages, such as stop closures and holiday timetables.
- Display operator notifications above departures in the departure board card.
- Show the lines that normally serve a stop, even when nothing is currently running, through the `usual_lines` attribute.
- Show new map markers with colours indicating the departure status:
  - 🟢 Green – the next bus is driving.
  - 🔵 Blue – scheduled departures are available.
  - 🟠 Orange – no information is available.
  - 🔴 Red – the stop is closed according to the operator.
- Show `Closed until 1 Apr`, or `Closed` without an end date, for a stop the operator has closed.
- Keep the marker colours unchanged while OVapi has problems.
- Warn when adding a stop that does not appear to be in use.

**Better stop management**
- Group stops by province on the integration page. Existing stops are moved automatically, and their entities are preserved.
- Deleting a province group also deletes its stops.
- Group stops by town under **Configure**.
- Choose per stop whose approach refreshes it, or let a stop follow nobody.

**Smarter proximity detection**
- Ignore people travelling in a vehicle or on a bicycle, using activity information from the Home Assistant Companion App.

**More flexible updates**
- Let a paused stop try again by itself at 06:00, 12:00 or 18:00, whichever comes first. Before, it waited until you pressed *Refresh*.
- Pause sooner when something fails: a stop after 2 errors in a row (was 5), everything after 5 (was 10). Settings you saved before are kept.
- Add two refresh frequency options:
  - `Every 30 min (06–09 and 16–19)`
  - `Hourly, every 30 min in rush hours`

### 🎨 Redesigned setup experience

Adding and configuring stops has been completely redesigned:

- Shorter screens, with a back button, a progress indicator and a summary at the end.
- One search field for addresses, stop names or TPC codes.
- An optional map that moves along with your search.
- Search within 500 metres of an address (previously 250 metres).
- Search all transport types instead of buses only.
- Get the option to expand your search when no stops are found.
- Browse search results in clear cards showing available lines and transport types. Bus, metro, tram and ferry each have their own colour, and a legend explains which lines have live times. Lines that only come from the timetable are shown next to them when that timetable is known.
- See under **Not shown** which stops nearby cannot be chosen, and why. A stop that could not be checked, because OVapi did not answer, is listed separately.
- Answer **"What do you use this stop for?"** instead of selecting a profile. Existing stops keep their current settings.
- Give **Move the marker** its own dedicated screen.
- Edit a stop on one short screen: name, lines, use and persons. Set the area on the device page; TPC codes and a destination filter can no longer be added there, and existing ones keep working.
- Fill in all lines when editing a stop: click one away to hide it. The field shows how many lines the stop has.
- Show only what has changed after saving the settings.
- Rename the workday sensor to **Travel day sensor**, with its own part under **Settings**. It can also be a calendar: any appointment today makes it a travel day. Your choice is kept.
- Configure refresh frequencies per stop, rather than relying on general defaults.

### 🐛 Fixed

- The Assist sentences, such as *"When does the bus leave?"*, were not recognised on recent versions of Home Assistant.

### 🧹 Under the hood

- New logo and icon with a bus, a tram and a metro.
- New name: **OV Timetables**, or **OV-vertrektijden** in Dutch. Custom names chosen by users are preserved.
- Setup screens now follow the language selected in your Home Assistant user profile.
- Proofread and improved Dutch and English translations throughout the integration.
- OV Timetables is now in the **Home Assistant Marketplace**.

### 🔒 Privacy

- The names, codes and lines of your stops, the address you type and arrival times no longer appear in the log or the diagnostics download.
- New: operator messages come from `gtfs.ovapi.nl`, once an hour, or at most every 15 minutes while stops are being refreshed. Your stops are not sent along.
- New: timetables come from NDOV Loket, for the operators of your stops. They are checked once a month, or when live data shows that there is a new one.
- New: while you search for a stop, your home location and the place of the pin go to PDOK, the Dutch government's address service, to look up the address.

### 🛡️ Security

- Download stops and timetables only from NDOV Loket, over a verified connection. The fallback to an unencrypted connection has been removed.
- Refuse files that are too large or malformed.
- Show operator messages as plain text only. Their source, `gtfs.ovapi.nl`, does not support encrypted connections.

---

**Full Changelog:** [`v1.2.1...v2.0.0`](https://github.com/GruttePier013/OVapi-stops-and-timetables/compare/v1.2.1...v2.0.0)

## [1.2.1]
### Fixed
- **1.2.0 did not load on Home Assistant 2026.11 and newer** (`AttributeError: 'RestoreStateData' object has no attribute 'last_states'`). It now works on both older and newer Home Assistant versions.

## [1.2.0]
### Added
- **Departure board card.** A dashboard card that comes with the integration: *+ Add card → OVapi departure board*, or `type: custom:ovapi-departure-board` with the stop's *Departures* sensor. It shows the next departures with line, destination, minutes until departure (counting down in the browser), delay, a live marker, passenger messages and cancelled departures with the operator's reason, plus a *Refresh* button. Dutch and English, with a visual editor. See *Departure board card* in the README.
- **Profiles per stop.** When you add a stop, one question sets its refresh settings: *Stop near home*, *Commute, morning*, *Commute, evening*, *Departure board* or *Now and then* (or the general defaults). When you edit a stop you can choose a profile again; *Keep the current settings* changes nothing. Every setting can still be changed on the stop's device. The zone radius stays as it is.
- **Area per stop.** Choose the room or area of a stop's device when you add or edit it, for Assist and dashboards.
- **Assist: "When does the bus leave?"** The intent `OvapiNextDeparture` answers with the next departure of your stops: the stop you name, the stops in the area you name or in the area of the voice satellite, otherwise the stops close to home. Data older than 2 minutes is refreshed first (`ASST`). LLM agents get it as a tool; Home Assistant's own agent understands Dutch and English sentences such as *wanneer gaat de bus* and *when does the next bus leave*.
- **Cancelled departures with the reason.** The *Departures* sensor has a new attribute `cancelled`: upcoming cancelled departures with `planned`, `line`, `destination`, `reason` and `advice` as the operator sends them (for example *Deze halte is vervallen voor lijn 74*). The `departures` attribute is unchanged. `get_departures` returns them per stop as `cancelled`.
- **Richer events.** `cancelled`, `delayed` and `live` events now also carry `journey_id`, `transport_type`, `reason`, `advice`, `tpc` and `stop`, so an automation can tell journeys apart and say why a bus is cancelled.
- **The `refresh` action answers per stop** when you give it a `response_variable`: `result` (`ok`, `part`, `fail`, or skipped: `rate`, `gap`, `busy`), `fetched` and `error`. Without a response variable it works as before.
- **Workday sensor for the commute schedules.** *Configure → Settings → Workday sensor*: choose a binary sensor of the Workday integration and the commute schedules (every 30 min 06–09 or 16–19, every 5 min in rush hours) skip weekends and holidays (trigger result `wday`). Other schedules run every day.
- **Switch per stop: _Refresh when departures are empty_**, with a general default under *Configure → Settings → defaults* (also on the first install screen; *Apply to existing stops* sets it for every stop). On: when the last departure is gone, the stop refreshes once (06:00–22:00), also with nobody near (`EMPT`). **Off by default**, also for existing stops after the update.
- The *Refresh frequency* entity shows `requests_per_day` and an explanation, with a warning for schedules that ask OVapi 100 times a day or more (*Every 5 min* all day is 288).
- The *Departures* sensor has `stale` (true while the data is out of date).
- The stop devices show the integration version.

### Changed
- **The refresh schedule you choose is the limit.** With the new switch off, an empty board only refreshes during a zone visit, when someone is near the stop. Before, every stop with a schedule other than *Never* also refreshed each time its board ran empty, about every 1.5 hours during the day, so *Daily* meant some ten refreshes a day. Now *Daily* is once a day and *Never* is never; between those refreshes the stop shows the *refresh data* state when the board is empty. Turn the switch on for a stop that should keep its board filled.
- **Line sensors are off by default for new installations.** Existing installations keep them (*Configure → Settings*).
- **Data counts as out of date after 1 hour by default** (was 12 hours): OVapi asks not to keep its data for more than 30 minutes. Installations that saved their own value keep it (*Configure → Settings*).
- **Scheduled refreshes are spread:** every installation starts its scheduled refreshes at its own fixed offset of up to 90 seconds after the clock time, so OVapi does not get every installation at 06:00:00 sharp. The stops of one installation still share their requests.

### Fixed
- The progress text when you add several directions ("Direction 1 of 2") was Dutch also in an English Home Assistant.

## [1.1.4]
### Changed
- **Refresh frequency in zone: every 2 minutes by default** (was 5). People walk to a stop: at about 5 km/h you cross the default 500 m zone in some 6 minutes, so a 5-minute tick gave at most one refresh on the way. With *Refresh only when approaching* (on by default) a refresh only happens while someone is getting closer, so standing at the stop costs nothing. Existing stops keep their setting; it applies to new stops and to *Configure → Settings → defaults*.

### Fixed
- **_Refresh only when approaching_ no longer fires for people outside the zone.** Before, any person getting 25 m closer to the stop counted, wherever they were: someone driving towards it from kilometers away, or another followed person's location updates, made the stop refresh at the next zone interval as long as anyone stood inside the zone. Now only persons **inside the approach zone** count (the zone radius, at least 300 m; see below), and the distance is measured from the moment they entered it.
- **GPS jitter no longer counts as approaching.** The distance must shrink by at least 25 m *and* by more than the combined `gps_accuracy` of the two fixes. A phone lying still whose position jumps a few tens of meters stays put. Fixes less accurate than 100 m (cell towers, Wi-Fi) are not used to detect approaching, and neither is a position taken from a zone (presence by router or Bluetooth).
- The zone interval refresh with _approach only_ also requires that the person who approached is still inside the zone. A person who leaves the zone stops counting as approaching right away.
- **A second person arriving at the stop now gets a refresh too.** Before, persons in the zone shared one visit: someone arriving while another person was there (or had just left, within the cool-down) got no refresh, and nothing at all once the visit's *stop after* time had passed. Now every person who arrives refreshes the stop (code `ZNEW`) and restarts the visit window; only the same person returning within the cool-down does not.
- **Small radius:** approaching is measured in an invisible *approach zone* of at least 300 m. With a radius of, say, 100 m there was no room to see anyone get closer.
- **Zone edge hysteresis:** someone inside the zone only leaves it beyond the radius plus 50 m (or plus their GPS accuracy), so a phone at the edge no longer flaps in and out. A very rough fix (accuracy worse than the radius and 100 m, such as a cell tower) no longer starts a visit.
- **Refresh when the last bus is gone** (`EMPT`) only happens for a stop with a schedule other than *Never*, or during a visit. With the default *Never* the stop polled OVapi each time the last departure of the day window left, even with nobody near.
- **An OVapi rate limit or pause no longer counts as an error of the stop.** Automatic refreshes during a rate limit are skipped; before they failed, counted towards the stop's maximum errors and could pause the stop.
- Only one refresh per stop runs at a time; a second trigger during it is skipped (`busy`).

### Added
- **Refresh just before you go** (`TDEP`). Once per visit (every arriving person gets one), the stop refreshes at *next departure − walking time − 2 minutes*, with the walking time from the nearest person in the zone at 5 km/h. Delays and cancellations show up at the moment you decide to leave, also for presence by zone only and for someone who stands still with *approach only* on. A bus you can no longer catch is skipped; not with *On entry (once)* and not after the visit window. *Updated* shows `departure_refresh_at`. At most one extra request per arrival.
- **Refresh triggers with reason codes.** The diagnostic sensor *Updated* has `trigger` (why the last data was fetched; kept in the history) and `recent_triggers` (the last 10 attempts, also skipped ones, such as `14:05:12 ZENT ok`). The diagnostics hold the last 20 and debug logging writes every one. Codes: `STRT` `SCHD` `ZENT` `ZNEW` `ZINT` `ZAPR` `TDEP` `EMPT` `BTN` `BALL` `ACT`; results `ok` `part` `fail` `gap` `busy` `paus` `boff` `blk` `rate`. See *Why did a stop refresh?* in the README.
- **Refresh triggers survive a restart**: they are stored (written at most once a minute and on shutdown), so `recent_triggers` and the diagnostics still show what happened before a restart.
- **GPS glitches are ignored**: a fix that jumps more than 1 km from the previous one, faster than 250 km/h, only counts once a newer fix confirms it (within 250 m). Until then the previous position is used, so a glitch can no longer start a visit or a refresh. A phone that was off for a while and comes back far away is not a glitch. The diagnostics count the ignored jumps.
- *Distance to person* has `radius_m`, `approach_zone_m` and `position` (`gps`, or `zone` for presence without coordinates: approaching cannot be measured then, so *approach only* gives these persons the arrival refresh only). The diagnostics count persons near the stop by zone only.

## [1.1.3]
### Changed
- The manifest names the integration's category (`vehicles_transport.public_transport`), so the Marketplace can file it under public transport. Nothing changes for existing installations.

## [1.1.2]
### Changed
- **An OVapi rate limit (HTTP 429) now blocks every request, manual ones included**, until OVapi's `Retry-After` has passed (at most 30 minutes). Before, the *Refresh* button, the `refresh` action, the stop search and the diagnostics still sent requests. A reload no longer lifts the wait either. The repair issue *OVapi is paused for a while* says so, and the diagnostics show `rate_limited_for_s`.
- `Retry-After` is read as seconds **or as an HTTP date**. Before, a date was ignored and the default of 5 minutes applied. A date in the past means no wait; any value is capped at 30 minutes.
- **Home Assistant 2026.3 or newer is required** (was 2026.2). The integration ships its own icon and logo in its `brand` folder, and Home Assistant shows those from 2026.3 on.
- Icon, logos and map markers compressed: the images in the release zip are about 75% smaller, with no visible difference.
- *Next departure* and the line sensors show the time in **whole minutes** (rounded down, like the `time` attribute). A shift of a few seconds in the expected time no longer changes the state.
- Departures where you can only get off (`GetIn: false`) are left out, like the terminus already was.
- *Next departure*, *Departures* and the line sensors get an **icon for the transport type**: tram, metro or ferry instead of always a bus.

### Added
- Attribute **`summary`** on *Next departure* and the line sensors, in every item of `departures` and in the `get_departures` response: `26 → IJburg (+3 min)`. A Tile card with `state_content: [state, summary]` shows *in 4 minutes · 26 → IJburg (+3 min)* without a template.
- Every departure (attribute `departures` and the `get_departures` response) has `transport_type` (`bus`, `tram`, `metro`, `boat`), `wheelchair_accessible` (`true`, `false`, or `null` when the operator does not say) and `journey_id` (OVapi's id of the journey, the same at every stop it calls at).

### Documentation
- README rebuilt in the same layout as the EnBW integration: an *Unofficial integration* notice at the top, *Which stops are supported?*, *Privacy and security*, and a *Disclaimer and use of the OVapi data* section that describes OVapi's rules and the GOVI licence (no storage beyond 30 minutes; not for punctuality analysis).
- New section *History (recorder)* with a ready-made `recorder: exclude` to keep the realtime data out of the history database.
- Trains: pointer to Home Assistant's own NS integration. Manual install from the release zip with its `.sha256` checksum. Badges for validation, tests and installs.
- A notice at the top of the README and the Dutch guide: the integration refreshes at the moment the data is used (zone entry, schedule, button or action) instead of polling every 30 seconds.
- Examples for a Tile card with `summary` and a *time to leave* notification from the *Next departure* timestamp.
- New `SECURITY.md`. The Dutch guide got the same notice, disclaimer and privacy sections.

## [1.1.1]
### Changed
- **OVapi is always reached over a verified connection; the fallback without certificate check is gone.** The certificate chain must lead to a trusted authority, be correctly signed and not expired, exactly as before. Only the host name check is wider: the certificate must be issued for a domain of the OVapi operator, `ovapi.nl` or `1313.nl` (or a host below them), instead of exactly `v0.ovapi.nl`. The check runs inside the TLS handshake, before any request (and so before any stop code) is sent.
- The option *Allow OVapi without certificate check*, the 24-hour retry and the repair issue *OVapi is used without certificate check* are removed. A leftover issue from 1.1.0 is cleared on startup, and the old option disappears from the settings the next time they are saved.
- When a certificate is not accepted, the repair issue *OVapi certificate not accepted* appears and the warning is logged once instead of on every refresh. Diagnostics show the verification rule and the names in the last accepted certificate.
- `scripts/capture_ovapi_fixture.py` uses the same check instead of falling back to no verification.

### Why it is built this way
Asked for `v0.ovapi.nl`, the OVapi server presents its default certificate. That certificate is issued for `1313.nl` (and a few other sites of the same operator); it does not contain a single `ovapi.nl` name. Certificate Transparency logs show that no certificate has listed `v0.ovapi.nl` since May 2024, and the last ones that did had CN `1313.nl` too. So the normal host name check always fails. That is a structural problem on OVapi's side, not a temporary outage. The alternatives were all worse:
- **No verification** (1.1.0's fallback): anyone in the network path can inject fake departures and see which stops you follow. It also showed a repair issue to every user that nobody could fix.
- **Plain HTTP**: works, but is weaker still. Even passive eavesdroppers can read the traffic.
- **Using another host name such as `de2.ovapi.nl`**: its certificate is valid, but the API only answers under the name `v0` (HTTP 404).
- **Pinning one certificate fingerprint**: the certificates are renewed every 90 days, and `v0` has a DNS TTL of about a minute, so OVapi can move it to another server at any time. Either would break without warning.

Accepting the operator's own domains is the best compromise. A trusted authority only issues a certificate for `ovapi.nl` or `1313.nl` to whoever controls that domain, so an attacker would need control over those domains. Certificate renewals and a failover to another OVapi server keep working. When OVapi fixes its certificate, the correct `v0.ovapi.nl` certificate passes as well, with no update needed.

This version was first published with a check for `ovapi.nl` names only. That version could not reach OVapi, because the live certificate only carries `1313.nl` names, and it was withdrawn the same day. If you installed it, redownload 1.1.1 via HACS (⋮ → Redownload).

## [1.1.0]
### Added
- Option *Allow OVapi without certificate check* (Error protection, on by default). While OVapi is used without verification, a repair issue says so; with the option off a certificate error is reported instead of skipped.
- Diagnostics: TLS state, TPC codes OVapi currently refuses, and request counters.

### Changed
- When a combined OVapi request is refused, the failing code is found by halving the request (at most 12 extra requests) instead of asking every code separately. A refused code (HTTP 4xx) is left out of automatic refreshes for an hour; a manual refresh tries it again on its own.
- Certificate errors are no longer retried and never trigger per-code requests.
- The same journey seen through two TPC codes of one stop is shown once (the live one wins); `TripStopStatus` is normalised to upper case.
- Stop file (CHB): processed elements are detached from the XML tree and unpacked data is handled per piece, which keeps peak memory low; the metadata file is written atomically and repaired from the index when it does not match.

## [1.0.0]
First public release of **OVapi bus departures**: live Dutch bus, tram and metro departures in Home Assistant, from OVapi with stop data from NDOV Loket.

### Highlights
- Search stops by place or street on a map, one stop per direction of travel.
- Stops on the map, with the next departure as the marker's state.
- Per stop: departures with line and delay, next departure, lines, an optional sensor per line and a *Live departure* indicator.
- Smart refreshing: nothing is polled by default; refresh by button, schedule, or when a person or device enters the stop's zone.
- Events for cancelled, delayed and live departures.
- Actions `refresh` and `get_departures` (with response data).
- Error protection, repairs and diagnostics, with locations redacted.
- English interface with a complete Dutch translation.

### Requirements
Home Assistant 2026.2.0 or newer. No API key or account needed.

### Upgrading
- From 0.10.x / 0.11.x: update or redownload via HACS and restart. Your stops and settings are kept.
- From 0.9.x (`ovapi_bustijden`): remove the old integration first and add your stops again (the domain changed).

### Changed since 0.11.1
- HACS installs `ovapi_bus_departures.zip` from the release, with a `.sha256` checksum next to it.
- README restructured, Dutch guide in `docs/HANDLEIDING.md`, complete MIT license text.
- Workflows for tests, HACS and hassfest validation and one-click releases; issue templates.
- Tests run on Home Assistant 2026.10.

## [0.11.1]
### Added
- Typos in the place or address when searching stops are corrected (fuzzy search and the PDOK spell checker). The field shows the corrected spelling with a note.
- Devices (`device_tracker`) can be followed for zone visits, next to persons.

### Fixed
- Zone visits and the distance sensors look at the state of the person or device: `unavailable` and `unknown` no longer keep an old position, and a person at `home` or in a named zone without GPS counts at that zone.

### Changed
- All personal and location-specific data is removed from tests and test data; the repository test checks this.

## [0.11.0]
### Added
- Action `ovapi_bus_departures.get_departures` (with a response): the upcoming departures for a specific stop (device or entity as target) and/or all stops inside a zone, optionally filtered by line, `limit` and `live_only`. It uses the data the stops already have and does not call OVapi.
- Event entity *Departure events* per stop: `cancelled`, `delayed` and `live`, with line, destination, times and delay as attributes. New setting *Delay that fires a 'delayed' event* (default 5 minutes).
- Binary sensor *Live departure*: on while at least one upcoming bus is really driving. (The `live` flag was already in the attributes; it is not in the summary text.)
- `refresh` accepts `entity_id: all`, and devices and areas as target.
- Repair issue when OVapi returns no departure at all for a stop for 7 days (daytime refreshes); it clears itself when departures return or the stop is removed.
- Blueprint *OVapi - notify when the bus leaves soon* (`blueprints/automation/ovapi_bus_departures/`).
- README: examples for the action, events, a Markdown dashboard card and the blueprint.
- Contract test with an OVapi answer (`tests/fixtures/ovapi_sample.json`, hand-written from the documented format) and `scripts/capture_ovapi_fixture.py` to store a real answer; every `tests/fixtures/ovapi_*.json` is tested automatically.

### Changed
- New logo and icon (bus at a stop), including a `dark_logo` with light text for dark themes.
- Changing the TPC codes of a stop keeps its device and entities (the stop key is stored and no longer derived from the first code).

## [0.10.3]
### Fixed
- Setup failed on recent Home Assistant versions with `AttributeError: 'RestoreStateData' object has no attribute 'last_states'`. That code only migrated number entities of the old `ovapi_bustijden` domain, which cannot exist in this domain, so it was removed (together with the helper `nearest_option`). Setup no longer touches the restore-state internals.

## [0.10.2]
### Added
- Certainty indicator: every departure has a `live` flag (`true` when OVapi reports the vehicle as `DRIVING` or `ARRIVED`, `false` when there is only a timetable time, for example `PLANNED`). It is in the `departures` attribute, on the *Next departure* sensor, and on the line sensors (also in `upcoming`). The *Departures* sensor has `live_count`.
- Setting *Only live departures count as next departure* (default off). On: departures without a live vehicle are ignored for the states of the stop, the next departure and the line sensors (they show Unknown / No departures); the attribute lists still contain everything.

## [0.10.1]
### Fixed
- Line sensors for lines with letters (for example `N74`) got an invalid, upper case entity id; Home Assistant warned this stops working in 2027.2. All entity ids are now slugified as a whole.
- An unexpected error while processing an OVapi answer is now counted like any other failed refresh (backoff, pause, repair issue) instead of retrying without limit.
- Unicode digits in a line number (for example `²`) no longer break the line sorting.

### Changed
- Moving persons no longer rewrite every entity of every stop: only *Persons nearby* and *Distance to person* are written when the proximity changes (fewer state writes and recorder load).
- A manual refresh (button or action) of the same stop is ignored within 10 seconds of the previous fetch. This stops automations that refresh on a state change of the stop itself from looping against OVapi.
- Automatic refreshes started by the zone or by an empty stop run as background tasks of the entry and are cancelled when it unloads.
- When the combined OVapi request fails because the server is down or unreachable, the stop codes are no longer requested one by one (that multiplied the requests during an outage).
- One failing entity can no longer stop the minute update of the other entities of a stop; a broken translation can no longer break an entity or the config flow.
- Diagnostics also redact addresses, coordinates and marker positions and fetch the stops in parallel.

### Security
- TPC codes must be numeric before they are put in a request path; a stop has at most 20 codes.
- The unverified OVapi connection (certificate problem of `v0.ovapi.nl`) no longer follows redirects.
- The NDOV Loket stop file: downloads are limited to 200 MB, unpacking to 2 GB (protection against a gzip bomb), and the listing may only point to the host it came from.
- Names from OVapi/NDOV are escaped before they are shown as Markdown in the config flow.
- Closing the config flow while the stop file downloads cancels the download and removes the partial file; parallel flows no longer write the same temporary files.

## [0.10.0]
### Changed (breaking)
- **The integration is now English** and was renamed: folder and domain `ovapi_bustijden` -> `ovapi_bus_departures`, name *OVapi bus departures*. Home Assistant treats a new domain as a new integration and cannot migrate config entries, entities or history across domains: remove the old integration and add your stops again.
- The Dutch name stays *OVapi bussen en halteinformatie* (translation title). The action is `ovapi_bus_departures.refresh`; the empty state is `No departures` (`Geen bussen` in Dutch).
- Dutch is now provided through translations (`translations/nl.json`): entity names, states (`No departures`/`Geen bussen`, `Refresh data`/`Data vernieuwen`), explanations and the stop selection texts follow the Home Assistant language.
- Every entity id now starts with `ovapi_` and is language-independent: `sensor.ovapi_<stop>_departures`, `sensor.ovapi_<stop>_next_departure`, `button.ovapi_refresh_all_stops`, and so on. Entity names are still translated.
- All attribute names are English: `departures`, `time`, `planned`, `minutes_until`, `delay_min`, `line`, `destination`, `destinations`, `line_name`, `direction`, `updated`, `data_age_min`, `messages`, `sources`, `line_filter`, `partial`, `missing_codes`, `failed_attempts`, `last_error`, `lines`, `count`, `persons`, `person_entities`, `nearest_m`, `upcoming`, `fetched`, `passes_in_response`, `cancelled`, `sources_ok`, `sources_total`, `explanation`, and so on.
- The map images are `stop_marker.png` and `stop_unknown.png`; the device name uses `to` for the direction (`Voorbeeldstad, Markt to Station`) and `Stop <code>` as the fallback name.
- The *Select stops* step is fully translated by your profile language (intro, count, `km from home` / `km van huis`, departure header); the "walking" wording was dropped. A stop without live data shows `⚠️ –`.
- The old `refresh_stops` action alias was removed; use `ovapi_bus_departures.refresh`.
- README is English.
- The *Search stops* step has shorter texts: search by place or address and press Enter, then use the map and marker to pick the zone.

## [0.9.2]
### Added
- Setting *Update minutes-until-departure every minute* (default on). Off: entities only update on a refresh or when a bus leaves (fewer state writes).
- When the last bus has left, the stop refreshes once (daytime 06:00-22:00 only, once per transition, honouring backoff and pause).
- Attribute `ontbrekende_codes` on *Vertrektijden* when OVapi returns nothing for a TPC code.

### Changed
- The stop list in the config flow shows a bold warning (⚠️) at the top when it was cut off at 25 directions; the list is still shown.
- Dynamic texts of the stop selection (departure headers, counts, distance from home, "unknown") now come from the translations (NL/EN) instead of being hard-coded Dutch.
- Attribute names harmonised to Dutch: *Afstand tot persoon* uses `persoon`, `in_zone`, `naderend`; *Opeenvolgende fouten* uses `gepauzeerd`, `max_fouten`, `laatste_fout`, `api_opeenvolgende_fouten`, `api_gepauzeerd_s`; *Gepauzeerd* uses `opeenvolgende_fouten`, `max_fouten`, `api_gepauzeerd_s`. Update templates that used the old English names.
- Automatic refreshes of the same stop are at least 60 s apart (manual refreshes always work).
- The first refresh at startup now honours pacing and the circuit breaker; reloading resets the pacing.
- Checking TPC codes in the config flow is bundled into combined requests (max 40 codes) and single-code requests run at most 5 at a time.
- Person updates that only change attributes (battery, accuracy) or move less than 5 m no longer re-evaluate the stops; untracked persons are ignored and stale reference data is cleaned up.
- The departure list is cached per minute and departed buses are pruned from memory every minute; the number of fetched departures stays in `opgehaald`.
- The raw OVapi response is no longer kept in memory; diagnostics fetch it when downloaded.
- Error texts and log lines are English.

## [0.9.1]
### Added
- Per stop (edit stop) you can move the marker on the HA map with a map picker. Tick *Reset marker* and submit to reset it. Only the marker moves; distances and zones keep using the real stop position.

### Changed
- *Vertrektijden* and the per-line sensors now always show all fetched departures. The *Departures in the attribute* setting (default 6) is removed, and the per-line `volgende` attribute lists every further departure with planned time, delay and status (was 3).
- README reorganised: separate sections for entities, settings, refreshing and error protection, plus a table with the two stop markers (normal and *Data vernieuwen*).

## [0.9.0]
All improvements from the EnBW Laadpalen integration in one release.

### Added
- **Error protection** (section in Settings): per-stop exponential backoff (60-900 s); pause after 5 consecutive errors with a repair issue and a *Gepauzeerd* diagnostic entity; API circuit breaker (10 errors or HTTP 429 with `Retry-After`, 60-1800 s, `api_paused` issue); minimum 3 s spacing between automatic calls; startup limited to 5 concurrent stops. Manual refresh always works.
- **Smarter zone visits:** one refresh on entry (at least 60 s after the previous), then the chosen interval; stop after 10/30/60/120 min or unlimited; cool-down (default 15 min); *Alleen vernieuwen bij naderen* switch (25 m closer); *Afstand tot persoon* sensor.
- **Defaults** for new stops (one screen on first install, later in Settings) with *Apply to existing stops* (off by default).
- Action `ovapi_bustijden.refresh` with a target picker and an *Alle haltes vernieuwen* button; `refresh_stops` stays as an alias.
- Diagnostics (also per device), *Opeenvolgende fouten* diagnostic entity, repair issues cleaned up on unload.
- `async_remove_config_entry_device`: removing a stop device also removes it from the configuration.
- Tests for translation placeholders, manifest/hacs.json, services and banned calls; mypy in CI.

### Changed
- Minimum Home Assistant 2026.2.0 (`hacs.json`); `import_executor` enabled; no deprecated calls; mypy clean.
- Informational attributes are excluded from the recorder (`MATCH_ALL`); stale data becomes *unknown* and is updated every minute.
- *Halte op kaart* is a sensor with `latitude`/`longitude` and `entity_picture`, without `location_name`. The *map logo* option stays.
- `services.yaml` uses only an entity filter (hassfest rejects device filters).
- Code, comments and docstrings are English; user-facing text stays Dutch.

### Migration
- The zone settings (interval and stop time) changed from numbers to selects; old values are converted to the nearest option. entity_ids and unique_ids are unchanged.
- Any leftover `device_tracker` of *Halte op kaart* (a sensor since 0.8) is removed.

### Not tested
Real map rendering (including the side-menu Map panel), real OVapi/network behaviour, and HACS/GitHub.

## [0.8.3]
- The OVapi certificate notice (`v0.ovapi.nl`, hostname mismatch) is logged at *info*; verification for that host is still disabled automatically, with a retry after 24 h.
- Repository moved to `GruttePier013/OVapi-stops-and-timetables`; README shortened for Home Assistant users.
- All examples are generic (no real places, streets or TPC codes).
- *Plaatsnaam* is now an address search (PDOK): a place centres the map (2 km), street + place puts the pin on the street (500 m), an address or postcode on that point (250 m). The *Address* and *Coordinates* fields were removed.
- Distance in the stop list is the distance from home in km (`0,7 km lopen van huis`); the *Afstand tot huis* sensor is calculated live.
- *Direction in device name* is on by default.

## [0.8.2]
- Added: *Plaatsnaam* field above the map, a separate *Extra opties* step, recorder-exclude hint in the README.
- *Halte op kaart* is named after the device and is a diagnostic; *Opgehaalde vertrektijden* counts departures still in the future.
- Line sensors on by default; *Vernieuwen als in zone* (off by default for stops in the home zone); new logo and stop markers.

## [0.8.1]
- Added: optional per-line sensors, tram/metro/ferry support, destination filter, configurable zone interval, reconfigure step, diagnostics, `icons.json`, repair issue for an NDOV file older than 90 days.
- Robustness: last data stays visible after a failed refresh, batched OVapi requests, retries, non-blocking first refresh, one minute timer per stop, SSL verification with fallback.
- Fixed: loading failed on newer Home Assistant versions (`async_extract_referenced_entity_ids` removed from `helpers.service`).

## [0.8.0]
- Renamed to **OVapi bussen en halteinformatie** (domain unchanged).
- Added: action `refresh_stops`, *stop after* setting, configurable stale-data timeout (default 12 h), *Data vernieuwen* state and unknown-stop marker, new logos.
- **Breaking:** *Halte op kaart* became a sensor (was a device_tracker); the old tracker is removed automatically. Update dashboards.

## [0.7.0]
- Zone refresh repeats every 2 minutes while a person is in the zone; optional direction in the device name; one checkbox per stop in the results step.
- *Personen nabij* shows `Geen` or names; the on/off *Persoon nabij* entity was removed.

## [0.6.x]
- 0.6.2: the re-download tick shows the NDOV file age; dynamic text is always Dutch.
- 0.6.1: a place name `unknown` from OVapi is ignored in default stop names.
- 0.6.0: *Lijnen* and *Personen nabij* sensors, map logo, NDOV file age tracking, new result list, codeowner @GruttePier013.

## [0.5.0]
- Stop source is now the NDOV Loket stop file (CHB); a quay (one direction) becomes one device and TPC codes are verified live.
- Three-phase config flow with a percentage progress ring; checkbox list right after choosing a zone.

## [0.4.0]
- Draggable search circle on the map picker; stops added per direction; OpenStreetMap tiles only.

## [0.3.0]
- GitHub workflows (HACS, hassfest, ruff, pytest), `hacs.json` with `country: NL`, sorted `manifest.json`, repository tests.

## [0.2.0]
- Correct OVapi endpoint, timezone fix, multiple TPC codes per stop with line filter, refresh schedule per stop, proximity, map in the config flow, NL/EN translations.
