/* The weekends a reader can travel, for both planners: a From and a To, and a
   calendar whose weekends, months or all can be switched on and off. No trip
   plays an event on a weekend that is off.

   A weekend is counted as the pipeline counts them (dgpt/amplan.py
   `weekend_ord`): the Sunday nearest an event's last day, in weeks since the
   first Sunday of 1970. What is off is kept per season, in this browser's
   storage and nowhere else. From and To are not kept: they are the first and
   the last weekend that is on, so the two ways of saying it can't disagree. */

import { dateRange, plural } from "./core.js";

const SUNDAY = 3;                                  // 4 January 1970, as a day
const weekendOf = (day) => Math.round((day - SUNDAY) / 7);
const dayOf = (y, m, d) => Date.UTC(y, m, d) / 864e5;
const isoOf = (day) => new Date(day * 864e5).toISOString().slice(0, 10);
const label = (w) => dateRange(isoOf(w * 7 + SUNDAY - 1), isoOf(w * 7 + SUNDAY));

/* A season's weekends, New Year's to New Year's. */
function weekendsOf(year) {
  const first = weekendOf(dayOf(year, 0, 1)), last = weekendOf(dayOf(year, 11, 31));
  return Array.from({ length: last - first + 1 }, (_, i) => first + i);
}

class Weekends {
  constructor(storage) {
    this.storage = storage;
    try { this.off = JSON.parse(localStorage.getItem(storage) || "{}") || {}; } catch { this.off = {}; }
  }
  /* The season's weekends that are off, and on. */
  out(year) { return Array.isArray(this.off[year]) ? this.off[year] : []; }
  has(year, w) { return !this.out(year).includes(w); }
  on(year) { const out = new Set(this.out(year)); return weekendsOf(year).filter((w) => !out.has(w)); }
  set(year, on) {
    const keep = new Set(on);
    this.off[year] = weekendsOf(year).filter((w) => !keep.has(w));
    try { localStorage.setItem(this.storage, JSON.stringify(this.off)); } catch { /* private mode etc. */ }
  }
  /* Start (or end) at weekend `w`. What is past it goes off; what opens up
     between it and the old start (or end) comes on. Past the old other end,
     it is from there to the season's. */
  from(year, w) {
    const on = this.on(year), late = on.length && on[on.length - 1] < w, first = late ? Infinity : on[0] ?? Infinity;
    this.set(year, weekendsOf(year).filter((x) => x >= w && (x < first || on.includes(x))));
  }
  to(year, w) {
    const on = this.on(year), early = on.length && on[0] > w, last = early ? -Infinity : on[on.length - 1] ?? -Infinity;
    this.set(year, weekendsOf(year).filter((x) => x <= w && (x > last || on.includes(x))));
  }
}

const weeksRowHtml = (id) => `<div class="tp-row pw-row"><span class="tp-label">When</span>
    <select id="${id}-from" class="am-to" aria-label="First weekend"></select><span class="tp-unit">to</span>
    <select id="${id}-to" class="am-to" aria-label="Last weekend"></select>
    <button type="button" class="tp-max" id="${id}-pick" aria-expanded="false" aria-controls="${id}-grid">Pick weekends</button>
    <span class="tp-unit" id="${id}-sum"></span>
    <div class="pw-grid" id="${id}-grid" hidden></div></div>`;

const MONTHS = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split(" ");

/* The calendar: a line a month, by the weekend's Saturday. */
function gridHtml(year) {
  const months = [];
  for (const w of weekendsOf(year)) {
    const sat = new Date((w * 7 + SUNDAY - 1) * 864e5), y = sat.getUTCFullYear(), key = `${y}-${sat.getUTCMonth()}`;
    if (!months.length || months[months.length - 1].key !== key) {
      months.push({ key, name: MONTHS[sat.getUTCMonth()] + (y === year ? "" : ` ’${String(y).slice(2)}`), ws: [] });
    }
    months[months.length - 1].ws.push([w, sat.getUTCDate()]);
  }
  return `<div class="pw-all"><button type="button" class="tp-max" data-pw="all">All</button>
      <button type="button" class="tp-max" data-pw="none">None</button>
      <span class="tp-unit">Tap a weekend, by its Saturday, or a whole month.</span></div>` +
    months.map((m) => `<div class="pw-month"><button type="button" class="pw-name" data-pw="month" data-w="${m.ws.map(([w]) => w).join()}"
      aria-label="All of ${m.name}">${m.name}</button>${m.ws.map(([w, d]) =>
      `<button type="button" class="pw-w" data-pw="one" data-w="${w}" aria-pressed="false" aria-label="${label(w)}">${d}</button>`).join("")}</div>`).join("");
}

/* Wire the row. `year()` is the season being planned; `changed()` runs after
   any change. Returns draw, for when the season changes. */
function wireWeeks(root, id, weekends, { year, changed }) {
  const part = (p) => root.querySelector(`#${id}-${p}`);
  const grid = part("grid"), pick = part("pick");
  const draw = () => {
    const y = year(), all = weekendsOf(y), on = weekends.on(y);
    const options = (cur) => (on.length ? "" : `<option value="" selected>—</option>`) + all.map((w) =>
      `<option value="${w}"${w === cur ? " selected" : ""}>${label(w)}</option>`).join("");
    part("from").innerHTML = options(on[0]);
    part("to").innerHTML = options(on[on.length - 1]);
    part("sum").textContent = on.length === all.length ? "all season" : `${on.length} of ${plural(all.length, "weekend")}`;
    // redrawn only for another season, so a tap keeps the focus where it was
    if (grid.dataset.year !== String(y)) { grid.innerHTML = gridHtml(y); grid.dataset.year = y; }
    grid.querySelectorAll(".pw-w").forEach((b) => b.setAttribute("aria-pressed", String(weekends.has(y, +b.dataset.w))));
  };
  const act = () => { draw(); changed(); };
  part("from").addEventListener("change", (e) => { weekends.from(year(), +e.target.value); act(); });
  part("to").addEventListener("change", (e) => { weekends.to(year(), +e.target.value); act(); });
  pick.addEventListener("click", () => {
    grid.hidden = !grid.hidden;
    pick.setAttribute("aria-expanded", String(!grid.hidden));
  });
  grid.addEventListener("click", (e) => {
    const b = e.target.closest("[data-pw]");
    if (!b) return;
    const y = year(), on = new Set(weekends.on(y)), ws = (b.dataset.w || "").split(",").map(Number);
    if (b.dataset.pw === "all") weekends.set(y, weekendsOf(y));
    else if (b.dataset.pw === "none") weekends.set(y, []);
    else {
      const off = ws.every((w) => on.has(w));      // a month partly on comes on
      ws.forEach((w) => (off ? on.delete(w) : on.add(w)));
      weekends.set(y, on);
    }
    act();
  });
  draw();
  return draw;
}

export { Weekends, weekendOf, weekendsOf, weeksRowHtml, wireWeeks };
