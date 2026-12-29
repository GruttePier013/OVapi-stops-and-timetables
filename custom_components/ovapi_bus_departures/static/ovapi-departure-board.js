/*
 * OVapi departure board: a Lovelace card for the "Departures" sensor of the OV Timetables integration.
 * Loaded automatically by the integration; add it with "+ Add card" -> "OVapi departure board".
 *
 *   type: custom:ovapi-departure-board
 *   entity: sensor.ovapi_example_town_market_departures
 *   title: Bus stop          # optional, default: the stop name
 *   max: 6                   # rows, 1-20
 *   show_cancelled: true     # cancelled departures, struck through, with the operator's reason
 *   show_accessibility: false
 *   show_refresh: true       # refresh button in the header (calls ovapi_bus_departures.refresh)
 *
 * Minutes until departure count down in the browser (from the departure time), without asking OVapi.
 */
const OVAPI_CARD_VERSION = "2.0.1";

const OVAPI_TEXTS = {
  en: {
    now: "now",
    min: "min",
    cancelled: "Cancelled",
    timetable: "Timetable only: no live vehicle",
    live: "Live: the vehicle is on its way",
    accessible: "Wheelchair accessible",
    none: "No departures",
    plan: "timetable",
    plan_next: "Nothing runs now. According to the timetable:",
    today: "today",
    tomorrow: "tomorrow",
    assigned_bus: "Assigned bus lines",
    assigned_tram: "Assigned tram lines",
    assigned_metro: "Assigned metro lines",
    assigned_boat: "Assigned ferries",
    stale: "Data is out of date: refresh to see departures",
    updated: "updated {age}",
    just_now: "just now",
    minutes_ago: "{n} min ago",
    hours_ago: "{n} h ago",
    refresh: "Refresh",
    not_departures: "Choose the Departures sensor of a stop",
    no_entity: "Choose the Departures sensor of a stop (entity)",
    late: "+{n}",
    back: "Click an earlier step to go back",
    all_lines: "All lines",
    legend: "Legend",
    legend_live: "Live times, vehicles with GPS",
    legend_plan: "Timetable",
    bus: "Bus",
    metro: "Metro",
    tram: "Tram",
    boat: "Ferry",
    name: "OVapi departure board",
    description: "Next departures of a stop, with delays, live vehicles and cancellations.",
    entity: "Departures sensor of the stop",
    title: "Title (empty = stop name)",
    max: "Rows",
    show_cancelled: "Show cancelled departures",
    show_accessibility: "Show wheelchair accessibility",
    show_refresh: "Refresh button",
  },
  nl: {
    now: "nu",
    min: "min",
    cancelled: "Vervallen",
    timetable: "Alleen volgens de dienstregeling: geen live voertuig",
    live: "Live: het voertuig is onderweg",
    accessible: "Rolstoeltoegankelijk",
    none: "Geen vertrektijden",
    plan: "dienstregeling",
    plan_next: "Er rijdt nu niets. Volgens de dienstregeling:",
    today: "vandaag",
    tomorrow: "morgen",
    assigned_bus: "Toegewezen buslijnen",
    assigned_tram: "Toegewezen tramlijnen",
    assigned_metro: "Toegewezen metrolijnen",
    assigned_boat: "Toegewezen veerboten",
    stale: "Gegevens verouderd: vernieuw om vertrektijden te zien",
    updated: "bijgewerkt {age}",
    just_now: "zojuist",
    minutes_ago: "{n} min geleden",
    hours_ago: "{n} uur geleden",
    refresh: "Vernieuwen",
    not_departures: "Kies de sensor Vertrektijden van een halte",
    no_entity: "Kies de sensor Vertrektijden van een halte (entity)",
    late: "+{n}",
    back: "Klik op een eerdere stap om terug te gaan",
    all_lines: "Alle lijnen",
    legend: "Legenda",
    legend_live: "Actuele tijden, voertuigen met gps",
    legend_plan: "Dienstregeling",
    bus: "Bus",
    metro: "Metro",
    tram: "Tram",
    boat: "Veerboot",
    name: "OVapi-vertrekbord",
    description: "De eerstvolgende vertrektijden van een halte, met vertraging, live voertuigen en vervallen ritten.",
    entity: "Sensor Vertrektijden van de halte",
    title: "Titel (leeg = naam van de halte)",
    max: "Aantal regels",
    show_cancelled: "Vervallen ritten tonen",
    show_accessibility: "Rolstoeltoegankelijkheid tonen",
    show_refresh: "Knop Vernieuwen",
  },
};

const OVAPI_ICONS = { bus: "mdi:bus", tram: "mdi:tram", metro: "mdi:subway-variant", boat: "mdi:ferry" };

/** The texts in the language Home Assistant is shown in; before it has loaded: the language of the page or browser. */
function ovapiTexts(hass) {
  const shown = hass || document.querySelector("home-assistant")?.hass;
  const lang = (shown?.locale?.language || shown?.language || document.documentElement.lang || navigator.language || "en").toLowerCase();
  return lang.startsWith("nl") ? OVAPI_TEXTS.nl : OVAPI_TEXTS.en;
}

function ovapiFormat(template, values) {
  return template.replace(/\{(\w+)\}/g, (_, key) => (key in values ? values[key] : ""));
}

function ovapiEscape(value) {
  return String(value ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
}

/** "14:35" today (or tomorrow when that is far in the past) as a timestamp in ms. */
function ovapiClockToday(hhmm, now) {
  const [h, m] = String(hhmm || "").split(":").map(Number);
  if (Number.isNaN(h) || Number.isNaN(m)) return now;
  const d = new Date(now);
  d.setHours(h, m, 0, 0);
  if (d.getTime() < now - 12 * 3600 * 1000) d.setDate(d.getDate() + 1);
  return d.getTime();
}

class OvapiDepartureBoard extends HTMLElement {
  static getConfigElement() {
    return document.createElement("ovapi-departure-board-editor");
  }

  static getStubConfig(hass) {
    const entity = Object.keys(hass.states).find(
      (id) => id.startsWith("sensor.ovapi_") && Array.isArray(hass.states[id].attributes.departures),
    );
    return { entity: entity || "", max: 6 };
  }

  setConfig(config) {
    if (!config || !config.entity) throw new Error(ovapiTexts().no_entity);
    this._config = { max: 6, show_cancelled: true, show_accessibility: false, show_refresh: true, ...config };
    this._render();
  }

  set hass(hass) {
    const state = hass.states[this._config?.entity];
    const first = !this._hass;
    this._hass = hass;
    if (first || state !== this._state) {
      this._state = state;
      this._render();
    }
  }

  getCardSize() {
    return 1 + Math.min(Number(this._config?.max) || 6, 10);
  }

  getGridOptions() {
    return { columns: 12, min_columns: 6, rows: "auto" };
  }

  connectedCallback() {
    this._timer = setInterval(() => this._render(), 20000); // minutes count down without a new state
    this._render();
  }

  disconnectedCallback() {
    clearInterval(this._timer);
  }

  _rows(attrs, now) {
    const rows = (attrs.departures || [])
      .filter((d) => d.exp * 1000 > now - 30000)
      .map((d) => ({ ...d, sort: d.exp * 1000 }));
    if (this._config.show_cancelled) {
      for (const c of attrs.cancelled || []) {
        const ts = ovapiClockToday(c.planned, now);
        if (ts > now - 30000) rows.push({ ...c, time: c.planned, sort: ts, exp: ts / 1000 });
      }
    }
    rows.sort((a, b) => a.sort - b.sort);
    return rows.slice(0, Math.max(1, Math.min(Number(this._config.max) || 6, 20)));
  }

  _age(attrs, now, t) {
    if (!attrs.updated) return "";
    const minutes = Math.max(0, Math.round((now - new Date(attrs.updated).getTime()) / 60000));
    if (minutes < 1) return ovapiFormat(t.updated, { age: t.just_now });
    if (minutes < 90) return ovapiFormat(t.updated, { age: ovapiFormat(t.minutes_ago, { n: minutes }) });
    return ovapiFormat(t.updated, { age: ovapiFormat(t.hours_ago, { n: Math.round(minutes / 60) }) });
  }

  /** "tomorrow", or the day and date when it is further away. */
  _day(ms, now, t) {
    const day = (value) => new Date(new Date(value).setHours(12, 0, 0, 0));
    const ahead = Math.round((day(ms) - day(now)) / 86400000);
    if (ahead <= 1) return ahead < 1 ? t.today : t.tomorrow;
    return new Date(ms).toLocaleDateString(this._hass.locale?.language || this._hass.language, { weekday: "long", day: "numeric", month: "long" });
  }

  /** The rows; departures from the timetable get a heading per day, as they are not about now. */
  _list(rows, now, t) {
    let day = "";
    return rows
      .map((d) => {
        if (d.status !== "TIMETABLE") return this._row(d, now, t);
        const at = this._day(d.exp * 1000, now, t);
        const first = day ? "" : `<div class="plan-next">${ovapiEscape(t.plan_next)}</div>`;
        const heading = at === day ? "" : `${first}<div class="plan-day">${ovapiEscape(at)}</div>`;
        day = at;
        return heading + this._row(d, now, t);
      })
      .join("");
  }

  _row(d, now, t) {
    const plan = d.status === "TIMETABLE";
    const icon = OVAPI_ICONS[d.transport_type] || "mdi:bus";
    const minutes = Math.round((d.exp * 1000 - now) / 60000);
    const when = d.cancelled ? "" : plan ? d.time : minutes <= 0 ? t.now : `${minutes} ${t.min}`;
    const delay = !d.cancelled && d.delay_min > 0 ? `<span class="late">${ovapiFormat(t.late, { n: d.delay_min })}</span>` : "";
    const status = d.cancelled
      ? `<span class="tag cancelled">${ovapiEscape(t.cancelled)}</span>`
      : d.live
        ? `<span class="live" title="${ovapiEscape(t.live)}"></span>`
        : `<ha-icon class="planned" icon="mdi:clock-outline" title="${ovapiEscape(t.timetable)}"></ha-icon>`;
    const access =
      this._config.show_accessibility && d.wheelchair_accessible
        ? `<ha-icon class="access" icon="mdi:wheelchair-accessibility" title="${ovapiEscape(t.accessible)}"></ha-icon>`
        : "";
    const reason = d.cancelled && (d.reason || d.advice)
      ? `<div class="reason">${ovapiEscape([d.reason, d.advice].filter(Boolean).join(" · "))}</div>`
      : "";
    return `
      <div class="row${d.cancelled ? " is-cancelled" : ""}${plan ? " is-plan" : ""}">
        <div class="line"><ha-icon icon="${icon}"></ha-icon><span>${ovapiEscape(d.line)}</span></div>
        <div class="dest">
          <div class="dest-name">${ovapiEscape(d.destination)}${access}</div>
          ${reason}
        </div>
        <div class="when">
          <div class="big">${status}${ovapiEscape(when)}</div>
          <div class="small">${ovapiEscape(plan ? t.plan : d.time)}${delay}</div>
        </div>
      </div>`;
  }

  _render() {
    if (!this._config || !this._hass) return;
    if (!this.shadowRoot) this.attachShadow({ mode: "open" });
    const t = ovapiTexts(this._hass);
    const state = this._hass.states[this._config.entity];
    const now = Date.now();
    const attrs = state?.attributes || {};
    const valid = state && Array.isArray(attrs.departures);
    const name = this._config.title || String(attrs.friendly_name || "").replace(/\s+(Departures|Vertrektijden)$/i, "");
    let body;
    if (!valid) {
      body = `<div class="empty">${ovapiEscape(t.not_departures)}</div>`;
    } else {
      const stale = attrs.stale === true; // same as the sensor's "Refresh data" state
      const rows = stale ? [] : this._rows(attrs, now);
      const usual = Object.entries(attrs.usual_lines_by_type || {}) // from the timetable
        .filter(([type]) => OVAPI_ICONS[type])
        .map(([type, lines]) => `<div class="usual"><ha-icon icon="${OVAPI_ICONS[type]}"></ha-icon>` +
          `<span>${ovapiEscape(t[`assigned_${type}`])} <b>${ovapiEscape(lines.join(", "))}</b></span></div>`)
        .join("");
      const messages = (attrs.messages || []).map((m) => `<div class="message">${ovapiEscape(m)}</div>`).join("");
      body = messages + (rows.length ? this._list(rows, now, t) : `<div class="empty">${ovapiEscape(stale ? t.stale : t.none)}${usual}</div>`);
    }
    const refresh = this._config.show_refresh && valid
      ? `<ha-icon-button class="refresh" label="${ovapiEscape(t.refresh)}"><ha-icon icon="mdi:refresh"></ha-icon></ha-icon-button>`
      : "";
    this.shadowRoot.innerHTML = `
      <style>
        ha-card { padding: 12px 16px 8px; }
        .header { display: flex; align-items: center; gap: 8px; margin-bottom: 4px; }
        .title { flex: 1; font-size: 1.15em; font-weight: 500; color: var(--primary-text-color); }
        .age { font-size: 0.8em; color: var(--secondary-text-color); }
        .refresh { --mdc-icon-button-size: 36px; color: var(--secondary-text-color); }
        .row { display: grid; grid-template-columns: auto 1fr auto; gap: 12px; align-items: center;
               padding: 8px 0; border-top: 1px solid var(--divider-color); }
        .row:first-of-type { border-top: none; }
        .line { display: flex; align-items: center; gap: 4px; min-width: 56px; padding: 2px 8px;
                border-radius: 8px; background: var(--primary-color); color: var(--text-primary-color, #fff);
                font-weight: 600; justify-content: center; --mdc-icon-size: 18px; }
        .dest { min-width: 0; }
        .dest-name { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; color: var(--primary-text-color); }
        .reason { font-size: 0.8em; color: var(--error-color); margin-top: 2px; }
        .when { text-align: right; }
        .big { display: flex; align-items: center; justify-content: flex-end; gap: 6px; font-weight: 600;
               font-size: 1.05em; color: var(--primary-text-color); white-space: nowrap; }
        .small { font-size: 0.8em; color: var(--secondary-text-color); white-space: nowrap; }
        .late { color: var(--error-color); margin-left: 4px; font-weight: 600; }
        .live { width: 8px; height: 8px; border-radius: 50%; background: var(--success-color, #43a047);
                box-shadow: 0 0 0 0 rgba(67, 160, 71, 0.6); animation: pulse 2s infinite; }
        @keyframes pulse { 70% { box-shadow: 0 0 0 6px rgba(67, 160, 71, 0); } 100% { box-shadow: 0 0 0 0 rgba(67, 160, 71, 0); } }
        @media (prefers-reduced-motion: reduce) { .live { animation: none; } }
        .planned { --mdc-icon-size: 14px; color: var(--secondary-text-color); }
        .access { --mdc-icon-size: 16px; margin-left: 4px; color: var(--secondary-text-color); vertical-align: -2px; }
        .plan-next { padding: 8px 0 2px; color: var(--secondary-text-color); }
        .plan-day { padding: 6px 0 2px; font-weight: 500; color: var(--primary-text-color); }
        .plan-day::first-letter { text-transform: uppercase; }
        .is-plan .line { background: none; color: var(--primary-text-color); box-shadow: inset 0 0 0 1px var(--divider-color); }
        .is-cancelled .line { background: var(--disabled-color, #9e9e9e); }
        .is-cancelled .dest-name, .is-cancelled .small { text-decoration: line-through; color: var(--secondary-text-color); }
        .tag.cancelled { font-size: 0.8em; color: var(--error-color); font-weight: 600; }
        .message { font-size: 0.85em; padding: 6px 8px; margin: 4px 0; border-radius: 6px;
                   background: rgba(var(--rgb-warning-color, 255, 166, 0), 0.15); color: var(--primary-text-color); }
        .empty { padding: 12px 0; color: var(--secondary-text-color); }
        .usual { display: flex; align-items: center; gap: 8px; margin-top: 8px; --mdc-icon-size: 18px; }
        .usual b { font-weight: 500; color: var(--primary-text-color); }
      </style>
      <ha-card>
        <div class="header">
          <div class="title">${ovapiEscape(name)}</div>
          <div class="age">${valid ? ovapiEscape(this._age(attrs, now, t)) : ""}</div>
          ${refresh}
        </div>
        ${body}
      </ha-card>`;
    const button = this.shadowRoot.querySelector(".refresh");
    if (button) {
      button.addEventListener("click", () =>
        this._hass.callService("ovapi_bus_departures", "refresh", { entity_id: this._config.entity }),
      );
    }
  }
}

class OvapiDepartureBoardEditor extends HTMLElement {
  setConfig(config) {
    this._config = config;
    this._render();
  }

  set hass(hass) {
    this._hass = hass;
    this._render();
  }

  _render() {
    if (!this._hass || !this._config) return;
    const t = ovapiTexts(this._hass);
    if (!this._form) {
      this._form = document.createElement("ha-form");
      this._form.addEventListener("value-changed", (ev) => {
        this._config = ev.detail.value;
        this.dispatchEvent(new CustomEvent("config-changed", { detail: { config: this._config }, bubbles: true, composed: true }));
      });
      this.appendChild(this._form);
    }
    this._form.computeLabel = (schema) => t[schema.name] || schema.name;
    this._form.hass = this._hass;
    this._form.data = { max: 6, show_cancelled: true, show_accessibility: false, show_refresh: true, ...this._config };
    this._form.schema = [
      { name: "entity", required: true, selector: { entity: { filter: { integration: "ovapi_bus_departures", domain: "sensor" } } } },
      { name: "title", selector: { text: {} } },
      { name: "max", selector: { number: { min: 1, max: 20, mode: "box" } } },
      { name: "show_cancelled", selector: { boolean: {} } },
      { name: "show_accessibility", selector: { boolean: {} } },
      { name: "show_refresh", selector: { boolean: {} } },
    ];
  }
}

/*
 * Going back in the configuration screens: the progress line on top is a picture; a click on an earlier step takes
 * the flow back to that screen (see back.py). The dialog of Home Assistant then fetches the screen as usual.
 */
const OVAPI_STEPS = [13, 69.2, 125.4, 181.7, 350.3, 519]; // as drawn by scripts/flow_images.py
const OVAPI_STEPS_WIDTH = 532;
const OVAPI_FIRST_STATION = 3; // before this one the dots of the first part are shown

function ovapiClickedStep(event) {
  const path = event.composedPath();
  const image = path.find((el) => el instanceof HTMLImageElement && el.src.includes("/flow/"));
  const found = image?.src.match(/\/ovapi_bus_departures_static\/flow\/\w+_(\d)\.svg.*[?&]flow=(\w+)/);
  if (!found) return null;
  const current = Number(found[1]);
  const box = image.getBoundingClientRect();
  const x = ((event.clientX - box.left) / box.width) * OVAPI_STEPS_WIDTH;
  let step = 0;
  OVAPI_STEPS.forEach((place, i) => {
    const shown = i === 0 || i >= OVAPI_FIRST_STATION || current < OVAPI_FIRST_STATION;
    if (shown && Math.abs(place - x) < Math.abs(OVAPI_STEPS[step] - x)) step = i;
  });
  const dialog = path.find((el) => el.localName === "dialog-data-entry-flow");
  return dialog && step <= current ? { image, dialog, step, flow: found[2] } : null;
}

async function ovapiGoBack({ dialog, step, flow }) {
  const hass = document.querySelector("home-assistant")?.hass;
  try {
    const answer = await hass.callApi("POST", `ovapi_bus_departures/flow/${flow}/back`, { position: step });
    dialog.dispatchEvent(new CustomEvent("flow-update", { detail: { stepPromise: hass.callApi("GET", answer.path) } }));
  } catch (err) {
    if (err?.status_code !== 404) console.warn("OVapi: going back failed", err); // 404: there is no earlier step
  }
}

/* A button for one step back, next to the button of the screen itself. */
const OVAPI_BACK = { nl: "Terug", en: "Back" };

function ovapiShowBack(dialog, shown) {
  const footer = ovapiFind(dialog.shadowRoot, (el) => el.localName === "ha-dialog-footer");
  let button = footer?.querySelector(":scope > .ovapi-back");
  if (!shown.back || !footer?.querySelector(':scope > ha-button[slot="primaryAction"]')) {
    button?.remove();
    return;
  }
  if (!button) {
    button = document.createElement("ha-button");
    button.className = "ovapi-back";
    button.slot = "secondaryAction";
    button.setAttribute("appearance", "plain");
    button.addEventListener("click", () => ovapiGoBack({ dialog, step: button.ovapiShown.position, flow: button.ovapiShown.flow }));
    footer.append(button);
  }
  button.ovapiShown = shown;
  const text = OVAPI_BACK[shown.language] || OVAPI_BACK.en;
  if (button.textContent !== text) button.textContent = text;
}

/* The notices and the summary: a bit more air, and persons and activities as the round labels of the settings. */
const OVAPI_TEXT_STYLE = `
  ha-markdown-element td { line-height: 22px; }
  ha-markdown-element hr { margin: 6px 0; }
  ha-markdown-element code {
    display: inline-flex; align-items: center; gap: 6px; margin: 2px 4px 4px 0; padding: 4px 12px; border-radius: 16px;
    font-family: inherit; font-size: 13px; line-height: 20px; color: var(--primary-text-color);
    background: color-mix(in srgb, var(--primary-text-color) 16%, transparent);
  }
  ha-markdown-element code ha-icon { --mdc-icon-size: 18px; margin-left: -4px; color: var(--secondary-text-color); }
  ha-markdown-element code.ovapi-done { display: none; }
  ha-markdown-element td em { font-style: normal; }
  ha-markdown-element td .ovapi-line { margin: 2px 2px 4px 0; vertical-align: middle; }`;

/* The menu has no text of its own above the choices, so it needs no room for that. */
const OVAPI_MENU_STYLE = ".content { padding: 0 !important; } .content + .options { margin-top: var(--ha-space-3, 12px) !important; }";

const OVAPI_ALERT_STYLE = ".content, .content > *, .main-content { line-height: 24px !important; }";

function ovapiStyleText(shown) {
  const root = shown.image.getRootNode();
  if (root.host?.localName !== "ha-markdown") return;
  ovapiAddStyle(root.host, OVAPI_TEXT_STYLE + OVAPI_LINE_STYLE + OVAPI_LEGEND_STYLE);
  const menu = root.host.getRootNode().host;
  if (menu?.localName === "step-flow-menu") ovapiAddStyle(menu, OVAPI_MENU_STYLE);
  for (const alert of root.querySelectorAll("ha-alert")) ovapiAddStyle(alert, OVAPI_ALERT_STYLE);
  for (const code of root.querySelectorAll("code:not(.ovapi-done)")) {
    const [found] = code.textContent.matchAll(OVAPI_LINE);
    if (found?.[0] !== code.textContent) continue; // a person or an activity
    code.classList.add("ovapi-done");
    code.before(ovapiLine(OVAPI_MODES[found[1]], found[2], code.parentElement.localName === "em"));
  }
}

/*
 * One search field for the map: on the search screen the field on top and the pin on the map follow each other. The
 * lookups are done by the integration (see back.py). The map field of Home Assistant has a second search field of its
 * own (since 2026.12); that one is hidden here, as it does the same without telling the field on top.
 */
const OVAPI_SEARCH_STEP = 1; // the position of the search screen on the progress line
const OVAPI_EDIT_STEP = 4;
const OVAPI_TYPING_MS = 800; // look up what is typed after this pause
let ovapiSearch = null; // the open search screen: { flow, field, map, typed, asked, turn, timer }
let ovapiWatch = 0;
const ovapiOwnEvents = new WeakSet();

function ovapiFind(root, found) {
  for (const el of root.querySelectorAll("*")) {
    if (found(el)) return el;
    const inside = el.shadowRoot && ovapiFind(el.shadowRoot, found);
    if (inside) return inside;
  }
  return null;
}

function ovapiScreen(dialog) {
  const image = dialog.shadowRoot && ovapiFind(dialog.shadowRoot, (el) => el instanceof HTMLImageElement && /_static\/flow\/(blank|[a-z]+_\d)\./.test(el.src)); // not the marker
  const found = image?.src.match(/_static\/flow\/(?:blank\.svg.*[?&]step=)?([a-z]+)_(\d)/);
  const flow = image?.src.match(/[?&]flow=(\w+)/)?.[1]; // not on the last screen
  return found ? { image, language: found[1], position: Number(found[2]), flow, back: image.src.includes("&back=1") } : undefined; // undefined: not one of our screens (yet)
}

function ovapiSearchScreen(dialog, shown) {
  if (shown.position !== OVAPI_SEARCH_STEP) return null;
  const map = ovapiFind(dialog.shadowRoot, (el) => el.localName === "ha-selector-location");
  const field = ovapiFind(dialog.shadowRoot, (el) => ["ha-form-string", "ha-selector-text"].includes(el.localName));
  return map && field ? { flow: shown.flow, map, field } : null;
}

/*
 * Moving the marker of a stop: show the picture the stop has on the map of Home Assistant. The map field itself only
 * takes a plain icon. The picture lies over it, on the same middle, so dragging works as always.
 */
const OVAPI_MARKER_STYLE = `
  .named-icon { position: relative; }
  .named-icon > * { visibility: hidden; }
  .named-icon::after {
    content: ""; position: absolute; left: 50%; top: 50%; width: 48px; height: 48px; transform: translate(-50%, -50%);
    background: url("/ovapi_bus_departures_static/stop_timetable.png?v=9b3274f4") center / contain no-repeat;
    border-radius: 50%; box-shadow: 0 1px 6px rgba(0, 0, 0, 0.6); cursor: grab;
  }`;

function ovapiShowMarker(dialog) {
  const field = ovapiFind(dialog.shadowRoot, (el) => el.localName === "ha-selector-location");
  if (!field || field.selector?.location?.radius) return; // the search map has a circle instead
  const map = field.shadowRoot && ovapiFind(field.shadowRoot, (el) => el.localName === "ha-map");
  if (!map?.shadowRoot || map.shadowRoot.querySelector("style.ovapi-marker")) return;
  const style = document.createElement("style");
  style.className = "ovapi-marker";
  style.textContent = OVAPI_MARKER_STYLE;
  map.shadowRoot.appendChild(style);
}

/* The chips of a choice: only the cross does something, so only that reacts; no tooltip that repeats the text. */
const OVAPI_CHIP_STYLE = ".primary.action { pointer-events: none; } md-ripple { display: none; } .trailing.action:hover { opacity: 0.7; }";

function ovapiTidyChips(root) {
  for (const el of root.querySelectorAll("*")) {
    if (el.localName === "ha-input-chip") {
      el.removeAttribute("title");
      ovapiAddStyle(el, OVAPI_CHIP_STYLE);
    } else if (el.shadowRoot) ovapiTidyChips(el.shadowRoot);
  }
}

/* Whom to follow: 'Everyone' stands there when nobody is chosen, and makes way for the first one who is. */
function ovapiTidyPersons(dialog) {
  const field = ovapiFind(dialog.shadowRoot, (el) => el.localName === "ha-selector-select" && el.selector?.select?.options?.some((o) => o.value === "everyone"));
  if (!field || !Array.isArray(field.value)) return;
  const chosen = field.value.filter((person) => person !== "everyone");
  const value = chosen.length ? chosen : ["everyone"];
  if (value.length !== field.value.length) ovapiSetField(field, value);
}

function ovapiAddStyle(el, css) {
  if (!el?.shadowRoot || el.shadowRoot.querySelector("style.ovapi-style")) return;
  const style = document.createElement("style");
  style.className = "ovapi-style";
  style.textContent = css;
  el.shadowRoot.appendChild(style);
}

/* A line as a chip in the colours of its type of transport; only a frame when it comes from the timetable. */
const OVAPI_LINE_STYLE = `
  .ovapi-line {
    --chip: color-mix(in srgb, #009ac7 30%, transparent); --text: var(--primary-text-color); --edge: #009ac7; --tile: #009ac7;
    display: inline-flex; align-items: center; gap: 5px; padding: 2px 8px 2px 3px; border-radius: 7px;
    font-size: 12px; font-weight: 500; line-height: 16px; color: var(--text); background: var(--chip);
  }
  .ovapi-metro { --chip: #575b60; --text: #fff; --edge: #8a8f95; --tile: #d32f2f; }
  .ovapi-tram { --chip: #eadfc8; --text: #5e2618; --edge: #a8765f; --tile: #8a3b24; }
  .ovapi-boat { --chip: #f4f5f6; --text: #2f353b; --edge: var(--primary-text-color); --tile: #2f353b; box-shadow: inset 0 0 0 1px #c4c9ce; }
  .ovapi-planned { color: var(--primary-text-color); background: none; box-shadow: inset 0 0 0 1px var(--edge); }
  .ovapi-line ha-icon, .ovapi-tile {
    --mdc-icon-size: 14px; display: inline-flex; flex: none; padding: 2px; border-radius: 5px; color: #fff; background: var(--tile);
  }
  .ovapi-boat.ovapi-planned ha-icon { box-shadow: 0 0 0 1px #6b7279; }
  .ovapi-tile { --mdc-icon-size: 16px; --tile: #009ac7; }
  .ovapi-tile.ovapi-metro { --tile: #d32f2f; }
  .ovapi-tile.ovapi-tram { --tile: #8a3b24; }
  .ovapi-tile.ovapi-boat { color: #2f353b; background: #f4f5f6; box-shadow: inset 0 0 0 1px #c4c9ce; }
  .ovapi-tip {
    position: fixed; inset: auto; margin: 0; padding: 5px 9px; border: 0; border-radius: 6px; pointer-events: none;
    font-size: 12px; line-height: 16px; color: var(--primary-background-color); background: var(--primary-text-color);
  }`;

/*
 * The found stops and the uses of a stop as cards: the name on top, the lines as chips or the explanation below it.
 * Home Assistant only shows a plain text per choice. That text stays (for a screen reader, and without this script);
 * it is made invisible and our own version of it is put next to it.
 */
const OVAPI_CHOICE_STYLE = `
  .checkbox-list:has(.ovapi-choice) { font-size: 0; }
  ha-checkbox:has(.ovapi-choice), ha-radio-option:has(.ovapi-choice) {
    font-size: 0; margin: 0 0 8px; border-radius: 12px; border: 1px solid var(--divider-color);
    background: var(--secondary-background-color); transition: background 0.15s, border-color 0.15s;
  }
  ha-checkbox:has(.ovapi-choice)::part(base) { width: 100%; box-sizing: border-box; align-items: center; padding: 10px 14px; }
  ha-checkbox:has(.ovapi-choice)::part(control) { font-size: 16px; } /* the check mark grows with it */
  ha-checkbox:has(.ovapi-choice)::part(label) { flex: 1; min-width: 0; }
  ha-radio-option:has(.ovapi-choice) { align-items: center; padding: 10px 14px; }
  ha-checkbox:has(.ovapi-choice):hover, ha-radio-option:has(.ovapi-choice):hover { border-color: var(--primary-color); }
  ha-checkbox.ovapi-on, ha-radio-option[aria-checked="true"]:has(.ovapi-choice) {
    border-color: var(--primary-color); background: color-mix(in srgb, var(--primary-color) 14%, var(--secondary-background-color));
  }
  ha-radio-group:has(> .ovapi-label) + ha-input-helper-text { display: none; }
  .ovapi-label { font-weight: 500; }
  .ovapi-label small { display: block; font-weight: 400; margin-top: 2px; font-size: 12px; line-height: 16px; color: var(--secondary-text-color); }
  .ovapi-choice { display: block; padding-left: 6px; font-size: 14px; line-height: 20px; color: var(--primary-text-color); white-space: normal; }
  .ovapi-choice b { font-weight: 500; }
  .ovapi-choice small { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; margin-top: 4px; font-size: 12px; line-height: 16px; color: var(--secondary-text-color); }
  .checkbox-list:has(.ovapi-pick) { display: flex; flex-wrap: wrap; } /* the lines of a stop: small ones next to each other */
  ha-checkbox:has(.ovapi-pick) { margin: 0 8px 8px 0; min-height: 0; max-width: 100%; box-sizing: border-box; }
  ha-checkbox:has(.ovapi-pick)::part(base) { padding: 7px 12px 7px 10px; }
  .ovapi-direction {
    display: flex; align-items: center; gap: 8px; flex: 1 0 100%; box-sizing: border-box; margin: 4px 0 6px; padding: 3px 0 3px 10px;
    border: 0; border-radius: 8px; background: none; cursor: pointer; text-align: left; font: inherit; font-size: 16px; line-height: 22px;
    color: var(--primary-text-color);
  }
  .ovapi-direction:hover { background: color-mix(in srgb, var(--primary-text-color) 6%, transparent); }
  .ovapi-direction:focus-visible { outline: 2px solid var(--primary-color); }
  .ovapi-direction b { font-weight: 500; }
  .ovapi-direction small { font-size: 14px; color: var(--secondary-text-color); }
  .ovapi-direction ha-icon { --mdc-icon-size: 22px; display: inline-flex; color: var(--primary-color); }
  .ovapi-direction[aria-checked="false"] ha-icon { color: var(--secondary-text-color); }
  .ovapi-all { margin-top: 0; padding-bottom: 8px; border-radius: 0; border-bottom: 1px solid var(--divider-color); }
  .ovapi-pick { display: flex; align-items: center; gap: 8px; padding-left: 0; font-size: 15px; }
  .ovapi-stop { font-size: 16px; line-height: 22px; }
  .ovapi-stop small { margin-top: 6px; font-size: 14px; line-height: 18px; }
  .ovapi-stop .ovapi-line, .ovapi-pick .ovapi-line { font-size: 14px; line-height: 18px; }
  .ovapi-stop .ovapi-line ha-icon, .ovapi-pick .ovapi-line ha-icon { --mdc-icon-size: 16px; }
  ha-checkbox:has(.ovapi-pick):not(.ovapi-on) .ovapi-pick { opacity: 0.55; }`;
const OVAPI_MODES = { "🚌": "bus", "🚋": "tram", "🚇": "metro", "⛴️": "boat" };
const OVAPI_LINE = /(🚌|🚋|🚇|⛴️)\u00a0(\S+)/gu;
const OVAPI_PICK = /^(?:(.+): )?(🚌|🚋|🚇|⛴️)\u00a0(\S+)(?: → (.+?))?( · [^·]+)?$/u; // [1]: the direction, at a busy stop
const OVAPI_TOWARDS = /^(.+?, )((?:richting|towards|alle lijnen|all lines|overige lijnen|other lines|nachtlijnen|night lines)(?: .+)?)$/; // the name of a stop, and where its lines go: that is in bold
const OVAPI_PLANNED = /^(🚌|🚋|🚇|⛴️) (.+?) (\S+(?:, \S+)*)$/u;

function ovapiElement(tag, className, ...content) {
  const el = document.createElement(tag);
  if (className) el.className = className;
  el.append(...content); // texts are added as text, never as HTML
  return el;
}

function ovapiIcon(mode, className = "") {
  const icon = ovapiElement("ha-icon", className);
  icon.setAttribute("icon", OVAPI_ICONS[mode]);
  return icon;
}

function ovapiLine(mode, line, planned) {
  const chip = ovapiElement("span", `ovapi-line ovapi-${mode}${planned ? " ovapi-planned" : ""}`, ovapiIcon(mode), line);
  chip.addEventListener("pointerenter", (event) => event.pointerType !== "touch" && ovapiShowTip(chip, planned));
  chip.addEventListener("pointerleave", () => chip.getRootNode().querySelector(".ovapi-tip")?.remove());
  return chip;
}

/* On top of everything (a popover), so the edge of the dialog never cuts it off. */
function ovapiShowTip(chip, planned) {
  const root = chip.getRootNode();
  root.querySelector(".ovapi-tip")?.remove();
  const t = ovapiTexts();
  const tip = ovapiElement("div", "ovapi-tip", planned ? t.legend_plan : t.legend_live);
  if (!tip.showPopover) return;
  tip.popover = "manual";
  root.append(tip);
  tip.showPopover();
  const at = chip.getBoundingClientRect();
  tip.style.left = `${Math.max(8, Math.min(at.left, window.innerWidth - tip.offsetWidth - 8))}px`;
  tip.style.top = `${at.top - tip.offsetHeight - 6}px`;
}

/* 'Markt, towards Noordstad: 🚌 74 → Station · timetable', a line to choose: its chip with the destination; null: this is no line. */
function ovapiPick(text) {
  const found = text.match(OVAPI_PICK);
  return found && ovapiElement("span", "ovapi-choice ovapi-pick", ovapiLine(OVAPI_MODES[found[2]], found[3], Boolean(found[5])), found[4] || "");
}

/*
 * The lines of a busy stop per direction: a row above each group that turns all its lines on or off, and one for all of
 * them on top. Home Assistant only knows one list, so the rows are put between its choices.
 */
function ovapiShowDirections(list, alone) {
  const choices = [...(list.shadowRoot?.querySelectorAll("ha-checkbox") || [])];
  const options = (list.selector?.select?.options || []).map((o) => ({ value: o.value, direction: o.label?.match(OVAPI_PICK)?.[1] }));
  const directions = [...new Set(options.map((o) => o.direction))];
  if (!directions[0] || choices.length !== options.length) {
    for (const row of list.shadowRoot?.querySelectorAll(".ovapi-direction") || []) row.remove();
    return;
  }
  const row = (before, className, text, lines) => {
    let ours = before.previousElementSibling;
    if (!ours?.classList.contains(className)) {
      ours = ovapiElement("button", `ovapi-direction ${className}`, ovapiElement("ha-icon", ""), ovapiElement("span", ""), ovapiElement("small", ""));
      ours.type = "button";
      ours.setAttribute("role", "checkbox");
      ours.addEventListener("click", () => {
        const { all, lines: own } = ours.ovapiShown;
        const kept = (list.value || []).filter((line) => !own.includes(line));
        const on = all ? kept : [...kept, ...own];
        ovapiSetField(list, options.map((o) => o.value).filter((line) => on.includes(line)));
      });
      before.before(ours);
    }
    const on = lines.filter((line) => (list.value || []).includes(line)).length;
    const state = on === lines.length ? "true" : on ? "mixed" : "false";
    const shown = `${text}|${on}|${lines.length}`;
    ours.ovapiShown = { all: state === "true", lines };
    if (ours.dataset.shown === shown) return ours;
    ours.dataset.shown = shown;
    ours.setAttribute("aria-checked", state);
    ours.children[0].setAttribute("icon", { true: "mdi:checkbox-marked", mixed: "mdi:minus-box", false: "mdi:checkbox-blank-outline" }[state]);
    const [, name, towards] = text.match(OVAPI_TOWARDS) || [null, "", text]; // as in the list of found stops
    ours.children[1].replaceChildren(name, ovapiElement("b", "", towards));
    ours.children[2].textContent = on === lines.length ? `${lines.length}` : `${on}/${lines.length}`;
    return ours;
  };
  const used = new Set();
  const [, name] = directions[0].match(OVAPI_TOWARDS) || [];
  const all = ovapiTexts().all_lines; // of several stops with the name: 'Markt, all lines'
  const everything = alone || !name ? all : `${name}${all.toLowerCase()}`;
  directions.forEach((direction, n) => {
    const own = options.filter((o) => o.direction === direction).map((o) => o.value);
    const first = row(choices[options.findIndex((o) => o.direction === direction)], "ovapi-one", direction, own);
    used.add(first);
    if (!n && directions.length > 1) used.add(row(first, "ovapi-all", everything, options.map((o) => o.value)));
  });
  for (const old of list.shadowRoot.querySelectorAll(".ovapi-direction")) if (!used.has(old)) old.remove();
}

/* 'Markt, towards Station · line 🚌 2 🚌 350' or 'Daily routine: to work' as [name, ...what goes below it]; null: leave it as it is. */
function ovapiParts(text) {
  if (!text.includes(" · ")) {
    const at = text.indexOf(": ");
    return at > 0 ? [text.slice(0, at), text.slice(at + 2)] : null;
  }
  const [name, ...rest] = text.split(" · ");
  const below = [];
  for (const part of rest) {
    const lines = [...part.matchAll(OVAPI_LINE)].map((m) => ovapiLine(OVAPI_MODES[m[1]], m[2], false));
    const planned = lines.length ? null : part.match(OVAPI_PLANNED);
    if (planned) below.push(...(below.length ? [] : [planned[2]]), ...planned[3].split(", ").map((line) => ovapiLine(OVAPI_MODES[planned[1]], line, true)));
    else below.push(...(lines.length ? lines : [ovapiElement("span", "", part)]));
  }
  return [name, ...below];
}

/* 'Which use' has an explanation; Home Assistant puts it below all choices, we put it below the name of the field. */
function ovapiShowExplanation(list) {
  const group = list.shadowRoot?.querySelector("ha-radio-group");
  const below = list.shadowRoot?.querySelector("ha-radio-group + ha-input-helper-text");
  const text = below?.querySelector("ha-markdown")?.content || below?.textContent.trim();
  if (!group || !text || !list.label) return;
  let ours = group.querySelector(":scope > .ovapi-label");
  if (!ours) {
    ours = ovapiElement("span", "ovapi-label");
    ours.slot = "label";
    group.append(ours);
  }
  if (ours.ovapiText === text) return;
  ours.ovapiText = text;
  ours.replaceChildren(list.label, ovapiElement("small", "", text));
}

/* Editing a stop: the name of the field above it, like the other fields. */
const OVAPI_NAME_STYLE = `
  wa-input::part(label) {
    position: static !important; padding: 0 0 8px !important; font-size: 14px !important; font-weight: 500 !important;
    color: var(--primary-text-color) !important;
  }
  wa-input::part(input) { padding-top: 0 !important; }`;

function ovapiTidyEdit(dialog, shown) {
  if (shown.position !== OVAPI_EDIT_STEP) return;
  const name = ovapiFind(dialog.shadowRoot, (el) => el.localName === "ha-form-string" && el.schema?.name === "name");
  ovapiAddStyle((name?.shadowRoot || name)?.querySelector("ha-input"), OVAPI_NAME_STYLE);
}

/* The lines of several stops: each has its name above its lines, so the title of the section would say it twice. */
function ovapiTidyStops(dialog) {
  const tidy = (root) => {
    for (const el of root.querySelectorAll("*")) {
      if (el.localName === "ha-form-expandable" && /^stop_\d+$/.test(el.schema?.name)) {
        if (!ovapiFind(el.shadowRoot, (x) => x.classList.contains("ovapi-direction"))) continue;
        ovapiAddStyle(el, ".content { padding: 0 !important; }");
        ovapiAddStyle(el.shadowRoot.querySelector("ha-expansion-panel"), ".top { display: none !important; } :host([outlined]) { border: 0 !important; }");
      } else if (el.shadowRoot) tidy(el.shadowRoot);
    }
  };
  tidy(dialog.shadowRoot);
}

function ovapiShowChoices(dialog, shown) {
  const found = [];
  const collect = (root) => {
    for (const el of root.querySelectorAll("*")) {
      if (el.localName === "ha-selector-select") found.push(el);
      else if (el.shadowRoot) collect(el.shadowRoot);
    }
  };
  collect(dialog.shadowRoot);
  for (const list of found) {
    ovapiShowExplanation(list);
    for (const choice of list.shadowRoot?.querySelectorAll("ha-checkbox, ha-radio-option") || []) {
      const text = [...choice.childNodes].filter((n) => n.nodeType === Node.TEXT_NODE).map((n) => n.data).join("").trim();
      choice.classList.toggle("ovapi-on", choice.checked === true);
      let ours = choice.querySelector(":scope > .ovapi-choice");
      if (ours?.ovapiText === text) continue;
      ours?.remove();
      ours = ovapiPick(text);
      const parts = ours ? null : ovapiParts(text);
      if (!ours && !parts) continue;
      const stop = parts?.[0].match(OVAPI_TOWARDS);
      const title = stop ? [stop[1], ovapiElement("b", "", stop[2])] : [ovapiElement("b", "", parts?.[0] || "")];
      ours ||= ovapiElement("span", `ovapi-choice${stop ? " ovapi-stop" : ""}`, ...title, ovapiElement("small", "", ...parts.slice(1)));
      ours.setAttribute("aria-hidden", "true"); // the text of Home Assistant is still there
      ours.ovapiText = text;
      ovapiAddStyle(list, OVAPI_CHOICE_STYLE + OVAPI_LINE_STYLE);
      choice.append(ours);
    }
    ovapiShowDirections(list, found.length === 1);
  }
  ovapiTidyStops(dialog);
  if (found.some((list) => list.shadowRoot?.querySelector(".ovapi-line"))) ovapiShowLegend(shown);
  ovapiShowHidden(dialog);
}

/* What the chips mean: a button in the blue notice above the stops. */
const OVAPI_LEGEND_STYLE = `
  .ovapi-explain {
    display: inline-flex; align-items: center; gap: 5px; padding: 0 2px; border: 0; background: none; cursor: pointer; white-space: nowrap;
    font: inherit; font-weight: 500; color: var(--primary-color);
  }
  .ovapi-explain ha-icon { --mdc-icon-size: 18px; display: inline-flex; }
  .ovapi-legend {
    position: fixed; inset: auto; margin: 0; box-sizing: border-box; width: 340px; max-width: calc(100vw - 16px); padding: 14px 16px 16px;
    border: 1px solid var(--divider-color); border-radius: 12px; font-size: 14px; line-height: 20px;
    color: var(--primary-text-color); background: var(--card-background-color); box-shadow: 0 8px 28px rgba(0, 0, 0, 0.5);
  }
  .ovapi-legend b { font-weight: 500; }
  .ovapi-legend div { display: flex; align-items: center; margin-top: 10px; }
  .ovapi-legend .ovapi-example { width: 76px; flex: none; }
  .ovapi-legend .ovapi-types { flex-wrap: wrap; justify-content: space-between; gap: 8px; margin-top: 14px; padding-top: 12px; border-top: 1px solid var(--divider-color); font-size: 13px; }
  .ovapi-legend .ovapi-types span { display: inline-flex; align-items: center; gap: 6px; }`;

function ovapiShowLegend(shown) {
  const root = shown.image.getRootNode();
  const notice = root.querySelector('ha-alert[alert-type="info"]');
  if (!notice || notice.querySelector(".ovapi-explain") || !HTMLElement.prototype.showPopover) return;
  const t = ovapiTexts();
  const row = (line, planned, text) => ovapiElement("div", "", ovapiElement("span", "ovapi-example", ovapiLine("bus", line, planned)), text);
  const types = ["bus", "metro", "tram", "boat"].map((mode) => ovapiElement("span", "", ovapiIcon(mode, `ovapi-tile ovapi-${mode}`), t[mode]));
  const legend = ovapiElement(
    "div", "ovapi-legend", ovapiElement("b", "", t.legend), row("22", false, t.legend_live), row("305", true, t.legend_plan), ovapiElement("div", "ovapi-types", ...types)
  );
  legend.popover = "auto"; // a click next to it closes it
  legend.setAttribute("role", "dialog");
  legend.setAttribute("aria-label", t.legend);
  const icon = ovapiElement("ha-icon", "");
  icon.setAttribute("icon", "mdi:help-circle-outline");
  const button = ovapiElement("button", "ovapi-explain", t.legend, icon);
  button.type = "button";
  button.slot = "action";
  button.popoverTargetElement = legend;
  legend.addEventListener("toggle", () => {
    const at = button.getBoundingClientRect();
    legend.style.left = `${Math.max(8, at.right - legend.offsetWidth)}px`;
    legend.style.top = `${at.bottom + 8}px`;
  });
  for (const el of [button, legend]) {
    el.addEventListener("keydown", (event) => {
      if (event.key !== "Escape" || !legend.matches(":popover-open")) return;
      event.stopPropagation(); // only the legend closes, not the whole dialog
      event.preventDefault();
      legend.hidePopover();
    });
  }
  notice.append(button, legend);
}

/* The stops that are not in the list: one row each, in the section below it. */
const OVAPI_HIDDEN_STYLE = `
  .ovapi-hidden { margin: 0; color: var(--secondary-text-color); font-size: 13px; line-height: 18px; }
  .ovapi-hidden > div { display: flex; align-items: center; gap: 10px; min-height: 36px; color: var(--primary-text-color); font-size: 14px; }
  .ovapi-hidden > div + div { border-top: 1px solid var(--divider-color); }
  .ovapi-hidden > span { display: block; padding: 4px 0; }
  .ovapi-hidden b { flex: 1; min-width: 0; font-weight: 400; }
  .ovapi-hidden small { flex: none; min-width: 44px; text-align: right; font-size: 12px; color: var(--secondary-text-color); }
  .ovapi-hidden + ha-form { display: none; }
  p[data-ovapi-replaced] { display: none; }`;
const OVAPI_HIDDEN = /^(🚌|🚋|🚇|⛴️) (.+)$/u;

function ovapiShowHidden(dialog) {
  const section = ovapiFind(dialog.shadowRoot, (el) => el.localName === "ha-form-expandable" && el.schema?.name === "hidden");
  const text = section?.shadowRoot?.querySelector("p:not([data-ovapi-replaced])");
  if (!text) return;
  const rows = text.textContent.split("\n").map((row) => {
    const found = row.trim().match(OVAPI_HIDDEN);
    if (!found) return ovapiElement("span", "", row);
    const [name, ...rest] = found[2].split(" · ");
    const mode = OVAPI_MODES[found[1]];
    return ovapiElement("div", "", ovapiIcon(mode, `ovapi-tile ovapi-${mode}`), ovapiElement("b", "", name), ...rest.map((part) => ovapiElement("small", "", part)));
  });
  text.setAttribute("data-ovapi-replaced", "");
  ovapiAddStyle(section, OVAPI_LINE_STYLE + OVAPI_HIDDEN_STYLE);
  text.after(ovapiElement("div", "ovapi-hidden", ...rows));
}

/*
 * The text above the search field is about the home address, or about what was typed before. It goes as soon as you
 * search for something else or on the map. A remark that asks to point it out on the map stays until you do.
 */
function ovapiTidyIntro(shown, screen) {
  const markdown = shown.image.getRootNode().querySelector("ha-markdown-element");
  const remark = screen.section?.schema?.expanded === true; // the map was opened for you
  const other = screen.moved || screen.typed !== screen.start || (!remark && ovapiMapIsOpen(screen.map));
  for (const text of markdown?.children || []) {
    if (text.localName === "p" && !text.querySelector("img")) text.style.display = other ? "none" : "";
  }
}

/* Compact: no title unless there is a message, a lower map, and the three numbers on one line. */
const OVAPI_SEARCH_MAP_STYLE = `
  .location-search { display: none; }
  p { margin: 0 0 8px; }
  :host > p:not(.ovapi-message) { display: none; }
  ha-locations-editor { --ha-locations-editor-map-height: 300px !important; margin: 0 0 8px; }`;
const OVAPI_NUMBERS_STYLE = `
  .root { display: grid; grid-template-columns: 2fr 1fr; gap: 8px; }
  .root > * { margin: 0 !important; min-width: 0; }
  .root > ha-form-grid { --form-grid-column-count: 2; --form-grid-min-width: 0; }`;

function ovapiTidyMap(map) {
  ovapiAddStyle(map.shadowRoot?.querySelector("ha-form"), OVAPI_NUMBERS_STYLE);
  // Home Assistant draws the map field before it is on the page: the circle then has no color, so it cannot be seen
  const editor = map.shadowRoot?.querySelector("ha-locations-editor");
  if (map.value && editor?.locations?.length && !editor.locations[0].radius_color) map.value = { ...map.value };
}

function ovapiMessage(map, text) {
  // a text of our own: Home Assistant sets the title of the field again with every update
  const ours = map.shadowRoot?.querySelector(".ovapi-message");
  if (!text) ours?.remove();
  else if (ours) ours.textContent = text;
  else map.shadowRoot?.prepend(ovapiElement("p", "ovapi-message", text));
}

/*
 * Home Assistant draws a screen in parts, and what this script adds can only follow after that. So a new screen of ours
 * stays invisible until it is complete, usually a few frames. It is never kept back for longer than OVAPI_COVER_MS.
 */
const OVAPI_COVER_MS = 800;

function ovapiSize(root) {
  let size = 0;
  for (const el of root.querySelectorAll("*")) {
    size += 1;
    if (el.shadowRoot && el.localName !== "ha-locations-editor") size += ovapiSize(el.shadowRoot); // a map keeps drawing
  }
  return size;
}

function ovapiCover(dialog, look) {
  let last;
  let covered = [];
  let until = 0;
  let size = 0;
  const uncover = () => {
    for (const el of covered) el.style.opacity = "";
    covered = [];
  };
  const frame = (now) => {
    if (!ovapiWatch || !dialog.isConnected) return uncover();
    requestAnimationFrame(frame);
    const step = dialog._step;
    const stepper = step?.description_placeholders?.stepper?.replaceAll("&amp;", "&");
    if (step !== last) {
      uncover();
      last = step;
      if (!stepper?.includes("/ovapi_bus_departures_static/")) return;
      covered = [...dialog.shadowRoot.querySelectorAll('step-flow-form, step-flow-menu, step-flow-abort, step-flow-create-entry, ha-dialog-footer')];
      for (const el of covered) el.style.opacity = "0"; // not hidden: that would take the focus away
      until = now + OVAPI_COVER_MS;
      size = 0;
      setTimeout(() => step === last && uncover(), OVAPI_COVER_MS * 2);
    }
    if (!covered.length) return;
    try {
      const src = ovapiScreen(dialog)?.image.getAttribute("src");
      if (src && stepper.includes(src)) look(); // not on what is left of the screen before
      const before = size;
      size = ovapiSize(dialog.shadowRoot);
      if ((src && stepper.includes(src) && size === before) || now > until) uncover();
    } catch (err) {
      uncover();
      console.warn("OVapi: a screen could not be completed", err);
    }
  };
  requestAnimationFrame(frame);
}

/* Looks a few times a second which screen is shown, only while a dialog with our screens is open. */
function ovapiWatchDialog(dialog) {
  if (ovapiWatch) return;
  let missed = 0;
  const look = () => {
    const shown = dialog.isConnected ? ovapiScreen(dialog) : undefined;
    const screen = shown && ovapiSearchScreen(dialog, shown);
    if (shown) {
      ovapiStyleText(shown);
      ovapiShowBack(dialog, shown);
      ovapiTidyChips(dialog.shadowRoot);
    }
    if (!screen) {
      ovapiSearch = null;
      if (screen === null) {
        ovapiShowMarker(dialog);
        ovapiShowChoices(dialog, shown);
        ovapiTidyPersons(dialog);
        ovapiTidyEdit(dialog, shown);
      }
    } else if (ovapiSearch?.map !== screen.map) {
      ovapiSearch = { ...screen, turn: 0, timer: 0 };
      ovapiSearch.section = ovapiFind(dialog.shadowRoot, (el) => el.localName === "ha-form-expandable" && el.schema?.name === "map");
      ovapiSearch.start = ovapiSearch.typed = ovapiSearch.asked = screen.field.data || screen.field.value || ""; // the map starts at this place
      ovapiAddStyle(screen.map, OVAPI_SEARCH_MAP_STYLE);
    }
    if (screen) {
      ovapiTidyMap(screen.map);
      ovapiTidyIntro(shown, ovapiSearch);
    }
    return screen !== undefined;
  };
  ovapiWatch = setInterval(() => {
    const open = dialog.isConnected && dialog._params; // also during a long download, which has no picture of ours
    const ours = open && [open.domain, open.startFlowHandler, dialog._step?.handler].includes("ovapi_bus_departures");
    missed = look() || ours ? 0 : missed + 1;
    if (missed <= 50 && dialog.isConnected) return;
    clearInterval(ovapiWatch);
    ovapiWatch = 0;
    ovapiSearch = null;
  }, 200);
  look();
  ovapiCover(dialog, look);
}

/* Be there from the first screen on: the dialog is added to the page just after Home Assistant asks for it. */
function ovapiDialogOpens(tries = 300) {
  const dialog = document.querySelector("home-assistant")?.shadowRoot?.querySelector("dialog-data-entry-flow");
  if (dialog?.shadowRoot && dialog._params) ovapiWatchDialog(dialog);
  else if (tries) requestAnimationFrame(() => ovapiDialogOpens(tries - 1));
}

function ovapiSetField(el, value) {
  const event = new CustomEvent("value-changed", { detail: { value }, bubbles: true, composed: true });
  ovapiOwnEvents.add(event);
  el.dispatchEvent(event);
}

function ovapiMapIsOpen(map) {
  return map.getClientRects().length > 0 && map.getBoundingClientRect().height > 0;
}

async function ovapiFollow(screen, place) {
  clearTimeout(screen.timer);
  const turn = ++screen.turn;
  const query = screen.typed;
  if (!place) screen.asked = query;
  let answer;
  try {
    const hass = document.querySelector("home-assistant")?.hass;
    answer = await hass.callApi("POST", `ovapi_bus_departures/flow/${screen.flow}/follow`, { query, ...place });
  } catch (err) {
    if (err?.status_code !== 404) console.warn("OVapi: the map could not follow the search field", err);
    return;
  }
  if (turn !== screen.turn || screen !== ovapiSearch) return; // something newer was typed or chosen
  if (place) {
    screen.moved = true;
    screen.typed = screen.asked = answer.query;
    ovapiSetField(screen.field, answer.query);
    ovapiMessage(screen.map, "");
    return;
  }
  if (answer.latitude !== undefined) {
    ovapiSetField(screen.map, { ...screen.map.value, latitude: answer.latitude, longitude: answer.longitude });
    await new Promise((done) => setTimeout(done, 100)); // the form draws the map field again
    if (turn !== screen.turn) return;
    screen.map.shadowRoot?.querySelector("ha-locations-editor")?.fitMarker?.("location");
  }
  ovapiMessage(screen.map, answer.message);
}

function ovapiSearchChanged(event) {
  const screen = ovapiSearch;
  const from = event.composedPath()[0];
  if (!screen || ovapiOwnEvents.has(event)) return;
  if (from === screen.field) {
    screen.typed = event.detail.value || "";
    screen.turn += 1; // an answer that is still on its way is about something else
    clearTimeout(screen.timer);
    if (ovapiMapIsOpen(screen.map)) screen.timer = setTimeout(() => ovapiFollow(screen), OVAPI_TYPING_MS);
  } else if (from === screen.map) {
    const { latitude, longitude } = event.detail.value || {};
    const before = screen.map.value || {};
    if (latitude === undefined || (latitude === before.latitude && longitude === before.longitude)) return; // the circle
    ovapiFollow(screen, { latitude, longitude });
  }
}

/* The map was folded open after typing something: go there. */
function ovapiMapOpened() {
  const screen = ovapiSearch;
  if (!screen) return;
  setTimeout(() => {
    if (screen === ovapiSearch && screen.asked !== screen.typed && ovapiMapIsOpen(screen.map)) ovapiFollow(screen);
  }, 400);
}

if (!customElements.get("ovapi-departure-board")) {
  document.addEventListener("show-dialog", (event) => {
    if (event.detail?.dialogTag === "dialog-data-entry-flow") ovapiDialogOpens();
  });
  ovapiDialogOpens(1); // it may be open already
  for (const kind of ["click", "focusin", "expanded-changed"]) {
    document.addEventListener(kind, (event) => {
      const dialog = event.composedPath().find((el) => el.localName === "dialog-data-entry-flow");
      if (dialog) ovapiWatchDialog(dialog);
      if (dialog && kind === "expanded-changed") ovapiMapOpened();
    });
  }
  document.addEventListener("value-changed", ovapiSearchChanged, true); // before the form changes its values
  document.addEventListener("click", (event) => {
    const clicked = ovapiClickedStep(event);
    if (clicked) ovapiGoBack(clicked);
  });
  document.addEventListener("pointermove", (event) => {
    if (!(event.composedPath()[0] instanceof HTMLImageElement)) return;
    const over = ovapiClickedStep(event);
    const image = event.composedPath()[0];
    if (!over && !image.dataset.ovapi) return;
    image.dataset.ovapi = "1";
    image.style.cursor = over ? "pointer" : "";
    image.title = over ? ovapiTexts().back : "";
  });
  customElements.define("ovapi-departure-board", OvapiDepartureBoard);
  customElements.define("ovapi-departure-board-editor", OvapiDepartureBoardEditor);
  const texts = ovapiTexts();
  window.customCards = window.customCards || [];
  window.customCards.push({
    type: "ovapi-departure-board",
    name: texts.name,
    description: texts.description,
    preview: true,
    documentationURL: "https://github.com/GruttePier013/OVapi-stops-and-timetables#departure-board-card",
  });
  console.info(`%c OVAPI-DEPARTURE-BOARD %c ${OVAPI_CARD_VERSION} `, "background:#1565c0;color:#fff", "");
}
