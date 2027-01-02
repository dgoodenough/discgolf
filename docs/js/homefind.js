/* The home finder both planners share: one box that takes a ZIP code, a
   town or a street address, suggests as you type, and hands back a point.

   The look-up is geo.js's offline table (no request leaves the page for it),
   searched alongside the planner's own places: the Tour planner's routed
   venue towns, the Am planner's event towns. Those rank first and say what
   they are, because picking one matters (a routed town has real road times).

   It is a combobox: arrows move through the suggestions, Enter takes the
   highlighted one (or the first), Escape closes the list, and a tap takes
   whichever was tapped. "Use my location" asks the browser, once, when
   pressed. */

import { esc } from "./core.js";
import { loadTowns, loadZips, nearestTown, search, townLabel } from "./geo.js";

const NOTE = "ZIP code, town or address. Looked up on this device: nothing you type is sent anywhere.";

function finderHtml(id, value, placeholder) {
  return `<div class="hf" id="${id}-box">
      <input id="${id}" class="hf-in" type="search" role="combobox" aria-autocomplete="list"
        aria-expanded="false" aria-controls="${id}-list" aria-describedby="${id}-note" autocomplete="off"
        spellcheck="false" enterkeyhint="search" placeholder="${esc(placeholder)}" value="${esc(value || "")}">
      <ul id="${id}-list" class="hf-list" role="listbox" hidden></ul>
    </div>
    <button type="button" class="tp-max hf-locate" id="${id}-locate">Use my location</button>
    <span class="hf-note tp-unit" id="${id}-note">${NOTE}</span>`;
}

/* The combobox itself, for any list (planstars.js finds events with it):
   `find(q)` gives the suggestions, { label, sub, kind } with kind "hint" for
   one that can't be picked; `pick(hit)`; `clear()` when the box is emptied;
   `typed(q, render)` on each keystroke, to draw again once something loads. */
function wireCombo(root, id, { find, pick: picked, clear = () => {}, typed: onType = () => {} }) {
  const input = root.querySelector(`#${id}`), list = root.querySelector(`#${id}-list`);
  let hits = [], at = -1, frame = 0, typed = false;

  const close = () => {
    list.hidden = true;
    input.setAttribute("aria-expanded", "false");
    input.removeAttribute("aria-activedescendant");
  };
  const mark = (i) => {
    at = i;
    list.querySelectorAll("[role=option]").forEach((li, k) => li.setAttribute("aria-selected", String(k === i)));
    if (i >= 0) input.setAttribute("aria-activedescendant", `${id}-o${i}`);
    else input.removeAttribute("aria-activedescendant");
  };
  const render = () => {
    const q = input.value.trim();
    if (!q) { hits = []; close(); return; }
    hits = find(q);
    if (!hits.length) { close(); return; }
    list.innerHTML = hits.map((h, i) => (h.kind === "hint"
      ? `<li class="hf-hint" role="presentation">${esc(h.label)}</li>`
      : `<li id="${id}-o${i}" role="option" aria-selected="false" data-i="${i}">${esc(h.label)}${h.sub
        ? ` <span class="hf-sub">${esc(h.sub)}</span>` : ""}</li>`)).join("");
    list.hidden = false;
    input.setAttribute("aria-expanded", "true");
    mark(-1);
  };
  const refresh = () => {
    cancelAnimationFrame(frame);
    frame = requestAnimationFrame(render);
    onType(input.value, render);
  };
  const pick = (h) => {
    if (!h || h.kind === "hint") return;
    close();
    typed = false;
    picked(h);
  };

  input.addEventListener("input", () => {
    typed = true;
    if (!input.value.trim()) { close(); clear(); return; }
    refresh();
  });
  input.addEventListener("keydown", (e) => {
    const opts = hits.map((h, i) => (h.kind === "hint" ? -1 : i)).filter((i) => i >= 0);
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      if (list.hidden) { render(); return; }
      e.preventDefault();
      const k = opts.indexOf(at), step = e.key === "ArrowDown" ? 1 : -1;
      mark(opts[(k + step + opts.length) % opts.length] ?? -1);
    } else if (e.key === "Enter") {
      e.preventDefault();
      if (list.hidden) render();
      pick(hits[at >= 0 ? at : opts[0]]);
    } else if (e.key === "Escape") {
      close();
    }
  });
  // pointerdown, not click: the input's blur would close the list first
  list.addEventListener("pointerdown", (e) => {
    const li = e.target.closest("[data-i]");
    if (!li) return;
    e.preventDefault();
    pick(hits[+li.dataset.i]);
  });
  // unless the reader is back in it by then
  input.addEventListener("blur", () => setTimeout(() => { if (document.activeElement !== input) close(); }, 150));
  return { redraw: () => { if (typed) render(); } };
}

/* Wire a finder rendered by finderHtml. `places()` returns the planner's own
   [{ label, lat, lon, kind, sub }]; `onPick(home)` gets { label, lat, lon,
   kind } or, when the box is cleared, null. */
function wireFinder(root, id, { places = () => [], onPick }) {
  const input = root.querySelector(`#${id}`), note = root.querySelector(`#${id}-note`);
  const box = wireCombo(root, id, {
    find: (q) => search(q, places()),
    pick: (h) => {
      input.value = h.kind === "zip" && h.sub ? `${h.label} · ${h.sub}` : h.label;
      onPick({ label: input.value, lat: h.lat, lon: h.lon, kind: h.kind });
    },
    clear: () => onPick(null),
    typed: (q, render) => { if (/\d{2}/.test(q)) loadZips().then(() => render()); },
  });
  // every focus: loadTowns() is one fetch however often it is asked, and a
  // failed one is retried here rather than never
  input.addEventListener("focus", () => {
    loadTowns().then((t) => {
      note.textContent = t ? NOTE : "The town look-up didn't load; the planner's own towns still work.";
      box.redraw();
    });
  });

  root.querySelector(`#${id}-locate`).addEventListener("click", () => {
    if (!navigator.geolocation) { note.textContent = "This browser can't share a location: type a town or ZIP."; return; }
    note.textContent = "Asking the browser for your location…";
    navigator.geolocation.getCurrentPosition(async (pos) => {
      const { latitude: lat, longitude: lon } = pos.coords;
      await loadTowns();
      const t = nearestTown(lat, lon);
      input.value = t ? `Near ${townLabel(t)}` : "Your location";
      note.textContent = NOTE;
      onPick({ label: input.value, lat, lon, kind: "gps" });
    }, () => { note.textContent = "Location unavailable: type a town or ZIP instead."; });
  });
}

/* The label for a point picked off the map. */
async function pointLabel(lat, lon) {
  await loadTowns();
  const t = nearestTown(lat, lon);
  return t ? `Pin near ${townLabel(t)}` : "Pin on the map";
}

export { finderHtml, pointLabel, wireCombo, wireFinder };
