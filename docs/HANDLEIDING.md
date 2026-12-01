# Handleiding: OVapi bus departures in Home Assistant

Deze handleiding gaat stap voor stap van installatie tot een dashboard met de eerstvolgende bussen
en een melding als je bus vertrekt, vertraagd is of uitvalt. Reken op 10 tot 15 minuten.

**Inhoud**

1. [Wat je nodig hebt](#1-wat-je-nodig-hebt)
2. [Hoe het werkt](#2-hoe-het-werkt)
3. [Installeren](#3-installeren)
4. [Haltes toevoegen](#4-haltes-toevoegen)
5. [Halte op de kaart](#5-halte-op-de-kaart)
6. [Entiteiten per halte](#6-entiteiten-per-halte)
7. [Verversen](#7-verversen)
8. [Actie get_departures](#8-actie-get_departures)
9. [Vertrekgebeurtenissen](#9-vertrekgebeurtenissen)
10. [Voorbeelden: dashboard en blueprint](#10-voorbeelden-dashboard-en-blueprint)
11. [Foutbeveiliging en meldingen](#11-foutbeveiliging-en-meldingen)
12. [Problemen oplossen](#12-problemen-oplossen)

---

## 1. Wat je nodig hebt

- Home Assistant **2026.2 of nieuwer**.
- Geen API-sleutel: OVapi is open.
- Voor verversen in de zone: een of meer **personen** of **apparaten** (`device_tracker`) met een locatie.

## 2. Hoe het werkt

De integratie haalt realtime vertrektijden op bij [OVapi](https://v0.ovapi.nl). Om OVapi niet
onnodig te belasten, staat de **vernieuwingsfrequentie standaard op *Nooit***. Er wordt alleen
ververst als je op **Vernieuwen** drukt, een schema loopt dat je zelf kiest, of een persoon of
apparaat in de zone van een halte komt.

Tussen twee verversingen tellen de minuten tot vertrek vanzelf af, en vertrokken bussen verdwijnen.

## 3. Installeren

**Via HACS:**

[![Open in HACS](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=GruttePier013&repository=OVapi-stops-and-timetables&category=integration)

1. HACS → ⋮ → *Aangepaste repositories* → `https://github.com/GruttePier013/OVapi-stops-and-timetables`, type *Integratie*.
2. Zoek **OVapi bus departures** → *Downloaden* → herstart Home Assistant.
3. Instellingen → Apparaten & diensten → *Integratie toevoegen* → **OVapi bus departures**.

**Handmatig:** kopieer `custom_components/ovapi_bus_departures` naar `config/custom_components/`
en herstart Home Assistant.

> **Kom je van versie 0.9.x (`ovapi_bustijden`)?** Verwijder de oude integratie en voeg je haltes
> opnieuw toe; entiteit-id's en attributen zijn nu Engels.

## 4. Haltes toevoegen

1. Kies **Haltes zoeken in een zone op de kaart**, of **Halte toevoegen via TPC-code** als je de OVapi-code al weet.
2. Typ een plaats (`Voorbeeldstad`) of straat + plaats en druk op Enter. Typefouten worden
   verbeterd; het veld toont dan de juiste spelling. Verplaats de pin en pas de cirkel aan
   (50–5000 m). Vink eventueel tram, metro of veerboot aan.
3. Vink de haltes aan. De eerste keer wordt het haltebestand van
   [NDOV Loket](https://data.ndovloket.nl/haltes/) gedownload (ongeveer 13 MB). Je ziet maximaal
   25 rijrichtingen; maak de straal kleiner om de rest te zien.
4. Per halte: een naam, de lijnen die je wilt (leeg = alle) en eventueel alleen bepaalde bestemmingen.

Later aanpassen gaat via **Configureren**: *Haltes zoeken*, *Halte toevoegen via TPC-code*,
*Halte bewerken*, *Haltes verwijderen*, *Instellingen*.

## 5. Halte op de kaart

De sensor **Halte op kaart** heeft een positie en een logo, en verschijnt dus als marker:

| Marker | Wanneer |
|:---:|---|
| <img src="../custom_components/ovapi_bus_departures/static/stop_marker.png" width="44" alt="Halte"> | actuele busgegevens |
| <img src="../custom_components/ovapi_bus_departures/static/stop_unknown.png" width="44" alt="Halte met vraagteken"> | *Refresh data*: verouderd of geen bus meer; druk op *Vernieuwen* |

Zet hem in een kaartkaart via YAML; de visuele editor toont alleen personen en zones:

```yaml
type: map
entities:
  - sensor.ovapi_voorbeeldstad_markt
default_zoom: 16
```

**Marker verplaatsen:** *Configureren → Halte bewerken*, sleep de pin (vink *Marker herstellen* aan
om terug te gaan). Alleen de marker verschuift; afstanden en zones gebruiken de echte positie.
Het **Kaart**-paneel in de zijbalk toont alleen personen, zones en trackers; gebruik dus een kaartkaart.

## 6. Entiteiten per halte

| Entiteit | Inhoud |
|---|---|
| **Vertrektijden** | `14:05 (Line 74)`, `No departures` of `Refresh data`; het attribuut `departures` bevat alle komende bussen |
| **Volgende vertrek** | tijdstip van de volgende bus (attributen: lijn, bestemming, vertraging, `live`) |
| **Lijnen** / **Lijn 34**, … | lijnen in de gegevens; eventueel een sensor per lijn |
| **Live vertrek** | aan zolang er echt een bus rijdt (`DRIVING` / `ARRIVED`) |
| **Vertrekgebeurtenissen** | gebeurtenis-entiteit: `cancelled`, `delayed`, `live` (stap 9) |
| **Halte op kaart** | kaartmarker (stap 5) |
| **Personen nabij** | wie er in de zone van de halte is |
| **Vernieuwen** | knop |

**Instellingen per halte** (op het apparaat):

| Entiteit | Standaard |
|---|---|
| **Vernieuwingsfrequentie** | *Nooit* · Dagelijks (06:00) · Ieder uur · Elke 30 min (06–09 uur) · Elke 30 min (16–19 uur) · Elke 5 min · Elke 5 min (06–09 en 16–19 uur) |
| **Vernieuwen als in zone** | schakelaar |
| **Alleen vernieuwen bij naderen** | schakelaar |
| **Zone radius** | 500 m |
| **Vernieuwingsfrequentie in zone** | 5 min (Bij binnenkomst (1x), 2, 5, 10, 15 min) |
| **Vernieuwen in zone stoppen na** | 30 min (10, 30, 60, 120 min, Onbeperkt) |

**Diagnose:** gepauzeerd, afstand tot persoon, opgehaalde vertrektijden, bijgewerkt. Standaard
uitgeschakeld: opeenvolgende fouten, afstand tot huis, OVapi timing-pointcode, NDOV haltecode (quay).

Het apparaat **OVapi** heeft de knop **Alle haltes vernieuwen**. Met *Alleen live vertrekken tellen
als volgende vertrek* (*Configureren → Instellingen*) negeer je bussen die alleen in de dienstregeling staan.

## 7. Verversen

**Handmatig of in een automatisering:**

```yaml
action: ovapi_bus_departures.refresh
target:
  entity_id: all      # of bepaalde haltes, apparaten of gebieden
```

- Een tweede handmatige verversing binnen 10 seconden wordt genegeerd.
- **Zonebezoek:** één verversing bij binnenkomst, daarna de gekozen frequentie tot de stoptijd.
  Personen die tegelijk in de zone zijn, delen één bezoek.
- Onder *Configureren → Instellingen* kies je welke personen of apparaten meetellen; leeg betekent alle personen.
- Een persoon zonder GPS telt mee op de positie van de zone waarin hij is (`home` of een benoemde
  zone); `unavailable` en `unknown` tellen nooit als nabij.

## 8. Actie get_departures

Geeft de komende vertrekken uit de huidige gegevens van de haltes terug, zonder OVapi aan te roepen
(ververs eerst als dat nodig is). Doel: een halte (apparaat of entiteit), een gebied,
`entity_id: all`, of alle haltes binnen een `zone`.

```yaml
action: ovapi_bus_departures.get_departures
target:
  device_id: 0123456789abcdef
data:
  zone: zone.home       # optioneel
  line: "74, 34"        # optioneel
  limit: 5              # 1-100, standaard 10
  live_only: false      # optioneel
response_variable: bus
```

Het antwoord bevat `departures` (op tijd gesorteerd) en `stops`. Elk vertrek heeft `stop`, `line`,
`destination`, `time`, `planned`, `expected`, `minutes_until`, `delay_min`, `status` en `live`.

## 9. Vertrekgebeurtenissen

`event.ovapi_<halte>_departure_events` gaat af als een verversing een verandering laat zien:

| Type | Wanneer |
|---|---|
| `cancelled` | de rit is nu uitgevallen |
| `delayed` | de vertraging is met minstens het ingestelde aantal minuten gegroeid (standaard 5) |
| `live` | de rit heeft nu een rijdende bus |

Attributen: `line`, `destination`, `planned`, `time`, `delay_min`, `minutes_until`, `status`.

Melding bij een uitgevallen bus:

```yaml
triggers:
  - trigger: state
    entity_id: event.ovapi_voorbeeldstad_markt_departure_events
conditions:
  - "{{ trigger.to_state.attributes.event_type == 'cancelled' }}"
actions:
  - action: notify.mobile_app_telefoon
    data:
      message: "Lijn {{ trigger.to_state.attributes.line }} van {{ trigger.to_state.attributes.planned }} valt uit"
```

## 10. Voorbeelden: dashboard en blueprint

**Markdown-kaart** met de volgende vijf vertrekken:

```yaml
type: markdown
title: Bus
content: >
  {% set d = state_attr('sensor.ovapi_voorbeeldstad_markt_departures', 'departures') or [] %}
  {% for x in d[:5] %}
  **{{ x.time }}**{% if x.delay_min > 0 %} (+{{ x.delay_min }}){% endif %} lijn {{ x.line }} naar {{ x.destination }}{{ "" if x.live else " ⏲" }}
  {% else %}
  Geen vertrekken
  {% endfor %}
```

**Blueprint "bus vertrekt bijna"** (melding als de volgende bus binnen N minuten vertrekt):

[![Blueprint importeren](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2FGruttePier013%2FOVapi-stops-and-timetables%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Fovapi_bus_departures%2Fbus_leaves_soon.yaml)

Of kopieer `blueprints/automation/ovapi_bus_departures/bus_leaves_soon.yaml` naar
`config/blueprints/automation/ovapi_bus_departures/`. Combineer hem met een vernieuwingsfrequentie
of een zonebezoek: een halte wordt alleen bijgewerkt als hij ververst.

## 11. Foutbeveiliging en meldingen

- Na 5 fouten achter elkaar **pauzeert** een halte (*Vernieuwen* hervat hem). Na 10 fouten of een
  HTTP 429 pauzeren alle automatische aanroepen tijdelijk. De drempels stel je in onder
  *Configureren → Instellingen → Foutbeveiliging*.
- Een mislukte verversing houdt de laatste gegevens en zet `last_error`.
- Realtime vertrektijden worden niet in de database opgeslagen.

Meldingen onder **Reparaties**:

| Melding | Wanneer |
|---|---|
| **Halte … is gepauzeerd** | de halte haalde de foutgrens |
| **OVapi is tijdelijk gepauzeerd** | te veel fouten of HTTP 429 |
| **Geen vertrektijden bij halte …** | 7 dagen lang geen enkel vertrek (de code bestaat misschien niet meer) |
| **Haltebestand van NDOV Loket is verouderd** | download het opnieuw via *Haltes zoeken* |

## 12. Problemen oplossen

| Probleem | Oplossing |
|---|---|
| Er wordt niets ververst | De vernieuwingsfrequentie staat standaard op *Nooit*. Gebruik de knop, een schema, of *Vernieuwen als in zone* met een gekozen persoon. |
| Status *Refresh data* | De gegevens zijn verouderd of er rijdt vandaag geen bus meer. Druk op *Vernieuwen*. |
| Marker niet op het kaartpaneel | Dat paneel toont alleen personen, zones en trackers. Gebruik een kaartkaart. |
| Treinstation zonder vertrektijden | OVapi heeft geen realtime gegevens voor treinen; niet ondersteund. |
| Halte gepauzeerd | Zie *Reparaties*; druk op *Vernieuwen* als de oorzaak weg is. |

Download bij problemen de **diagnostiek** (locaties zijn afgeschermd) en open een
[issue](https://github.com/GruttePier013/OVapi-stops-and-timetables/issues).

**Debug-logging:**

```yaml
logger:
  logs:
    custom_components.ovapi_bus_departures: debug
```
