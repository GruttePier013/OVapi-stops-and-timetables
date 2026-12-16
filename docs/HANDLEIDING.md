# Handleiding: OVapi bus departures in Home Assistant

Zie in Home Assistant **wanneer je bus echt vertrekt**: realtime vertrektijden van bussen (en eventueel
trams, metro's en veerboten) via [OVapi](https://v0.ovapi.nl). Deze handleiding gaat stap voor stap van
installatie tot een dashboard met de eerstvolgende bussen en een melding als je bus vertrekt, vertraagd is
of uitvalt. Reken op 10 tot 15 minuten.

> [!IMPORTANT]
> **Onofficiële integratie.** De integratie gebruikt de gratis communitydienst OVapi. OVapi biedt die zonder
> enige garantie aan, vraagt elke gebruiker de belasting laag te houden en zegt dat de GOVI-licentie op de
> gegevens van toepassing is en dat je ze niet langer dan 30 minuten mag bewaren. Gebruik hem alleen voor
> jezelf, niet commercieel, en op eigen risico. Lees de [disclaimer](#15-disclaimer-en-gebruik-van-de-ovapi-gegevens)
> voordat je installeert.

> [!TIP]
> **Verse gegevens op het moment dat je ze nodig hebt, niet elke 30 seconden pollen.** Veel ov-integraties
> vragen hun API voor elke halte elke 30 tot 60 seconden om gegevens, dag en nacht. Deze niet: standaard wordt
> er niets opgehaald (*Nooit*). OVapi wordt alleen gevraagd op het moment dat de gegevens gebruikt worden:
> - 📍 **als je in de buurt van de halte komt:** een persoon of apparaat komt in de zone van de halte (één keer
>   bij binnenkomst, daarna elke 2 tot 15 minuten zolang iemand er is, tot de tijd die je kiest), eventueel
>   **alleen terwijl iemand dichterbij komt**;
> - 🗓️ **volgens een schema per halte**, bijvoorbeeld elke 30 minuten tussen 06:00 en 09:00 voor je woon-werkverkeer;
> - 👆 **op verzoek:** de knop *Vernieuwen*, of de actie `refresh` vanuit je eigen automatisering (wekker,
>   vertrek van je werk, een dashboard openen, …).
>
> Tussen twee verversingen tellen de minuten tot vertrek vanzelf af, zonder aanroep. Haltes delen zo veel
> mogelijk één verzoek. Zie [Verversen](#7-verversen).

## Wat kan het?

- 🗺️ **Haltes op de kaart:** elke halte is een marker met de volgende bus als status; de marker verandert als de gegevens verouderd zijn.
- 🔍 **Haltes zoeken** op plaats of straat op een kaart, één halte per rijrichting. Typefouten worden verbeterd.
- 🚌 **Per halte:** vertrektijden met vertraging en lijn, de volgende vertrektijd, lijnen, eventueel een sensor per lijn, en een indicator *Live vertrek*.
- ♿ **Per vertrek:** soort vervoer, rolstoeltoegankelijkheid en het rit-id van OVapi, als de vervoerder die meestuurt.
- 📍 **Op tijd verversen in plaats van continu pollen:** standaard wordt niets opgehaald; ververs met de knop, een schema, of automatisch als een persoon of apparaat in de zone van de halte komt.
- 🔔 **Gebeurtenissen** bij uitgevallen, vertraagde en live bussen.
- 🛡️ **Zuinig voor OVapi:** haltes delen zo veel mogelijk één verzoek, automatische aanroepen worden gespreid, met back-off per halte, een globale pauze bij herhaalde fouten en volledig respect voor HTTP 429.
- 🩺 **Reparaties en diagnostiek** (locaties afgeschermd).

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
12. [Geschiedenis (recorder)](#12-geschiedenis-recorder)
13. [Problemen oplossen](#13-problemen-oplossen)
14. [Privacy en beveiliging](#14-privacy-en-beveiliging)
15. [Disclaimer en gebruik van de OVapi-gegevens](#15-disclaimer-en-gebruik-van-de-ovapi-gegevens)

---

## 1. Wat je nodig hebt

- Home Assistant **2026.3 of nieuwer**.
- Geen API-sleutel: OVapi is open.
- Voor verversen in de zone: een of meer **personen** of **apparaten** (`device_tracker`) met een locatie.

**Welke haltes werken?** Bus-, tram-, metro- en veerhaltes in Nederland waarvoor OVapi realtime gegevens
heeft. **Treinen niet:** OVapi heeft geen realtime NS-gegevens. Gebruik daarvoor de ingebouwde integratie
[Nederlandse Spoorwegen (NS)](https://www.home-assistant.io/integrations/nederlandse_spoorwegen/) van Home
Assistant (gratis NS-API-sleutel). Of een bus echt rijdt, hangt af van wat de vervoerder doorgeeft: een
vertrek zonder rijdende bus is alleen een tijd uit de dienstregeling (`live: false`).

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

**Handmatig:** download `ovapi_bus_departures.zip` uit de
[nieuwste release](https://github.com/GruttePier013/OVapi-stops-and-timetables/releases/latest), pak hem uit
in `config/custom_components/ovapi_bus_departures/` en herstart Home Assistant. Bij elke release hoort ook
`ovapi_bus_departures.zip.sha256`; controleer de download met `sha256sum -c ovapi_bus_departures.zip.sha256`.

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
| **Volgende vertrek** | tijdstip van de volgende bus, in hele minuten; het icoon volgt de soort vervoer (bus, tram, metro, veerboot). Attributen: `summary` (`26 → IJburg (+3 min)`), lijn, bestemming, vertraging, `live` |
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
| **Vernieuwingsfrequentie in zone** | 2 min (Bij binnenkomst (1x), 2, 5, 10, 15 min) |
| **Vernieuwen in zone stoppen na** | 30 min (10, 30, 60, 120 min, Onbeperkt) |

**Diagnose:** gepauzeerd, afstand tot persoon, opgehaalde vertrektijden, bijgewerkt. Standaard
uitgeschakeld: opeenvolgende fouten, afstand tot huis, OVapi timing-pointcode, NDOV haltecode (quay).

Elk vertrek in het attribuut `departures` heeft onder meer `time`, `planned`, `minutes_until`,
`delay_min`, `line`, `destination`, `status` en `live`, en sinds 1.1.2 ook `transport_type` (`bus`, `tram`,
`metro`, `boat`), `wheelchair_accessible` (`true`, `false`, of `null` als de vervoerder het niet doorgeeft)
en `journey_id` (het rit-id van OVapi, gelijk bij elke halte waar de rit stopt).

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
  Personen in de zone delen één bezoek, maar **een andere persoon die aankomt** ververst ook en laat het
  bezoekvenster opnieuw beginnen. Dezelfde persoon die binnen de wachttijd terugkomt niet.
- **Alleen bij naderen:** alleen personen binnen de *naderzone* tellen: de zone-radius, maar minstens 300 m
  (een onzichtbare cirkel; er wordt geen Home Assistant-zone gemaakt). De afstand moet minstens 25 m kleiner
  worden én meer dan de GPS-nauwkeurigheid van beide posities. Posities onnauwkeuriger dan 100 m en
  zoneposities tellen nooit mee. Iemand die kilometers verderop richting de halte reist, ververst niets.
- **Vlak voor vertrek** (`TDEP`): één keer per bezoek (elke persoon die aankomt krijgt er een) ververst de halte
  op *volgend vertrek − looptijd − 2 minuten*. De looptijd is de afstand van de dichtstbijzijnde persoon in de
  zone bij 5 km/u en beweegt mee. Een bus die je niet meer haalt, wordt overgeslagen. Werkt ook bij alleen
  zone-aanwezigheid. Niet bij *Bij binnenkomst (1x)* en niet na het bezoekvenster. *Bijgewerkt* toont
  `departure_refresh_at`.
- **Zonerand:** wie binnen is, gaat pas weg voorbij de radius plus 50 m (of plus de GPS-nauwkeurigheid), zodat
  een telefoon op de rand niet steeds in en uit gaat. Een positie die onnauwkeuriger is dan de radius (en
  100 m) start geen bezoek, en een GPS-sprong ook niet (meer dan 1 km, sneller dan 250 km/u, tot een volgende
  positie hem bevestigt).
- Onder *Configureren → Instellingen* kies je welke personen of apparaten meetellen; leeg betekent alle
  personen (`person`-entiteiten, geen device trackers). Wil je dat niemand een halte ververst, zet dan de
  schakelaar *Vernieuwen als in zone* van die halte uit.

**Waarom ververste een halte?** De diagnosesensor **Bijgewerkt** heeft twee attributen: `trigger` (waarom de
laatste gegevens zijn opgehaald; staat in de geschiedenis, dus per verversing terug te zien) en
`recent_triggers`, de laatste 10 pogingen, nieuwste eerst, bijvoorbeeld `14:05:12 ZENT ok` of
`14:00:00 SCHD gap`. De diagnostiek-download bevat de laatste 20 en debug-logging schrijft ze allemaal.

| Code | Aanleiding |
|---|---|
| `STRT` | eerste verversing na het (her)laden van de integratie |
| `SCHD` | vernieuwingsfrequentie (schema) |
| `ZENT` | de eerste gevolgde persoon kwam binnen de zone-radius (begin van een bezoek) |
| `ZNEW` | nog een gevolgde persoon kwam aan tijdens een bezoek; het bezoekvenster begint opnieuw |
| `ZINT` | verversing volgens de frequentie in zone (*Alleen vernieuwen bij naderen* uit) |
| `ZAPR` | verversing in zone omdat iemand dichterbij kwam (*Alleen vernieuwen bij naderen* aan) |
| `TDEP` | één keer per bezoek, vlak voordat je naar het eerstvolgende haalbare vertrek moet lopen |
| `EMPT` | het laatste vertrek is weg (overdag; alleen met een schema anders dan *Nooit*, of tijdens een bezoek) |
| `BTN` / `BALL` | knop *Vernieuwen* van de halte / *Alle haltes vernieuwen* |
| `ACT` | actie `ovapi_bus_departures.refresh` |

Resultaat: `ok`, `part` (een deel van de TPC-codes mislukte), `fail`; of overgeslagen: `gap` (te kort na de
vorige), `busy` (er liep al een verversing), `paus` (halte gepauzeerd), `boff` (wachten na fouten), `blk`
(OVapi gepauzeerd), `rate` (OVapi-limiet). De triggers blijven bewaard na een herstart.
- Een persoon zonder GPS telt mee op de positie van de zone waarin hij is (`home` of een benoemde
  zone); `unavailable` en `unknown` tellen nooit als nabij.
- **Alleen zone-aanwezigheid** (router, Bluetooth, of de app met alleen zone-updates): iemand telt als nabij
  als het middelpunt van zijn zone binnen de radius van de halte ligt; `not_home` zonder coördinaten betekent
  weg. Zo'n positie beweegt niet, dus *naderen* is niet te meten: met *Alleen vernieuwen bij naderen* aan
  krijgen deze personen alleen de verversing bij aankomst. Aanwezigheid die flapt (wifi slaapt) ververst één
  keer, niet per flap. *Afstand tot persoon* toont `position: zone` of `gps`. Tip: een eigen kleine zone
  rond de halte (of onderweg ernaartoe) geeft zone-gebruikers een duidelijke aankomst.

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
`destination`, `summary`, `time`, `planned`, `expected`, `minutes_until`, `delay_min`, `status`, `live`,
`transport_type`, `wheelchair_accessible` en `journey_id`.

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

**Tegelkaart** zonder templates: de tijd tot de volgende bus met lijn, bestemming en vertraging
(`over 4 minuten · 26 → IJburg (+2 min)`):

```yaml
type: tile
entity: sensor.ovapi_voorbeeldstad_markt_next_departure
state_content:
  - state
  - summary
```

**Tijd om te gaan:** een melding 8 minuten voor de volgende bus, direct op het tijdstip van *Volgende vertrek*.
Die volgt de laatste gegevens; combineer hem dus met een verversfrequentie of zonebezoek voor die halte:

```yaml
triggers:
  - trigger: time
    at:
      entity_id: sensor.ovapi_voorbeeldstad_markt_next_departure
      offset: "-00:08:00"
actions:
  - action: notify.mobile_app_telefoon
    data:
      message: "Tijd om te gaan: {{ state_attr('sensor.ovapi_voorbeeldstad_markt_next_departure', 'summary') }}"
```

**Markdown-kaart** met de volgende vijf vertrekken (♿ als de bus rolstoeltoegankelijk is):

```yaml
type: markdown
title: Bus
content: >
  {% set d = state_attr('sensor.ovapi_voorbeeldstad_markt_departures', 'departures') or [] %}
  {% for x in d[:5] %}
  **{{ x.time }}**{% if x.delay_min > 0 %} (+{{ x.delay_min }}){% endif %} lijn {{ x.line }} naar {{ x.destination }}{{ "" if x.live else " ⏲" }}{{ " ♿" if x.wheelchair_accessible else "" }}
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

- **Per halte:** na een fout wacht de halte steeds langer (tot 15 minuten). Na 5 fouten achter elkaar
  **pauzeert** de halte (*Vernieuwen* hervat hem).
- **Hele API:** na 10 fouten achter elkaar pauzeren alle automatische aanroepen tijdelijk, elke keer wat langer.
- **Begrenzing (HTTP 429):** helemaal geen aanroepen meer, **ook geen handmatige**, tot de `Retry-After` van
  OVapi voorbij is (seconden of een datum; 5 minuten als hij ontbreekt, hoogstens 30 minuten). Herladen heft
  dat niet op.
- **Gecombineerde verzoeken:** haltes die tegelijk verversen delen één OVapi-verzoek (tot 40 codes), zoals
  OVapi vraagt. Een code die OVapi weigert, wordt met een paar extra verzoeken gevonden en een uur overgeslagen.
- **Spreiding:** automatische aanroepen wachten minstens 3 seconden na de vorige.
- De knop *Vernieuwen* en de actie `refresh` slaan de pauze en back-off van een halte en de API-pauze na
  fouten over, maar niet een begrenzing door OVapi.
- Een mislukte verversing houdt de laatste gegevens en zet `last_error`.

De drempels en de spreiding stel je in onder *Configureren → Instellingen → Foutbeveiliging*. Houd ze
bescheiden: OVapi is een gratis dienst (zie de [disclaimer](#15-disclaimer-en-gebruik-van-de-ovapi-gegevens)).

Meldingen onder **Reparaties**:

| Melding | Wanneer |
|---|---|
| **Halte … is gepauzeerd** | de halte haalde de foutgrens |
| **OVapi is tijdelijk gepauzeerd** | te veel fouten of HTTP 429 |
| **OVapi-certificaat niet geaccepteerd** | het certificaat van OVapi kwam niet door de controle (zie stap 14) |
| **Geen vertrektijden bij halte …** | 7 dagen lang geen enkel vertrek (de code bestaat misschien niet meer) |
| **Haltebestand van NDOV Loket is verouderd** | download het opnieuw via *Haltes zoeken* |

## 12. Geschiedenis (recorder)

De integratie schrijft de vertreklijsten nooit naar de recorder: alle attributen van haar entiteiten blijven
buiten de geschiedenisdatabase. De **status** van een aantal entiteiten komt daar wel in, zoals bij elke
entiteit: *Vertrektijden*, *Volgende vertrek*, *Halte op kaart*, de lijnsensoren, *Live vertrek* en
*Vertrekgebeurtenissen*. Home Assistant bewaart die standaard 10 dagen.

Volgens OVapi mogen de gegevens niet langer dan 30 minuten bewaard worden (zie de
[disclaimer](#15-disclaimer-en-gebruik-van-de-ovapi-gegevens)). Houd de realtime gegevens buiten je
geschiedenis door de entiteiten van de integratie uit te sluiten in `configuration.yaml`:

```yaml
recorder:
  exclude:
    entity_globs:
      - sensor.ovapi_*
      - binary_sensor.ovapi_*
      - event.ovapi_*
```

Daarmee vallen ook de diagnose-sensoren weg. Heb je entiteit-id's hernoemd, zet die er dan ook bij.
Dashboards, automatiseringen en de actie `get_departures` blijven werken: die gebruiken de huidige status,
niet de geschiedenis.

## 13. Problemen oplossen

| Probleem | Oplossing |
|---|---|
| Er wordt niets ververst | De vernieuwingsfrequentie staat standaard op *Nooit*. Gebruik de knop, een schema, of *Vernieuwen als in zone* met een gekozen persoon. |
| Status *Refresh data* | De gegevens zijn verouderd of er rijdt vandaag geen bus meer. Druk op *Vernieuwen*. |
| Vernieuwen-knop doet niets | Misschien begrenst OVapi even (zie *Reparaties*); dat stopt vanzelf, na hoogstens 30 minuten. |
| Zoeken vindt haltes, maar geen enkele met live gegevens | OVapi begrenst misschien of is onbereikbaar. Probeer het later opnieuw. |
| Marker niet op het kaartpaneel | Dat paneel toont alleen personen, zones en trackers. Gebruik een kaartkaart. |
| Treinstation zonder vertrektijden | OVapi heeft geen realtime gegevens voor treinen. Gebruik de [NS-integratie](https://www.home-assistant.io/integrations/nederlandse_spoorwegen/). |
| Halte gepauzeerd | Zie *Reparaties*; druk op *Vernieuwen* als de oorzaak weg is. |

Download bij problemen de **diagnostiek** (locaties zijn afgeschermd) en open een
[issue](https://github.com/GruttePier013/OVapi-stops-and-timetables/issues).

**Debug-logging:**

```yaml
logger:
  logs:
    custom_components.ovapi_bus_departures: debug
```

## 14. Privacy en beveiliging

- **Geen telemetrie.** De integratie praat alleen met drie diensten:
  - **OVapi** (`v0.ovapi.nl`) voor de vertrektijden. OVapi krijgt de TPC-codes van de haltes die je volgt, en
    tijdens het zoeken de codes van de haltes rond de pin. Je eigen locatie en die van gevolgde personen
    worden nooit verstuurd; zones en afstanden worden in Home Assistant zelf berekend.
  - **NDOV Loket** (`data.ndovloket.nl`) om het haltebestand te downloaden, de eerste keer en als het oud is.
    Daarbij wordt niets over jou verstuurd.
  - **PDOK Locatieserver** (`api.pdok.nl`) om de plaats of het adres dat je typt om te zetten in
    coördinaten, alleen tijdens het zoeken.
- **Gecontroleerde verbinding met OVapi.** De certificaatketen, handtekening en geldigheid worden gewoon
  gecontroleerd. Alleen de naamcontrole is verruimd tot de eigen domeinen van de beheerder (`ovapi.nl`,
  `1313.nl`), omdat `v0.ovapi.nl` het `1313.nl`-certificaat van de beheerder laat zien. Er is geen
  terugval zonder controle; waarom staat in de [changelog van 1.1.1](../CHANGELOG.md).
- **Personen en coördinaten** blijven in Home Assistant. De diagnostiek schermt alle coördinaten en locaties af.
- **Logs of diagnostiek delen?** Kijk ze eerst na.
- **Beveiligingsprobleem gevonden?** Meld het privé, zie [SECURITY.md](../SECURITY.md).

## 15. Disclaimer en gebruik van de OVapi-gegevens

**Niet gelieerd.** Dit is een onofficiële integratie, gemaakt door de community. Ze is niet gelieerd aan,
goedgekeurd door of ondersteund door OVapi, openOV, NDOV Loket, PDOK, NS of een vervoerder waarvan ze
vertrektijden toont. Hun namen staan hier alleen om te zeggen waar de gegevens vandaan komen.

**Waar de gegevens vandaan komen.**

- **Vertrektijden:** [OVapi](https://v0.ovapi.nl), een gratis communitydienst (openOV) die de realtime
  gegevens (KV78Turbo) van de Nederlandse vervoerders doorgeeft.
- **Haltes:** het landelijke haltebestand (CHB) van [NDOV Loket](https://data.ndovloket.nl/haltes/).
- **Adreszoeken en spelling:** de [PDOK Locatieserver](https://www.pdok.nl).

**De regels van OVapi.** De [documentatie van OVapi](https://github.com/skywave/KV78Turbo-OVAPI/wiki)
vraagt elke gebruiker om:

- meerdere haltes in één verzoek te vragen (met komma's) in plaats van één voor één;
- gzip-compressie te gebruiken;
- een user agent mee te sturen, zodat misbruik te herleiden is;
- niet te veel gegevens op te vragen, ook niet door dezelfde haltes vaak automatisch op te vragen. Bij
  intensief gebruik raadt OVapi aan een KV78Turbo-licentie bij openOV aan te vragen en de software zelf te
  draaien.

De integratie volgt de eerste drie regels vanzelf. De vierde hangt af van hoe je haar instelt.

**De GOVI-licentie.** Dezelfde documentatie zegt, behalve voor de gegevens van GVB, HTM en Veolia Haaglanden:

- de GOVI-licentie (`GOVI-1.0-TravelInfo`) is van toepassing op de gegevens;
- de gegevens mogen **niet langer dan 30 minuten bewaard** worden;
- de gegevens zijn **niet geschikt om de stiptheid van vervoerders te analyseren**.

GOVI is het landelijke systeem waarmee de Nederlandse vervoerders hun realtime reisinformatie delen. De
licentie stond op `openov.nl/license/GOVI-1.0-TravelInfo`. Toen dit werd nagekeken (december 2026), was die
pagina niet bereikbaar. De volledige tekst kon dus niet gelezen worden en wordt hier niet samengevat. Andere
bronnen melden dat openOV de realtime gegevens nu als CC0 vermeldt. Dat is voor OVapi niet bevestigd, en de
documentatie van OVapi is niet aangepast. Deze integratie volgt daarom de strengste lezing: bovenstaande
regels gelden.

**Wat dat voor jou betekent**

- Gebruik haar alleen **voor jezelf en niet commercieel**. Verkoop, publiceer of verspreid de gegevens niet
  (bijvoorbeeld op een openbaar scherm of in een product), en gebruik ze niet om de stiptheid van vervoerders
  te beoordelen.
- **Houd je geschiedenis kort:** sluit de entiteiten van de integratie uit van de recorder
  (zie [Geschiedenis](#12-geschiedenis-recorder)), zodat de realtime gegevens niet langer dan 30 minuten
  bewaard worden.
- **Houd de belasting laag.** De standaardinstellingen (frequentie *Nooit*, gecombineerde verzoeken,
  spreiding, back-off, respect voor HTTP 429) zijn daarvoor bedoeld; zet ze niet lager om vaker op te vragen.
  Heb je meer nodig, vraag dan een eigen licentie aan bij openOV.
- OVapi kan de dienst op elk moment zonder aankondiging wijzigen, beperken of stoppen. De integratie werkt
  dan mogelijk niet meer en moet misschien aangepast of verwijderd worden.
- De gegevens kunnen fout, te laat of onvolledig zijn; een bus die als rijdend wordt getoond, kan alsnog
  uitvallen, en een geplande tijd is geen belofte. Vertrouw er niet op voor iets tijdkritisch.
- Het adreszoeken en het haltebestand komen van openbare Nederlandse diensten (PDOK, NDOV Loket). Bekijk hun
  eigen voorwaarden als je hun gegevens buiten deze integratie gebruikt.
- Dit is geen juridisch advies.

De integratie wordt geleverd **zonder enige garantie**, en de maker aanvaardt geen aansprakelijkheid voor het
gebruik ervan.

**Licentie:** MIT (zie [LICENSE](../LICENSE)). Die geldt alleen voor de code van deze integratie, niet voor
de gegevens van OVapi, NDOV Loket of PDOK, en niet voor namen of logo's.
