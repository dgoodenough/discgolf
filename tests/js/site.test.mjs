/* The site, opened in a browser at three moments of a season, on a desktop and
   on a phone. The first half looks at every tab; the second does what readers
   do. */
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import path from "node:path";
import { after, before, describe, test } from "node:test";
import { DOCS, MOMENTS, bundle } from "./bundles.mjs";
import { DESKTOP, NARROW, PHONE, launch, open, serve } from "./browser.mjs";

const VIEWS = ["forecast", "possible", "race", "scorecard", "whatif", "euro", "rookies", "tour", "am"];
const ARCHIVED = ["forecast", "possible", "race", "scorecard"];
const sites = {};
let browser;
describe("the site", { concurrency: 4 }, () => {

before(async () => {
  browser = await launch();
  for (const m of MOMENTS) sites[m] = await serve(m);
});
after(async () => {
  await browser?.close();
  await Promise.all(Object.values(sites).map((s) => s.close()));
});

/* The view is up: its section shows, with something in it that isn't a "Loading…". */
const shown = (page, view) => page.waitForFunction((v) => {
  const el = document.querySelector(`#view-${v}`);
  return !el.hidden && el.innerText.trim().length > 40 && !/^\s*Loading/.test(el.innerText);
}, view);

async function go(page, view) {
  const side = page.locator(`#side-nav [data-side=${view === "tour" || view === "am" ? "plan" : "pro"}]`);
  if (!(await side.getAttribute("aria-current"))) await side.click();
  const button = page.locator(`#view-seg [data-view=${view}]`);
  if (!(await button.isVisible())) await page.locator("#view-more").click();
  await button.click();
  await shown(page, view);
}

/* What no view may ever show: a missing field printed as a word, a page wider
   than the screen, or two tabs at once. */
async function look(page, where) {
  await page.waitForTimeout(60);
  const found = await page.evaluate(() => {
    const holes = /\b(undefined|NaN|null|Infinity)\b|\[object /;
    const bad = [];
    const walk = document.createTreeWalker(document.querySelector("#app"), NodeFilter.SHOW_TEXT);
    while (walk.nextNode()) if (holes.test(walk.currentNode.data)) bad.push(walk.currentNode.data.trim().slice(0, 120));
    for (const el of document.querySelectorAll("#app *")) {
      for (const a of el.attributes) if (holes.test(a.value)) bad.push(`${el.tagName} ${a.name}="${a.value.slice(0, 120)}"`);
    }
    return { bad, wide: document.documentElement.scrollWidth,
      up: document.querySelectorAll("#main > section:not([hidden])").length };
  });
  assert.deepEqual(found.bad.slice(0, 5), [], `${where}: a missing value is on the page`);
  // not innerWidth: on a phone that grows with a page that is too wide
  assert.ok(found.wide <= page.viewportSize().width, `${where}: the page is ${found.wide}px wide`);
  assert.equal(found.up, 1, `${where}: tabs showing`);
  assert.deepEqual(page.wrong, [], where);
}

for (const moment of MOMENTS) for (const [device, options] of [["desktop", DESKTOP], ["phone", NARROW]]) {
  test(`${moment}, ${device}: every tab, both divisions`, async () => {
    const page = await open(browser, sites[moment], options);
    await page.goto(sites[moment].url);
    for (const view of VIEWS) {
      await go(page, view);
      await look(page, `mpo ${view}`);
      if (view === "am") continue;                  // no divisions there
      await page.locator("[data-div=fpo]").click();
      await shown(page, view);
      await look(page, `fpo ${view}`);
      await page.locator("[data-div=mpo]").click();
      await shown(page, view);
    }
    await page.context().close();
  });
}

for (const [device, options] of [["desktop", DESKTOP], ["phone", NARROW]]) {
  test(`the 2026 archive, ${device}: every tab, both divisions`, async () => {
    const page = await open(browser, sites.preseason, options);
    await page.goto(`${sites.preseason.url}#2026`);
    for (const div of ["mpo", "fpo"]) {
      await page.locator(`[data-div=${div}]`).click();
      for (const view of ARCHIVED) {
        await go(page, view);
        await look(page, `2026 ${div} ${view}`);
      }
    }
    assert.match(await page.innerText("#archive-note"), /2026 archive/);
    await page.selectOption("#season-sel", "live");
    await page.waitForFunction(() => /2027/.test(document.querySelector("#kicker").textContent));
    await page.context().close();
  });
}

/* ---------- what readers do ---------- */

const visit = (name, moment, options, run) => test(name, async () => {
  const page = await open(browser, sites[moment], options);
  try {
    await run(page, sites[moment].url);
    assert.deepEqual(page.wrong, []);
  } finally { await page.context().close(); }
});
const rows = "#forecast-table tbody tr.expandable";

visit("the table shows every player, with the bundle's own odds", "live", DESKTOP, async (page, url) => {
  await page.goto(`${url}#mpo/forecast`);
  await page.waitForSelector(rows);
  const d = bundle("live/mpo.json");
  const names = await page.locator(`${rows} .plink`).allInnerTexts();
  assert.deepEqual([...names].sort(), d.players.map((p) => p.name).sort());
  const points = await page.locator(rows).evaluateAll((trs) => trs.map((t) => +t.dataset.pdga));
  const odds = points.map((n) => d.players.find((p) => p.pdga === n).p_champ);
  assert.deepEqual(odds, [...odds].sort((a, b) => b - a), "not sorted by Cup odds");
});

visit("the Rookies tab: the race, best first, and what it sorts by", "live", NARROW, async (page, url) => {
  const race = bundle("live/mpo.json").players.filter((p) => p.roy && p.roy.p > 0).sort((a, b) => b.roy.p - a.roy.p);
  assert.ok(race.length > 1);
  await page.goto(`${url}#mpo/rookies`);
  await shown(page, "rookies");
  const names = () => page.locator("#rookie-table .plink").allInnerTexts();
  assert.deepEqual(await names(), race.map((p) => p.name));
  assert.match(await page.innerText("#headline"), /top rookie/);
  await page.click("#rookie-table th[data-key=rating]");
  assert.deepEqual(await names(), [...race].sort((a, b) => b.rating - a.rating).map((p) => p.name));
  await go(page, "forecast");                           // which puts its own headline back
  assert.match(await page.innerText("#headline"), /Powerball Cup/);
  await page.goto("about:blank");
  await page.goto(`${url}#mpo-${race[0].pdga}`);
  await page.waitForSelector("tr.detail");
  assert.match(await page.innerText("tr.detail"), /Top rookie/);
});

visit("Advanced has a Sponsor column: last season's is marked, and nobody is an empty cell", "preseason", DESKTOP, async (page, url) => {
  await page.goto(url);
  await shown(page, "forecast");
  assert.equal(await page.locator("#forecast-table th[data-key=sponsor]").count(), 0);
  await page.locator("#cols-seg button", { hasText: "Advanced" }).click();
  await page.click("#forecast-table th[data-key=sponsor]");
  const at = await page.locator("#forecast-table thead th").evaluateAll((ths) => ths.findIndex((th) => th.dataset.key === "sponsor"));
  const cell = (pdga) => page.locator(`#forecast-table tr[data-pdga="${pdga}"] td`).nth(at);
  assert.equal(await page.locator("#forecast-table tbody tr").first().getAttribute("data-pdga"), "6003");   // Discraft, first by name
  assert.match(await cell(6003).innerHTML(), /class="dim".*2026; nothing reported since.*Discraft/);
  assert.equal(await cell(6002).innerText(), "Innova");
  assert.match(await cell(6005).innerHTML(), /other brands.*Infinite Discs/);
  assert.equal(await cell(6004).innerText(), "Free agent");
  assert.equal(await cell(6006).innerText(), "");
  await look(page, "the Sponsor column");
});

visit("a bundle from before the award was forecast says so", "preseason", DESKTOP, async (page, url) => {
  await page.route(/\/data\/mpo\.core\.json/, async (route) => {
    const d = bundle("preseason/mpo.core.json");
    delete d.meta.roy;
    d.players.forEach((p) => delete p.roy);
    await route.fulfill({ json: d });
  });
  await page.goto(`${url}#mpo/rookies`);
  await shown(page, "rookies");
  assert.match(await page.innerText("#view-rookies"), /no rookie odds/);
});

/* A field the site reads and the bundle no longer has shows up as a column of
   zeroes or dashes, not as an error. By the playoffs every column says
   something, and not the same thing about everybody. */
const SAME = {                              // columns with one answer for all, and why
  live: ["Proj. dropped"],                  // too short a season to drop a result
  playoffs: ["Proj. dropped", "Ivy Hill", "Ivy Hill pts cut"],     // it has been played
};
for (const [moment, div] of [["live", "mpo"], ["live", "fpo"], ["playoffs", "mpo"]]) {
  visit(`no column is empty: ${moment} ${div}`, moment, DESKTOP, async (page, url) => {
    for (const view of ["forecast", "euro"]) {
      await page.goto("about:blank");
      await page.goto(`${url}#${div}/${view}`);
      await shown(page, view);
      if (view === "forecast") {
        await page.locator("#cols-seg button", { hasText: "Advanced" }).click();
        await page.waitForSelector("#forecast-table .spark svg");
      }
      const same = await page.evaluate((v) => {
        const table = document.querySelector(v === "forecast" ? "#forecast-table" : "#proj-euro-table");
        const rows = [...table.querySelectorAll("tbody tr.expandable")];
        return [...table.querySelectorAll("thead th")].flatMap((th, i) =>
          new Set(rows.map((r) => r.cells[i].innerText.trim() || r.cells[i].innerHTML.replace(/data-pdga="\d+"/g, ""))).size > 1
            ? [] : [th.innerText.replace(/[▲▼]/, "").trim()]);
      }, view);
      assert.deepEqual(same.filter((c) => !SAME[moment].includes(c)), [], view);
    }
  });
}

visit("a live event opens on Event odds; a link still decides", "live", DESKTOP, async (page, url) => {
  await page.goto(url);
  await shown(page, "race");
  assert.match(await page.innerText("#view-race"), /Green Mountain Championship is on now/i);
  assert.match(await page.innerText("#live-note"), /LIVE now: Green Mountain/);
  assert.ok(await page.locator("#view-race svg path").count() > 3, "no chart");
  await page.goto("about:blank");
  await page.goto(`${url}#mpo/possible`);
  await shown(page, "possible");
});

test("between seasons, Event odds does not show last season's event", async (t) => {
  // the newest recorded race is still 2026's until the first 2027 event
  const site = await serve("preseason", { "liveodds.json": path.join(DOCS, "archive/2026/data/liveodds.json") });
  t.after(() => site.close());
  const page = await open(browser, site);
  await page.goto(`${site.url}#mpo/race`);
  await shown(page, "race");
  const text = await page.innerText("#view-race");
  assert.match(text, /No event in progress\. Next is Cherry Blossom Open/);
  assert.doesNotMatch(text, /event \d{4,}/);
  assert.deepEqual(page.wrong, []);
  await page.context().close();
});

visit("a finished event keeps its odds: any of 2026's, from the dropdown", "preseason", NARROW, async (page, url) => {
  const text = () => page.innerText("#view-race");
  const says = (re) => page.waitForFunction((r) => new RegExp(r).test(document.querySelector("#view-race").innerText), re.source);
  const pick = (name) => page.locator("#race-event").evaluate((sel, n) => {
    sel.value = [...sel.options].find((o) => o.text.includes(n)).value;
    sel.dispatchEvent(new Event("change"));
  }, name);
  await page.goto(`${url}#2026/mpo/race`);
  await says(/Powerball Cup — final\. Gannon Buhr won/);
  await page.waitForFunction(() => /not recorded/.test(document.querySelector("#race-event").innerText));
  const d = JSON.parse(readFileSync(path.join(DOCS, "archive/2026/data/mpo.json"), "utf8"));
  // every points event, and the one that pays none
  assert.equal(await page.locator("#race-event option").count(), d.schedule.length + 1);
  await pick("Idlewild");
  await says(/Idlewild — final\. .+ won\./);
  assert.match(page.url(), /#2026\/mpo\/race\?event=96417$/);
  const won = d.players.find((p) => p.banked.some((b) => b.tid === 96417 && b.place === 1)).name;
  assert.ok((await text()).includes(`${won} won.`));
  assert.ok(await page.locator("#race-chart path").count() > 3, "no chart");
  const top = await page.locator("#view-race .pv-tall tbody tr").first().innerText();
  assert.ok(top.startsWith("1st") && top.includes(won) && top.includes("100%"), top);
  const places = await page.locator("#view-race .pv-tall tbody tr td:first-child").allInnerTexts();
  assert.deepEqual(places.map((t) => parseInt(t, 10)), places.map((t) => parseInt(t, 10)).sort((a, b) => a - b));
  await look(page, "a past event");
  await pick("World Championships");
  await says(/Recording started at hole \d+ of 90\. Recording stopped before the last putt/);
  await look(page, "a race recorded in part");
  const [box, sel] = await Promise.all([page.locator(".race-pick").boundingBox(), page.locator("#race-event").boundingBox()]);
  assert.ok(sel.x + sel.width <= box.x + box.width + 0.5, "the dropdown's arrow is cut off");
  await pick("Ledgestone");
  await says(/weren't recorded, so there is no chart/);
  await look(page, "a race never recorded");
  await pick("United States Disc Golf Championship");
  await says(/United States Disc Golf Championship — final\. .+ won\. Not a DGPT points event/);
  await look(page, "a past event with no points");
  await page.click("#division-seg [data-div=fpo]");         // which FPO didn't play
  await says(/Powerball Cup — final/);
  await page.goBack();
  await page.goBack();
  await says(/Ledgestone/);
  await page.reload();
  await says(/Ledgestone.* weren't recorded/s);
});

visit("Event odds lists the season's events, and says when one starts", "preseason", NARROW, async (page, url) => {
  await page.goto(`${url}#mpo/race`);
  await shown(page, "race");
  const d = bundle("preseason/mpo.json");
  const next = d.schedule.find((e) => !e.completed);
  assert.equal(await page.locator("#race-event option").count(), d.schedule.length + 1);   // and "Pick an event"
  await page.selectOption("#race-event", String(next.tid));
  assert.match(await page.innerText("#view-race"), /Its chart starts with the first scores/);
  await look(page, "an event to come");
});

visit("opening a player, and changing what they play", "playoffs", DESKTOP, async (page, url) => {
  const d = bundle("playoffs/mpo.json");
  const p = d.players.filter((x) => x.p_cut > 0.3 && x.p_cut < 0.8)[0];
  await page.goto(`${url}#mpo-${p.pdga}`);
  const cut = page.locator("#wf-cut");
  await page.waitForFunction(() => !document.querySelector("#wf-cut")?.classList.contains("dim"));
  const model = await cut.innerText();
  assert.equal(model, `${Math.round(p.p_cut * 100)}%`);
  const ticked = page.locator(".wf-box:enabled:checked");
  while (await ticked.count()) await ticked.first().uncheck();
  assert.match(await page.innerText("#wf-swing"), /▼/, "staying home cost them nothing");
  await page.click("#wf-reset");
  assert.equal(await cut.innerText(), model);
  await look(page, "an open row");
  await page.locator(`tr[data-pdga="${p.pdga}"]`).click({ position: { x: 5, y: 5 } });
  await page.waitForSelector("#wf-cut", { state: "detached" });
});

visit("a player who wasn't on tour last season can be looked up", "preseason", DESKTOP, async (page, url) => {
  const p = bundle("preseason/mpo.json").players.find((x) => x.name === "Newface Two");
  assert.ok(p.pool && p.exp_starts > 0 && !bundle("preseason/mpo.core.json").players.find((x) => x.pdga === p.pdga).att);
  // a link opens the row before the half with their events in it has landed
  await page.goto(`${url}#mpo-${p.pdga}`);
  await page.waitForSelector("#wf-cut");
  const row = page.locator(`tr[data-pdga="${p.pdga}"]`);
  assert.equal(await row.locator("td").first().innerText(), "–");
  assert.match(await page.innerText("tr.detail"), /Not on tour last season/);
  const box = page.locator(".wf-box:enabled");
  assert.equal(await page.locator(".wf-box:enabled:checked").count(), 0);
  for (let i = 0; i < await box.count(); i++) await box.nth(i).check();
  assert.match(await page.innerText("#wf-swing"), /▲/, "a full season did nothing for them");
});

visit("finding a player, sorting, and going back", "live", DESKTOP, async (page, url) => {
  await page.goto(`${url}#fpo/forecast`);
  await page.waitForSelector(rows);
  await page.fill("#fc-q", "handley");
  await page.press("#fc-q", "Enter");
  await page.waitForSelector("#wf-cut");
  assert.equal(new URL(page.url()).hash, "#fpo-133547");
  await page.locator('#forecast-table th[data-key="points"]').click();
  assert.match(page.url(), /sort=points\.desc/);
  await go(page, "possible");
  await go(page, "scorecard");
  await page.goBack();
  await shown(page, "possible");
  await page.goBack();
  await shown(page, "forecast");
  assert.match(page.url(), /#fpo.*sort=points\.desc/);
});

for (const [hash, view, becomes] of [["#mpo/next", "forecast", ""], ["#2027/fpo", "forecast", "#fpo"],
  ["#1999/mpo", "forecast", ""], ["#2026/mpo/whatif", "forecast", "#2026"], ["#fpo/euro", "euro", "#fpo/euro"],
  ["#2026/mpo/rookies", "forecast", "#2026"]]) {
  visit(`an old or odd link still opens something: ${hash}`, "preseason", DESKTOP, async (page, url) => {
    await page.goto(url + hash);
    await shown(page, view);
    assert.equal(new URL(page.url()).hash, becomes);
  });
}

visit("a phone: players on the first screen, tabs behind More, tips on a tap", "preseason", PHONE, async (page, url) => {
  await page.goto(url);
  await page.waitForSelector(rows);
  const first = await page.locator(rows).first().boundingBox();
  assert.ok(first.y + first.height < PHONE.viewport.height, `the first player is ${Math.round(first.y)}px down`);
  assert.equal(await page.locator("[data-view=whatif]").isVisible(), false);
  await go(page, "whatif");
  const [, who] = /starts from (.+)'s projected/.exec(await page.innerText("#view-whatif"));
  const bid = bundle("preseason/2027_mpo.json").players.find((p) => p.name === who).p_cut;
  assert.ok(bid > 0.3 && bid < 0.7, `it starts from ${who}, whose Auto Bid is ${bid}, not from the bubble`);
  assert.match(await page.locator('[data-key="winnings"] .wi-tile-v').innerText(), /^\$[\d,]+$/);
  assert.match(await page.innerText("#view-more"), /What if/);
  // clear of the screen's edge first: a tap that has to scroll there closes what it opened
  const mark = page.locator("#view-whatif [data-tip]").first();
  await mark.evaluate((el) => el.scrollIntoView({ block: "center", behavior: "instant" }));
  await page.waitForTimeout(100);
  await mark.tap();
  assert.ok(await page.locator("#spark-tip").isVisible(), "the explanation did not open");
  assert.ok((await page.innerText("#spark-tip")).length > 10);
});

visit("a EuroTour row plays what-if", "preseason", DESKTOP, async (page, url) => {
  await page.goto(`${url}#mpo/euro`);
  const p = bundle("preseason/et_mpo.json").players.find((q) => q.p_any < 0.6);
  await page.click(`#proj-euro-table tr[data-pdga="${p.pdga}"] td >> nth=0`);
  const odds = async () => parseFloat((await page.innerText("[data-odds=any]")).replace(/[<>%]/g, ""));
  const model = await odds();
  assert.ok(Math.abs(model - 100 * p.p_any) < 1, `starts at ${model}, not the forecast's`);
  assert.equal(await page.locator(".wf-box").count(), p.att.length);
  await page.click("[data-wf=all]");
  assert.equal(await page.locator(".wf-box:checked").count(), p.att.length);
  assert.ok(await odds() > model + 5, "playing everything gained them nothing");
  assert.match(await page.innerText("[data-swing=any]"), /▲/);
  await page.click("[data-wf=reset]");
  assert.equal(await odds(), model);
  // the event they are likeliest to play, clicked until it says they don't
  const ei = p.att.indexOf(Math.max(...p.att)), plays = page.locator(".wf-plays").nth(ei);
  assert.match(await plays.innerText(), /%/);
  for (let i = 0; i < 2 && await plays.innerText() !== "no"; i++) await page.click(`.wf-box[data-ei="${ei}"]`);
  assert.equal(await plays.innerText(), "no");
  assert.ok(await odds() < model, "staying home cost them nothing");
});

visit("What if follows its sliders", "preseason", DESKTOP, async (page, url) => {
  await page.goto(`${url}#mpo/whatif`);
  const cup = page.locator('.wi-tile[data-key="p_cup_win"] .wi-tile-v');
  const at = async (end) => {
    await page.focus("#wi-rating");
    await page.keyboard.press(end);
    await page.waitForTimeout(150);
    return parseFloat((await cup.innerText()).replace(/[<>%]/g, ""));
  };
  const [worst, best] = [await at("Home"), await at("End")];
  assert.ok(best > worst + 5, `Win Cup ${worst}% at the bottom, ${best}% at the top`);
});

visit("the Tour planner plans from a typed town, and tells nobody", "preseason", DESKTOP, async (page, url) => {
  await page.goto(`${url}#mpo/tour`);
  await shown(page, "tour");
  const home = page.locator('#view-tour input[role="combobox"]').first();
  await home.fill("Emporia, KS");
  await page.locator('#view-tour [role="option"]').first().click();
  await page.waitForFunction(() => /Emporia/.test(document.querySelector("#view-tour").innerText));
  await page.waitForSelector("#view-tour svg path");          // the map
  // page.wrong would hold a request to anywhere else
});

visit("the Tour planner counts tour events and A-tiers apart", "preseason", PHONE, async (page, url) => {
  await page.goto(`${url}#mpo/tour`);
  await shown(page, "tour");
  // one drawing per setting; the badges are the open trip's events
  const after = async (act) => {
    const n = await page.evaluate(() => +(document.querySelector("#tp-results").dataset.drawn || 0));
    await act();
    await page.waitForFunction((was) => +document.querySelector("#tp-results").dataset.drawn > was, n);
    return page.evaluate(() => {
      const kinds = [...document.querySelectorAll(".tp-trip-block[open] .tp-cat")].map((x) => x.textContent);
      const at = (id) => +document.querySelector(id).value;
      return { atiers: kinds.filter((k) => k === "A").length, tour: kinds.filter((k) => k !== "A").length, sliders: [at("#tp-n"), at("#tp-a")] };
    });
  };
  const slide = (id, v) => after(() => page.locator(id).fill(String(v)));
  await page.waitForSelector(".tp-trip-block[open] .tp-cat");
  assert.deepEqual(await slide("#tp-a", 0), { atiers: 0, tour: 4, sliders: [4, 0] });
  assert.deepEqual(await slide("#tp-a", 2), { atiers: 2, tour: 4, sliders: [4, 2] });
  await after(() => page.click("[data-key=style] [data-v=road]"));
  const full = await after(() => page.click("#tp-fill"));
  assert.ok(full.tour > 4 && full.tour === full.sliders[0] && full.atiers === full.sliders[1]);
  await after(() => page.click("[data-key=set] [data-v=tour]"));
  assert.equal(await page.isVisible("#tp-a"), false);
});

/* The open trip's legs add up to what its heading says, give or take the rounding. */
const addsUp = async (page) => {
  const [sum, total] = await page.evaluate(() => {
    const trip = document.querySelector(".tp-trip-block[open]");
    const min = (t) => 60 * (/(\d+)h/.exec(t)?.[1] || 0) + +(/(\d+)m/.exec(t)?.[1] || 0);
    return [[...trip.querySelectorAll("tbody .tp-drive")].reduce((s, td) => s + min(td.textContent), 0) / 60,
      parseFloat(/([\d.]+) h/.exec(trip.querySelector("summary").textContent)[1])];
  });
  assert.ok(Math.abs(sum - total) <= 1.5, `the legs take ${sum} hours, the trip ${total}`);
};

visit("flying opens Europe in the Tour planner, and a map of it", "preseason", NARROW, async (page, url) => {
  await page.goto(`${url}#mpo/tour`);
  await shown(page, "tour");
  const after = async (act) => {
    // back to 0, since some of these redraw the controls and start a new count
    await page.evaluate(() => { document.querySelector("#tp-results").dataset.drawn = "0"; });
    await act();
    await page.waitForFunction(() => +document.querySelector("#tp-results").dataset.drawn > 0);
    return page.innerText("#tp-results");
  };
  await after(() => page.click("[data-key=set] [data-v=tour]"));
  await after(() => page.click("#tp-any"));
  const drive = await after(() => page.click("#tp-fill"));
  assert.ok(!/fly /.test(drive) && !/Norway/.test(drive));
  assert.equal(await page.locator("[data-key=europe]").count(), 0);
  const fly = await after(() => page.click("[data-key=travel] [data-v=fly]"));
  assert.match(fly, /fly [A-Z]{3}–[A-Z]{3}/);
  assert.match(fly, /Norway/);
  await addsUp(page);
  assert.match(fly, /then straight on/);                      // home base, but not home from Europe between events
  await page.waitForFunction(() => document.querySelectorAll("#tp-results .pm-frame").length === 2);
  assert.ok(await page.locator("#tp-results .pm-frame").nth(1).locator(".pm-stop").count() >= 2);
  await look(page, "flying");
  assert.ok(!/Norway/.test(await after(() => page.click("[data-key=europe] [data-v='0']"))));
  const back = await after(() => page.click("[data-key=travel] [data-v=car]"));
  assert.ok(!/fly |Norway/.test(back));
});

visit("the Am planner goes anywhere, as an amateur or a pro", "preseason", NARROW, async (page, url) => {
  await page.addInitScript(() => localStorage.getItem("amplan.home") || localStorage.setItem("amplan.home", JSON.stringify({ label: "Emporia, KS", lat: 38.4, lon: -96.18 })));
  await page.goto(`${url}#mpo/am`);
  await shown(page, "am");
  await page.locator("[data-key=year] button").last().click();      // the season the made-up events are in
  await page.waitForSelector("#am-itin");
  const said = () => page.innerText("#am-results");
  assert.ok(!/Oslo/.test(await said()));
  await page.selectOption("#am-to", "Norway");
  assert.match(await said(), /No matching .* in Norway that you can drive to/);
  await page.click("[data-key=travel] [data-v=fly]");
  await page.waitForFunction(() => /Oslo, Norway · fly [A-Z]{3}–OSL/.test(document.querySelector("#am-results").innerText));
  await page.waitForSelector("#am-results .pm-frame .pm-stop");
  await addsUp(page);
  await look(page, "a trip to Norway");
  // no road crosses the Gulf of Finland, short as the way is
  await page.evaluate(() => localStorage.setItem("amplan.home", JSON.stringify({ label: "Helsinki", lat: 60.17, lon: 24.94 })));
  await page.reload();
  await page.waitForSelector("#am-itin, #am-results .pv-intro");
  await page.locator("[data-key=year] button").last().click();
  await page.selectOption("#am-to", "Estonia");
  assert.match(await said(), /No matching/);
  await page.click("[data-key=travel] [data-v=fly]");
  await page.waitForFunction(() => /Tallinn, Estonia · fly HEL–TLL/.test(document.querySelector("#am-results").innerText));
  // the pro tour's stop is there for a pro, and not for an amateur
  const elite = page.locator(".am-tier[data-t=ES]");
  await page.selectOption("#am-to", "KS");
  assert.equal(await elite.isVisible(), false);
  assert.match(await page.innerText("#am-to option[value=KS]"), /\(3\)/);
  await page.click("[data-key=playing] [data-v=pro]");
  assert.equal(await elite.isVisible(), true);
  assert.match(await page.innerText("#am-to option[value=KS]"), /\(4\)/);
});

visit("a starred event is in every trip, in both planners, and stays starred", "preseason", NARROW, async (page, url) => {
  const trip = (root) => page.evaluate((r) => {
    const open = document.querySelector(`${r} .tp-trip-block[open]`);
    return open ? [...open.querySelectorAll("[data-star]")].map((x) => ({ key: x.dataset.star, on: x.getAttribute("aria-pressed") === "true" })) : [];
  }, root);
  const until = (root, test) => page.waitForFunction(([r, names]) => {
    const all = [...document.querySelectorAll(`${r} .tp-trip-block`)];
    return all.length && all.every((t) => names.every((n) => t.querySelector(`[data-star="${n}"][aria-pressed=true]`)));
  }, [root, test]);
  const find = async (id, name) => {
    await page.fill(id, name);
    await page.locator(`${id}-list [role=option]`).first().click();
  };
  await page.goto(`${url}#mpo/tour`);
  await page.waitForSelector("#tp-results .tp-trip-block");
  await find("#tp-star", "Big Easy");
  await until("#tp-results", ["Big Easy Open"]);
  await find("#tp-star", "ledgestone");
  await until("#tp-results", ["Big Easy Open", "Ledgestone Open"]);        // twenty weekends apart
  assert.ok(+await page.inputValue("#tp-w") >= 20);
  await find("#tp-star", "European Open");
  assert.match(await page.innerText("#tp-star-stars"), /European Open.*needs Fly \+ rental/s);
  await look(page, "three stars");
  await page.click("[data-key=travel] [data-v=fly]");
  await until("#tp-results", ["Big Easy Open", "European Open", "Ledgestone Open"]);
  assert.ok(!/needs/.test(await page.innerText("#tp-star-stars")));
  // two on one weekend: it says so, and one tap mends it
  const rival = bundle("preseason/tourplan.json");
  const at = rival.events.find((e) => e.name === "Ledgestone Open");
  const other = rival.events.find((e) => e.wk === at.wk && e.mpo && e !== at);
  await find("#tp-star", other.name);
  await page.waitForFunction(() => /same weekend/.test(document.querySelector("#tp-results").innerText));
  await page.click(`[data-unstar="${other.name}"]`);
  await until("#tp-results", ["Ledgestone Open"]);
  await page.reload();
  await until("#tp-results", ["Big Easy Open", "Ledgestone Open"]);

  // in the other planner, from the trip itself
  await page.evaluate(() => localStorage.setItem("amplan.home", JSON.stringify({ label: "Emporia, KS", lat: 38.4, lon: -96.18 })));
  await go(page, "am");
  await page.locator("[data-key=year] button").last().click();
  await page.waitForSelector("#am-itin [data-star]");
  assert.ok((await trip("#am-results")).every((e) => !e.on), "one planner's stars showed up in the other");
  await find("#am-star", "Test Open 17");
  await until("#am-results", ["17"]);
  const extra = (await trip("#am-results")).find((e) => !e.on).key;
  await page.click(`#am-results .tp-trip-block[open] [data-star="${extra}"]`);
  await until("#am-results", ["17", extra]);
  await page.click(`#am-results .tp-trip-block[open] [data-star="${extra}"]`);
  await page.waitForFunction(() => document.querySelectorAll("#am-star-stars .ps-chip").length === 1);
  await look(page, "a star in the Am planner");
});

visit("a skipped event is in no trip, in either planner, until it is let back in", "preseason", NARROW, async (page, url) => {
  const names = (root) => page.evaluate((r) => [...document.querySelectorAll(`${r} .tp-trip-block [data-star]`)].map((x) => x.dataset.star), root);
  const gone = (root, key) => page.waitForFunction(([r, k]) => {
    const all = [...document.querySelectorAll(`${r} .tp-trip-block [data-star]`)].map((x) => x.dataset.star);
    return all.length && !all.includes(k);
  }, [root, key]);
  await page.addInitScript(() => localStorage.setItem("amplan.home", JSON.stringify({ label: "Emporia, KS", lat: 38.4, lon: -96.18 })));
  for (const [tab, id] of [["tour", "tp"], ["am", "am"]]) {
    const root = `#${id}-results`, skip = (key) => page.click(`${root} .tp-trip-block[open] [data-skip="${key}"]`);
    const load = async () => {
      await page.reload();
      if (tab === "am") await page.locator("[data-key=year] button").last().click();
    };
    await page.goto(`${url}#mpo/${tab}`);
    await load();
    await page.waitForSelector(`${root} .tp-trip-block`);
    assert.equal(await page.isVisible(`#${id}-skip-row`), false);
    const before = await names(root), one = before[0];
    await skip(one);
    await gone(root, one);
    assert.ok(await page.isVisible(`#${id}-skip [data-unskip="${one}"]`));
    await load();                                                      // remembered
    await gone(root, one);
    const two = (await names(root))[0];
    await page.click(`${root} .tp-trip-block[open] [data-star="${two}"]`);
    await page.waitForSelector(`${root} [data-star="${two}"][aria-pressed=true]`);
    await skip(two);                                                   // no longer going to it either
    await gone(root, two);
    assert.equal(await page.locator(`#${id}-star-stars .ps-chip`).count(), 0);
    await look(page, `skipping in ${tab}`);
    await page.click(`#${id}-skip [data-unskip-all]`);
    await page.waitForFunction(([r, was]) => [...document.querySelectorAll(`${r} .tp-trip-block [data-star]`)]
      .map((x) => x.dataset.star).join() === was, [root, before.join()]);
    assert.equal(await page.isVisible(`#${id}-skip-row`), false);
    // going to one that was skipped lets it back in
    await skip(one);
    await gone(root, one);
    const chip = await page.innerText(`#${id}-skip .ps-chip`);
    await page.fill(`#${id}-star`, chip.split("\n")[0].replace(/ (Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec) .*/, ""));
    await page.locator(`#${id}-star-list [role=option]`).first().click();
    await page.waitForSelector(`${root} [data-star="${one}"][aria-pressed=true]`);
    assert.equal(await page.isVisible(`#${id}-skip-row`), false);
  }
});

visit("trips keep to the weekends that are on, in both planners", "preseason", NARROW, async (page, url) => {
  await page.addInitScript(() => localStorage.setItem("amplan.home", JSON.stringify({ label: "Emporia, KS", lat: 38.4, lon: -96.18 })));
  for (const [tab, id, months, count, later] of [["tour", "tp", ["Jun", "Jul"], 9, 27], ["am", "am", ["Feb", "Mar"], 8, 9]]) {
    const load = async () => {
      await page.reload();
      if (tab === "am") await page.locator("[data-key=year] button").last().click();
      await page.waitForSelector(`#${id}-when-grid .pw-w`, { state: "attached" });
    };
    const on = () => page.evaluate((i) => [...document.querySelectorAll(`#${i}-when-grid .pw-w[aria-pressed=true]`)].map((x) => x.dataset.w), id);
    // the weekend of each event of the trips on the page, by its Saturday
    const played = () => page.evaluate((i) => [...document.querySelectorAll(`#${i}-results .tp-trip-block[open] tr:has([data-star]) .tp-when`)]
      .map((x) => x.textContent), id);
    const settled = async (tap) => {
      const drawn = () => page.evaluate((i) => +document.querySelector(`#${i}-results`).dataset.drawn, id);
      const was = await drawn();
      await tap();
      await page.waitForFunction(([i, n]) => +document.querySelector(`#${i}-results`).dataset.drawn > n, [id, was]);
    };
    await page.goto(`${url}#mpo/${tab}`);
    await load();
    await page.waitForSelector(`#${id}-results .tp-trip-block`);
    assert.match(await page.innerText(`#${id}-when-sum`), /all season/);
    const before = await played(), n = await page.inputValue(`#${id}-n`);
    assert.ok(before.length >= 2);

    // from none, one at a time: as many events as there are weekends for
    await page.click(`#${id}-when-pick`);
    await settled(() => page.click(`#${id}-when-grid [data-pw=none]`));
    assert.match(await page.innerText(`#${id}-results`), /Pick at least two weekends/);
    await look(page, `${tab}, no weekends`);
    for (const month of months) await settled(() => page.click(`#${id}-when-grid [aria-label="All of ${month}"]`));
    assert.equal((await on()).length, count);
    assert.equal(await page.innerText(`#${id}-when-sum`), `${count} of 53 weekends`);
    await page.waitForSelector(`#${id}-results .tp-trip-block`);
    for (const when of await played()) assert.match(when, new RegExp(months.join("|")));
    // all that the two months have room for, not the two the first weekends had
    const [now, most] = await page.evaluate((i) => [+document.querySelector(`#${i}-n`).value, +document.querySelector(`#${i}-n`).max], id);
    assert.equal(now, Math.min(+n, most), "the events played did not come back");
    await look(page, `${tab}, two months`);

    // one of the trip's own weekends goes off, and stays off
    const gone = (await played())[0], [, mon, day] = gone.match(/([A-Z][a-z]+) (?:\d+–)?(\d+)$/);
    const w = Math.round((Date.parse(`${mon} ${day} 2027 UTC`) / 864e5 - 3) / 7);
    await settled(() => page.click(`#${id}-when-grid .pw-w[data-w="${w}"]`));
    assert.ok(!(await played()).includes(gone));
    await load();
    await page.waitForSelector(`#${id}-results .tp-trip-block`);
    assert.equal(await page.innerText(`#${id}-when-sum`), `${count - 1} of 53 weekends`);
    assert.ok(!(await played()).includes(gone));

    // a start later on, from the menu; a star outside it says why it is out
    const name = tab === "tour" ? "Big Easy Open" : null;
    await settled(() => page.selectOption(`#${id}-when-from`, { index: later }));
    for (const when of await played()) assert.match(when, new RegExp(months[1]));
    if (name) {
      await page.fill("#tp-star", name);
      await page.locator("#tp-star-list [role=option]").first().click();
      assert.match(await page.innerText("#tp-star-stars"), /not on your weekends/);
      assert.ok(await page.locator("#tp-results .tp-trip-block").count());
    }
    await page.click(`#${id}-when-pick`);
    if (name) await page.click("#tp-star-stars [data-unstar]");
    await settled(() => page.click(`#${id}-when-grid [data-pw=all]`));
    await page.waitForFunction(([i, k]) => document.querySelectorAll(`#${i}-results .tp-trip-block[open] [data-star]`).length === k, [id, before.length]);
    assert.equal(await page.inputValue(`#${id}-n`), n);
  }
});

visit("the Tour planner plans from the reader's own home, however they travel", "preseason", NARROW, async (page, url) => {
  const results = () => page.innerText("#tp-results");
  for (const [home, say] of [["Worcester, MA", /would rank #\d+|is outside the top/], ["Honolulu, HI", /Your best trip takes ~/]]) {
    await page.goto(`${url}#mpo/tour`);
    await page.reload();
    await page.waitForSelector("#tp-results .tp-trip-block");
    for (const travel of ["fly", "car"]) for (const style of ["road", "hub"]) {
      await page.click(`[data-key=travel] [data-v=${travel}]`);
      await page.click(`[data-key=style] [data-v=${style}]`);
      if (!(await page.inputValue("#tp-home")).includes(home)) {
        await page.waitForTimeout(300);
        await page.fill("#tp-home", home);
        await page.locator("#tp-home-list [role=option]").first().click();
      }
      // the answer for these settings, not the one before it
      const want = home === "Honolulu, HI" && travel === "car" ? /No trip .* by car: try Fly/ : say;    // nobody drives from there
      const mode = [`#tp-itin .pv-form:text-is("${style === "hub" ? "home between events" : "road trip"}")`, `#tp-itin h2:has-text("${home}")`];
      if (want === say) for (const m of mode) await page.waitForSelector(m);
      await page.waitForFunction(([way, re]) => {
        const text = document.querySelector("#tp-results").innerText;
        return text.includes(`ranked by the total ${way} of`) && new RegExp(re).test(text);
      }, [travel === "fly" ? "travel" : "driving", want.source]);
      assert.equal(await page.locator("#tp-itin .tp-trip-block").count() > 0, want === say, `${home}, ${travel}, ${style}`);
      assert.ok(!(await results()).includes("the top town's is below"));
    }
    await look(page, `from ${home}`);
  }
});

visit("a tab stays where it is when it is picked", "preseason", DESKTOP, async (page, url) => {
  await page.goto(url);
  await shown(page, "forecast");
  for (const size of [DESKTOP.viewport, NARROW.viewport]) {
    await page.setViewportSize(size);
    for (const views of [["tour", "am"], ["forecast", "possible", "race"]]) {
      const at = [];
      for (const v of views) {
        await go(page, v);
        await shown(page, v);
        const { x, y } = await page.locator("#view-seg").boundingBox();
        at.push(`${Math.round(x)},${Math.round(y)}`);
      }
      assert.equal(new Set(at).size, 1, `${size.width}px, ${views}: ${at.join(" / ")}`);
    }
  }
});

visit("the forecast and the planners are two sides, each with its own tabs", "preseason", NARROW, async (page, url) => {
  const tabs = () => page.evaluate(() => [...document.querySelectorAll("#view-seg [data-view]:not([hidden])")].map((b) => b.dataset.view));
  await page.goto(url);
  await shown(page, "forecast");
  const pro = ["forecast", "possible", "race", "scorecard", "whatif", "euro", "rookies"];
  assert.deepEqual(await tabs(), pro);
  await go(page, "race");
  await page.click("[data-side=plan]");
  await shown(page, "tour");
  assert.deepEqual(await tabs(), ["tour", "am"]);
  assert.equal(await page.isVisible("#view-more"), false);
  assert.equal(await page.isVisible("#season-sel"), false);
  assert.ok(await page.isVisible("#division-seg"));
  await go(page, "am");
  assert.equal(await page.isVisible("#division-seg"), false);     // amateurs have no MPO and FPO
  await go(page, "tour");
  await page.click("[data-side=pro]");                 // back to the tab that was open
  await shown(page, "race");
  assert.deepEqual(await tabs(), pro);
  await page.goBack();
  await shown(page, "tour");
  assert.deepEqual(await tabs(), ["tour", "am"]);
  // from an archived season, the planners are the live site's
  await page.goto(`${url}#2026/mpo/forecast`);
  await page.reload();
  await shown(page, "forecast");
  await page.click("[data-side=plan]");
  await shown(page, "tour");
  assert.ok(!/2026/.test(new URL(page.url()).hash));
  assert.equal(await page.isVisible("#archive-note"), false);
});

visit("women's-only events wait to be asked for", "preseason", NARROW, async (page, url) => {
  await page.addInitScript(() => localStorage.setItem("amplan.home", JSON.stringify({ label: "Emporia, KS", lat: 38.4, lon: -96.18 })));
  await page.goto(`${url}#mpo/am`);
  await page.locator("[data-key=year] button").last().click();
  const kansas = () => page.innerText("#am-to option[value=KS]");
  const before = await kansas();
  await page.fill("#am-star", "Ladies");
  await page.waitForSelector("#am-star-list .hf-hint");
  await page.click("[data-key=women] [data-v='1']");
  assert.notEqual(await kansas(), before);
  await page.fill("#am-star", "Ladies ");
  await page.waitForSelector("#am-star-list [role=option]");
  // straight out and back in: the list the box is closing must not take the new one with it
  await page.evaluate(() => { const i = document.querySelector("#am-star"); i.blur(); i.focus(); i.dispatchEvent(new Event("input")); });
  await page.waitForTimeout(250);
  assert.ok(await page.isVisible("#am-star-list"));
  await page.reload();
  await page.waitForSelector("[data-key=women] .active");
  assert.equal(await page.innerText("[data-key=women] .active"), "Show");
});

visit("the theme is kept", "preseason", DESKTOP, async (page, url) => {
  await page.goto(url);
  const light = () => page.evaluate(() => document.documentElement.classList.contains("ledger-light"));
  await page.click("[data-theme=light]");
  assert.equal(await light(), true);
  await page.reload();
  assert.equal(await light(), true);
  await page.click("[data-theme=dark]");
  assert.equal(await light(), false);
});

test("no signal: the last copy, and it says so", async (t) => {
  const site = await serve("live");
  t.after(() => site.close());
  const page = await open(browser, site, { ...DESKTOP, serviceWorkers: "allow" });
  await page.goto(`${site.url}#mpo/possible`);
  await shown(page, "possible");
  await page.evaluate(() => navigator.serviceWorker.ready);
  await page.waitForFunction(() => navigator.serviceWorker.controller);
  await page.reload();                              // this one goes through the worker
  await shown(page, "possible");
  await page.waitForFunction(async () => !!(await caches.match(new URL("data/mpo.core.json", location.href).href)));
  await site.close();
  await page.reload();
  await shown(page, "possible");
  await page.waitForFunction(() => /^Offline/.test(document.querySelector("#conn-note").textContent));
  await page.context().close();
});

test("the rules page", async () => {
  for (const options of [DESKTOP, PHONE]) {
    const page = await open(browser, sites.preseason, options);
    await page.goto(`${sites.preseason.url}how-it-works.html`);
    const wide = await page.evaluate(() => document.documentElement.scrollWidth);
    assert.ok(wide <= options.viewport.width, `${wide}px wide`);
    assert.deepEqual(page.wrong, []);
    await page.context().close();
  }
});

});
