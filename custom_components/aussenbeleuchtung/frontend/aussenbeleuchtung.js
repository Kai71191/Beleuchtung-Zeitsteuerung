/* Beleuchtung Zeitsteuerung als Seitenleisten-Ansicht und Dashboard-Karte. */

/* Home Assistant ersetzt beim Start customElements und HTMLElement. Was vorher
   angemeldet wurde, kennt das Dashboard nicht ("Konfigurationsfehler"). */
await Promise.race([
  customElements.whenDefined("home-assistant"),
  new Promise((resolve) => setTimeout(resolve, 15000)),
]);

(() => {
  if (customElements.get("aussenbeleuchtung-card")) return;

  const DOMAIN = "aussenbeleuchtung";
  const SAVE_DELAY = 600;
  const SLOTS = {
    morning: { name: "Morgens", icon: "mdi:weather-sunset-up" },
    evening: { name: "Abends", icon: "mdi:weather-night" },
  };
  const TYPES = { time: "Uhrzeit", sunrise: "Sonnenaufgang", sunset: "Sonnenuntergang" };
  const MODES = { shared: "Gemeinsam", own: "Eigene Zeiten", off: "Aus" };
  const TABS = {
    aussen: { name: "Lampen Zeit", icon: "mdi:outdoor-lamp" },
    saison: { name: "Saison", icon: "mdi:string-lights" },
    times: { name: "Zeitsteuerung", icon: "mdi:calendar-clock" },
    motion: { name: "Bewegung", icon: "mdi:motion-sensor" },
  };
  const AREAS = {
    alle: { label: "Alles", show: ["aussen", "saison", "motion"] },
    aussen_bewegung: { label: "Lampen Zeit und Bewegung", show: ["aussen", "motion"] },
    beide: { label: "Lampen Zeit und Saison", show: ["aussen", "saison"] },
    aussen: { label: "Nur Lampen Zeit", show: ["aussen"] },
    saison: { label: "Nur Saisonbeleuchtung", show: ["saison"] },
    bewegung: { label: "Nur Bewegungsmelder", show: ["motion"] },
  };
  const WIDE = 820;
  const DAY = {
    early: { name: "Früh", color: "#efb07e" },
    noon: { name: "Mittag", color: "#9fd0ee" },
    evening: { name: "Abend", color: "#dd8a5c" },
    night: { name: "Nacht", color: "#4a5d8c" },
  };
  const LEVELS = {
    very_low: "Sehr niedrig", low: "Niedrig", medium: "Mittel", high: "Hoch",
    very_high: "Sehr hoch", max: "Maximal",
  };
  const MONTHS = ["Januar", "Februar", "März", "April", "Mai", "Juni", "Juli",
    "August", "September", "Oktober", "November", "Dezember"];
  const DAYS = [31, 29, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31];
  const two = (n) => String(n).padStart(2, "0");
  const dayText = (md) => `${Number(md.slice(3))}. ${MONTHS[Number(md.slice(0, 2)) - 1]}`;
  const WEEK = ["Mo", "Di", "Mi", "Do", "Fr", "Sa", "So"];
  /* [0,1,2,3,4,6] wird "Mo–Fr, So" */
  const weekText = (days) => {
    const runs = [];
    for (const d of [...days].sort((x, y) => x - y)) {
      const last = runs[runs.length - 1];
      if (last && last[1] === d - 1) last[1] = d;
      else runs.push([d, d]);
    }
    return runs
      .map(([a, b]) => (a === b ? WEEK[a] : b - a === 1 ? `${WEEK[a]}, ${WEEK[b]}` : `${WEEK[a]}–${WEEK[b]}`))
      .join(", ");
  };
  const CAN_FADE = 32; // LightEntityFeature.TRANSITION
  const BLOCK_TEXT = { person: ["Zuhause", "Abwesend"], media_player: ["Spielt", "Spielt nicht"] };
  const minutes = (text) => Number(text.slice(0, 2)) * 60 + Number(text.slice(3, 5));
  /* Lux-Regler: logarithmisch von 1 bis 10000, auf gut lesbare Werte gerundet */
  const luxOf = (pos) => {
    const lux = 10 ** (pos / 25);
    const step = lux < 100 ? 1 : lux < 1000 ? 10 : 100;
    return Math.max(1, Math.round(lux / step) * step);
  };
  const posOf = (lux) => clamp(Math.round(Math.log10(Math.max(1, lux)) * 25), 0, 100);

  const COLORS = ["#ff2a1a", "#ff7a00", "#ffc107", "#22c93d", "#00c2c7", "#2453ff", "#8a2be2", "#ff3fa4"];
  const COLOR_MODES = ["hs", "xy", "rgb", "rgbw", "rgbww"];
  const WHITES = [[1000, 255, 110, 20], [2000, 255, 154, 60], [2700, 255, 191, 115],
    [4000, 255, 226, 192], [5000, 255, 241, 226], [6500, 240, 244, 255], [12000, 200, 219, 255]];

  const hex = (rgb) => `#${rgb.map((v) => v.toString(16).padStart(2, "0")).join("")}`;
  const rgbOf = (text) => [1, 3, 5].map((i) => parseInt(text.slice(i, i + 2), 16));
  function white(kelvin) {
    const i = Math.max(1, WHITES.findIndex((w) => w[0] >= kelvin));
    const [a, b] = [WHITES[i - 1], WHITES[i]];
    const part = (kelvin - a[0]) / (b[0] - a[0]);
    return `rgb(${[1, 2, 3].map((n) => Math.round(a[n] + (b[n] - a[n]) * part)).join(",")})`;
  }

  const esc = (value) =>
    String(value ?? "").replace(
      /[&<>"']/g,
      (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]
    );
  const clamp = (value, min, max) => Math.min(max, Math.max(min, value));
  const clone = (value) => JSON.parse(JSON.stringify(value));

  /* Gleicht vorhandenes DOM an neues Markup an, statt es zu ersetzen.
     So bleiben Fokus, offene Auswahllisten und laufende Klicks erhalten. */
  function morph(from, to, active) {
    const a = [...from.childNodes];
    const b = [...to.childNodes];
    b.forEach((next, i) => {
      const cur = a[i];
      if (!cur) return from.appendChild(next);
      if (
        cur.nodeType !== next.nodeType ||
        cur.nodeName !== next.nodeName ||
        (cur.dataset?.key || "") !== (next.dataset?.key || "")
      ) {
        return cur.replaceWith(next);
      }
      if (cur.nodeType !== Node.ELEMENT_NODE) {
        if (cur.data !== next.data) cur.data = next.data;
        return undefined;
      }
      for (const { name } of [...cur.attributes]) {
        if (!next.hasAttribute(name)) cur.removeAttribute(name);
      }
      for (const { name, value } of [...next.attributes]) {
        if (cur.getAttribute(name) !== value) cur.setAttribute(name, value);
      }
      if (cur.nodeName !== "HA-ICON" && cur.nodeName !== "HA-MENU-BUTTON") {
        morph(cur, next, active);
      }
      if (cur !== active) {
        if (cur.nodeName === "INPUT") cur.value = next.getAttribute("value") ?? "";
        if (cur.nodeName === "SELECT") {
          cur.value = next.querySelector("[selected]")?.value ?? "";
        }
      }
      return undefined;
    });
    a.slice(b.length).forEach((node) => node.remove());
  }

  const STYLE = `
    :host { display:block; container-type:inline-size;
      --lit:#f2a31b; --lit-text:#8a5600; --night:#2b3a5c; --day:#bcd9ec; --dawn:#e8b48a;
      --muted:var(--secondary-text-color,#727272);
      --line:var(--divider-color,rgba(0,0,0,.12));
      --soft:var(--secondary-background-color,#f1f1f1);
      --accent:var(--primary-color,#03a9f4);
      color:var(--primary-text-color,#212121); }
    :host([dark]) { --lit-text:#ffc65c; --night:#1c2842; --day:#5f86a3; --dawn:#a8765a; }
    * { box-sizing:border-box; }
    button,input,select { font:inherit; color:inherit; }
    button { background:none; border:0; padding:0; cursor:pointer; text-align:inherit;
      -webkit-tap-highlight-color:transparent; }
    :focus-visible { outline:2px solid var(--accent); outline-offset:2px; }
    .wrap { display:grid; gap:16px; align-items:start; }
    .tabs { display:flex; gap:4px; padding:4px; border-radius:12px; background:var(--soft); }
    .tabs button { flex:1 1 auto; min-width:0; min-height:44px; border-radius:9px; display:flex; gap:6px;
      align-items:center; justify-content:center; font-weight:500; color:var(--muted); }
    .tabs button[aria-selected=true] { background:var(--card-background-color,#fff);
      color:var(--primary-text-color); box-shadow:0 1px 2px rgba(0,0,0,.16); }
    .card { background:var(--ha-card-background,var(--card-background-color,#fff));
      border-radius:var(--ha-card-border-radius,12px); padding:16px;
      border:var(--ha-card-border-width,1px) solid var(--ha-card-border-color,var(--line));
      box-shadow:var(--ha-card-box-shadow,none); }
    .error { color:var(--error-color,#db4437); font-size:14px; margin:0 0 12px; }
    .empty { color:var(--muted); line-height:1.5; margin:0; }

    .head { display:flex; justify-content:space-between; align-items:flex-start; gap:12px; }
    .head > div:first-child { min-width:0; }
    h2 { font-size:19px; line-height:1.3; font-weight:600; margin:0; overflow-wrap:anywhere; }
    .sub { color:var(--muted); font-size:14px; line-height:1.4; margin-top:3px; }
    .seg { display:flex; padding:3px; border-radius:10px; background:var(--soft); flex:none; }
    .seg button { min-height:40px; padding:0 12px; border-radius:8px; font-size:14px;
      font-weight:500; color:var(--muted); white-space:nowrap; text-align:center; }
    .seg button[aria-pressed=true] { background:var(--card-background-color,#fff);
      color:var(--primary-text-color); box-shadow:0 1px 2px rgba(0,0,0,.18); }
    :host([dark]) .seg button[aria-pressed=true], :host([dark]) .tabs button[aria-selected=true] {
      background:#50555c; color:#fff; }
    .seg.full button { flex:1; padding:0 6px; }

    .bar { position:relative; height:10px; border-radius:5px; overflow:hidden; }
    .bar.big { height:22px; border-radius:7px; }
    .bar i { position:absolute; top:0; bottom:0; background:var(--lit);
      box-shadow:0 0 0 1px rgba(0,0,0,.25); min-width:2px; }
    .bar i.blocked { background:repeating-linear-gradient(135deg,var(--lit) 0 2px,transparent 2px 6px); }
    .bar b { position:absolute; top:0; bottom:0; width:2px; margin-left:-1px;
      background:#fff; box-shadow:0 0 0 1px rgba(0,0,0,.55); }
    .bar.idle { opacity:.4; }
    .ticks { display:flex; justify-content:space-between; color:var(--muted);
      font-size:12px; margin-top:4px; font-variant-numeric:tabular-nums; }

    .block { margin-top:18px; }
    .fold { width:100%; display:flex; align-items:center; gap:10px; min-height:44px; }
    .fold strong { flex:1; font-weight:600; font-size:15px; }
    .more { margin-top:8px; padding-top:8px; border-top:1px solid var(--line); }
    .fold strong small { display:block; font-weight:400; font-size:14px; line-height:1.4; color:var(--muted); margin-top:2px; }
    .fold .hint { color:var(--accent); font-size:14px; font-weight:500; }
    .summary { display:grid; grid-template-columns:1fr 1fr; gap:8px; margin-top:12px; }
    .summary div { min-width:0; }
    .summary span { display:block; color:var(--muted); font-size:13px; }
    .summary em { font-style:normal; font-size:16px; font-weight:500;
      font-variant-numeric:tabular-nums; }
    .summary em.none { color:var(--muted); font-weight:400; }

    .slots { display:grid; gap:18px; margin-top:12px; }
    .slot-head { display:flex; align-items:center; gap:10px; min-height:44px; }
    .slot-head strong { flex:1; font-weight:600; font-size:15px; }
    .slot-head ha-icon { color:var(--muted); --mdc-icon-size:22px; }
    .point { display:grid; grid-template-columns:28px minmax(0,1fr) 124px; gap:4px 8px;
      align-items:center; margin-top:8px; }
    .point > label { color:var(--muted); font-size:14px; }
    .point small { grid-column:2 / -1; color:var(--muted); font-size:13px; line-height:1.35; }
    select, input { width:100%; min-height:44px; border-radius:9px; border:1px solid var(--line);
      background:var(--soft); padding:0 10px; min-width:0; }
    select { -webkit-appearance:none; appearance:none; padding-right:24px; text-overflow:ellipsis;
      background-image:linear-gradient(45deg,transparent 50%,currentColor 50%),linear-gradient(-45deg,transparent 50%,currentColor 50%);
      background-size:5px 5px; background-position:calc(100% - 14px) 50%,calc(100% - 9px) 50%; background-repeat:no-repeat; }
    select option { background:var(--card-background-color,#fff); }
    input[type=time] { text-align:center; -webkit-appearance:none; appearance:none; }
    .step { display:grid; grid-template-columns:40px minmax(0,1fr) 40px; border:1px solid var(--line);
      border-radius:9px; background:var(--soft); overflow:hidden; }
    .step button { min-height:42px; display:grid; place-items:center; }
    .step ha-icon { --mdc-icon-size:18px; }
    .step input { border:0; background:none; border-radius:0; padding:0; text-align:center;
      min-height:42px; -moz-appearance:textfield; font-variant-numeric:tabular-nums; }
    .step input::-webkit-inner-spin-button { display:none; }
    .step :focus-visible { outline-offset:-2px; }
    .note { font-size:13px; line-height:1.4; color:var(--lit-text); margin:8px 0 0; }

    .soc { display:grid; grid-template-columns:minmax(0,1fr) auto; gap:10px 12px;
      align-items:center; margin-top:8px; padding-top:14px; border-top:1px solid var(--line); }
    .soc .txt { font-size:15px; font-weight:500; line-height:1.35; }
    .soc .txt span { display:block; font-weight:400; font-size:14px; color:var(--muted); margin-top:2px; }
    .soc .limit { grid-column:1 / -1; display:flex; align-items:center; gap:12px;
      justify-content:space-between; font-size:14px; color:var(--muted); }
    .soc .step { width:124px; color:var(--primary-text-color); }

    .list { margin:18px -16px -16px; border-top:1px solid var(--line); }
    .row { padding:12px 16px 14px; border-bottom:1px solid var(--line); }
    .row:last-child { border-bottom:0; }
    .line { display:flex; align-items:center; gap:12px; }
    .open { flex:1; min-width:0; display:flex; align-items:center; gap:12px; min-height:44px; }
    .open > ha-icon { flex:none; color:var(--muted); }
    .on .open > ha-icon { color:var(--lit); }
    .name { min-width:0; }
    .name b { display:block; font-weight:500; font-size:16px; line-height:1.3; overflow-wrap:anywhere; }
    .name span { display:block; color:var(--muted); font-size:14px; line-height:1.35; }
    .name .own { color:var(--accent); }
    .row > .bar { margin-top:10px; }
    .detail { margin-top:14px; display:grid; gap:14px; }
    .all { display:flex; align-items:center; gap:12px; margin-top:14px; padding:8px 0 8px 12px;
      border-radius:12px; background:var(--soft); }
    .all > ha-icon { flex:none; color:var(--muted); }
    .all.on > ha-icon { color:var(--lit); }
    .all .txt { flex:1; min-width:0; font-size:16px; font-weight:600; line-height:1.3; }
    .all .txt span { display:block; font-size:14px; font-weight:400; color:var(--muted); }
    .all .sw { margin-right:8px; }
    .light { display:grid; gap:12px; }
    .light h3 { font-size:15px; font-weight:600; margin:0; }
    .light .lrow { display:flex; align-items:center; gap:12px; min-height:44px; }
    .light .lrow span { flex:1; font-size:15px; }
    .light .lrow output { font-weight:500; font-variant-numeric:tabular-nums; }
    input[type=range] { -webkit-appearance:none; appearance:none; border:0; padding:0;
      background:none; min-height:44px; display:block; cursor:pointer; margin:0; }
    input[type=range]::-webkit-slider-runnable-track { height:20px; border-radius:10px;
      background:var(--track); box-shadow:inset 0 0 0 1px var(--line); }
    input[type=range]::-moz-range-track { height:20px; border-radius:10px;
      background:var(--track); box-shadow:inset 0 0 0 1px var(--line); }
    input[type=range]::-webkit-slider-thumb { -webkit-appearance:none; width:28px; height:28px;
      margin-top:-4px; border-radius:50%; background:#fff; border:1px solid rgba(0,0,0,.25);
      box-shadow:0 1px 4px rgba(0,0,0,.35); }
    input[type=range]::-moz-range-thumb { width:28px; height:28px; border-radius:50%;
      background:#fff; border:1px solid rgba(0,0,0,.25); box-shadow:0 1px 4px rgba(0,0,0,.35); }
    .colors { display:grid; grid-template-columns:repeat(8,minmax(0,1fr)); gap:2px; }
    .colors button { height:44px; display:grid; place-items:center; }
    .colors button::before { content:""; width:32px; height:32px; border-radius:50%;
      background:var(--c); box-shadow:inset 0 0 0 1px rgba(0,0,0,.2); }
    .colors button[aria-pressed=true]::before { box-shadow:0 0 0 2px var(--card-background-color,#fff),0 0 0 4px var(--accent); }
    input[type=color] { padding:4px; height:44px; width:72px; flex:none; cursor:pointer; }
    .badge { font-size:13px; font-weight:400; color:var(--muted); white-space:nowrap; margin-left:6px; }
    .badge i { display:inline-block; width:10px; height:10px; border-radius:50%; margin-left:5px;
      box-shadow:0 0 0 1px var(--line); vertical-align:-1px; }
    .field { display:grid; gap:4px; }
    .field label { color:var(--muted); font-size:13px; }
    .tip { color:var(--muted); font-size:14px; line-height:1.4; margin:0; }

    .sw { flex:none; width:52px; height:44px; display:grid; place-items:center; }
    .sw::before { content:""; grid-area:1/1; width:46px; height:26px; border-radius:13px;
      background:var(--muted); opacity:.45; transition:background .15s,opacity .15s; }
    .sw::after { content:""; grid-area:1/1; width:20px; height:20px; border-radius:50%;
      background:#fff; box-shadow:0 1px 2px rgba(0,0,0,.35); transform:translateX(-10px);
      transition:transform .15s; }
    .sw[aria-checked=true]::before { background:var(--accent); opacity:1; }
    .sw.lamp[aria-checked=true]::before { background:var(--lit); }
    .sw[aria-checked=true]::after { transform:translateX(10px); }
    .sw:disabled { opacity:.35; cursor:default; }
    @media (prefers-reduced-motion:reduce) { .sw::before,.sw::after { transition:none; } }

    @container (min-width:560px) {
      .slots { grid-template-columns:1fr 1fr; gap:24px; }
    }
    .wrap.two { grid-template-columns:1fr 1fr; }
    .wrap.two .slots { grid-template-columns:1fr; gap:18px; }
    .wrap.wide .tabs { grid-column:1 / -1; width:420px; max-width:100%; }
    .wrap.wide:not(.two) { max-width:760px; margin:0 auto; }

    .day { position:relative; height:26px; border-radius:7px; overflow:hidden; }
    .day.small { height:10px; border-radius:5px; }
    .day i { position:absolute; top:0; bottom:0; font-style:normal; font-size:13px; font-weight:500;
      line-height:26px; text-align:center; color:#1b2230; overflow:hidden; white-space:nowrap; }
    .day i.night { color:#fff; }
    .day.small i { font-size:0; }
    .day b { position:absolute; top:0; bottom:0; width:2px; margin-left:-1px;
      background:#fff; box-shadow:0 0 0 1px rgba(0,0,0,.55); }
    .soc .dates { grid-column:1 / -1; display:grid; gap:8px; }
    .soc .dates div { display:grid; grid-template-columns:32px 76px minmax(0,1fr); gap:8px; align-items:center; font-size:14px; color:var(--muted); }
    .soc .dates select { color:var(--primary-text-color); font-size:16px; }
    .other { margin-top:18px; padding-top:14px; border-top:1px solid var(--line); }
    .other h4, .which { font-size:14px; font-weight:600; color:var(--accent); margin:12px 0 0; }
    .days { display:grid; grid-template-columns:repeat(7,minmax(0,1fr)); gap:6px; margin-top:10px; }
    .days button { min-height:44px; border-radius:9px; text-align:center; font-size:15px;
      background:var(--soft); color:var(--muted); }
    .days button[aria-pressed=true] { background:var(--accent); color:var(--text-primary-color,#fff); font-weight:600; }
    .add { width:100%; min-height:52px; padding:0 16px; display:flex; align-items:center; gap:12px;
      color:var(--accent); font-size:15px; font-weight:500; }
    .link { min-height:44px; display:flex; align-items:center; gap:10px; color:var(--accent); font-size:15px; font-weight:500; }
    .empty + .add { margin:8px -16px -12px; width:calc(100% + 32px); }

    dialog { border:0; padding:0; margin:auto; width:min(560px,100vw); max-width:none; height:min(780px,100dvh); max-height:none;
      color:var(--primary-text-color,#212121); background:var(--card-background-color,#fff); overflow:hidden; }
    dialog[open] { display:flex; flex-direction:column; }
    dialog::backdrop { background:rgba(0,0,0,.5); }
    @media (min-width:600px) { dialog { border-radius:16px; } }
    dialog header { display:flex; align-items:center; gap:4px; padding:8px 16px 8px 6px;
      padding-top:max(8px,env(safe-area-inset-top)); border-bottom:1px solid var(--line); }
    dialog h2 { font-size:18px; }
    dialog .x { width:44px; height:44px; display:grid; place-items:center; flex:none; }
    dialog .body { flex:1; min-height:0; display:flex; flex-direction:column; }
    dialog .search { display:flex; align-items:center; gap:10px; margin:12px 16px 8px; padding:0 12px;
      border:1px solid var(--line); border-radius:10px; background:var(--soft); color:var(--muted); }
    dialog .search input { border:0; background:none; padding:0; color:var(--primary-text-color); outline:none; }
    dialog .search:focus-within { border-color:var(--accent); }
    dialog .opts { flex:1; overflow-y:auto; overscroll-behavior:contain; padding-bottom:12px; }
    dialog .opts > .tip, dialog .opts > h4, dialog .opts > .field { margin:12px 16px; }
    dialog h4 { font-size:14px; color:var(--muted); font-weight:600; margin-bottom:4px; }
    dialog .opt { width:100%; min-height:56px; padding:8px 16px; display:flex; align-items:center; gap:14px; }
    dialog .opt > ha-icon { flex:none; color:var(--muted); }
    dialog .opt > span { flex:1; min-width:0; }
    dialog .opt b { display:block; font-weight:500; font-size:16px; line-height:1.3; overflow-wrap:anywhere; }
    dialog .opt small { display:block; font-size:13px; line-height:1.4; color:var(--muted); overflow-wrap:anywhere; }
    dialog .opt small.set { color:var(--primary-text-color); font-size:14px; }
    dialog .opt small.need { color:var(--error-color,#db4437); font-size:14px; }
    dialog .opt[aria-checked=true] .mark { color:var(--accent); }
    dialog .adopt { margin:4px 16px 8px; width:calc(100% - 32px); min-height:56px; padding:8px 14px; display:flex; align-items:center;
      gap:12px; border-radius:12px; background:var(--soft); }
    dialog .adopt ha-icon { flex:none; color:var(--lit); }
    dialog .adopt span { flex:1; min-width:0; }
    dialog .adopt b { display:block; font-size:15px; font-weight:500; }
    dialog .adopt small { display:block; font-size:13px; line-height:1.4; color:var(--muted); overflow-wrap:anywhere; }
    dialog .adopt em { flex:none; font-style:normal; font-weight:600; font-size:14px; color:var(--accent); }
    dialog .opt:disabled { opacity:.45; cursor:default; }
    dialog .opt:focus-visible { outline-offset:-3px; }
    dialog .error { margin:8px 16px 0; }
    dialog footer { padding:12px 16px; padding-bottom:max(12px,env(safe-area-inset-bottom)); border-top:1px solid var(--line); }
    dialog .save { width:100%; min-height:48px; border-radius:10px; text-align:center; font-weight:600;
      background:var(--accent); color:var(--text-primary-color,#fff); }
    dialog .save:disabled { opacity:.45; cursor:default; }
    dialog .del { margin:16px 16px 4px; min-height:44px; padding:0 14px; border-radius:10px; font-weight:500;
      color:var(--error-color,#db4437); border:1px solid currentColor; }
    dialog .del.sure { background:var(--error-color,#db4437); color:#fff; }
    .starts { display:grid; gap:8px; margin-top:12px; }
    .starts div { display:grid; grid-template-columns:12px minmax(0,1fr) 124px; gap:10px; align-items:center; }
    .starts i { width:12px; height:12px; border-radius:50%; box-shadow:0 0 0 1px var(--line); }
    .starts span { font-size:15px; }
    .starts small { display:block; font-size:13px; color:var(--muted); }
    .moving .open > ha-icon { color:var(--accent); }
    .on .open > ha-icon { color:var(--lit); }
    .meta { display:flex; flex-wrap:wrap; gap:4px 14px; font-size:14px; color:var(--muted); }
    .meta span { display:inline-flex; align-items:center; gap:4px; }
    .meta ha-icon { --mdc-icon-size:16px; }
    .lasting { display:inline-flex; align-items:center; gap:8px; min-height:44px; justify-self:start;
      padding:0 16px 0 12px; border-radius:22px; background:var(--soft); color:var(--muted); font-size:15px; font-weight:500; }
    .lasting ha-icon { --mdc-icon-size:20px; }
    .lasting[aria-pressed=true] { background:var(--lit); color:#2a1a00; }
    .row.slim { padding-top:6px; padding-bottom:6px; }
    .row.slim .line { gap:4px; }
    .row.slim .open { min-height:48px; }
    .row.slim .detail { margin:10px 0 8px; }
    .row.slim .name .low { display:inline; color:var(--error-color,#db4437); font-weight:500; }
    .bulb { flex:none; width:44px; height:44px; display:grid; place-items:center; color:var(--muted); }
    .bulb ha-icon { grid-area:1/1; --mdc-icon-size:22px; }
    .bulb[aria-pressed=true]::before { content:""; grid-area:1/1; width:36px; height:36px; border-radius:50%; background:var(--lit); }
    .bulb[aria-pressed=true] { color:#2a1a00; }
    .meta .last { flex-basis:100%; }
    .meta .low { color:var(--error-color,#db4437); font-weight:500; }
    .part { display:grid; gap:12px; }
    .part + .part { padding-top:14px; border-top:1px solid var(--line); }
    .part h3 { font-size:15px; font-weight:600; margin:0; }
    .pair { display:grid; grid-template-columns:minmax(0,1fr) auto; gap:4px 12px; align-items:center; min-height:44px; font-size:15px; }
    .pair small { display:block; font-size:13px; line-height:1.35; color:var(--muted); margin-top:2px; }
    .pair .step, .pair select { width:124px; }
    .pair .exact { width:96px; text-align:center; -moz-appearance:textfield; }
    .pair .exact::-webkit-inner-spin-button { display:none; }
    .seg .now::after { content:""; display:block; width:5px; height:5px; border-radius:50%;
      background:var(--lit); margin:1px auto -6px; }
    @container (min-width:1240px) {
      .wrap.two .slots { grid-template-columns:1fr 1fr; gap:24px; }
    }
  `;

  /* ------------------------------------------ Lampen und Melder verwalten */
  const LAMPS = ["light", "switch", "input_boolean", "group"];
  const MOTION = ["motion", "occupancy", "presence", "moving"];
  const cls = (state) => state.attributes.device_class;
  /* fits: was ohne Suche angezeigt wird; gesucht wird in allen domains */
  const FIELDS = {
    lamps: { name: "Lampen", many: true, domains: LAMPS, fits: () => true, main: true },
    motion: { name: "Bewegungssensor", domains: ["binary_sensor", "input_boolean"], fits: (s) => MOTION.includes(cls(s)) },
    motion_extra: { name: "Weitere Bewegungssensoren", many: true, optional: true,
      domains: ["binary_sensor", "input_boolean"], fits: (s) => MOTION.includes(cls(s)) },
    lux: { name: "Helligkeit (Lux)", optional: true, domains: ["sensor", "input_number"], fits: (s) => cls(s) === "illuminance" },
    battery: { name: "Batteriestand", optional: true, domains: ["sensor", "binary_sensor", "input_number"], fits: (s) => cls(s) === "battery" },
    sensitivity: { name: "Empfindlichkeit", optional: true, domains: ["select", "number", "input_select", "input_number", "sensor"],
      fits: (s, id) => /sensitiv|empfindlich/i.test(`${id} ${s.attributes.friendly_name}`) },
    blocker: { name: "Sperre", optional: true, main: true,
      domains: ["input_boolean", "binary_sensor", "switch", "schedule", "calendar", "media_player", "person"],
      fits: (s, id) => /^(input_boolean|schedule|person|calendar)\./.test(id) },
  };
  const MAX_ROWS = 80;

  class Editor {
    constructor(card) {
      this.card = card;
      this.el = document.createElement("dialog");
      card.shadowRoot.append(this.el);
      // Eingaben im Dialog gehen die Karte dahinter nichts an.
      for (const type of ["click", "input", "change", "focusout"]) {
        this.el.addEventListener(type, (ev) => {
          ev.stopPropagation();
          if (type === "click") this._click(ev);
          if (type === "input") this._input(ev);
        });
      }
      this.el.addEventListener("cancel", (ev) => {
        ev.preventDefault();
        this._back();
      });
    }
    get hass() { return this.card._hass; }

    openLamps(group) {
      const sel = group.circuits.map((c) => c.entity_id);
      this._show({ kind: "lamps", group, pick: this._picker("lamps", sel) });
    }
    openZone(zone) {
      const form = zone
        ? {
            name: zone.name, motion: zone.motions[0], motion_extra: zone.motions.slice(1), lamps: [...zone.lamps],
            lux: zone.lux, battery: zone.battery, sensitivity: zone.sensitivity, blocker: zone.blocker,
          }
        : { name: "", motion: null, motion_extra: [], lamps: [], lux: null, battery: null, sensitivity: null, blocker: null };
      this._show({ kind: "zone", zone, form, pick: null });
    }
    _show(state) {
      this.card._flush();
      this.state = { error: null, busy: false, ask: false, ...state };
      this.el.replaceChildren();
      this.render();
      this.el.showModal();
    }
    close() {
      this.state = null;
      if (this.el.open) this.el.close();
    }
    _back() {
      if (this.state?.busy) return;
      if (this.state?.kind === "zone" && this.state.pick) {
        this.state.pick = null;
        this.render();
      } else this.close();
    }
    _picker(field, sel) {
      // Ausgewähltes steht beim Öffnen oben und springt danach nicht mehr.
      return { field, sel: [...sel], top: new Set(sel), q: "" };
    }

    _place(eid) {
      const { entities = {}, devices = {}, areas = {} } = this.hass;
      const item = entities[eid];
      return areas[item?.area_id || devices[item?.device_id]?.area_id]?.name || "";
    }
    /* Lampen im Bereich des Melders, oder mit dem Bereich im Namen */
    _nearby() {
      const motion = this.state.form?.motion;
      const area = motion && this._place(motion);
      if (!area) return { area: "", lamps: [] };
      const word = area.toLowerCase();
      const lamps = Object.entries(this.hass.states)
        .filter(([eid, state]) => {
          const domain = eid.split(".")[0];
          const item = this.hass.entities?.[eid];
          if (!LAMPS.includes(domain) || item?.hidden || item?.platform === DOMAIN || item?.entity_category) return false;
          const name = `${state.attributes.friendly_name || ""} ${eid}`.toLowerCase();
          // Schalter nur, wenn sie nach Licht klingen: Im Garten hängt auch die Pumpe.
          if (domain !== "light" && !/licht|lampe|leucht|light|lamp/.test(name)) return false;
          const place = this._place(eid);
          return place ? place === area : word.length > 2 && name.includes(word);
        })
        .map(([eid]) => eid)
        .sort((a, b) => this.card._nameOf(a).localeCompare(this.card._nameOf(b), "de"));
      return { area, lamps };
    }
    /* Ist eine Gruppe dabei, reicht sie statt ihrer einzelnen Lampen. */
    _proposal(lamps) {
      const inside = new Set(
        lamps.flatMap((eid) => {
          const { entity_id: a, group_entities: b } = this.hass.states[eid].attributes;
          return [a, b].flat().filter((m) => m && m !== eid);
        })
      );
      return lamps.filter((eid) => !inside.has(eid));
    }
    _taken(eid) {
      if (this.state.kind !== "lamps") return "";
      const other = this.card._server.groups.find(
        (g) => g.id !== this.state.group.id && g.circuits.some((c) => c.entity_id === eid)
      );
      return other ? `Schon bei ${TABS[other.id].name}` : "";
    }
    _candidates({ field, sel, top, q }) {
      const rule = FIELDS[field];
      const words = q.toLowerCase().split(/\s+/).filter(Boolean);
      const rows = [];
      for (const [eid, state] of Object.entries(this.hass.states)) {
        if (!rule.domains.includes(eid.split(".")[0])) continue;
        const item = this.hass.entities?.[eid];
        const chosen = sel.includes(eid) || top.has(eid);
        if (!chosen) {
          if (item?.hidden) continue;
          // Eigene Schalter und Gerätekonfiguration sind keine Lampen
          if (rule.main && (item?.platform === DOMAIN || item?.entity_category)) continue;
          if (field === "motion_extra" && eid === this.state.form.motion) continue;
          if (!words.length && !rule.fits(state, eid)) continue;
        }
        const name = this.card._nameOf(eid);
        const place = this._place(eid);
        const text = `${name} ${eid} ${place}`.toLowerCase();
        if (words.every((w) => text.includes(w))) rows.push({ eid, name, place, state });
      }
      if (!words.length) {
        // Gelöschte Entitäten zeigen, damit man sie entfernen kann
        for (const eid of sel) {
          if (!this.hass.states[eid]) rows.push({ eid, name: eid, place: "Nicht gefunden" });
        }
      }
      const near = new Set(field === "lamps" && this.state.kind === "zone" ? this._nearby().lamps : []);
      const rank = (r) =>
        top.has(r.eid) ? 0 : near.has(r.eid) ? 1 : field === "lamps" && !r.eid.startsWith("light.") ? 3 : 2;
      for (const r of rows) r.near = rank(r) === 1;
      return rows.sort((a, b) => rank(a) - rank(b) || a.name.localeCompare(b.name, "de"));
    }

    _pickHtml(pick) {
      const rule = FIELDS[pick.field];
      const rows = this._candidates(pick);
      const area = rows.some((r) => r.near) ? this._nearby().area : "";
      let part = "";
      const list = rows.slice(0, MAX_ROWS).map(({ eid, name, place, state, near }) => {
        // Zwischenüberschriften nur, wenn es Vorschläge gibt
        const title = !area ? "" : near ? `Vorschläge aus ${area}` : pick.top.has(eid) ? "Ausgewählt" : "Weitere Lampen";
        const head = title && title !== part ? `<h4 data-key="h-${title}">${esc(title)}</h4>` : "";
        part = title;
        const on = pick.sel.includes(eid);
        const taken = this._taken(eid);
        const icon = state?.attributes.icon || { light: "mdi:lightbulb", switch: "mdi:toggle-switch-outline", binary_sensor: "mdi:motion-sensor", sensor: "mdi:eye" }[eid.split(".")[0]] || "mdi:shape-outline";
        const mark = rule.many
          ? on ? "mdi:checkbox-marked" : "mdi:checkbox-blank-outline"
          : on ? "mdi:radiobox-marked" : "mdi:radiobox-blank";
        return `${head}<button class="opt" data-key="${esc(eid)}" data-do="toggle" data-value="${esc(eid)}" role="${rule.many ? "checkbox" : "radio"}" aria-checked="${on}" ${taken ? "disabled" : ""}>
          <ha-icon icon="${esc(icon)}"></ha-icon>
          <span><b>${esc(name)}</b><small>${esc([taken || place, eid].filter(Boolean).join(" · "))}</small></span>
          <ha-icon class="mark" icon="${mark}"></ha-icon></button>`;
      });
      const more = rows.length > MAX_ROWS ? `<p class="tip">${rows.length - MAX_ROWS} weitere. Nutze die Suche.</p>` : "";
      const none = rows.length ? "" : `<p class="tip">${pick.q ? "Nichts gefunden." : "Keine passende Entität erkannt. Suche nach dem Namen."}</p>`;
      const clear = rule.optional && !rule.many && !pick.q
        ? `<button class="opt" data-key="-" data-do="clear" role="radio" aria-checked="${!pick.sel.length}"><ha-icon icon="mdi:minus-circle-outline"></ha-icon><span><b>Keine Auswahl</b></span><ha-icon class="mark" icon="${pick.sel.length ? "mdi:radiobox-blank" : "mdi:radiobox-marked"}"></ha-icon></button>`
        : "";
      return `<div class="search"><ha-icon icon="mdi:magnify"></ha-icon><input type="search" data-do="q" value="${esc(pick.q)}" placeholder="Name oder Raum suchen" aria-label="Suchen"></div>
        <div class="opts" data-key="opts-${pick.field}">${clear}${list.join("")}${none}${more}</div>`;
    }
    _adoptHtml() {
      if (this.state.form.lamps.length) return "";
      const { area, lamps } = this._nearby();
      const proposal = this._proposal(lamps);
      if (!proposal.length) return "";
      const names = proposal.map((eid) => this.card._nameOf(eid)).join(", ");
      return `<button class="adopt" data-key="adopt" data-do="adopt"><ha-icon icon="mdi:lightbulb-on-outline"></ha-icon>
        <span><b>Vorschlag aus ${esc(area)}</b><small>${esc(names)}</small></span><em>Übernehmen</em></button>`;
    }
    _formHtml() {
      const { form } = this.state;
      const row = (field, hint) => {
        const rule = FIELDS[field];
        const value = [form[field]].flat().filter(Boolean);
        const text = value.length ? value.map((eid) => this.card._nameOf(eid)).join(", ") : rule.optional ? "Keine Auswahl" : "Bitte wählen";
        return `<button class="opt pickrow" data-key="${field}" data-do="pick" data-value="${field}">
          <span><b>${rule.name}</b><small class="${value.length ? "set" : rule.optional ? "" : "need"}">${esc(text)}</small>${hint ? `<small>${hint}</small>` : ""}</span>
          <ha-icon icon="mdi:chevron-right"></ha-icon></button>`;
      };
      return `<div class="opts" data-key="form">
        ${row("motion")}
        <div class="field"><label>Name</label><input type="text" maxlength="60" data-do="name" value="${esc(form.name)}" placeholder="zum Beispiel Hof" aria-label="Name"></div>
        ${row("lamps")}
        ${this._adoptHtml()}
        <h4>Optional</h4>
        ${row("lux", "Nötig für „Nur bei Dunkelheit“.")}${row("battery")}${row("sensitivity")}${row("motion_extra")}
        ${row("blocker", "Solange sie an ist, geht bei Bewegung kein Licht an.")}
        ${this.state.zone ? `<button class="del ${this.state.ask ? "sure" : ""}" data-do="delete">${this.state.ask ? "Wirklich löschen? Nochmal tippen" : "Bewegungsmelder löschen"}</button>` : ""}
      </div>`;
    }
    render() {
      const { state } = this;
      if (!state) return;
      const { pick, kind, form, busy } = state;
      const sub = kind === "zone" && pick;
      const title = sub
        ? FIELDS[pick.field].name
        : kind === "lamps"
          ? `Lampen für „${state.group.name}“`
          : state.zone ? "Bewegungsmelder ändern" : "Bewegungsmelder hinzufügen";
      const ready = kind === "lamps" || sub || (form.name.trim() && form.motion && form.lamps.length);
      const count = pick && FIELDS[pick.field].many ? ` (${pick.sel.length})` : "";
      const save = sub ? `Übernehmen${count}` : busy ? "Wird gespeichert …" : `Speichern${count}`;
      const html = `<header><button class="x" data-do="back" aria-label="${sub ? "Zurück" : "Schließen"}"><ha-icon icon="${sub ? "mdi:arrow-left" : "mdi:close"}"></ha-icon></button><h2>${esc(title)}</h2></header>
        <div class="body" data-key="${sub || kind === "lamps" ? `pick-${pick.field}` : "form"}">${pick ? this._pickHtml(pick) : this._formHtml()}</div>
        ${state.error ? `<p class="error" role="alert">${esc(state.error)}</p>` : ""}
        ${sub && !FIELDS[pick.field].many ? "" : `<footer><button class="save" data-do="save" ${ready && !busy ? "" : "disabled"}>${save}</button></footer>`}`;
      const next = document.createElement("div");
      next.innerHTML = html;
      morph(this.el, next, this.card.shadowRoot.activeElement);
    }

    _input(ev) {
      const { do: what } = ev.target.dataset;
      if (what === "q") this.state.pick.q = ev.target.value;
      else if (what === "name") this.state.form.name = ev.target.value;
      else return;
      this.render();
    }
    _click(ev) {
      const el = ev.target.closest("[data-do]");
      const { state } = this;
      if (!el || el.disabled || !state || state.busy) return;
      const { do: what, value } = el.dataset;
      const { pick } = state;
      if (what !== "delete") state.ask = false;
      if (what === "back") return void this._back();
      if (what === "pick") {
        state.pick = this._picker(value, [state.form[value]].flat().filter(Boolean));
      } else if (what === "adopt") {
        state.form.lamps = this._proposal(this._nearby().lamps);
      } else if (what === "clear") {
        state.form[pick.field] = null;
        state.pick = null;
      } else if (what === "toggle") {
        if (FIELDS[pick.field].many) {
          pick.sel = pick.sel.includes(value) ? pick.sel.filter((e) => e !== value) : [...pick.sel, value];
        } else {
          state.form[pick.field] = value;
          state.pick = null;
          if (pick.field === "motion") this._suggest(value);
        }
      } else if (what === "save") {
        if (state.kind === "zone" && pick) {
          state.form[pick.field] = pick.sel;
          state.pick = null;
        } else return void this._save();
      } else if (what === "delete") {
        if (state.ask) return void this._send({ type: `${DOMAIN}/remove_zone`, zone: state.zone.id });
        state.ask = true;
      }
      this.render();
    }
    /* Passende Werte desselben Geräts eintragen, Name vorschlagen */
    async _suggest(motion) {
      const { state } = this;
      const { form } = state;
      if (!form.name.trim()) {
        const name = this.card._nameOf(motion).replace(/[\s_-]*(bewegung(ssensor|smelder)?|motion|occupancy|anwesenheit|presence)\s*$/i, "");
        form.name = name.trim() || this._place(motion);
      }
      form.motion_extra = form.motion_extra.filter((e) => e !== motion);
      this.render();
      try {
        Object.assign(form, await this.hass.callWS({ type: `${DOMAIN}/suggest`, motion }));
      } catch (err) {
        // Ohne Vorschlag wählt man die Sensoren selbst
      }
      if (this.state === state) this.render();
    }
    _save() {
      const { kind, group, form, pick, zone } = this.state;
      if (kind === "lamps") {
        return this._send({ type: `${DOMAIN}/set_lamps`, group: group.id, entity_ids: pick.sel });
      }
      const data = Object.fromEntries(Object.entries(form).filter(([, v]) => (Array.isArray(v) ? v.length : v)));
      return this._send({ type: `${DOMAIN}/save_zone`, ...data, ...(zone ? { zone: zone.id } : {}) });
    }
    async _send(message) {
      const { state } = this;
      state.busy = true;
      state.error = null;
      this.render();
      try {
        const result = await this.hass.callWS(message);
        // Neuen Melder gleich aufklappen, damit man sein Licht einstellen kann
        if (result?.zone) this.card._open.add(result.zone);
        this.close();
      } catch (err) {
        state.busy = false;
        state.error = `Nicht gespeichert: ${err?.message || err}`;
        this.render();
      }
    }
  }

  class LightingCard extends HTMLElement {
    constructor() {
      super();
      this.attachShadow({ mode: "open" });
      this._config = {};
      this._open = new Set();
      this._timers = new Map();
      this._drafts = new Map();
      this._parts = new Map();
      this._watched = [];
      this._wide = false;
      this._resize = new ResizeObserver(([entry]) => {
        const wide = entry.contentRect.width >= WIDE;
        if (wide === this._wide) return;
        this._wide = wide;
        this._render();
      });
      const root = this.shadowRoot;
      root.innerHTML = `<style>${STYLE}</style><div class="wrap"></div>`;
      this._root = root.querySelector(".wrap");
      this._editor = new Editor(this);
      root.addEventListener("click", (ev) => this._onClick(ev));
      root.addEventListener("input", (ev) => this._onInput(ev));
      root.addEventListener("change", (ev) => this._onChange(ev));
      root.addEventListener("focusout", () => queueMicrotask(() => this._render()));
    }

    /* ---------------------------------------------------- Lovelace-Schnittstelle */
    setConfig(config) {
      if (config.bereich && !AREAS[config.bereich]) {
        throw new Error(`bereich muss einer dieser Werte sein: ${Object.keys(AREAS).join(", ")}`);
      }
      this._config = config;
      this._render();
    }
    getCardSize() { return 10; }
    getGridOptions() { return { columns: 12, min_columns: 6 }; }
    static getStubConfig() { return { bereich: "alle" }; }
    static getConfigForm() {
      return {
        schema: [
          {
            name: "bereich",
            selector: {
              select: {
                mode: "dropdown",
                options: Object.entries(AREAS).map(([value, { label }]) => ({ value, label })),
              },
            },
          },
        ],
        computeLabel: () => "Angezeigter Bereich",
      };
    }

    set hass(hass) {
      const old = this._hass;
      this._hass = hass;
      if (old?.connection !== hass.connection) this._subscribe();
      const changed = this._watched.some((id) => old?.states[id] !== hass.states[id]);
      if (!old || changed || this.hasAttribute("dark") !== !!hass.themes?.darkMode) this._render();
    }

    connectedCallback() {
      this._subscribe();
      this._resize.observe(this);
      this._clock = setInterval(() => this._render(), 60000);
    }
    disconnectedCallback() {
      clearInterval(this._clock);
      this._resize.disconnect();
      this._flush();
      this._unsubscribe();
      this._editor.close();
    }

    async _subscribe() {
      if (!this._hass || !this.isConnected) return;
      this._unsubscribe();
      const token = (this._token = {});
      try {
        const unsub = await this._hass.connection.subscribeMessage(
          (data) => {
            if (token !== this._token) return;
            this._server = data;
            this._watched = [
              ...data.groups.flatMap((g) => g.circuits.map((c) => c.entity_id)),
              ...data.motion.zones.flatMap((z) => [...z.motions, z.blocker, z.lux, z.battery, z.sensitivity, ...z.lamps]),
            ].filter(Boolean);
            this._error = null;
            this._applyDrafts();
            this._render();
          },
          { type: `${DOMAIN}/subscribe` }
        );
        if (token === this._token) this._unsub = unsub;
        else unsub();
      } catch (err) {
        if (token !== this._token) return;
        this._error = "Die Integration „Beleuchtung Zeitsteuerung“ antwortet nicht. Ist sie eingerichtet?";
        this._render();
        // z. B. während die Integration neu geladen wird
        this._retry = setTimeout(() => this._subscribe(), 5000);
      }
    }
    _unsubscribe() {
      clearTimeout(this._retry);
      this._token = null;
      this._unsub?.()?.catch?.(() => {});
      this._unsub = null;
    }

    /* ------------------------------------------------------------- Speichern */
    /* Eingaben gelten sofort in der Anzeige und gehen gebündelt an den Server. */
    _applyDrafts() {
      const data = clone(this._server);
      for (const [key, draft] of this._drafts) {
        for (const group of data.groups) {
          if (key === group.id) Object.assign(group, clone(draft));
          for (const circuit of group.circuits) {
            if (key === circuit.entity_id) Object.assign(circuit, clone(draft));
          }
        }
        if (key === "motion") Object.assign(data.motion, clone(draft));
        const zone = data.motion.zones.find((z) => z.id === key);
        if (zone) Object.assign(zone, clone(draft));
      }
      this._data = data;
    }
    _save(key, changes, delay = 0) {
      this._drafts.set(key, { ...this._drafts.get(key), ...clone(changes) });
      this._applyDrafts();
      this._render();
      clearTimeout(this._timers.get(key));
      this._timers.set(key, setTimeout(() => this._send(key), delay));
    }
    _flush() {
      for (const [key, timer] of this._timers) {
        clearTimeout(timer);
        this._send(key);
      }
    }
    async _send(key) {
      this._timers.delete(key);
      const draft = this._drafts.get(key);
      if (!draft) return;
      const target = this._server.groups.some((g) => g.id === key)
        ? { type: `${DOMAIN}/update_group`, group: key }
        : key === "motion"
          ? { type: `${DOMAIN}/update_motion` }
          : this._server.motion.zones.some((z) => z.id === key)
            ? { type: `${DOMAIN}/update_zone`, zone: key }
            : { type: `${DOMAIN}/update_circuit`, entity_id: key };
      let failed = null;
      try {
        await this._hass.callWS({ ...target, ...draft });
      } catch (err) {
        failed = `Nicht gespeichert: ${err?.message || err}`;
      }
      // Wurde währenddessen weiter geändert, gilt der neuere Entwurf.
      if (this._drafts.get(key) === draft) this._drafts.delete(key);
      this._applyDrafts();
      this._error = failed;
      this._render();
    }

    /* -------------------------------------------------------------- Eingaben */
    _zone(key) {
      return this._data.motion.zones.find((z) => z.id === key);
    }
    /* Lichteinstellung eines Kreises oder einer Tageszeit eines Melders */
    _lightAt(id, part) {
      return clone(part ? this._zone(id).slots[part].light : this._scope(id).light);
    }
    _setLight(id, part, light, delay) {
      if (!part) return this._save(id, { light }, delay);
      const slots = clone(this._zone(id).slots);
      slots[part].light = light;
      return this._save(id, { slots }, delay);
    }
    _lampsOf(id) {
      return this._zone(id)?.lamps || [id];
    }
    _setFade(id, part, seconds, delay) {
      if (!Number.isFinite(seconds)) return;
      const fade = { ...this._scope(id).fade, [part]: clamp(seconds, 0, 300) };
      this._save(id, { fade }, delay);
    }
    _isMoving(zone) {
      return zone.motions.some((eid) => this._hass.states[eid]?.state === "on");
    }
    _nameOf(eid) {
      return this._hass.states[eid]?.attributes.friendly_name || eid;
    }
    _setSensitivity(id, value) {
      const eid = this._zone(id).sensitivity;
      const domain = eid.split(".")[0];
      const [service, data] = domain.endsWith("select")
        ? ["select_option", { option: value }]
        : ["set_value", { value: Number(value) }];
      this._hass.callService(domain, service, { entity_id: eid, ...data }).catch(() => {});
    }
    _scope(key) {
      if (key === "motion") return this._data.motion;
      if (this._zone(key)) return this._zone(key);
      for (const group of this._data.groups) {
        if (group.id === key) return group;
        const circuit = group.circuits.find((c) => c.entity_id === key);
        if (circuit) return circuit;
      }
      return null;
    }
    _editPoint(el, edit, delay) {
      const { scope, slot, point, alt } = el.closest("[data-point]").dataset;
      const schedule = clone(this._scope(scope).schedule);
      edit((alt ? schedule.alt : schedule)[slot][point]);
      this._save(scope, { schedule }, delay);
    }
    _onClick(ev) {
      const el = ev.target.closest("[data-act]");
      if (!el || el.disabled || !this._data) return;
      const { act, id, value, part } = el.dataset;
      if (act === "tab") {
        this._tab = value;
        this._render();
      } else if (act === "open") {
        if (!this._open.delete(id)) this._open.add(id);
        this._render();
      } else if (act === "mode") {
        const item = this._scope(id);
        if (item.mode === value) return;
        const changes = { mode: value };
        if (value === "own" && !item.schedule) {
          const group = this._data.groups.find((g) => g.circuits.includes(item));
          changes.schedule = group.schedule;
        }
        this._save(id, changes);
      } else if (act === "slot") {
        const schedule = clone(this._scope(id).schedule);
        const slot = (el.dataset.alt ? schedule.alt : schedule)[value];
        slot.enabled = !slot.enabled;
        this._save(id, { schedule });
      } else if (act === "alt") {
        const schedule = clone(this._scope(id).schedule);
        const { morning, evening } = schedule;
        // Beim ersten Mal mit den bisherigen Zeiten für Sa und So beginnen
        schedule.alt = schedule.alt
          ? { ...schedule.alt, enabled: !schedule.alt.enabled }
          : clone({ enabled: true, days: [5, 6], morning, evening });
        this._save(id, { schedule });
      } else if (act === "alt-day") {
        const schedule = clone(this._scope(id).schedule);
        const day = Number(value);
        const { days } = schedule.alt;
        schedule.alt.days = days.includes(day)
          ? days.filter((d) => d !== day)
          : [...days, day].sort((x, y) => x - y);
        this._save(id, { schedule });
      } else if (act === "season") {
        const { season } = this._scope(id);
        this._save(id, { season: { ...season, enabled: !season.enabled } });
      } else if (act === "fade") {
        const { fade } = this._scope(id);
        this._save(id, { fade: { ...fade, enabled: !fade.enabled } });
      } else if (act === "fade-step") {
        this._setFade(id, part, this._scope(id).fade[part] + Number(value), SAVE_DELAY);
      } else if (act === "hours-step") {
        const hours = clamp(this._data.motion.permanent_hours + Number(value), 0, 24);
        this._save("motion", { permanent_hours: hours }, SAVE_DELAY);
      } else if (act === "block-when") {
        this._save(id, { block_when: value });
      } else if (act === "soc") {
        this._save(id, { soc_enabled: !this._scope(id).soc_enabled });
      } else if (act === "soc-step") {
        const now = this._scope(id).soc_min;
        this._save(id, { soc_min: clamp(now + Number(value), 0, 100) }, SAVE_DELAY);
      } else if (act === "offset-step") {
        this._editPoint(
          el,
          (p) => (p.offset = clamp(p.offset + Number(value), -720, 720)),
          SAVE_DELAY
        );
      } else if (act === "lamp") {
        const on = this._hass.states[id]?.state === "on";
        this._switchLamp(id, !on);
      } else if (act === "edit-lamps") {
        this._editor.openLamps(this._scope(id));
      } else if (act === "edit-zone") {
        this._editor.openZone(id ? this._zone(id) : null);
      } else if (act === "all") {
        this._switchAll(id, el.getAttribute("aria-checked") !== "true");
      } else if (act === "fix-brightness") {
        const light = this._lightAt(id, part);
        const now = part ? 0 : this._hass.states[id]?.attributes.brightness;
        light.brightness = light.brightness ? null : now ? clamp(Math.round(now / 2.55), 1, 100) : 100;
        this._setLight(id, part, light);
      } else if (act === "color-type") {
        const light = this._lightAt(id, part);
        if ((light.color?.type || "last") === value) return;
        const [min, max] = this._range(id);
        light.color =
          value === "temp"
            ? { type: "temp", kelvin: clamp(2700, min, max) }
            : value === "rgb"
              ? { type: "rgb", rgb: rgbOf(COLORS[2]) }
              : null;
        this._setLight(id, part, light);
      } else if (act === "color") {
        const light = { ...this._lightAt(id, part), color: { type: "rgb", rgb: rgbOf(value) } };
        this._setLight(id, part, light);
      } else if (act === "part") {
        this._parts.set(id, value);
        this._render();
      } else if (act === "flip") {
        this._save(id, { [value]: !this._zone(id)[value] });
      } else if (act === "part-on") {
        const slots = clone(this._zone(id).slots);
        slots[part].enabled = !slots[part].enabled;
        this._save(id, { slots });
      } else if (act === "delay-step") {
        const slots = clone(this._zone(id).slots);
        slots[part].delay = clamp(slots[part].delay + Number(value), 0, 120);
        this._save(id, { slots }, SAVE_DELAY);
      } else if (act === "starts") {
        const zone = this._zone(id);
        if (!!zone.starts === (value === "own")) return;
        this._save(id, { starts: value === "own" ? this._data.motion.starts : null });
      } else if (act === "sens-step") {
        const state = this._hass.states[this._zone(id).sensitivity];
        const { min = 0, max = 100 } = state.attributes;
        this._setSensitivity(id, clamp(Number(state.state) + Number(value), min, max));
      }
    }
    async _switchAll(group, on) {
      const members = this._scope(group).circuits.map((c) => c.entity_id);
      const waiting = members.filter((id) => this._timers.has(id));
      waiting.forEach((id) => clearTimeout(this._timers.get(id)));
      await Promise.all(waiting.map((id) => this._send(id)));
      try {
        await this._hass.callWS({ type: `${DOMAIN}/switch_group`, group, on });
        this._error = null;
      } catch (err) {
        this._error = err?.message || String(err);
      }
      this._render();
    }
    async _switchLamp(id, on) {
      // Eine gerade geänderte Helligkeit soll beim Einschalten schon gelten.
      if (this._timers.has(id)) {
        clearTimeout(this._timers.get(id));
        await this._send(id);
      }
      try {
        await this._hass.callWS({ type: `${DOMAIN}/switch`, entity_id: id, on });
      } catch (err) {
        this._error = `Nicht geschaltet: ${err?.message || err}`;
        this._render();
      }
    }
    _range(id) {
      const all = this._lampsOf(id)
        .map((eid) => this._hass.states[eid]?.attributes)
        .filter((a) => a?.min_color_temp_kelvin && a?.max_color_temp_kelvin);
      if (!all.length) return [2000, 6500];
      return [
        Math.min(...all.map((a) => a.min_color_temp_kelvin)),
        Math.max(...all.map((a) => a.max_color_temp_kelvin)),
      ];
    }
    /* Regler: Anzeige folgt sofort, die Lampe nach kurzer Pause. */
    _onInput(ev) {
      const { field, id, part } = ev.target.dataset;
      if (field === "lux") {
        this._save(id, { lux_max: luxOf(Number(ev.target.value)) }, 300);
        return;
      }
      if (!["brightness", "kelvin", "rgb"].includes(field)) return;
      const light = this._lightAt(id, part);
      if (field === "brightness") light.brightness = Number(ev.target.value);
      if (field === "kelvin") light.color = { type: "temp", kelvin: Number(ev.target.value) };
      if (field === "rgb") light.color = { type: "rgb", rgb: rgbOf(ev.target.value) };
      this._setLight(id, part, light, 300);
    }
    _onChange(ev) {
      const el = ev.target;
      const { field, id, part } = el.dataset;
      if (field === "type") {
        this._editPoint(el, (p) => {
          p.type = el.value;
        }, 0);
      } else if (field === "time") {
        if (el.value) this._editPoint(el, (p) => (p.time = el.value.slice(0, 5)), SAVE_DELAY);
      } else if (field === "offset") {
        const minutes = Math.round(Number(el.value));
        if (Number.isFinite(minutes)) {
          this._editPoint(el, (p) => (p.offset = clamp(minutes, -720, 720)), 0);
        }
      } else if (field === "season") {
        const season = { ...this._scope(id).season };
        let [month, day] = season[part].split("-").map(Number);
        if (el.dataset.unit === "month") month = Number(el.value);
        else day = Number(el.value);
        season[part] = `${two(month)}-${two(Math.min(day, DAYS[month - 1]))}`;
        this._save(id, { season });
      } else if (field === "hours") {
        const hours = Math.round(Number(el.value));
        if (el.value !== "" && Number.isFinite(hours)) {
          this._save("motion", { permanent_hours: clamp(hours, 0, 24) });
        }
      } else if (field === "fade") {
        if (el.value !== "") this._setFade(id, part, Math.round(Number(el.value)), 0);
      } else if (field === "soc") {
        const limit = Math.round(Number(el.value));
        if (el.value !== "" && Number.isFinite(limit)) {
          this._save(id, { soc_min: clamp(limit, 0, 100) });
        }
      } else if (field === "start") {
        if (!el.value) return;
        const starts = { ...this._scope(id).starts, [part]: el.value.slice(0, 5) };
        this._save(id, { starts }, SAVE_DELAY);
      } else if (field === "lux-exact") {
        const lux = Math.round(Number(el.value));
        if (lux >= 1) this._save(id, { lux_max: Math.min(lux, 100000) });
      } else if (field === "delay") {
        const delay = Math.round(Number(el.value));
        if (el.value === "" || !Number.isFinite(delay)) return;
        const slots = clone(this._zone(id).slots);
        slots[part].delay = clamp(delay, 0, 120);
        this._save(id, { slots });
      } else if (field === "sens") {
        if (el.value !== "") this._setSensitivity(id, el.value);
      } else if (field === "name") {
        this._save(id, { name: el.value.trim() || null });
      }
    }

    /* --------------------------------------------------------------- Texte */
    _fmt(iso, options) {
      return new Intl.DateTimeFormat("de-DE", {
        timeZone: this._hass.config.time_zone,
        ...options,
      }).format(new Date(iso));
    }
    _clockText(iso) {
      return iso ? this._fmt(iso, { hour: "2-digit", minute: "2-digit" }) : "–";
    }
    _when(iso) {
      const at = new Date(iso);
      const end = new Date(this._data.day_end);
      if (at < end) return this._clockText(iso);
      if (at - end < 86400000) return `morgen ${this._clockText(iso)}`;
      return `${this._fmt(iso, { weekday: "short" })} ${this._clockText(iso)}`;
    }
    _at(iso) {
      const text = this._when(iso);
      return text.includes(" ") ? text.replace(" ", " um ") : `um ${text}`;
    }
    _offsetText(point) {
      const event = TYPES[point.type];
      const total = Math.abs(point.offset);
      if (!total) return `Zum ${event}`;
      const h = Math.floor(total / 60);
      const m = total % 60;
      const span = [h && `${h} h`, m && `${m} min`].filter(Boolean).join(" ");
      return `${span} ${point.offset < 0 ? "vor" : "nach"} ${event}`;
    }
    _status(group, circuit) {
      const state = this._hass.states[circuit.entity_id];
      const on = state?.state === "on";
      if (!state) return "Entität nicht gefunden";
      if (state.state === "unavailable") {
        return circuit.pending ? "Nicht erreichbar, wird nachgeholt" : "Nicht erreichbar";
      }
      if (on && circuit.permanent) return "Dauerlicht";
      if (on && circuit.by_motion) return "Vom Bewegungsmelder an";
      if (group.mode === "off" || circuit.mode === "off") {
        return on ? "Zeitsteuerung aus, von Hand an" : "Zeitsteuerung aus";
      }
      if (circuit.soc_blocked && !on) return "Bleibt aus, Akku zu niedrig";
      const next = circuit.next;
      if (circuit.desired) {
        if (!on) return "Von Hand ausgeschaltet";
        return next ? `An bis ${this._when(next.at)}` : "An";
      }
      if (on) return "Von Hand eingeschaltet";
      if (next) return `Ein ${this._at(next.at)}`;
      return group.paused ? `Pause bis ${dayText(group.season.start)}` : "Keine Schaltung geplant";
    }

    /* ------------------------------------------------------------- Bausteine */
    _bar(windows, { big = false, idle = false } = {}) {
      const start = +new Date(this._data.day_start);
      const span = +new Date(this._data.day_end) - start;
      const pos = (t) => clamp(((+new Date(t) - start) / span) * 100, 0, 100);
      const { sunrise, sunset } = this._data;
      let sky = "var(--day)";
      if (sunrise && sunset) {
        const [r, s] = [pos(sunrise), pos(sunset)];
        sky = `linear-gradient(90deg,var(--night) ${r - 4}%,var(--dawn) ${r}%,var(--day) ${r + 4}%,var(--day) ${s - 4}%,var(--dawn) ${s}%,var(--night) ${s + 4}%)`;
      }
      const lit = windows
        .map((w) => {
          const [a, b] = [pos(w.start), pos(w.end)];
          return `<i class="${w.blocked ? "blocked" : ""}" style="left:${a.toFixed(2)}%;width:${(b - a).toFixed(2)}%"></i>`;
        })
        .join("");
      const label = windows.length
        ? `Heute an: ${windows
            .filter((w) => !w.blocked)
            .map((w) => `${this._clockText(w.start)} bis ${this._clockText(w.end)}`)
            .join(", ")}`
        : "Heute keine Schaltung";
      return `<div class="bar ${big ? "big" : ""} ${idle ? "idle" : ""}" role="img" aria-label="${esc(label)}" style="background:${sky}">${lit}<b style="left:${pos(Date.now()).toFixed(2)}%"></b></div>`;
    }
    _switch(act, on, label, data = "", extra = "") {
      return `<button class="sw ${extra}" role="switch" aria-checked="${on}" aria-label="${esc(label)}" data-act="${act}" ${data}></button>`;
    }
    _stepper(act, field, value, step, label, data = "") {
      return `<div class="step">
        <button data-act="${act}" data-value="-${step}" ${data} aria-label="${label} verringern"><ha-icon icon="mdi:minus"></ha-icon></button>
        <input type="number" data-field="${field}" ${data} value="${value}" aria-label="${label}">
        <button data-act="${act}" data-value="${step}" ${data} aria-label="${label} erhöhen"><ha-icon icon="mdi:plus"></ha-icon></button>
      </div>`;
    }
    _point(scope, slot, name, config, resolved, alt) {
      const label = `${SLOTS[slot].name} ${name === "on" ? "Ein" : "Aus"}`;
      const options = Object.entries(TYPES)
        .map(([k, v]) => `<option value="${k}" ${k === config.type ? "selected" : ""}>${v}</option>`)
        .join("");
      const isTime = config.type === "time";
      return `<div class="point" data-point="${name}" data-slot="${slot}" data-scope="${esc(scope)}" ${alt ? `data-alt="1"` : ""}>
        <label>${name === "on" ? "Ein" : "Aus"}</label>
        <select data-field="type" aria-label="${label} Auslöser">${options}</select>
        ${
          isTime
            ? `<input type="time" data-key="time" data-field="time" value="${esc(config.time)}" aria-label="${label} Uhrzeit">`
            : this._stepper("offset-step", "offset", config.offset, 5, `${label} Versatz in Minuten`)
        }
        ${isTime ? "" : `<small>${this._offsetText(config)}, heute ${this._clockText(resolved)}</small>`}
      </div>`;
    }
    /* Zeiten samt abweichender Wochentage */
    _times(scope, schedule, preview) {
      const alt = schedule.alt;
      const on = !!alt?.enabled;
      const id = `data-id="${esc(scope)}"`;
      const rest = on ? WEEK.map((_, i) => i).filter((i) => !alt.days.includes(i)) : [];
      const chips = on
        ? `<div class="days">${WEEK.map(
            (name, i) =>
              `<button data-act="alt-day" ${id} data-value="${i}" aria-pressed="${alt.days.includes(i)}">${name}</button>`
          ).join("")}</div>`
        : "";
      const altPart = !on
        ? ""
        : alt.days.length
          ? `<h4>Zeiten für ${weekText(alt.days)}</h4>${this._slots(scope, alt, preview?.alt, true)}`
          : `<p class="tip" style="margin-top:10px">Wähle mindestens einen Tag.</p>`;
      return `<div data-key="times">
        ${on ? `<h4 class="which">${rest.length ? `Zeiten für ${weekText(rest)}` : "Diese Zeiten gelten an keinem Tag"}</h4>` : ""}
        ${this._slots(scope, schedule, preview)}
        <div class="other" data-key="other">
          <div class="pair"><div>Andere Zeiten an bestimmten Tagen<small>${
            on ? "Es zählt der Tag, an dem das Licht angeht." : "Zum Beispiel am Wochenende."
          }</small></div>${this._switch("alt", on, "Andere Zeiten an bestimmten Tagen", id)}</div>
          ${chips}${altPart}
        </div>
      </div>`;
    }
    _slots(scope, schedule, preview, alt = false) {
      return `<div class="slots">${Object.entries(SLOTS)
        .map(([slot, meta]) => {
          const config = schedule[slot];
          const view = preview?.[slot] || {};
          const points = config.enabled
            ? this._point(scope, slot, "on", config.on, view.on, alt) +
              this._point(scope, slot, "off", config.off, view.off, alt) +
              (preview && !view.valid
                ? `<p class="note">Entfällt heute, weil Aus nicht nach Ein liegt.</p>`
                : "")
            : "";
          return `<section>
            <div class="slot-head"><ha-icon icon="${meta.icon}"></ha-icon><strong>${meta.name}</strong>
            ${this._switch("slot", config.enabled, `${meta.name} schalten`, `data-id="${esc(scope)}" data-value="${slot}" ${alt ? `data-alt="1"` : ""}`)}</div>
            ${points}
          </section>`;
        })
        .join("")}</div>`;
    }
    _summary(schedule, preview) {
      return `<div class="summary">${Object.entries(SLOTS)
        .map(([slot, meta]) => {
          const view = preview[slot];
          const text = !schedule[slot].enabled
            ? "Aus"
            : view.valid
              ? `${this._clockText(view.on)} – ${this._clockText(view.off)}`
              : "Entfällt heute";
          const none = !schedule[slot].enabled || !view.valid;
          return `<div><span>${meta.name}</span><em class="${none ? "none" : ""}">${text}</em></div>`;
        })
        .join("")}</div>`;
    }
    /* Selten Gebrauchtes, zugeklappt. Was aktiv ist, steht in der Zeile. */
    _more(id, active, content) {
      const key = `${id}:more`;
      const open = this._open.has(key);
      return `<div class="more" data-key="more">
        <button class="fold" data-act="open" data-id="${key}" aria-expanded="${open}">
          <strong>Weitere Einstellungen<small>${active.filter(Boolean).join(" · ") || "Nichts eingeschaltet"}</small></strong>
          <span class="hint">${open ? "Schließen" : "Ändern"}</span>
        </button>
        ${open ? content : ""}
      </div>`;
    }
    _groupMore(group) {
      const { soc, soc_entity: sensor } = this._data;
      const { season } = group;
      const low = soc !== null && soc < group.soc_min;
      const battery = low
        ? `Akku ${Math.round(soc)} %, morgens bleibt es aus`
        : `Morgens aus unter ${group.soc_min} % Akku`;
      return this._more(
        group.id,
        [
          season?.enabled && `${dayText(season.start)} bis ${dayText(season.end)}`,
          sensor && group.soc_enabled && battery,
          group.fade.enabled && "Weiches Dimmen",
        ],
        this._season(group) +
          this._soc(group) +
          this._fade(
            group.id,
            group.fade,
            group.circuits.map((c) => c.entity_id),
            (eid) => !!group.circuits.find((c) => c.entity_id === eid).light.brightness
          )
      );
    }
    _motionMore(motion) {
      const hours = motion.permanent_hours;
      return this._more(
        "motion",
        [motion.fade.enabled && "Weiches Dimmen", hours ? `Dauerlicht endet nach ${hours} h` : "Dauerlicht ohne Ende"],
        `${this._fade("motion", motion.fade, [...new Set(motion.zones.flatMap((z) => z.lamps))], () => true)}
        <div class="soc" data-key="hours">
          <div class="txt">Dauerlicht endet nach (Stunden)<span>${
            hours ? "Ab dem Einschalten." : "Bei 0 bleibt es an, bis du es ausschaltest."
          }</span></div>
          ${this._stepper("hours-step", "hours", hours, 1, "Dauerlicht Stunden")}
        </div>`
      );
    }
    _soc(group) {
      if (!this._data.soc_entity) return "";
      const { soc } = this._data;
      const id = `data-id="${group.id}"`;
      const value = soc === null ? "unbekannt" : `${Math.round(soc)} %`;
      let hint = `Akku jetzt ${value}`;
      if (group.soc_enabled && soc !== null && soc < group.soc_min) {
        hint += ", so bleibt es morgens aus";
      }
      return `<div class="soc">
        <div class="txt">Morgens Akku beachten<span>${hint}</span></div>
        ${this._switch("soc", group.soc_enabled, "Morgens Akku beachten", id)}
        ${
          group.soc_enabled
            ? `<div class="limit"><span>Aus lassen unter (%)</span>${this._stepper("soc-step", "soc", group.soc_min, 5, "Mindest-Ladestand", id)}</div>`
            : ""
        }
      </div>`;
    }
    _season(group) {
      if (!group.season) return "";
      const { season } = group;
      const id = `data-id="${group.id}"`;
      const pick = (part, label) => {
        const [month, day] = season[part].split("-").map(Number);
        const days = Array.from({ length: DAYS[month - 1] }, (_, i) => i + 1);
        return `<div><span>${label}</span>
          <select data-field="season" ${id} data-part="${part}" data-unit="day" aria-label="${label}: Tag">${days
            .map((d) => `<option value="${d}" ${d === day ? "selected" : ""}>${d}.</option>`)
            .join("")}</select>
          <select data-field="season" ${id} data-part="${part}" data-unit="month" aria-label="${label}: Monat">${MONTHS.map(
            (m, i) => `<option value="${i + 1}" ${i + 1 === month ? "selected" : ""}>${m}</option>`
          ).join("")}</select></div>`;
      };
      const hint = !season.enabled
        ? "Aus: Die Zeiten gelten das ganze Jahr."
        : group.paused
          ? `Pause bis ${dayText(season.start)}`
          : `Aktiv bis einschließlich ${dayText(season.end)}`;
      return `<div class="soc" data-key="season">
        <div class="txt">Nur in diesem Zeitraum<span>${hint}</span></div>
        ${this._switch("season", season.enabled, "Nur in diesem Zeitraum", id)}
        ${season.enabled ? `<div class="dates">${pick("start", "Von")}${pick("end", "Bis")}</div>` : ""}
      </div>`;
    }
    _fade(id, fade, lamps, ready) {
      const attrs = `data-id="${id}"`;
      const fits = lamps.filter(
        (eid) => (this._hass.states[eid]?.attributes.supported_features || 0) & CAN_FADE && ready(eid)
      ).length;
      const need = id === "motion" ? "Die Lampe muss weiche Übergänge können." : "Nötig sind weiche Übergänge und eine feste Helligkeit.";
      const hint = fade.enabled
        ? `Wirkt bei ${fits} von ${lamps.length} Lampen.${fits < lamps.length ? ` ${need}` : ""}`
        : "Nur die Helligkeit, die Farbe wechselt sofort.";
      const row = (part, label) =>
        `<div class="limit"><span>${label} (Sekunden)</span>${this._stepper("fade-step", "fade", fade[part], 1, `Weiches ${label}`, `${attrs} data-part="${part}"`)}</div>`;
      return `<div class="soc" data-key="fade">
        <div class="txt">Weiches Dimmen<span>${hint}</span></div>
        ${this._switch("fade", fade.enabled, "Weiches Dimmen", attrs)}
        ${fade.enabled ? row("on", "Einschalten") + row("off", "Ausschalten") : ""}
      </div>`;
    }
    /* Was die Lampe kann, meldet Home Assistant in supported_color_modes. */
    _abilities(id) {
      const modes = this._lampsOf(id)
        .filter((eid) => eid.startsWith("light."))
        .flatMap((eid) => this._hass.states[eid]?.attributes.supported_color_modes || []);
      return {
        dim: modes.some((m) => !["onoff", "unknown"].includes(m)),
        temp: modes.includes("color_temp"),
        rgb: modes.some((m) => COLOR_MODES.includes(m)),
      };
    }
    _badge(circuit) {
      const { dim, temp, rgb } = this._abilities(circuit.entity_id);
      const { brightness, color } = circuit.light;
      const text = dim && brightness ? `${brightness} %` : "";
      let tone = "";
      if (temp && color?.type === "temp") tone = white(color.kelvin);
      if (rgb && color?.type === "rgb") tone = hex(color.rgb);
      if (!text && !tone) return "";
      return `<span class="badge" style="display:inline">${text}${tone ? `<i style="background:${tone}"></i>` : ""}</span>`;
    }
    _light(eid, light, part = "") {
      const id = `data-id="${esc(eid)}" ${part ? `data-part="${part}"` : ""}`;
      const can = this._abilities(eid);
      if (!can.dim) {
        return part ? `<p class="tip">Diese Lampen lassen sich nur ein- und ausschalten.</p>` : "";
      }
      const { brightness, color } = light;
      const slider = (field, min, max, step, value, track, label) =>
        `<input type="range" data-key="${field}" data-field="${field}" ${id} min="${min}" max="${max}" step="${step}" value="${value}" style="--track:${track}" aria-label="${label}">`;
      let html = `<div class="lrow"><span>Helligkeit</span><output>${brightness ? `${brightness} %` : "Wie zuletzt"}</output>
        ${this._switch("fix-brightness", !!brightness, "Feste Helligkeit", id)}</div>`;
      if (brightness) {
        html += slider("brightness", 1, 100, 1, brightness, "linear-gradient(90deg,var(--night),var(--lit))", "Helligkeit in Prozent");
      }
      const types = [["last", "Wie zuletzt"], can.temp && ["temp", "Weißton"], can.rgb && ["rgb", "Farbe"]].filter(Boolean);
      if (types.length > 1) {
        const type = color?.type || "last";
        const [min, max] = this._range(eid);
        const kelvin = type === "temp" ? clamp(color.kelvin, min, max) : 0;
        html += `<div class="lrow" data-key="color"><span>Lichtfarbe</span><output>${
          type === "temp" ? `${kelvin} K` : ""
        }</output>${
          type === "rgb"
            ? `<input type="color" data-field="rgb" ${id} value="${hex(color.rgb)}" aria-label="Eigene Farbe">`
            : ""
        }</div>
        <div class="seg full">${types
          .map(
            ([k, v]) =>
              `<button data-act="color-type" ${id} data-value="${k}" aria-pressed="${k === type}">${v}</button>`
          )
          .join("")}</div>`;
        if (type === "temp") {
          const steps = [0, 0.25, 0.5, 0.75, 1].map((p) => white(min + (max - min) * p));
          html += slider("kelvin", min, max, 50, kelvin, `linear-gradient(90deg,${steps.join(",")})`, "Farbtemperatur in Kelvin");
        }
        if (type === "rgb") {
          html += `<div class="colors">${COLORS.map(
            (c) =>
              `<button data-act="color" ${id} data-value="${c}" style="--c:${c}" aria-pressed="${c === hex(color.rgb)}" aria-label="Farbe ${c}"></button>`
          ).join("")}</div>`;
        }
      }
      return `<div class="light" data-key="light${part}">${part ? "" : "<h3>Licht beim Einschalten</h3>"}${html}</div>`;
    }
    _circuit(group, circuit) {
      const eid = circuit.entity_id;
      const state = this._hass.states[eid];
      const on = state?.state === "on";
      const ready = state && state.state !== "unavailable";
      const friendly = state?.attributes.friendly_name || eid;
      const name = circuit.name || friendly;
      const open = this._open.has(eid);
      const idle = group.mode === "off" || circuit.mode === "off";
      const id = `data-id="${esc(eid)}"`;
      const icon =
        state?.attributes.icon || (group.id === "saison" ? "mdi:string-lights" : "mdi:outdoor-lamp");
      const modes = Object.entries(MODES)
        .map(
          ([k, v]) =>
            `<button data-act="mode" ${id} data-value="${k}" aria-pressed="${k === circuit.mode}">${v}</button>`
        )
        .join("");
      const body =
        circuit.mode === "own" && circuit.schedule
          ? this._times(eid, circuit.schedule, circuit.preview)
          : `<p class="tip">${
              circuit.mode === "off"
                ? "Dieser Kreis wird nicht automatisch geschaltet."
                : "Schaltet mit den gemeinsamen Zeiten."
            }</p>`;
      return `<div class="row ${on ? "on" : ""}" data-key="${esc(eid)}">
        <div class="line">
          <button class="open" data-act="open" ${id} aria-expanded="${open}">
            <ha-icon icon="${esc(icon)}"></ha-icon>
            <span class="name"><b>${esc(name)}${this._badge(circuit)}</b><span>${esc(this._status(group, circuit))}${
              circuit.mode === "own" ? ` · <span class="own" style="display:inline">Eigene Zeiten</span>` : ""
            }</span></span>
          </button>
          ${this._switch("lamp", on, `${name} von Hand schalten`, `${id} ${ready ? "" : "disabled"}`, "lamp")}
        </div>
        ${this._bar(circuit.windows, { idle })}
        ${
          open
            ? `<div class="detail" data-key="detail">
                <div class="seg full">${modes}</div>
                ${body}
                ${this._light(eid, circuit.light)}
                <div class="field"><label>Name</label>
                  <input type="text" maxlength="60" data-field="name" ${id} value="${esc(circuit.name || "")}" placeholder="${esc(friendly)}" aria-label="Name"></div>
              </div>`
            : ""
        }
      </div>`;
    }
    _all(group) {
      const states = group.circuits.map((c) => this._hass.states[c.entity_id]?.state);
      const lit = states.filter((s) => s === "on").length;
      const ready = states.some((s) => s && s !== "unavailable");
      const text = !lit ? "Alle aus" : lit === states.length ? "Alle an" : `${lit} von ${states.length} an`;
      return `<div class="all ${lit ? "on" : ""}" data-key="all">
        <ha-icon icon="mdi:lightbulb-group"></ha-icon>
        <div class="txt">Alle Lampen<span>${text}</span></div>
        ${this._switch("all", lit > 0, `Alle Lampen ${group.name} schalten`, `data-id="${group.id}" ${ready ? "" : "disabled"}`, "lamp")}
      </div>`;
    }
    get _admin() {
      return !!this._hass.user?.is_admin;
    }
    _addLamps(group, text) {
      if (!this._admin) return "";
      return `<button class="add" data-key="add" data-act="edit-lamps" data-id="${group.id}"><ha-icon icon="mdi:plus"></ha-icon>${text}</button>`;
    }
    _addZone() {
      if (!this._admin) return "";
      return `<button class="add" data-key="add" data-act="edit-zone" data-id=""><ha-icon icon="mdi:plus"></ha-icon>Bewegungsmelder hinzufügen</button>`;
    }
    _group(group) {
      if (!group.circuits.length) {
        return `<section class="card" data-key="${group.id}"><h2>${esc(group.name)}</h2>
          <p class="empty" style="margin-top:8px">Noch keine Lampen ausgewählt.</p>${this._addLamps(group, "Lampen hinzufügen")}</section>`;
      }
      const off = group.mode === "off";
      const next = group.next;
      const count = next ? next.on.length + next.off.length : 0;
      const nextText = off
        ? "Zeitsteuerung ist aus"
        : next
          ? `Nächste Schaltung ${this._at(next.at)}: ${count} ${count === 1 ? "Kreis" : "Kreise"} ${
              next.on.length && next.off.length ? "schalten" : next.on.length ? "ein" : "aus"
            }`
          : group.paused
            ? `Saisonpause bis ${dayText(group.season.start)}`
            : "Keine Schaltung geplant";
      const open = this._open.has(group.id);
      const { alt } = group.schedule;
      const useAlt = !!alt && group.preview.alt_today;
      const week = alt?.enabled
        ? weekText(WEEK.map((_, i) => i).filter((i) => alt.days.includes(i) === useAlt))
        : "";
      const modes = [["auto", "Automatik"], ["off", "Aus"]]
        .map(
          ([k, v]) =>
            `<button data-act="mode" data-id="${group.id}" data-value="${k}" aria-pressed="${k === group.mode}">${v}</button>`
        )
        .join("");
      return `<section class="card group" data-key="${group.id}">
        <div class="head">
          <div><h2>${esc(group.name)}</h2><div class="sub">${esc(nextText)}</div></div>
          <div class="seg">${modes}</div>
        </div>
        ${this._all(group)}
        <div class="block">
          ${this._bar(group.windows, { big: true, idle: off })}
          <div class="ticks"><span>0</span><span>6</span><span>12</span><span>18</span><span>24</span></div>
          ${this._summary(useAlt ? group.schedule.alt : group.schedule, useAlt ? group.preview.alt : group.preview)}
          ${week ? `<p class="tip" style="margin-top:8px">Heute gelten die Zeiten für ${week}.</p>` : ""}
          <button class="fold" data-act="open" data-id="${group.id}" aria-expanded="${open}">
            <strong>Gemeinsame Zeiten</strong><span class="hint">${open ? "Schließen" : "Ändern"}</span>
          </button>
          ${open ? this._times(group.id, group.schedule, group.preview) : ""}
        </div>
        ${this._groupMore(group)}
        <div class="list" data-key="list">${group.circuits.map((c) => this._circuit(group, c)).join("")}${this._addLamps(group, "Lampen hinzufügen oder entfernen")}</div>
      </section>`;
    }

    /* ------------------------------------------------------ Bewegungsmelder */
    _nowMinutes() {
      return minutes(this._clockText(new Date().toISOString()));
    }
    _currentPart(windows) {
      const now = this._nowMinutes();
      const last = [...windows].reverse().find((w) => minutes(w.start) <= now);
      return (last || windows[windows.length - 1]).slot;
    }
    _dayBar(windows, small = false) {
      const parts = windows.flatMap((w) => {
        const [a, b] = [minutes(w.start), minutes(w.end)];
        if (a === b) return windows.every((x) => x.start === w.start) ? [[w.slot, 0, 1440]] : [];
        return a < b ? [[w.slot, a, b]] : [[w.slot, a, 1440], [w.slot, 0, b]];
      });
      const html = parts
        .map(([slot, a, b]) => {
          const label = b - a >= 170 ? DAY[slot].name : "";
          return `<i class="${slot}" style="left:${((a / 1440) * 100).toFixed(2)}%;width:${(((b - a) / 1440) * 100).toFixed(2)}%;background:${DAY[slot].color}">${label}</i>`;
        })
        .join("");
      const text = windows.map((w) => `${DAY[w.slot].name} ab ${w.start}`).join(", ");
      return `<div class="day ${small ? "small" : ""}" role="img" aria-label="${text}">${html}<b style="left:${((this._nowMinutes() / 1440) * 100).toFixed(2)}%"></b></div>`;
    }
    _starts(id, starts, windows) {
      return `<div class="starts">${Object.entries(DAY)
        .map(([slot, meta]) => {
          const end = windows.find((w) => w.slot === slot)?.end;
          return `<div><i style="background:${meta.color}"></i><span>${meta.name}<small>bis ${end}</small></span>
            <input type="time" data-field="start" data-id="${esc(id)}" data-part="${slot}" value="${starts[slot]}" aria-label="${meta.name} beginnt um"></div>`;
        })
        .join("")}</div>`;
    }
    _number(eid) {
      const value = Number.parseFloat(this._hass.states[eid]?.state);
      return Number.isFinite(value) ? value : null;
    }
    _zoneStatus(zone, part) {
      if (this._data.motion.mode === "off" || !zone.enabled) return "Ausgeschaltet";
      if (zone.permanent) {
        return zone.permanent_until
          ? `Dauerlicht bis ${this._when(zone.permanent_until)}`
          : "Dauerlicht, bis du es ausschaltest";
      }
      const states = zone.motions.map((eid) => this._hass.states[eid]?.state).filter(Boolean);
      if (!states.length) return "Melder nicht gefunden";
      const moving = this._isMoving(zone);
      if (zone.active && moving) {
        return zone.lit ? "Bewegung, Licht an" : "Bewegung, Lampen leuchten schon";
      }
      if (zone.lit && zone.until) return `Keine Bewegung, Licht bis ${this._clockText(zone.until)}`;
      if (zone.blocked) return `Gesperrt durch „${this._nameOf(zone.blocker)}“`;
      if (states.every((s) => s === "unavailable")) return "Melder nicht erreichbar";
      if (!moving) return "Keine Bewegung";
      if (!zone.slots[part].enabled) return `Bewegung, ${DAY[part].name} ohne Licht`;
      const lux = zone.lux ? this._number(zone.lux) : null;
      if (zone.lux_enabled && lux !== null && lux >= zone.lux_max) return "Bewegung, aber hell genug";
      return "Bewegung";
    }
    _lastMotion(iso) {
      if (!iso) return "noch keine erfasst";
      const at = new Date(iso);
      const today = new Date(this._data.day_start);
      const time = this._clockText(iso);
      if (at >= today) return `heute ${time}`;
      if (today - at <= 86400000) return `gestern ${time}`;
      return `${this._fmt(iso, { weekday: "short", day: "2-digit", month: "2-digit" })} ${time}`;
    }
    _battery(zone) {
      if (!zone.battery) return null;
      const state = this._hass.states[zone.battery]?.state;
      const level = this._number(zone.battery);
      const binary = zone.battery.startsWith("binary_sensor.");
      const low = binary ? state === "on" : level !== null && level < 20;
      const text = binary
        ? low ? "Batterie schwach" : state === "off" ? "Batterie gut" : "Batterie unbekannt"
        : level === null ? "Batterie unbekannt" : `Batterie ${Math.round(level)} %`;
      return { low, text };
    }
    /* Eine Zeile je Melder: Zustand, Lux und nur eine schwache Batterie */
    _zoneLine(zone, part) {
      const status = this._zoneStatus(zone, part);
      const last = this._lastMotion(zone.last_motion).replace("heute ", "");
      const parts = [
        status !== "Keine Bewegung" ? status : zone.last_motion ? `Zuletzt ${last}` : "Noch keine Bewegung",
      ];
      const lux = zone.lux ? this._number(zone.lux) : null;
      if (lux !== null) parts.push(`${Math.round(lux)}\u00a0lx`);
      const battery = this._battery(zone);
      const warn = battery?.low ? ` · <span class="low">${battery.text.replace(/ /g, "\u00a0")}</span>` : "";
      return esc(parts.join(" · ")) + warn;
    }
    _zoneMeta(zone) {
      const items = [
        `<span class="last"><ha-icon icon="mdi:history"></ha-icon>Letzte Bewegung: ${this._lastMotion(zone.last_motion)}</span>`,
      ];
      if (zone.lux) {
        const lux = this._number(zone.lux);
        items.push(`<span><ha-icon icon="mdi:brightness-6"></ha-icon>${lux === null ? "Lux unbekannt" : `${Math.round(lux)} lx`}</span>`);
      }
      const battery = this._battery(zone);
      if (battery) {
        const { low, text } = battery;
        items.push(`<span class="${low ? "low" : ""}"><ha-icon icon="${low ? "mdi:battery-alert-variant-outline" : "mdi:battery"}"></ha-icon>${text}</span>`);
      }
      if (zone.motions.length > 1) {
        items.push(`<span><ha-icon icon="mdi:motion-sensor"></ha-icon>${zone.motions.length} Sensoren</span>`);
      }
      const n = zone.lamps.length;
      items.push(`<span><ha-icon icon="mdi:lightbulb-outline"></ha-icon>${n} ${n === 1 ? "Lampe" : "Lampen"}</span>`);
      return `<div class="meta">${items.join("")}</div>`;
    }
    _sensitivity(zone, id) {
      const state = zone.sensitivity && this._hass.states[zone.sensitivity];
      if (!state) return "";
      const domain = zone.sensitivity.split(".")[0];
      const name = (option) => {
        const text = this._hass.formatEntityState?.(state, option) ?? option;
        return text === option ? LEVELS[option] || option : text;
      };
      let control;
      if (state.state === "unavailable") control = "Nicht erreichbar";
      else if (domain.endsWith("select")) {
        control = `<select data-field="sens" ${id} aria-label="Bewegungsempfindlichkeit">${(state.attributes.options || [])
          .map((o) => `<option value="${esc(o)}" ${o === state.state ? "selected" : ""}>${esc(name(o))}</option>`)
          .join("")}</select>`;
      } else if (domain.endsWith("number")) {
        control = this._stepper("sens-step", "sens", esc(state.state), state.attributes.step || 1, "Bewegungsempfindlichkeit", id);
      } else control = esc(name(state.state));
      return `<section class="part" data-key="sens"><div class="pair"><div>Bewegungsempfindlichkeit</div>${control}</div></section>`;
    }
    _blocker(zone, id) {
      if (!zone.blocker) return "";
      const [on, off] = BLOCK_TEXT[zone.blocker.split(".")[0]] || ["Ein", "Aus"];
      const button = (value, text) =>
        `<button data-act="block-when" ${id} data-value="${value}" aria-pressed="${zone.block_when === value}">${text}</button>`;
      return `<section class="part" data-key="block">
        <div class="pair"><div>Sperre: ${esc(this._nameOf(zone.blocker))}<small>${
          zone.blocked ? "Gesperrt, bei Bewegung geht kein Licht an." : "Zurzeit nicht gesperrt."
        }</small></div></div>
        <div class="pair"><div>Sperren bei</div><div class="seg">${button("on", on)}${button("off", off)}</div></div>
      </section>`;
    }
    _luxPart(zone, id) {
      if (!zone.lux) {
        return `<section class="part" data-key="lux"><p class="tip">Ohne Lux-Sensor schaltet dieser Melder allein auf Bewegung, auch tagsüber.</p></section>`;
      }
      const lux = this._number(zone.lux);
      const now = lux === null
        ? "Lux-Wert unbekannt, gilt als dunkel"
        : `Jetzt ${Math.round(lux)} lx${zone.lux_enabled ? (lux < zone.lux_max ? ", dunkel genug" : ", zu hell") : ""}`;
      return `<section class="part" data-key="lux">
        <div class="pair"><div>Nur bei Dunkelheit einschalten<small>${now}</small></div>
          ${this._switch("flip", zone.lux_enabled, "Nur bei Dunkelheit einschalten", `${id} data-value="lux_enabled"`)}</div>
        ${
          zone.lux_enabled
            ? `<div class="pair"><div>Einschalten unter (Lux)</div>
                <input class="exact" type="number" data-field="lux-exact" ${id} value="${zone.lux_max}" aria-label="Lux-Schwelle"></div>
              <input type="range" data-field="lux" ${id} min="0" max="100" step="1" value="${posOf(zone.lux_max)}" style="--track:linear-gradient(90deg,var(--night),var(--dawn) 55%,var(--day))" aria-label="Lux-Schwelle">`
            : ""
        }</section>`;
    }
    _zoneRow(zone) {
      const id = `data-id="${esc(zone.id)}"`;
      const now = this._currentPart(zone.windows);
      const part = this._parts.get(zone.id) || now;
      const open = this._open.has(zone.id);
      const moving = this._isMoving(zone);
      const slot = zone.slots[part];
      const names = (list) => esc(list.map((eid) => this._nameOf(eid)).join(", "));
      const tabs = Object.entries(DAY)
        .map(
          ([k, v]) =>
            `<button class="${k === now ? "now" : ""}" data-act="part" ${id} data-value="${k}" aria-pressed="${k === part}">${v.name}</button>`
        )
        .join("");
      const range = zone.windows.find((w) => w.slot === part);
      const usable = this._data.motion.mode !== "off" && zone.enabled;
      const lasting = `data-act="flip" ${id} data-value="permanent" aria-pressed="${zone.permanent}"`;
      const bulb = `<ha-icon icon="${zone.permanent ? "mdi:lightbulb-on" : "mdi:lightbulb-on-outline"}"></ha-icon>`;
      const detail = `<div class="detail" data-key="detail">
        ${this._zoneMeta(zone)}
        ${usable ? `<button class="lasting" ${lasting}>${bulb}${zone.permanent ? "Dauerlicht an" : "Dauerlicht"}</button>` : ""}
        <section class="part" data-key="parts">
          <h3>Licht je Tageszeit</h3>
          <div class="seg full">${tabs}</div>
          <div class="pair"><div>Licht bei Bewegung<small>${range.start} bis ${range.end}${part === now ? ", jetzt aktiv" : ""}</small></div>
            ${this._switch("part-on", slot.enabled, `${DAY[part].name}: Licht bei Bewegung`, `${id} data-part="${part}"`)}</div>
          ${
            slot.enabled
              ? `<div class="pair" data-key="delay-${part}"><div>Leuchtdauer (Minuten)<small>${
                  slot.delay
                    ? "Ab erkannter Bewegung. Bei anhaltender Bewegung bleibt das Licht länger an."
                    : "Geht aus, sobald keine Bewegung mehr erkannt wird."
                }</small></div>${this._stepper("delay-step", "delay", slot.delay, 1, `${DAY[part].name}: Leuchtdauer in Minuten`, `${id} data-part="${part}"`)}</div>
                ${this._light(zone.id, slot.light, part)}`
              : ""
          }
        </section>
        ${this._luxPart(zone, id)}
        <section class="part" data-key="after">
          <div class="pair"><div>Leuchtende Lampen anpassen<small>${
            zone.adjust
              ? "Lampen, die schon an sind, wechseln bei Bewegung auf dieses Licht und danach zurück."
              : "Lampen, die schon an sind, bleiben unverändert."
          }</small></div>
            ${this._switch("flip", zone.adjust, "Leuchtende Lampen anpassen", `${id} data-value="adjust"`)}</div>
        </section>
        <section class="part" data-key="starts">
          <h3>Zeitfenster</h3>
          <div class="seg full">
            <button data-act="starts" ${id} data-value="shared" aria-pressed="${!zone.starts}">Gemeinsam</button>
            <button data-act="starts" ${id} data-value="own" aria-pressed="${!!zone.starts}">Eigene</button>
          </div>
          ${zone.starts ? this._dayBar(zone.windows, true) + this._starts(zone.id, zone.starts, zone.windows) : ""}
        </section>
        ${this._sensitivity(zone, id)}
        ${this._blocker(zone, id)}
        <section class="part" data-key="lamps">
          <p class="tip">Lampen: ${names(zone.lamps)}</p>
          <p class="tip">${zone.motions.length > 1 ? "Sensoren" : "Sensor"}: ${names(zone.motions)}</p>
          ${this._admin ? `<button class="link" data-act="edit-zone" ${id}><ha-icon icon="mdi:pencil"></ha-icon>Sensoren, Lampen oder Sperre ändern</button>` : ""}
        </section>
      </div>`;
      return `<div class="row slim ${zone.lit ? "on" : moving ? "moving" : ""}" data-key="${esc(zone.id)}">
        <div class="line">
          <button class="open" data-act="open" ${id} aria-expanded="${open}">
            <ha-icon icon="${moving ? "mdi:motion-sensor" : "mdi:motion-sensor-off"}"></ha-icon>
            <span class="name"><b>${esc(zone.name)}</b><span>${this._zoneLine(zone, now)}</span></span>
          </button>
          ${usable ? `<button class="bulb" data-key="bulb" ${lasting} title="Dauerlicht" aria-label="Dauerlicht ${esc(zone.name)}">${bulb}</button>` : ""}
          ${this._switch("flip", zone.enabled, `${zone.name} aktiv`, `${id} data-value="enabled"`)}
        </div>
        ${open ? detail : ""}
      </div>`;
    }
    _motion() {
      const motion = this._data.motion;
      if (!motion.zones.length) {
        return `<section class="card" data-key="motion"><h2>Bewegungsmelder</h2>
          <p class="empty" style="margin-top:8px">Noch kein Bewegungsmelder angelegt.</p>${this._addZone()}</section>`;
      }
      const off = motion.mode === "off";
      const open = this._open.has("motion");
      const moving = motion.zones.filter((z) => this._isMoving(z)).length;
      const now = DAY[this._currentPart(motion.windows)].name;
      const text = off
        ? "Bewegungssteuerung ist aus"
        : moving
          ? `Jetzt ${now}, Bewegung an ${moving} ${moving === 1 ? "Melder" : "Meldern"}`
          : `Jetzt ${now}, keine Bewegung`;
      const modes = [["auto", "Automatik"], ["off", "Aus"]]
        .map(
          ([k, v]) =>
            `<button data-act="mode" data-id="motion" data-value="${k}" aria-pressed="${k === motion.mode}">${v}</button>`
        )
        .join("");
      return `<section class="card" data-key="motion">
        <div class="head"><div><h2>Bewegungsmelder</h2><div class="sub">${text}</div></div><div class="seg">${modes}</div></div>
        <div class="block">
          ${this._dayBar(motion.windows)}
          <div class="ticks"><span>0</span><span>6</span><span>12</span><span>18</span><span>24</span></div>
          <button class="fold" data-act="open" data-id="motion" aria-expanded="${open}">
            <strong>Gemeinsame Zeitfenster</strong><span class="hint">${open ? "Schließen" : "Ändern"}</span></button>
          ${open ? this._starts("motion", motion.starts, motion.windows) : ""}
        </div>
        ${this._motionMore(motion)}
        <div class="list" data-key="list">${motion.zones.map((z) => this._zoneRow(z)).join("")}${this._addZone()}</div>
      </section>`;
    }

    _render() {
      if (!this._hass) return;
      this.toggleAttribute("dark", !!this._hass.themes?.darkMode);
      const wanted = AREAS[this._config.bereich || "alle"].show;
      // Leere Bereiche nur dort zeigen, wo man sie gezielt füllen kann
      const fill = this._admin && (this.panel || wanted.length === 1);
      const groups = (this._data?.groups || []).filter(
        (g) => wanted.includes(g.id) && (g.circuits.length || fill)
      );
      const motion = !!this._data && wanted.includes("motion");
      const error = this._error ? `<p class="error" role="alert">${esc(this._error)}</p>` : "";
      let html;
      let shown = [];
      if (!groups.length && !motion) {
        html = `<section class="card">${
          error ||
          `<p class="empty">${
            this._data
              ? "Noch keine Lampen ausgewählt. Ein Administrator kann sie in der Seitenleiste unter Beleuchtung Zeitsteuerung hinzufügen."
              : "Wird geladen …"
          }</p>`
        }</section>`;
      } else {
        // Breite Ansicht: Lampen Zeit und Saison nebeneinander unter einem Register
        const merge = this._wide && groups.length > 1;
        const ids = [...(merge ? ["times"] : groups.map((g) => g.id)), ...(motion ? ["motion"] : [])];
        const tab = ids.includes(this._tab) ? this._tab : ids[0];
        const tabs =
          ids.length > 1
            ? `<div class="tabs" role="tablist" data-key="tabs">${ids
                .map(
                  (k) =>
                    `<button role="tab" data-act="tab" data-value="${k}" aria-selected="${k === tab}"><ha-icon icon="${TABS[k].icon}"></ha-icon>${TABS[k].name}</button>`
                )
                .join("")}</div>`
            : "";
        shown = tab === "times" ? groups : groups.filter((g) => g.id === tab);
        html = tabs + error + (tab === "motion" ? this._motion() : shown.map((g) => this._group(g)).join(""));
      }
      this._root.classList.toggle("wide", this._wide);
      this._root.classList.toggle("two", shown.length > 1);
      const next = document.createElement("div");
      next.innerHTML = html;
      morph(this._root, next, this.shadowRoot.activeElement);
    }
  }
  customElements.define("aussenbeleuchtung-card", LightingCard);

  class LightingPanel extends HTMLElement {
    constructor() {
      super();
      this.attachShadow({ mode: "open" }).innerHTML = `
        <style>
          :host { display:block; min-height:100%; background:var(--primary-background-color); }
          header { position:sticky; top:0; z-index:2; height:var(--header-height,56px);
            display:flex; align-items:center; gap:8px; padding:0 12px;
            background:var(--app-header-background-color,var(--primary-color));
            color:var(--app-header-text-color,#fff);
            border-bottom:var(--app-header-border-bottom,none); }
          h1 { font-size:20px; font-weight:400; margin:0; }
          main { max-width:1320px; margin:0 auto; padding:16px 12px 32px; }
        </style>
        <header><ha-menu-button></ha-menu-button><h1>Beleuchtung Zeitsteuerung</h1></header>
        <main><aussenbeleuchtung-card></aussenbeleuchtung-card></main>`;
      this._menu = this.shadowRoot.querySelector("ha-menu-button");
      this._card = this.shadowRoot.querySelector("aussenbeleuchtung-card");
      this._card.panel = true;
    }
    set hass(hass) {
      this._menu.hass = hass;
      this._card.hass = hass;
    }
    set narrow(narrow) { this._menu.narrow = narrow; }
  }
  customElements.define("aussenbeleuchtung-panel", LightingPanel);

  window.customCards = window.customCards || [];
  window.customCards.push({
    type: "aussenbeleuchtung-card",
    name: "Beleuchtung Zeitsteuerung",
    description: "Zeitsteuerung und Bewegungsmelder für Lampen und Saisonbeleuchtung",
    preview: false,
  });
})();
