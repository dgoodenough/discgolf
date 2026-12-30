/* docs/js/sim.js: the simulations that run in the reader's browser, held to the
   Python ones they copy. */
import "./globals.mjs";
import assert from "node:assert/strict";
import { beforeEach, test } from "node:test";
import { bundle, seed } from "./bundles.mjs";
import { below, cardEvent, cardMove, cardOdds, cardSeason, DROP_CLASSES, dropIn, dropInPrep, eventProj, expected, noise, replay, roundSd, seasonPart } from "../../docs/js/sim.js";

beforeEach(() => seed(7));
const near = (a, b, by, what) => assert.ok(Math.abs(a - b) <= by, `${what}: ${a} against ${b}`);

for (const [name, { meta, rows, below: chances }] of Object.entries(bundle("model.json"))) {
  test(`the score model is scoremodel.py's (${name})`, () => {
    for (const r of rows) {
      const at = `rating ${r.rating}, ${r.rounds} rounds`;
      const sd = roundSd(meta, r.rating);
      near(expected(meta, r.rating, r.rounds, 1000), r.expected, 1e-9, `expected, ${at}`);
      near(sd * Math.sqrt(r.rounds), r.spread, 1e-9, `spread, ${at}`);
      const part = seasonPart(meta, sd, r.rounds, 1);
      near(part.shift, r.season, 1e-9, `season, ${at}`);
      near(Math.hypot(part.shift, part.sd), r.spread, 1e-9, `season and event together, ${at}`);
      if (meta.skew) near(part.skew * part.sd, meta.skew * r.spread, 1e-9, `lean, ${at}`);
      else assert.equal(part.skew, 0);
    }
    const at = below(meta.skew || 0);
    for (const [x, p] of chances) near(at(x), p, 0.0004 + 0.02 * Math.min(p, 1 - p), `P(under ${x})`);
  });
}

test("a leaning draw keeps its average and spread, and matches its own odds", () => {
  for (const k of [0, 0.5, 0.6, 0.95]) {
    const n = 200000, x = Float64Array.from({ length: n }, () => noise(k));
    const mean = x.reduce((s, v) => s + v, 0) / n;
    near(mean, 0, 0.01, `mean at ${k}`);
    near(x.reduce((s, v) => s + (v - mean) ** 2, 0) / n, 1, 0.02, `variance at ${k}`);
    for (const t of [-2, -1, 0, 2]) near(x.filter((v) => v < t).length / n, below(k)(t), 0.004, `under ${t} at ${k}`);
  }
});

/* Each of these on the forecast as it ships, and with the skewed draw on. */
const DRAWS = ["preseason", "skewed"].flatMap((when) => ["mpo", "fpo"].map((div) => [when, div]));

for (const [when, div] of DRAWS) {
  test(`${div}, ${when}: somebody wins every kind of event, once`, () => {
    const d = bundle(`${when}/${div}.json`);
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

/* The EuroTour rows' what-if, before anyone clicks, against the forecast. */
for (const [when, div] of DRAWS) {
  test(`${div}, ${when}: a EuroTour row starts from about the forecast's odds`, () => {
    const d = bundle(`${when}/et_${div}.json`);
    const racing = d.players.filter((p) => p.p_any > 0.05 && p.p_any < 0.95).filter((_, i) => i % 3 === 0);
    assert.ok(racing.length >= 5);
    let bias = 0;
    for (const p of racing) {
      const r = cardOdds(cardSeason(d, p));
      near(r.any, p.p_any, 0.15, `${p.name} a card`);
      near(r.mean_pts / p.mean_pts, 1, 0.1, `${p.name} points`);
      assert.ok(r.first <= r.full && r.full <= r.any, p.name);
      bias += (r.any - p.p_any) / racing.length;
    }
    near(bias, 0, 0.05, "all of them together");
  });

  test(`${div}, ${when}: a click in a EuroTour row does what the full simulation does`, () => {
    const d = bundle(`${when}/et_${div}.json`);
    for (const t of bundle(`${when}/cards.json`)[div]) {
      const p = d.players.find((q) => q.pdga === t.pdga), season = cardSeason(d, p);
      const was = cardOdds(season), now = cardOdds(season, t.settled);
      const at = `${p.name} ${JSON.stringify(t.settled)}`;
      assert.ok(Math.abs(t.p_any - p.p_any) > 0.08, `${at}: too small a change to test`);
      near(cardMove(p.p_any, was.any, now.any), t.p_any, 0.08, `a card, ${at}`);
      // reads about 0.04 high for a player at everything, with either draw, and
      // the two simulations behind it are 0.015 apart by luck alone
      near(cardMove(p.p_full, was.full, now.full), t.p_full, when === "skewed" ? 0.08 : 0.06, `Full Tour Card, ${at}`);
      assert.deepEqual(cardOdds(season, t.settled), now, "the same clicks, the same answer");
    }
  });

  // a minute for MPO's 400 players, so the skewed draw is held to it in FPO only
  if (when === "preseason" || div === "fpo") test(`${div}, ${when}: somebody wins every EuroTour event, once`, () => {
    const d = bundle(`${when}/et_${div}.json`), won = d.schedule.map(() => 0);
    for (const p of d.players) {
      const season = cardSeason(d, p);
      d.schedule.forEach((e) => { won[e.ei] += p.att[e.ei] * cardEvent(season, e.ei).win; });
    }
    // the page has the top of the table; the rest win now and then
    const titles = new Set(d.players.map((p) => p.nat)).size;
    d.schedule.forEach((e) => {
      const most = e.cls === "et_nat" ? titles * 1.06 : 1.06;
      assert.ok(won[e.ei] < most && won[e.ei] > (e.tour === "both" ? 0 : 0.6 * most), `${e.short}: ${won[e.ei]} of ${most}`);
    });
  });
}

test("a click moves the forecast's odds and never past 0 or 1", () => {
  assert.equal(cardMove(0.4, 0.3, 0.3), 0.4);
  assert.equal(cardMove(0.4, 0.3, 1), 1);
  assert.equal(cardMove(0.4, 0.3, 0), 0);
  assert.equal(cardMove(0, 0, 0), 0);
  assert.equal(cardMove(1, 1, 1), 1);
});

/* The What-if tab: an invented player with a real one's rating and starts
   should have about the real one's season. Only about: they are added to the
   field rather than swapped in, and start a whole number of events. */
for (const [when, div] of DRAWS) {
  test(`${div}, ${when}: a copy of a real player does about as well as they do`, () => {
    const d = bundle(`${when}/2027_${div}.json`);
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
  test(`${div}, ${when}: the What-if tab agrees with the full simulation`, () => {
    const prep = dropInPrep(bundle(`${when}/2027_${div}.json`));
    for (const t of bundle(`${when}/dropin.json`)[div]) {
      const r = dropIn(prep, { rating: t.rating, elite: 99, elite_plus: 99, major: 99, jomez: 0 }, 12000);
      const at = `rated ${t.rating}`;
      near(r.mean_pts / t.mean_pts, 1, 0.04, `points, ${at}`);
      near(r.mean_rank, t.mean_rank, 1 + 0.04 * t.mean_rank, `rank, ${at}`);
      // on the bubble it reads 5-6 points low, since a frozen field gives up no
      // points to you (measured over three seeds, with and without the pool)
      near(r.p_cut, t.p_cut, 0.09, `Auto Bid, ${at}`);
      near(r.p_champ, t.p_champ, 0.09, `Cup, ${at}`);
      near(r.p_cup_win, t.p_cup_win, 0.015 + 0.1 * t.p_cup_win, `Win Cup, ${at}`);
    }
  });

  test(`${div}, ${when}: winnings are the prize money for the places finished`, () => {
    const d = bundle(`${when}/2027_${div}.json`), w = d.meta.whatif, cfg = { rating: d.players[3].rating, elite: 4 };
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

  test(`${div}, ${when}: a better rating is a better season`, () => {
    const prep = dropInPrep(bundle(`${when}/2027_${div}.json`));
    const [lo, hi] = prep.range;
    let last = null;
    for (const rating of [lo, (lo + hi) / 2, hi]) {
      const r = dropIn(prep, { rating, elite: 4, elite_plus: 2, major: 2, jomez: 2 }, 3000);
      if (last) assert.ok(r.mean_pts > last.mean_pts && r.mean_rank < last.mean_rank, `at ${rating}`);
      last = r;
    }
  });
}
