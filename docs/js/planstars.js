/* Starred events, for both planners: the ones the reader is definitely going
   to. Every trip has to play them (tourplan-search.js `pin`), so this holds
   the list, its row in the controls, and the star beside an event's name.

   And the opposite: events to skip, which no trip plays (one that doesn't
   offer the reader's division, say, which no feed tells us). The same kind of
   list, and never the same event in both.

   Kept in this browser's storage and nowhere else, like the home. A star is
   { key, name, when, year, s, place }: enough to still say what it was if the
   event leaves the calendar, or to find it again under a new id (a likely
   repeat gets one when the PDGA lists it). */

import { esc } from "./core.js";
import { wireCombo } from "./homefind.js";

const FOUND = 8;

class Stars {
  constructor(storage) {
    this.storage = storage;
    try { this.list = JSON.parse(localStorage.getItem(storage) || "[]"); } catch { this.list = []; }
    if (!Array.isArray(this.list)) this.list = [];
  }
  save() {
    try { localStorage.setItem(this.storage, JSON.stringify(this.list)); } catch { /* private mode etc. */ }
  }
  has(key) { return this.list.some((s) => s.key === key); }
  add(star) { if (!this.has(star.key)) { this.list.push(star); this.save(); } }
  drop(key) { this.list = this.list.filter((s) => s.key !== key); this.save(); }
  toggle(star) { if (this.has(star.key)) this.drop(star.key); else this.add(star); }

  /* Follow events whose key has changed: same name, same year, within five
     weeks of where it was. `all` is every event as a star. */
  follow(all) {
    const known = new Set(all.map((e) => e.key));
    let moved = false;
    for (const s of this.list) {
      if (known.has(s.key)) continue;
      const e = all.find((x) => x.name === s.name && x.year === s.year && Math.abs(x.s - s.s) <= 35 && !this.has(x.key));
      if (e) { Object.assign(s, e); moved = true; }
    }
    if (moved) this.save();
  }
}

/* The star beside an event in an itinerary. */
const starBtn = (key, name, on) => `<button type="button" class="ps-star${on ? " on" : ""}" data-star="${esc(key)}"
  aria-pressed="${!!on}" aria-label="${on ? "Going to" : "Star"} ${esc(name)}">${on ? "★" : "☆"}</button>`;

/* The way to skip an event, after its place in an itinerary. */
const skipBtn = (key, name) => ` · <button type="button" class="ps-skip" data-skip="${esc(key)}" aria-label="Skip ${esc(name)}">skip</button>`;

/* The controls' row of skipped events: there only while there are some. */
const skipRowHtml = (id) => `<div class="tp-row ps-row" id="${id}-row" hidden><span class="tp-label">Skipping</span>
    <div class="ps-list ps-skips" id="${id}"></div></div>`;

const skipChips = (list) => [...list].sort((a, b) => a.s - b.s).map((s) =>
  `<span class="ps-chip off"><span>${esc(s.name)} <span class="tp-unit ps-when">${esc(s.when)}</span></span><button type="button"
    data-unskip="${esc(s.key)}" aria-label="Stop skipping ${esc(s.name)}">×</button></span>`).join("") +
  (list.length > 1 ? `<button type="button" class="tp-max" data-unskip-all>Clear all</button>` : "");

/* The controls' row: a box that finds any event, and what is starred so far.
   `why(star)` says what keeps a star out of the trip, or "". */
const rowHtml = (id) => `<div class="tp-row ps-row"><label class="tp-label" for="${id}">Going to</label>
    <div class="hf" id="${id}-box">
      <input id="${id}" class="hf-in" type="search" role="combobox" aria-autocomplete="list" aria-expanded="false"
        aria-controls="${id}-list" autocomplete="off" spellcheck="false" enterkeyhint="search"
        placeholder="Find an event you're definitely playing">
      <ul id="${id}-list" class="hf-list" role="listbox" hidden></ul>
    </div>
    <div class="ps-list" id="${id}-stars"></div></div>`;

function chipsHtml(stars, why) {
  if (!stars.length) return `<span class="tp-unit">Star an event, here or in a trip below, and every trip is planned around it.</span>`;
  return [...stars].sort((a, b) => a.s - b.s).map((s) => {
    const no = why(s);
    return `<span class="ps-chip${no ? " off" : ""}"><b>★</b> <span>${esc(s.name)} <span class="tp-unit ps-when">${esc(s.when)}</span><span class="tp-unit">${no
      ? ` · ${esc(no)}` : ""}</span></span><button type="button" data-unstar="${esc(s.key)}" aria-label="Remove ${esc(s.name)}">×</button></span>`;
  }).join("");
}

/* Every typed word somewhere in an event's name or place; ones whose name
   starts that way first, then by date. */
function findEvents(q, all) {
  const plain = (t) => t.toLowerCase().normalize("NFD").replace(/[\u0300-\u036f]/g, "");
  const words = plain(q).split(/[\s,]+/).filter(Boolean);
  if (!words.length || q.trim().length < 2) return [];
  const hits = all.filter((e) => { const t = plain(`${e.name} ${e.place}`); return words.every((w) => t.includes(w)); });
  const first = (e) => (plain(e.name).startsWith(plain(q.trim())) ? 0 : 1);
  return hits.sort((x, y) => first(x) - first(y) || x.s - y.s).slice(0, FOUND);
}

/* Wire the row. `all()` is every event that could be starred, as stars;
   `changed()` runs after any change to the list. Starring one that was being
   skipped stops that. */
function wireStars(root, id, stars, { all, why, changed, skips }) {
  const draw = () => { root.querySelector(`#${id}-stars`).innerHTML = chipsHtml(stars.list, why); };
  const input = root.querySelector(`#${id}`);
  wireCombo(root, id, {
    find: (q) => {
      const hits = findEvents(q, all()).map((e) => ({ ...e, label: e.name, sub: `${e.when} · ${e.place}` }));
      return hits.length || q.trim().length < 2 ? hits : [{ label: "No event by that name", kind: "hint" }];
    },
    pick: ({ label, sub, ...star }) => { input.value = ""; skips.drop(star.key); stars.add(star); changed(); },
  });
  root.querySelector(`#${id}-stars`).addEventListener("click", (e) => {
    const x = e.target.closest("[data-unstar]");
    if (x) { stars.drop(x.dataset.unstar); changed(); }
  });
  draw();
  return draw;
}

/* Wire the skipped row; `shown(s)` says whether one belongs to what is being
   planned. */
function wireSkips(root, id, skips, { shown = () => true, changed }) {
  const box = root.querySelector(`#${id}`), here = () => skips.list.filter(shown);
  const draw = () => {
    const list = here();
    root.querySelector(`#${id}-row`).hidden = !list.length;
    box.innerHTML = skipChips(list);
  };
  box.addEventListener("click", (e) => {
    const x = e.target.closest("[data-unskip]");
    if (x) skips.drop(x.dataset.unskip);
    else if (e.target.closest("[data-unskip-all]")) here().forEach((s) => skips.drop(s.key));
    else return;
    changed();
  });
  draw();
  return draw;
}

/* Taps on the stars and skips in an itinerary; `star(key)` is that event as a
   star. One listener on a box whose contents come and go. */
function wireTaps(box, stars, skips, star, changed) {
  box.addEventListener("click", (e) => {
    const b = e.target.closest("[data-star], [data-skip]");
    if (!b) return;
    const s = star(b.dataset.star ?? b.dataset.skip);
    if (b.dataset.skip != null) { stars.drop(s.key); skips.add(s); } else stars.toggle(s);
    changed();
  });
}

/* Two stars that can't both be played. */
const clashHtml = ([p, e], when) => `<b>${esc(p.name)}</b> (${when(p)}) and <b>${esc(e.name)}</b> (${when(e)}) ${
  p.wk === e.wk ? "are on the same weekend" : "run into each other"}: remove one of them from <b>Going to</b> to plan around the other.`;

export { Stars, clashHtml, findEvents, rowHtml, skipBtn, skipRowHtml, starBtn, wireSkips, wireStars, wireTaps };
