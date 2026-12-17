/*
 * OVapi departure board: a Lovelace card for the "Departures" sensor of the OVapi bus departures integration.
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
const OVAPI_CARD_VERSION = "1.2.0";

const OVAPI_TEXTS = {
  en: {
    now: "now",
    min: "min",
    cancelled: "Cancelled",
    timetable: "Timetable only: no live vehicle",
    live: "Live: the vehicle is on its way",
    accessible: "Wheelchair accessible",
    none: "No departures",
    stale: "Data is out of date: refresh to see departures",
    updated: "updated {age}",
    just_now: "just now",
    minutes_ago: "{n} min ago",
    hours_ago: "{n} h ago",
    refresh: "Refresh",
    not_departures: "Choose the Departures sensor of a stop",
    late: "+{n}",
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
    timetable: "Alleen dienstregeling: geen live voertuig",
    live: "Live: het voertuig is onderweg",
    accessible: "Rolstoeltoegankelijk",
    none: "Geen vertrekken",
    stale: "Gegevens verouderd: vernieuw om vertrekken te zien",
    updated: "bijgewerkt {age}",
    just_now: "zojuist",
    minutes_ago: "{n} min geleden",
    hours_ago: "{n} uur geleden",
    refresh: "Vernieuwen",
    not_departures: "Kies de sensor Vertrekken van een halte",
    late: "+{n}",
    name: "OVapi-vertrekbord",
    description: "Eerstvolgende vertrekken van een halte, met vertraging, live voertuigen en vervallen ritten.",
    entity: "Sensor Vertrekken van de halte",
    title: "Titel (leeg = naam van de halte)",
    max: "Regels",
    show_cancelled: "Vervallen ritten tonen",
    show_accessibility: "Rolstoeltoegankelijkheid tonen",
    show_refresh: "Knop Vernieuwen",
  },
};

const OVAPI_ICONS = { bus: "mdi:bus", tram: "mdi:tram", metro: "mdi:subway-variant", boat: "mdi:ferry" };

function ovapiTexts(hass) {
  const lang = ((hass && (hass.locale?.language || hass.language)) || "en").toLowerCase();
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
    if (!config || !config.entity) throw new Error("entity is required");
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

  _row(d, now, t) {
    const icon = OVAPI_ICONS[d.transport_type] || "mdi:bus";
    const minutes = Math.round((d.exp * 1000 - now) / 60000);
    const when = d.cancelled ? "" : minutes <= 0 ? t.now : `${minutes} ${t.min}`;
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
      <div class="row${d.cancelled ? " is-cancelled" : ""}">
        <div class="line"><ha-icon icon="${icon}"></ha-icon><span>${ovapiEscape(d.line)}</span></div>
        <div class="dest">
          <div class="dest-name">${ovapiEscape(d.destination)}${access}</div>
          ${reason}
        </div>
        <div class="when">
          <div class="big">${status}${ovapiEscape(when)}</div>
          <div class="small">${ovapiEscape(d.time)}${delay}</div>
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
    const name = this._config.title || String(attrs.friendly_name || "").replace(/\s+(Departures|Vertrekken)$/i, "");
    let body;
    if (!valid) {
      body = `<div class="empty">${ovapiEscape(t.not_departures)}</div>`;
    } else {
      const stale = attrs.stale === true; // same as the sensor's "Refresh data" state
      const rows = stale ? [] : this._rows(attrs, now);
      const messages = (attrs.messages || []).map((m) => `<div class="message">${ovapiEscape(m)}</div>`).join("");
      body = messages + (rows.length ? rows.map((d) => this._row(d, now, t)).join("") : `<div class="empty">${ovapiEscape(stale ? t.stale : t.none)}</div>`);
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
        .is-cancelled .line { background: var(--disabled-color, #9e9e9e); }
        .is-cancelled .dest-name, .is-cancelled .small { text-decoration: line-through; color: var(--secondary-text-color); }
        .tag.cancelled { font-size: 0.8em; color: var(--error-color); font-weight: 600; }
        .message { font-size: 0.85em; padding: 6px 8px; margin: 4px 0; border-radius: 6px;
                   background: rgba(var(--rgb-warning-color, 255, 166, 0), 0.15); color: var(--primary-text-color); }
        .empty { padding: 12px 0; color: var(--secondary-text-color); }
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

if (!customElements.get("ovapi-departure-board")) {
  customElements.define("ovapi-departure-board", OvapiDepartureBoard);
  customElements.define("ovapi-departure-board-editor", OvapiDepartureBoardEditor);
  const texts = ovapiTexts(document.querySelector("home-assistant")?.hass);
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
