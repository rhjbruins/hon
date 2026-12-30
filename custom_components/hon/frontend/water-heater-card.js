/**
 * Dashboard card with a drawing of a heat pump water heater.
 *
 * Shows the "water_heater" entity of this integration. The hot water is drawn on
 * top of the cold water, as it is in the tank, and takes up the part that is left.
 */
const CARD = "hon-water-heater-card";

const TEXTS = {
  en: {
    card: "hOn water heater",
    description: "A drawing of the tank with its temperature and the hot water left",
    entity: "Water heater",
    name: "Name",
    water: "Hot water",
    litres: "about {left} of {total}\u00a0L",
    target: "Target",
    mode: "Mode",
    heating: "Heating",
    heat_pump: "Heat pump",
    electric: "Electric",
    both: "Heat pump and electric",
    idle: "Not heating",
    unavailable: "Unavailable",
    missing: "Entity not found",
  },
  nl: {
    card: "hOn-boiler",
    description: "Een tekening van de boiler met de temperatuur en het resterende warme water",
    entity: "Boiler",
    name: "Naam",
    water: "Warm water",
    litres: "circa {left} van {total}\u00a0L",
    target: "Ingesteld",
    mode: "Stand",
    heating: "Verwarming",
    heat_pump: "Warmtepomp",
    electric: "Elektrisch",
    both: "Warmtepomp en elektrisch",
    idle: "Verwarmt niet",
    unavailable: "Niet beschikbaar",
    missing: "Entiteit niet gevonden",
  },
};

const texts = (hass) => {
  const language = hass?.locale?.language || hass?.language || navigator.language;
  return TEXTS[language.split("-")[0]] || TEXTS.en;
};

// The water in the drawing
const TOP = 104;
const HEIGHT = 224;
const COLD = [43, 108, 176];
// Water temperature in °C -> color. All dark enough for the white text on top.
const COLORS = [
  [25, COLD],
  [38, [168, 88, 24]],
  [50, [188, 66, 28]],
  [65, [176, 36, 36]],
];

function waterColor(celsius) {
  if (celsius === null) return "rgb(188, 66, 28)";
  let [low, from] = COLORS[0];
  for (const [high, to] of COLORS) {
    if (celsius <= high) {
      const part = high === low ? 0 : Math.max(0, (celsius - low) / (high - low));
      return `rgb(${from.map((c, i) => Math.round(c + (to[i] - c) * part)).join(", ")})`;
    }
    [low, from] = [high, to];
  }
  return `rgb(${from.join(", ")})`;
}

const TEMPLATE = `
<style>
  :host { display: block; height: 100%; }
  ha-card {
    height: 100%; box-sizing: border-box; padding: 16px; cursor: pointer;
    container-type: inline-size; color: var(--primary-text-color);
  }
  ha-card:focus-visible { outline: 2px solid var(--primary-color); }
  h2 { margin: 0 0 12px; font-size: 16px; font-weight: 500; line-height: 24px; overflow-wrap: anywhere; }
  .content { display: flex; align-items: center; gap: 24px; }
  svg { flex: 0 1 180px; width: 180px; min-width: 120px; }
  dl { flex: 1; min-width: 0; margin: 0; }
  dt { font-size: 12px; line-height: 16px; color: var(--secondary-text-color); }
  dd { margin: 0 0 12px; font-size: 16px; line-height: 22px; overflow-wrap: anywhere; }
  dl > div:last-child dd { margin-bottom: 0; }
  @container (max-width: 279px) {
    .content { flex-direction: column; align-items: stretch; gap: 16px; }
    svg { align-self: center; flex: none; width: 150px; }
  }
  [hidden] { display: none; }
  .body { fill: var(--secondary-background-color, #eee); stroke: var(--secondary-text-color, #777); stroke-width: 2; }
  .line { fill: none; stroke: var(--secondary-text-color, #777); stroke-width: 2; stroke-linecap: round; }
  .cold { fill: rgb(${COLD.join(", ")}); }
  .cold-pipe { stroke: rgb(${COLD.join(", ")}); }
  .hot-pipe { stroke: rgb(188, 66, 28); }
  .pipe { fill: none; stroke-width: 8; }
  .hot { transition: fill 1s; }
  .fan { fill: var(--secondary-text-color, #777); transform-origin: 100px 50px; }
  .element { fill: none; stroke: #ffd54f; stroke-width: 5; stroke-linecap: round; stroke-linejoin: round; }
  text { fill: #fff; text-anchor: middle; font-family: inherit; }
  .temperature { font-size: 44px; font-weight: 500; }
  .level { font-size: 26px; }
  .running .fan { fill: var(--primary-color); animation: spin 3s linear infinite; }
  .off .water { filter: saturate(0.35); }
  .unavailable .water { filter: grayscale(1); }
  @keyframes spin { to { transform: rotate(360deg); } }
  @media (prefers-reduced-motion: reduce) { .running .fan { animation: none; } }
</style>
<ha-card tabindex="0" role="button">
  <h2></h2>
  <div class="content">
    <svg viewBox="16 4 180 352" aria-hidden="true">
      <clipPath id="tank"><rect x="42" y="${TOP}" width="116" height="${HEIGHT}" rx="12"/></clipPath>
      <path class="pipe hot-pipe" d="M168 124h26"/>
      <path class="pipe cold-pipe" d="M168 308h26"/>
      <path class="line" d="M52 342v10M148 342v10"/>
      <rect class="body" x="30" y="90" width="140" height="252" rx="16"/>
      <rect class="body" x="30" y="8" width="140" height="84" rx="16"/>
      <circle class="line" cx="100" cy="50" r="32"/>
      <g class="fan">
        <circle cx="100" cy="50" r="5"/>
        <path id="blade" d="M100 46C90 38 90 26 101 23C109 28 108 39 100 46Z"/>
        <use href="#blade" transform="rotate(120 100 50)"/>
        <use href="#blade" transform="rotate(240 100 50)"/>
      </g>
      <path class="line" d="M46 40v20M154 40v20"/>
      <g class="water" clip-path="url(#tank)">
        <rect class="cold" x="42" y="${TOP}" width="116" height="${HEIGHT}"/>
        <path class="hot"/>
        <path class="element" d="M60 306h12l8-12 12 24 12-24 12 24 8-12h16"/>
      </g>
      <text class="temperature" x="100" y="208"></text>
      <text class="level" x="100" y="244"></text>
    </svg>
    <dl>
      <div data-row="water"><dt></dt><dd></dd></div>
      <div data-row="target"><dt></dt><dd></dd></div>
      <div data-row="mode"><dt></dt><dd></dd></div>
      <div data-row="heating"><dt></dt><dd></dd></div>
    </dl>
  </div>
</ha-card>`;

const number = (value) => (typeof value === "number" ? value : null);

class HonWaterHeaterCard extends HTMLElement {
  setConfig(config) {
    if (!config.entity?.startsWith("water_heater.")) {
      throw new Error("Choose a water_heater entity");
    }
    this._config = config;
    if (!this.shadowRoot) {
      this.attachShadow({ mode: "open" }).innerHTML = TEMPLATE;
      const card = this._find("ha-card");
      card.addEventListener("click", () => this._moreInfo());
      card.addEventListener("keydown", (event) => {
        if (event.key !== "Enter" && event.key !== " ") return;
        event.preventDefault();
        this._moreInfo();
      });
    }
    this._drawn = undefined;
    if (this._hass) this.hass = this._hass;
  }

  set hass(hass) {
    this._hass = hass;
    const state = hass.states[this._config.entity];
    const language = hass.locale?.language;
    // Every change in Home Assistant ends up here, also those of other entities
    if (this._drawn && this._drawn[0] === state && this._drawn[1] === language) return;
    this._drawn = [state, language];
    this._draw(hass, state);
  }

  _find(selector) {
    return this.shadowRoot.querySelector(selector);
  }

  _moreInfo() {
    this.dispatchEvent(
      new CustomEvent("hass-more-info", {
        bubbles: true,
        composed: true,
        detail: { entityId: this._config.entity },
      }),
    );
  }

  _row(name, label, value) {
    const row = this._find(`[data-row="${name}"]`);
    row.hidden = value === null;
    row.querySelector("dt").textContent = label;
    row.querySelector("dd").textContent = value ?? "";
  }

  _draw(hass, state) {
    const t = texts(hass);
    const attributes = state?.attributes ?? {};
    const available = state !== undefined && state.state !== "unavailable";
    const temperature = available ? number(attributes.current_temperature) : null;
    const target = available ? number(attributes.temperature) : null;
    const level = available ? number(attributes.hot_water_level) : null;
    const volume = available ? number(attributes.tank_volume) : null;
    const heatPump = available && attributes.heat_pump_heating === true;
    const electric = available && attributes.electric_heating === true;
    const unit = hass.config.unit_system.temperature;
    const degrees = (value) => `${Math.round(value)} ${unit}`;
    const name = this._config.name || attributes.friendly_name || this._config.entity;

    this._find("h2").textContent = name;
    this._find(".temperature").textContent =
      temperature === null ? "–" : `${Math.round(temperature)}°`;
    this._find(".level").textContent = level === null ? "" : `${level}%`;

    // Without a level the whole tank gets the color of its temperature
    const share = Math.min(100, Math.max(0, level ?? 100)) / 100;
    const edge = TOP + HEIGHT * share;
    const wave = share === 0 || share === 1 ? 0 : 5;
    const hot = this._find(".hot");
    hot.setAttribute(
      "d",
      `M42 ${TOP}H158V${edge}q-14.5 ${wave} -29 0t-29 0t-29 0t-29 0Z`,
    );
    const celsius =
      temperature !== null && unit === "°F" ? ((temperature - 32) * 5) / 9 : temperature;
    hot.style.fill = waterColor(celsius);

    this._find(".element").style.display = electric ? "" : "none";
    const svg = this._find("svg");
    svg.classList.toggle("running", heatPump);
    svg.classList.toggle("off", state?.state === "off");
    svg.classList.toggle("unavailable", !available);

    let water = null;
    if (level !== null && volume !== null) {
      // The heater reports the level in twelfths, so the litres are rounded
      const left = Math.min(volume, Math.round((volume * level) / 1000) * 10);
      water = t.litres.replace("{left}", left).replace("{total}", volume);
    } else if (level !== null) {
      water = `${level}%`;
    }
    this._row("water", t.water, water);
    this._row("target", t.target, target === null ? null : degrees(target));
    let mode = state === undefined ? t.missing : t.unavailable;
    if (available) mode = hass.formatEntityState?.(state) ?? state.state;
    this._row("mode", t.mode, mode);
    let heating = t.idle;
    if (heatPump && electric) heating = t.both;
    else if (heatPump) heating = t.heat_pump;
    else if (electric) heating = t.electric;
    this._row("heating", t.heating, available ? heating : null);

    const label = [name];
    if (temperature !== null) label.push(degrees(temperature));
    if (level !== null) label.push(`${t.water} ${level}%`);
    label.push(mode);
    this._find("ha-card").setAttribute("aria-label", label.join(", "));
  }

  getCardSize() {
    return 7;
  }

  getGridOptions() {
    return { columns: 12, min_columns: 6 };
  }

  static getStubConfig(hass) {
    const entity = Object.keys(hass.states).find((id) => isHonHeater(hass, id));
    return { entity: entity ?? "" };
  }

  static getConfigForm() {
    return {
      schema: [
        {
          name: "entity",
          required: true,
          selector: { entity: { filter: { domain: "water_heater", integration: "hon" } } },
        },
        { name: "name", selector: { text: {} } },
      ],
      computeLabel: (field) => texts(document.querySelector("home-assistant")?.hass)[field.name],
    };
  }
}

const isHonHeater = (hass, id) =>
  id.startsWith("water_heater.") && hass.entities?.[id]?.platform === "hon";

if (!customElements.get(CARD)) {
  customElements.define(CARD, HonWaterHeaterCard);
  const t = texts(null);
  window.customCards = window.customCards || [];
  window.customCards.push({
    type: CARD,
    name: t.card,
    description: t.description,
    preview: true,
    getEntitySuggestion: (hass, id) =>
      isHonHeater(hass, id) ? { config: { type: `custom:${CARD}`, entity: id } } : null,
  });
}
