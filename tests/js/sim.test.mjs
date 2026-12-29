/* docs/js/sim.js: the simulations that run in the reader's browser, held to the
   Python ones they copy. */
import "./globals.mjs";
import assert from "node:assert/strict";
import { beforeEach, test } from "node:test";
import { bundle, seed } from "./bundles.mjs";
import { DROP_CLASSES, dropIn, dropInPrep, eventProj, expected, replay, roundSd, seasonPart } from "../../docs/js/sim.js";

beforeEach(() => seed(7));
const near = (a, b, by, what) => assert.ok(Math.abs(a - b) <= by, `${what}: ${a} against ${b}`);

for (const [name, { meta, rows }] of Object.entries(bundle("model.json"))) {
  test(`the score model is scoremodel.py's (${name})`, () => {
    for (const r of rows) {
      const at = `rating ${r.rating}, ${r.rounds} rounds`;
      const sd = roundSd(meta, r.rating);
      near(expected(meta, r.rating, r.rounds, 1000), r.expected, 1e-9, `expected, ${at}`);
      near(sd * Math.sqrt(r.rounds), r.spread, 1e-9, `spread, ${at}`);
      const part = seasonPart(meta, sd, r.rounds, 1);
      near(part.shift, r.season, 1e-9, `season, ${at}`);
      near(Math.hypot(part.shift, part.sd), r.spread, 1e-9, `season and event together, ${at}`);
    }
  });
}

for (const div of ["mpo", "fpo"]) {
  test(`${div}: somebody wins every kind of event, once`, () => {
    const d = bundle(`preseason/${div}.json`);
    const kinds = new Set(["doubles"]);                       // teams, not players
    d.events.forEach((e, i) => {
      if (kinds.has(e.cls)) return;
      kinds.add(e.cls);
      const wins = d.players.filter((p) => p.att[i] > 0.001)
        .reduce((s, p) => s + p.att[i] * eventProj(d, p, e).win, 0);
      near(wins, 1, 0.06, e.name);
    });
    assert.ok(kinds.size >= 5);
  });
}

/* The what-if in an open row: over every way the events left could go for a
   player, each as likely as the forecast has it, it should give back the
   forecast's own Auto Bid. */
test("the row's what-if agrees with the forecast", () => {
  const d = bundle("playoffs/mpo.json");
  const bubble = d.players.filter((p) => p.p_cut > 0.1 && p.p_cut < 0.9);
  assert.ok(bubble.length >= 5 && d.events.length <= 3, "too few players on the bubble, or too many events");
  let bias = 0;
  for (const p of bubble) {
    let cut = 0, pts = 0;
    for (let ways = 0; ways < 2 ** d.events.length; ways++) {
      const plays = d.events.map((_, i) => !!(ways & (1 << i)));
      const chance = plays.reduce((c, on, i) => c * (on ? p.att[i] : 1 - p.att[i]), 1);
      const r = replay(d, p, new Set(d.events.filter((_, i) => plays[i]).map((e) => e.tid)));
      cut += chance * r.pCut; pts += chance * r.meanPts;
    }
    near(cut, p.p_cut, 0.06, `${p.name} Auto Bid`);
    near(pts / p.mean_pts, 1, 0.04, `${p.name} points`);
    bias += (cut - p.p_cut) / bubble.length;
  }
  near(bias, 0, 0.015, "all of them together");
});

test("playing one more event never hurts", () => {
  const d = bundle("live/mpo.json");
  const all = new Set(d.events.map((e) => e.tid));
  for (const p of d.players.filter((q) => q.p_cut > 0.1 && q.p_cut < 0.9).slice(0, 5)) {
    const none = replay(d, p, new Set()), every = replay(d, p, all);
    assert.ok(every.pCut > none.pCut && every.meanPts > none.meanPts, p.name);
  }
});

/* The What-if tab: an invented player with a real one's rating and starts
   should have about the real one's season. Only about: they are added to the
   field rather than swapped in, and start a whole number of events. */
for (const div of ["mpo", "fpo"]) {
  test(`${div}: a copy of a real player does about as well as they do`, () => {
    const d = bundle(`preseason/2027_${div}.json`);
    const prep = dropInPrep(d);
    for (const p of d.players.filter((q, i) => i % 5 === 0 && q.exp_starts > 8)) {
      const cfg = { rating: p.model_rating ?? p.rating };
      for (const c of DROP_CLASSES) {
        cfg[c] = Math.round(d.schedule.filter((e) => e.ei != null && e.cls === c).reduce((s, e) => s + p.att[e.ei], 0));
      }
      const r = dropIn(prep, cfg, 4000);
      near(r.mean_pts / p.mean_pts, 1, 0.2, `${p.name} points`);
      near(r.p_cup_win, p.p_cup_win, 0.15, `${p.name} Win Cup`);
      near(r.hist.reduce((s, x) => s + x, 0), 1, 1e-9, "every season finishes somewhere");
      near(r.strokes.reduce((s, x) => s + x, 0), 1, 1e-9, "and starts the Cup somewhere or misses it");
    }
  });

  /* ... and about the season they would have if the pipeline simulated them. */
  test(`${div}: the What-if tab agrees with the full simulation`, () => {
    const prep = dropInPrep(bundle(`preseason/2027_${div}.json`));
    for (const t of bundle("dropin.json")[div]) {
      const r = dropIn(prep, { rating: t.rating, elite: 99, elite_plus: 99, major: 99, jomez: 0 }, 12000);
      const at = `rated ${t.rating}`;
      near(r.mean_pts / t.mean_pts, 1, 0.04, `points, ${at}`);
      near(r.mean_rank, t.mean_rank, 1 + 0.04 * t.mean_rank, `rank, ${at}`);
      near(r.p_cut, t.p_cut, 0.05, `Auto Bid, ${at}`);
      near(r.p_champ, t.p_champ, 0.05, `Cup, ${at}`);
      near(r.p_cup_win, t.p_cup_win, 0.015 + 0.1 * t.p_cup_win, `Win Cup, ${at}`);
    }
  });

  test(`${div}: winnings are the prize money for the places finished`, () => {
    const d = bundle(`preseason/2027_${div}.json`), w = d.meta.whatif, cfg = { rating: d.players[3].rating, elite: 4 };
    assert.ok(w.prizes.elite[0] > w.prizes.elite[9] && w.prizes.championship[0] > w.prizes.championship[1]);
    const real = dropIn(dropInPrep(d), cfg, 3000);
    assert.ok(real.winnings > real.cup_winnings && real.cup_winnings > 0);
    w.prizes = { championship: [1] };                    // a dollar for winning the Cup
    const cup = dropIn(dropInPrep(d), cfg, 20000);
    near(cup.winnings, cup.p_cup_win, 0.01, "places at the Cup against the odds of winning it");
    w.prizes = { elite: Array(200).fill(10) };           // ten for turning up
    near(dropIn(dropInPrep(d), cfg, 500).winnings, 40, 1e-9, "four starts");
    w.prizes = undefined;                                // a bundle from before prize money
    assert.equal(dropIn(dropInPrep(d), cfg, 100).winnings, null);
  });

  test(`${div}: a better rating is a better season`, () => {
    const prep = dropInPrep(bundle(`preseason/2027_${div}.json`));
    const [lo, hi] = prep.range;
    let last = null;
    for (const rating of [lo, (lo + hi) / 2, hi]) {
      const r = dropIn(prep, { rating, elite: 4, elite_plus: 2, major: 2, jomez: 2 }, 3000);
      if (last) assert.ok(r.mean_pts > last.mean_pts && r.mean_rank < last.mean_rank, `at ${rating}`);
      last = r;
    }
  });
}
