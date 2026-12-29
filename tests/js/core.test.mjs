/* docs/js/core.js and cells.js: what a number reads as, what the URL means,
   and the two-part bundle put back together. */
import "./globals.mjs";
import assert from "node:assert/strict";
import { beforeEach, test } from "node:test";
import { MOMENTS, bundle } from "./bundles.mjs";
import { DEFAULT_SORT, dateRange, fmtPct, fmtStroke, loadDetail, loadDiv, ordinal, playoffNames, readHash, setSeason,
  state, writeHash } from "../../docs/js/core.js";
import { countedTids, eventLink, liveEvents, liveThru, shortName } from "../../docs/js/cells.js";

test("a probability only reads as certain when it is", () => {
  for (const [x, text] of [[1, "100%"], [0.9996, ">99.9%"], [0.9994, ">99%"], [0.996, ">99%"], [0.994, "99%"],
    [0.413, "41%"], [0.0994, "9.9%"], [0.0996, "10%"], [0.021, "2.1%"], [0.0004, "<0.1%"], [0, "0%"]]) {
    assert.equal(fmtPct(x), text, `${x}`);
  }
});

test("ordinals, dates and Cup scores", () => {
  assert.deepEqual([1, 2, 3, 4, 11, 12, 13, 21, 102, 111].map(ordinal),
    ["1st", "2nd", "3rd", "4th", "11th", "12th", "13th", "21st", "102nd", "111th"]);
  assert.equal(dateRange("2027-02-26", "2027-02-28"), "Feb 26–28");
  assert.equal(dateRange("2027-04-30", "2027-05-02"), "Apr 30–May 2");
  assert.deepEqual([fmtStroke(-10), fmtStroke(0)], ["−10", "E"]);
});

test("a link says the same thing it was made from", () => {
  const views = ["forecast", "possible", "race", "whatif", "tour"];
  const sorts = [DEFAULT_SORT, { key: "p_cut", dir: "asc" }];
  for (const season of [null, 2026]) for (const div of ["mpo", "fpo"]) for (const view of views)
    for (const sort of sorts) for (const pdga of [null, 75412]) {
      Object.assign(state, { season, div, view, sort });
      writeHash({ pdga });
      const said = readHash() || { season: null, div: "mpo", pdga: null, view: "forecast", sort: DEFAULT_SORT };
      const table = pdga || view === "forecast";
      assert.deepEqual(said, { season, div, pdga, view: table ? "forecast" : view,
        sort: table ? { ...sort } : { ...DEFAULT_SORT } }, location.hash);
    }
  Object.assign(state, { season: 2026, div: "fpo", view: "race", sort: { ...DEFAULT_SORT }, raceEvent: 96417 });
  writeHash();
  assert.equal(location.hash, "#2026/fpo/race?event=96417");
  assert.equal(readHash().event, 96417);
  state.view = "possible";                                    // it is the race's, not the season's
  writeHash();
  assert.equal(location.hash, "#2026/fpo/possible");
  state.raceEvent = null;
  assert.equal(readHash("#nonsense"), null);
  assert.equal(readHash("#mpo-75412").pdga, 75412);           // the first permalinks
  state.season = null;
});

/* ---------- loading ---------- */

let files, asked;
beforeEach(() => {
  asked = [];
  globalThis.fetch = async (url) => {
    const name = url.replace(/^data\//, "").replace(/\?.*/, "");
    asked.push(name);
    const body = files[name];
    return { ok: body !== undefined, status: body ? 200 : 404, headers: new Headers(),
      json: async () => structuredClone(body) };
  };
});
/* an empty page: nothing in memory for the live season */
function reopen(moment, change = {}) {
  setSeason(null);
  delete state.data.mpo; delete state.data.fpo;
  state.movers = state.race = undefined;
  files = {};
  for (const f of ["mpo.json", "mpo.core.json", "mpo.detail.json", "movers.json", "liveodds.json"]) {
    files[f] = bundle(`${moment}/${f}`);
  }
  Object.assign(files, change);
}

for (const moment of MOMENTS) {
  test(`${moment}: the split bundle, put back together, is the whole one`, async () => {
    reopen(moment);
    const d = await loadDiv("mpo");
    assert.equal(d.cutline, undefined);
    assert.ok(!asked.includes("mpo.json"), "first paint fetched the whole bundle");
    assert.equal(await loadDetail(d), d);
    const { event_names, detail, ...merged } = d;
    assert.deepEqual(merged, files["mpo.json"]);
  });
}

test("no core file: the whole bundle is read instead", async () => {
  reopen("live", { "mpo.core.json": undefined });
  assert.deepEqual(await loadDiv("mpo"), files["mpo.json"]);
});

test("a detail file from another refresh is never mixed in", async () => {
  const newer = bundle("live/mpo.json");
  newer.meta.generated = "2099-01-01T00:00:00+00:00";
  reopen("live", { "mpo.detail.json": { ...bundle("live/mpo.detail.json"), generated: newer.meta.generated,
    cutline: [1, 2, 3] }, "mpo.json": newer });
  let told = 0;
  addEventListener("dgpt:bundle", () => { told++; });
  const d = await loadDetail(await loadDiv("mpo"));
  assert.deepEqual(d.cutline, newer.cutline);
  assert.equal(state.data.mpo.meta.generated, newer.meta.generated);   // the newer one takes over
  assert.equal(told, 1);
});

/* ---------- what the bundle means ---------- */

for (const moment of MOMENTS) for (const div of ["mpo", "fpo"]) {
  test(`${moment} ${div}: the results marked as counting add up to the player's points`, () => {
    const d = bundle(`${moment}/${div}.json`);
    for (const p of d.players) {
      const counted = countedTids(p, d.meta);
      const sum = p.banked.filter((b) => counted.has(b.tid)).reduce((s, b) => s + b.pts, 0);
      assert.ok(Math.abs(sum - p.points) < 0.05, `${p.name}: ${sum} against ${p.points}`);
    }
  });
}

test("the event being played is the one marked live", () => {
  const d = bundle("live/mpo.json");
  assert.deepEqual(liveEvents(d).map((e) => e.name), ["Green Mountain Championship"]);
  assert.deepEqual(liveEvents(bundle("preseason/mpo.json")), []);
  const e = d.events.find((x) => x.tid === liveEvents(d)[0].tid);
  for (const p of d.players.filter((q) => q.live?.[e.tid])) assert.equal(liveThru(e, p.live[e.tid]), 30);
});

test("the playoffs take their names from the bundle", () => {
  assert.equal(playoffNames(bundle("live/mpo.json").meta).p1, "Ivy Hill");
  assert.equal(playoffNames({}).p1, "GMC");                   // 2026's bundles name none
});

test("event names and links", () => {
  assert.equal(shortName("DGPT Playoffs at Ivy Hill"), "Ivy Hill");
  assert.equal(shortName("DGPT Playoffs - DGPT Powerball Cup"), "DGPT Powerball Cup");
  assert.equal(shortName("2027 PDGA Champions Cup presented by Someone"), "Champions Cup");
  assert.match(eventLink(109873, "x"), /pdga\.com\/tour\/event\/109873/);
  assert.doesNotMatch(eventLink(270004, "x"), /href/);        // no PDGA page to link to yet
});
