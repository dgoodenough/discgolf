# Model ideas — offseason lever backlog

A running log of score-model / forecast levers to investigate. **Not a
mid-season worklist:** every change here alters published odds, so nothing gets
implemented until the offseason, after the season's predictions are frozen and
gradeable (`python -m dgpt.evaluate`). The point of writing them down now is to
capture the hunch *and the evidence that prompted it* while it's fresh.

Each entry: the hypothesis, why it would move the forecast, how the model treats
it today, how to test it against cached rounds, the confounds to rule out, and a
rough gate for "is it worth the added complexity."

Engineering hardening (pipeline robustness, testing, alerting — changes that
*don't* alter published odds) has its own backlog in [HARDENING.md](HARDENING.md).

---

## 0. The 2026 scorecard (offseason, 2026-12)

The season's snapshots graded against what happened, before any lever below
is judged. `python -m dgpt.evaluate --division MPO --bundle <final mpo.json>`
(the bundle read off the `site` branch with `git show origin/site:docs/data/mpo.json`,
never committed). The final bundle reports the season's facts as 0/1 —
`p_cut` (auto bid), `p_champ` (Cup field: 28+4 MPO, 18+2 FPO), `p_cup_win` —
and the GMC / MVP points gates come from the last history block where they
were locked at 0/1. Three things had to be fixed in `evaluate.py` first: it
crashed on the blank `p_cup_win` of every snapshot before that column existed
(2026-09-05); it scored `p_gmc`/`p_mvp` after their playoff was played, when the
sim retires them to all-zero, as a field-wide miss; and pooling snapshots
counted a bubble player fifty times. All three are handled (retired blocks
skipped, a one-row-per-player calibration table added, base-rate skill and log
loss alongside Brier).

```
Brier (skill vs base-rate forecast)   first snapshot   ~midseason      late           last open
                                      07-04, 13 in     08-03, 17 in    09-08, 21 in   09-27, 22-23 in
MPO p_champ  (in Cup field)           .0159 (.75)      .0125 (.73)     .0094 (.79)    .0053 (.88)
MPO p_cut    (auto bid)               .0089 (.84)      .0075 (.81)     .0045 (.88)    .0016 (.96)
MPO p_gmc    (top-100 gate)           .0228 (.87)      .0072 (.94)     locked
MPO p_mvp    (top-72 gate)            .0112 (.92)      .0064 (.93)     .0027 (.97)    locked
MPO p_cup_win                         —                —               .00054 (.63)   .00053 (.63)
FPO p_champ                           .0226 (.80)      .0123 (.86)     .0108 (.88)    .0047 (.95)
FPO p_cut                             .0082 (.92)      .0020 (.97)     .0014 (.98)    .00003 (1.0)
FPO p_gmc    (top-50 gate)            .0361 (.84)      .0210 (.88)     locked
FPO p_mvp    (top-36 gate)            .0444 (.75)      .0199 (.86)     .00006         locked
FPO p_cup_win                         —                —               .0032 (.33)    .0035 (.27)

Cup winners vs the last pre-Cup snapshot:
  MPO  Gannon Buhr     44.5%  favourite (next: Wysocki 17.8, Heimburg 11.6)
  FPO  Silva Saarinen  22.3%  favourite (next: Salonen 19.4, Handley 19.0, Scoggins 18.0)
```

```
Calibration, one row per player (mean p over the snapshots it was open), MPO
           p_champ            p_cut              p_gmc              p_mvp
 bin       n  mean  obs       n  mean  obs       n  mean  obs       n  mean  obs
 0-10%   302  0.6%  1.0%     57  1.1%  0%      330  0.4%  0%      198  0.5%  0.5%
10-30%    16   18%    6%      3   16%  0%       20   19%    5%        3   20%    0%
30-50%     2   40%  100%      4   38%   75%     11   39%   55%        4   43%   25%
50-70%     7   61%   29%      5   61%   40%      5   66%  100%        6   61%   67%
70-90%     3   84%  100%      3   83%  100%      4   80%  100%        3   79%  100%
90-100%    9   98%  100%     10   98%  100%     14   98%  100%       21   99%  100%

Players whose mean p was 20-90%: expected vs observed (sd of the count)
MPO  p_champ 9.0 vs 8 (1.9)   p_cut 7.1 vs 8 (1.6)   p_gmc 12.9 vs 16 (2.4)   p_mvp 8.3 vs 8 (1.8)
FPO  p_champ 4.1 vs 3 (1.3)   p_cut 3.5 vs 4 (0.9)   p_gmc  3.8 vs 4 (1.3)    p_mvp 5.0 vs 5 (1.5)
```

What it says:

- **Every column beats the base rate at every snapshot**, including the first
  one graded (13 events in — the history starts 2026-07-04, so the
  preseason and early-season calls were never recorded and cannot be graded).
  Skill rises through the season as it should; nothing gets *worse* with more
  information except FPO `p_cup_win`, where a five-way race the model called
  nearly flat (22/19/19/18/14%) was won by the favourite, and the fading skill
  is the field's odds converging rather than the favourite's moving.
- **The middle of the calibration table is too thin to read.** Fewer than
  twenty players per division ever sat between 30% and 70% on any question;
  every mid bin is n<=11. The one pattern worth a look is the MPO GMC gate:
  of the 29 players whose mean `p_gmc` was 20-90%, 16 cleared it against 12.9
  expected — underconfident in the direction of "the bubble player makes it",
  but z~1.2. Not a finding; a thing to recheck against 2027's scorecard.
- **The pooled-over-snapshots table is misleading and should not be quoted.**
  It shows MPO `p_cut` 20-30% resolving at 51% and 70-80% at 47%, but those
  are a handful of bubble players repeated across fifty snapshots, which is
  why `evaluate.py` now prints the per-player table beside it.
- Both Cups went to the favourite. That is two draws, not evidence; it is
  recorded here because the variance work in item 1 moves exactly these
  numbers.

Pipeline gaps the grading turned up (HARDENING territory, not model changes):
`snapshot._PRED_KEYS` omits `p_cup_win`, so a day whose only change is Cup
odds is "unchanged" and skipped — the history stops at 2026-09-28 and holds
no snapshot from Cup week at all. The history also starts 13 events in, so
the hardest calls of the season are unrecorded. And the final-results seam
is implicit: nothing writes an actuals file, which is why `--bundle` exists.

---

## 1. Rating-dependent round-score variance (heteroskedasticity)

**Status:** fitted 2026-12, gate met, prototyped OFF behind `simulate.SD_BY_RATING` · raised 2026-07 (mid-season hunch)

**Hypothesis.** Round-score standard deviation *decreases* with rating. Players
at every rating level have blow-up/outlier rounds, but the very best play more
consistently, so their round-to-round spread is tighter. I.e. the model's noise
term should shrink as rating rises, not stay flat.

**How the model treats it today.** `ROUND_SD` is a single pooled constant (4.2
event-level, of which ~3.65 is pure per-round noise and the rest within-event
form correlation; see `simulate.py`). It's applied identically to every player:
`score = mu + N(0, ROUND_SD*sqrt(rounds))`, with `mu` the only rating-dependent
term. `calibrate.fit()` estimates one residual SD pooled across all
player-rounds — homoskedastic by construction. So this hunch is exactly the
claim that `ROUND_SD` should become `ROUND_SD(rating)`.

**Why it matters.** SD drives the *tails*, which is where this forecast earns
its keep — win %, podium, and the automatic-bid cutline all live in the tails,
not the mean. If elite players are genuinely more consistent than a flat SD
assumes, the current model is over-dispersing the favorites (giving away too
much of their win probability to the field) and simultaneously handing longshots
too fat a tail. Heins-style "anyone can win a single event" is real, but if it's
weaker for the top tier than we model, elite win odds are understated and field
win odds overstated. Net effect concentrates most on marquee players' event-win
and No.1-seed numbers.

**How to test (cached rounds already have what we need).**
- First look is already wired up: `python -m dgpt.calibrate --by-rating` prints a
  round-SD-by-rating histogram (equal-count buckets) for MPO and FPO straight
  from the cached rounds. A clean downward trend across buckets is the
  first-order confirmation. (It reuses `calibrate.fit()`'s per-player-round
  residuals `(score - field_mean) - b*(rating - field_mean)`.)
- Firmer: regress `log(residual^2)` on `rating` (Breusch–Pagan-style) for a slope + significance, pooled within-event so course/conditions difference out (the regression is already de-meaned within each event-round).
- Cross-check with the existing PIT diagnostic: if the pooled SD is ~right on average but the tails are miscalibrated *asymmetrically by tier* — elite totals landing too near their predicted median (peaked PIT for high-rating), field totals too fat in the ends — that's the signature of a rating-varying SD the single constant can't capture. Worth adding a per-tier PIT table to `calibrate.py` to see this directly.

**First look (2026-07, mid-season cache — 94 rounds, 6,667 player-rounds).**
Ran `calibrate --by-rating`. The hunch holds and is material — round-SD falls
~0.8 strokes (~20% relative) from the bottom to the top rating bucket in both
divisions, well past the materiality gate below.

```
MPO (pooled round-SD 3.62)         FPO (pooled round-SD 3.67)
 928-996    sd 4.10                 810-913    sd 4.03
 996-1009   sd 3.85                 913-931    sd 4.07
1009-1020   sd 3.58                 931-948    sd 3.53
1020-1028   sd 3.37                 948-959    sd 3.66
1028-1034   sd 3.46                 959-966    sd 3.30
1034-1062   sd 3.29                 966-990    sd 3.32
```

MPO declines smoothly / ~monotonically; FPO looks more like a threshold (flat
~4.05 below ~930, then a step down) — though FPO buckets hold ~325 rounds vs
MPO's ~785, so FPO estimates are ~1.6x noisier. Offseason: fit both a linear
slope (likely MPO) and a two-tier step (likely FPO), cross-validate across
events, and re-run the PIT check split by tier.

**Confounds to rule out.**
- *Withdrawals truncate blow-ups.* DNF/999 rounds are dropped from the fit
  (`collect_rounds` filters `GrandTotal==999`), so the worst rounds are missing —
  and they may be missing *unevenly* by tier (a 1000-rated am grinds out a +12;
  a touring pro WDs). That biases estimated SD downward, plausibly more for the
  field than the elite, which could *mask* or *invert* the true effect. Need to
  check WD rates by rating before trusting the raw bucket SDs.
- *Few-rounds noise.* Per-player SD is noisy with few rounds; use rating buckets
  or a shrinkage/hierarchical estimate, not raw per-player variances.
- *No regular-round cut* on the DGPT means low selection bias (everyone plays all
  rounds) — a genuine advantage over trying this in ball golf. Good.
- *Is it rating, or tier?* The effect might be a threshold ("touring elite play
  consistently") rather than smooth in rating. Fit both a linear slope and a
  simple two-tier step; prefer the simpler one that fits.

**Implementation sketch if it holds.** Make the noise term
`sd(rating) = max(floor, a - b*(rating - 1000))` (or a gentle `exp` form),
refit `a, b` in `calibrate.py` alongside `rating_pts_per_stroke`, and swap the
scalar for the function in `simulate.draw_event`'s two score-draw sites. Keep the
event-level correlation structure as-is. Localized change; the risk is
overfitting `b` on one season, so cross-validate across events and gate on PIT.

**Worth-it gate.** Only ship if (a) the slope is material — say, more than
~0.4–0.5 strokes of round-SD across the observed rating range, not a rounding
artifact — and (b) per-tier PIT calibration visibly improves out-of-sample.
If the effect is real but tiny, log it as "confirmed, immaterial" and move on.

### Offseason fit, 2026-12

**Verdict: ship — the gate as written is met** (owner's call; prototyped
behind `simulate.SD_BY_RATING`, off by default). Linear for *both* divisions,
not the FPO step the mid-season histogram suggested. One caveat to weigh
before flipping it: the out-of-sample gain is clear at the round level, but at
the event level the sim actually draws from, and on event outcomes, it is
within noise either way.

*Data.* No PDGA credentials here, no cached rounds in the repo, nothing in the
site bundle (it banks points, not scores). The public live-scoring endpoint
`dgpt.live_api` already uses needs no auth, so every completed 2026 points
event was pulled into `data/cache/live/` (gitignored) through `live_api`'s
own cache: 159 round sheets, 23 MPO and 22 FPO events (Heinola Open FPO's
sheets 404). `calibrate.collect_rounds` crashed on Pro Worlds' pooled sheets
and now reads them through `live_api._body`. Everything below is
`python -m dgpt.calibrate --sd-study`.

```
Full season: 156 rounds, 11,468 player-rounds   (refit rpps MPO 5.77, FPO 7.54; pooled SD 3.75 / 3.69)

round-level residual SD by rating (equal-count buckets)
MPO  860-996 4.21 | 996-1011 3.97 | 1011-1021 3.87 | 1021-1028 3.56 | 1028-1036 3.49 | 1036-1060 3.29
FPO  801-911 4.17 | 911-932  3.81 | 932-950   3.56 | 950-962   3.66 | 962-970   3.52 | 970-999   3.34

event-level SD = (sum of a player's round residuals)/sqrt(R) — the quantity ROUND_SD=4.2 is
MPO  860-999 4.74 | 999-1013 4.16 | 1013-1023 3.87 | 1023-1030 4.13 | 1030-1036 3.97 | 1036-1060 3.58
FPO  840-920 4.52 | 920-943  4.58 | 943-953   3.77 | 953-963   4.01 | 963-972   3.62 | 972-999   3.60

fits                 slope /100 rating pts (player-cluster bootstrap 95% CI)   span p5->p95      step
MPO round  sd = 3.59 - 1.57/100*(r-1020)  (-1.91..-1.19)                    1.02 strokes      4.05 <1019, 3.45 above
MPO event  sd = 3.95 - 2.00/100*(r-1020)  (-2.72..-1.26)                    1.36 strokes      4.97 <991,  3.95 above
FPO round  sd = 3.63 - 0.78/100*(r-945)   (-1.12..-0.43)                    0.88 strokes      4.02 <936,  3.50 above
FPO event  sd = 4.09 - 1.26/100*(r-945)   (-2.03..-0.62)                    1.22 strokes      4.56 <943,  3.77 above
```

Gate (a), materiality: the span is 0.9-1.4 strokes against a 0.4-0.5 bar, and
no CI comes near zero. Met with room.

Gate (b), out of sample: leave-one-event-out — refit the rating slope and every
SD model without the event, then score the held-out event.

```
held-out log-lik per obs, gain vs one constant SD (± paired-by-event SE), events where it wins
                  linear                       step
MPO round    +.0076 ± .0026   18/23       +.0041 ± .0022   12/23
MPO event    +.0053 ± .0063   15/23       -.0011 ± .0040   12/23
FPO round    +.0043 ± .0021   15/22       +.0039 ± .0023   15/22
FPO event    +.0041 ± .0040   12/22       +.0001 ± .0038   11/22

held-out PIT by tier — share in the outer two deciles (20% if calibrated) / L1 distance from uniform
                   round level                         event level
                   const        linear                 const        linear
MPO  <1010        22.8 .080    19.5 .066              25.2 .148    20.5 .162
MPO  1010-1030    18.2 .088    19.8 .065              18.0 .166    18.5 .156
MPO  >=1030       14.8 .161    19.6 .077              14.8 .201    20.0 .139
FPO  <930         22.8 .129    19.8 .085              26.8 .326    20.5 .211
FPO  930-960      18.5 .128    19.2 .132              20.4 .190    19.4 .190
FPO  >=960        16.3 .076    19.9 .061              16.6 .150    19.3 .144
```

That is the exact signature the hunch predicted, now seen out of sample: under
one constant SD the top tier lands in the tails 15% of the time instead of 20
(SD too wide for them) and the bottom tier 23-27% (too narrow), at both levels;
the linear model brings every tier to 19.5-20.5. It is "visibly improves",
which is what (b) asks. Linear beats step everywhere it matters — MPO is
smooth in rating, and FPO's apparent shelf at ~930 does not survive held-out
scoring at the event level. Prefer the one-parameter-shape model for both.

Outcome replay (the forecast's own currency; an ad-hoc script, not committed: 40k draws per
event, held-out SD params, the sim's own rpps and ROUND_SD, Cup excluded):

```
            winner log loss          mean P(favourite wins)   favourites who won
            prod   const   linear    prod   linear
MPO (22)    2.527  2.513   2.521     .337   .410              9/22  (41%)
FPO (22)    1.882  1.873   1.876     .332   .360              10/22 (45%)
linear vs prod, per event: MPO -0.006 ± 0.036, FPO -0.006 ± 0.022 (better on 13/22, 14/22)
```

Neutral within noise — 22 events cannot separate these. The one suggestive
number: MPO favourites won 41% of the time, exactly what the linear model
says (41%) and more than production's 34%.

*Confounds.*

- *WD truncation — it masks the effect, it does not create it.* WD rates fall
  with rating (MPO 4.2% of entries at 860-993, 0.5% at 1035-1060; FPO 2.3% ->
  0.0%), so the dropped blow-ups are bottom-heavy. `collect_rounds` also drops
  a withdrawn player's *completed* rounds (86 of them); putting those back
  moves the MPO buckets to 4.24 ... 3.34 (steeper at the bottom). Worst case,
  imputing every round a WD cost (85 MPO, 21 FPO) as a +2.5 SD blow-up:
  MPO bottom bucket 4.53, top 3.37, slope -1.92/100 (span 1.25); FPO span
  1.10. The fitted slope is a floor on the true one.
- *Few-rounds noise.* Handled by pooling within rating, never per player; the
  bootstrap resamples players, so a few prolific elites cannot carry it.
- *Rating or tier?* Answered above: smooth (linear) fits as well or better
  everywhere held out.
- *Course type.* Not separated. Round SD by class runs 3.47 (Cup) to 4.00
  (majors), but the top tier plays more majors, which would bias *against*
  the finding.
- *Event vs round.* Within-event form correlation does not undo the shape:
  event-level SD falls with rating at least as steeply as round-level. The
  pooled event-level SD fits at 4.09 MPO / 4.04 FPO against the 4.2 constant.

*The prototype.* `simulate.SD_SHAPE_2026` is the event-level linear fit
divided by its pooled SD, so switching it on reshapes the spread around the
calibrated 4.2 rather than also re-levelling it:
`sd = ROUND_SD * clip(a + b*(rating - center), lo, hi)`, clipped at the
fit's 1st/99th-percentile ratings (MPO 3.24 at 1060, 4.06 at 1020, 5.29 at
960; FPO 3.60 at 995, 4.19 at 950, 5.11 at 880). It is wired into singles
events pre-event and live, the Cup (season draw, and live through
`sideodds.cup_stats`), side events, and the 2027 projection; doubles teams,
the Worlds play-in and the pre-event display stats keep the constant.
Effect on the published 2027 tab (20k sims, the run reproduces the published
bundle exactly with the flag off):

```
2027 Cup win          off      on
MPO Gannon Buhr      .478     .574
MPO Wysocki          .147     .140
MPO Heimburg         .092     .079
MPO players >= 1%     11        9
FPO Salonen          .283     .301
FPO players >= 1%      7        6
```

To ship: set `simulate.SD_BY_RATING = simulate.SD_SHAPE_2026`, then update
the `round_sd` that `export.py` / `project.py` write to `meta` (still the
scalar) and the site's How-it-works copy — `docs/js/sim.js` replays events in
the browser with a single SD and would disagree with the bundle until it
reads the per-player shape. Refit on 2027's rounds before 2028.

**Spin-off threads (from this discussion, not yet fleshed out):**
- Variance may track *course type* (tight wooded vs open bomber courses) or
  weather more than rating — a wooded-course SD multiplier could be the better
  lever, or a confound to control here.
- Item 2 below finds the same shape in a different quantity: a player's *rating*
  is also more stable the higher it is (drift SD 7.18 at the bottom of the MPO
  table against 4.77 at the top). Two measures of consistency moving together is
  either one cause or one artifact — fit them looking at each other, not blind.
- The truncation point above argues for capturing a per-round data-quality /
  WD-rate summary during refresh, so the offseason fit isn't blind to what's
  missing.

---

## 2. Rating drift over a forecast horizon (and why the good ones drift down)

**Status:** fitted 2026-12, gate (first half) met, prototyped OFF behind `season2027.RATING_DRIFT` ·
raised 2026-09, after the 2027 tab shipped · parked until the 2026 Cup was played
and the season frozen (done)

**Hypothesis.** A player's rating on the day of a future event is not their
rating today, and the difference is not symmetric noise. It has a *level*
(ratings mean-revert, so the further above the field you are the more the pull
is downward) and a *spread* that grows with the horizon. The model currently
has neither.

**What surfaced it.** The 2027 projection makes Gannon Buhr a 42.9% favourite
to win the Powerball Cup. The live 2026 forecast, with 21 of 24 events banked,
makes him 43.2%. Those are the same number, and they are the same number for a
structural reason worth writing down: the Cup is one four-round event whose
outcome is a function of (rating vs the field) and (starting strokes), the seed
ladder tops out at -7, and he is at the cap in both years. So an entire extra
season of dominance buys him nothing at the Cup — there is nothing above -7 to
win. The whole top of the board repeats too (Wysocki 17→16, Heimburg 11→12,
Robinson 7→7, McMahon 5→5).

None of that is wrong. What *is* wrong is the confidence: a forecast fourteen
months out is exactly as sharp as one taken three events from the end, and it
has no business being. Frozen ratings are the reason. This is the single
assumption most responsible for the 2027 tab reading as an echo of the 2026 one.

**Prior art — we already had a version of this, in 2021.**
`archive/2021/DGPTModelV2.ipynb` (cells 2 and 4) carried an
`EventMeanRegression` term:

```python
# Create a Mean Regression so that Events further out have more uncertainty
EventMeanRegressionValue = np.log10(np.absolute(days_until_event))
SingleRoundExpectedScoreValue = -1 * (
    (Rating - EventDivisionAverageRating)
    / (RatingPointsPerStroke + EventMeanRegressionValue)   # inflated divisor
)
```

It did not survive the rebuild — nothing in `simulate.py` reads a start date
into the score model. Three things to know before porting it back:

- **It shrank the mean, not the variance,** despite the comment. Inflating
  rating-points-per-stroke pulls every player's expected score toward the field
  average, so a distant event gets a flatter, more egalitarian field rather than
  a wider one. `ROUND_SD` never moved. The favourite's edge does dent, which is
  the effect it was remembered for, but it gets there by making everyone more
  alike rather than by admitting we do not know who anyone will be.
- **The units are arbitrary.** It adds log10(days) — a pure number — to a
  rating-points-per-stroke quantity. It works because the magnitudes happen to
  land well, not because it measures anything, and there is nothing for the
  constant to be fit against.
- **It never saturates.** log10 keeps creeping: a decade out gives a divisor of
  9.6, not infinity. And the archived cell's own `###Placeholder` comments flag
  that a past event takes `log10(|negative days|)` and gets a positive shrink.

For scale, the 2021 formula applied to the 2027 calendar (170-407 days out from
today) leaves every event keeping only **70-73%** of the rating edge. Gannon's
~60-point gap over a 1000-rated field would read as ~7 strokes over four rounds
instead of ~10 — easily enough to move 43% into the thirties. So the term is not
a rounding detail; whatever replaces it needs to be defensible.

**First look: the asymmetry is real, and it is in our own data.**
`predictions/history_*.csv` carries a per-snapshot `rating` column, so this
season is already a rating time series. Over 2026-07-04 to 2026-09-08 (58
snapshots, though PDGA publishes monthly so that is really only ~2 rating
updates), per player first-vs-last, by starting-rating quartile:

```
MPO (716 players)          start range   mean change    sd    gained
  bottom quartile           853-978         +3.64      7.18     62%
  2nd                       979-997         +0.31      5.94     47%
  3rd                       997-1010        +0.06      5.73     47%
  top quartile             1010-1062        -0.34      4.77     40%
  slope of change on starting rating: -0.065 per rating point

FPO (222 players)          start range   mean change    sd    gained
  bottom quartile           805-877         +3.24     10.09     56%
  2nd                       879-906         +1.76      9.03     53%
  3rd                       906-935         +1.67      8.18     58%
  top quartile              935-990         +1.54      6.55     53%
  slope of change on starting rating: -0.013 per rating point
```

The bigger they are, the harder they fall — and the less room they had to climb
in the first place. In MPO the top quartile is the only band with a negative
mean and the only one where a minority (40%) gained at all, while the bottom
quartile gained 62%. That is what a rating ceiling looks like: 1030 to 1040 is a
much scarcer move than 970 to 980, because rating is scored against course
rating and the headroom thins out at the top.

Note the second finding hiding in that table: **the spread shrinks with rating
too** (7.18 → 4.77 in MPO). Higher-rated players are more stable in rating, not
just more capped — which rhymes with item 1 above and may share a cause.

FPO is much weaker (slope -0.013, every band positive, whole division up +2.05),
on a third of the sample. Treat the effect as an MPO finding for now.

**Why it matters.** It is the difference between a 2027 tab that echoes 2026 and
one that says something. Symmetric drift would barely move Gannon — he could
drift to 1075 as readily as 1045. Mean-reverting drift puts his *expected* 2027
rating below today's and caps his upside, which is what actually brings 43%
down and widens the field behind him. It should also make the 2026 forecast very
slightly less sharp about its own remaining events, which is correct and which
is why this cannot ship mid-season.

**How to test.**
- Fit an Ornstein-Uhlenbeck / AR(1) form on the history file: `Δrating = -k *
  (rating - mu) * Δt + sigma * sqrt(Δt) * eps`, with `k`, `mu` and `sigma`
  estimated per division. The quartile table above is the crude version of `k`;
  the fit is the real one.
- **Do not extrapolate the 9-week slope linearly.** -0.065 per rating point over
  two months is a *reversion rate*, and over fourteen months reversion saturates
  toward an equilibrium rather than compounding — a naive linear read would pull
  a 1060 player 25 points below a 1000 player, which is nonsense. The OU form
  handles this; a linear fit does not.
- Let `sigma` be rating-dependent, per the spread column above, and check it
  against item 1's variance work rather than fitting the two blind to each other.
- Grade it: re-run the 2027 tab with and without drift and look at whether the
  favourite's odds and the size of the contending pack move the way a
  fourteen-month horizon should.

**Confounds to rule out.**
- *Selection.* Players enter the standings table by playing, and playing well.
  The bottom quartile's +3.64 is partly genuine improvement and partly a low
  starting point regressing up. Fit on the full ratings snapshot, not on the
  standings table.
- *Two rating updates is thin.* 58 snapshots is not 58 observations — PDGA
  publishes monthly. A full season (or two) of history is the honest sample, and
  `data/current_ratings.json` only keeps the current one. Consider retaining a
  dated ratings archive during refresh so the offseason fit is not this short.
- *Age and career stage.* "High rating drifts down" and "young players drift up"
  are different claims that this table cannot separate. Worth a birth-year or
  first-PDGA-year covariate before attributing it all to the ceiling.
- *Is it a ceiling or a cap?* Check whether the top-band effect is smooth in
  rating or a hard shelf near ~1050 where almost nobody has ever gone higher.

**Worth-it gate.** Ship only if the drift materially widens the 2027 tab
(favourite off 43% by more than Monte Carlo noise, and a visibly larger
contending pack) AND the 2026 forecast's own calibration does not degrade —
this touches both, and the live forecast is the product. If the fit comes back
with reversion too slow to matter over a season, log it as "confirmed,
immaterial" and just say so on the tab instead.

### Offseason fit, 2026-12

**Verdict: ship, on the 2027 tab** (owner's call; prototyped behind
`season2027.RATING_DRIFT`, off by default). The first half of the gate is met
by a wide margin and survives every parameter variant tried. The second half
— the live 2026 forecast's calibration — was not tested, because the
prototype deliberately does not touch `simulate.py`: drift lives only in the
forward projection, which is exactly where a fourteen-month horizon is. If
the owner later wants drift inside the live forecast (horizons <= 3 months;
expected effect ~0.5 stroke/round for a top player), that needs its own
replay of the 2026 snapshots and is not covered here.

*Data — better than the note feared.* `data/current_ratings.json` only keeps
the current snapshot, but the pipeline commits it on every refresh, so its git
history *is* the dated ratings archive the note asked for: 138 versions,
2026-07-15 to 2026-12-08, ~13-17k MPO and ~1.4-1.8k FPO players — the whole
pool, not the standings table. Mass-change commits mark the PDGA publishes:
five rating states (Jul 15, Aug 11, Sep 8, Oct 13, Nov 10), four monthly
transitions, lags up to 3.9 months. `python -m dgpt.ratingdrift` rebuilds it
and fits `r(t+h) - mu = phi_h (r(t) - mu) + e`, `phi_h = exp(-k h)`, at every
lag, three populations, ratings >= 900 MPO / >= 800 FPO.

```
MPO                         lag 1 mo   2 mo    3 mo    3.9 mo        mu (lag 3.9)   resid sd 3.9 mo
whole pool        k /yr      .100      .095    .092    .089          989            8.28
pool, active*     k /yr      .219      .144    .121    .109          989            9.05
standings table   k /yr      .182      .164    .155    .159          1017           5.96
FPO
whole pool        k /yr      .024      .033    .037    .039          960 (unstable) 8.82
pool, active*     k /yr      .052      .047    .046    .047          960 (unstable) 9.50
standings table   k /yr      .035      .017    .013    .026          1160 (nonsense) 7.27
* rating moved at least once inside the lag (drops the ~50% of the pool that is idle in a month)

MPO 1-month change by starting rating (whole pool)          3.9-month change
  band        n      mean    sd                              mean    sd
  900-950   25759   +0.45   5.07                            +1.71   9.00
  950-980   16509   +0.14   4.25                            +0.65   7.77
  980-1000   5081   +0.02   3.88                            +0.25   7.12
 1000-1010   1120   -0.18   3.28                            -0.24   6.02
 1010-1020    588   -0.23   3.80                            -0.82   6.88
 1020-1030    330   +0.07   2.99                            +0.75   5.39
 1030-1040    150   -0.29   2.49                            -0.78   3.63
 1040-1050     40   -0.57   1.96                            -2.10   3.21
 1050+         12   -0.58   1.04                             (n<5)
FPO top bands: 960-975 +0.39 (n 70), 975-990 +0.75 (n 16), 990+ +1.33 (n 9) per month
```

Read:

- **MPO reversion is real and roughly OU-shaped.** `k` is stable across lags
  in the table population (.18 -> .16) and in the whole pool (.10 -> .09) —
  OU predicts exactly that; the short-lag inflation in the active subset is
  the selection of "moved this month", which fades with the lag. The three
  populations disagree on *k* (.09-.16/yr) and *mu* (989 vs 1017) but agree
  on what matters for the top: Gannon's expected slide by the 2027 Cup is
  -6.2 points under the table fit and -7.2 under the active-pool fit.
- **FPO shows no reversion.** `k` fits at .01-.05/yr with a *mu* that wanders
  from 950 to 1385 — unidentified. The top FPO bands drift *up*. FPO gets
  spread only (`k = 0`); its upward drift is not modelled.
- **Ceiling or cap?** Smooth. The mean change turns negative gently from
  ~1000 and steepens through 1040-1050; there is no shelf. But only three MPO
  players have ever been >= 1050 in this archive (1063, 1053, 1052), so the
  very top is thin whichever way it is read.
- **The spread narrows with rating, steeply** — 5.07 a month at 900-950,
  1.96 at 1040-1050, 1.04 above. Fitted as `sigma(r)` linear per sqrt(year),
  clipped: MPO 9.55 at 1000, 6.84 at 1030, 5.68 at >= 1043; FPO 11.9 at 930,
  10.3 at 990. Against item 1: round SD falls ~22% bottom to top, rating
  drift SD ~60%. Same direction — both are "consistency rises with rating" —
  but the drift gradient is much steeper, and the gap is plausibly
  mechanical: a rating averages the rounds of the last year, and the top
  players play the most rated rounds, so their rating moves least per round
  played. One real cause plus a round-count amplifier; the two levers do not
  double-count, because one is the noise *given* the rating and the other is
  the uncertainty *in* the rating.
- *Sub-diffusion.* Residual SD grows slower than sqrt(lag) (MPO whole pool
  4.62 -> 8.28 over 1 -> 3.9 mo; sqrt would give 9.1), so extrapolating the
  3.9-month spread to 12 months as OU does likely overstates it by 10-25%.
  Tested below as sigma x 0.75.

*Confounds.*

- *Selection.* Addressed by fitting the whole pool as well as the table. The
  prototype uses the **table** fit deliberately: the 2027 roster *is* the 2026
  table, so its selection is the conditioning we want for this forecast,
  even though it is the wrong one for reading `k` as a law of ratings. The
  whole-pool fits are the sensitivity check.
- *Only monthly updates.* Four transitions is the honest sample; it is now
  ~4x the note's first look (which was two updates on the table only), and
  every month the pipeline runs adds one. Refit before the 2027 season.
- *Age and career stage.* **Blocked**: no birth-year or first-PDGA-year data
  without PDGA API credentials (`pdga_api` needs `.env`). With them, a
  member-profile pull for the ~900 table players would give the covariate.
- *Ceiling vs cap.* Above: smooth, thin at the very top.

*The prototype.* `season2027.RATING_DRIFT = season2027.DRIFT_FIT_2026` makes
each simulated season walk every player's rating along one OU path from the
ratings' publish date (2026-11-10) through every event's start date and the
Cup (`ratingdrift.sample_paths`: exact OU transition, sigma at the rating the
step starts from). Ratings, field averages and the Cup are all read off the
path; attendance is not (it does not depend on rating in this model), and the
EuroTour's unnamed outside field keeps today's ratings. Drift draws come from
their own generator, so with drift on the season's own random stream is the
same draw for draw — every difference below is paired, and far smaller than
the independent-run SE of 0.0035 at p=0.45.

```
2027 Powerball Cup win (20k sims; off reproduces the published bundle exactly)
                         off     drift   +SD lever   both
MPO Gannon Buhr  1060   .478     .345     .574       .400
MPO Wysocki      1051   .147     .120     .140       .123
MPO Heimburg     1048   .092     .085     .079       .085
MPO Robinson     1046   .062     .060     .052       .058
MPO Tipton       1041   .021     .028     .016       .025
MPO McMahon      1040   .012     .017     .008       .015
MPO players >= 1%         11       18        9         13
MPO 1/sum(p^2)          3.76     6.66     2.78       5.26
MPO P(No.1 seed), fav   .971     .817     .992       .845
MPO p_cut in (5%,95%)     36       53       34         53
FPO Salonen       999   .283     .240     .301       .253
FPO players >= 1%          7        9        6          9
FPO 1/sum(p^2)          5.09     6.35     4.83       5.99

MPO drift variants (Gannon's Cup win / players >= 1% / 1/sum(p^2))
  table fit (prototype)          .345   18   6.66
  reversion only (sigma 0)       .417   12   4.71
  spread only (k 0)              .398   12   5.25
  sigma x 0.75 (sub-diffusion)   .373   13   5.79
  whole-pool active fit          .274   24   9.78
```

Gate, first half: the favourite moves 6-20 points depending on the variant
(13 at the prototype), against a paired MC noise well under one; the
contending pack at >= 1% grows from 11 to 12-24 and the effective number of
contenders from 3.8 to 4.7-9.8. Reversion and spread contribute about
equally. The 2027 tab stops echoing 2026: Gannon's 47.8% (2026's live
forecast had him at 44.5% the day before the Cup) becomes 34.5%, the No.1
seed stops being a 97% lock, and 17 more players are live for the 28th auto
bid. Note the interaction with item 1: the SD lever alone pushes Gannon *up*
to 57%; with both on he is at 40%. They should be decided together.

To ship: set `season2027.RATING_DRIFT = season2027.DRIFT_FIT_2026` (the
bundle's `meta.notes` then carries `season2027.DRIFT_NOTE` automatically, so
the page says what the code did). Refit with `python -m dgpt.ratingdrift`
once a few 2027 updates exist, and move `asof` with it.

---

## 3. The lab (2026-12-27)

`python -m dgpt.lab` (`dgpt/lab/`) grades candidate score models on the round
archive, walking forward through every archived season: each event is
predicted by models fitted only on the events that ended before it started,
and graded on each player's total over the event's common rounds (the rounds
nearly the whole field played, so a finals cut does not choose who is graded).
The full tables are [LAB.md](LAB.md), regenerated by the command; this section
is what they say. With 2025 and 2026 archived: 45 events graded per division,
4,679 MPO and 1,984 FPO player-events. A log-score gain is per player-event,
against a baseline refitted the same way; the bracket is a 95% interval from
resampling events, and a bracket that includes zero is not yet a finding.

**What helps, honestly measured (no look-ahead):**

- **Each player's record against their rating.** From the archive's hole
  scores: on every earlier hole, a player's strokes relative to the players who
  played that hole, less what the rating gap predicts, averaged and shrunk
  toward zero (60 holes of evidence count half). About half of it carries into
  the next event. MPO +0.0240 [+0.0110, +0.0364], 32 of 45 events; FPO +0.0157
  [+0.0000, +0.0325]. The single biggest gain, in both divisions. Read plainly,
  ratings lag: some players keep beating theirs, and their past does say so.
- **Spread by rating** (better players more consistent): +0.0089 in both
  divisions, intervals [+0.0017, +0.0160] MPO and [+0.0042, +0.0138] FPO,
  beating the baseline in 33 and 32 of 45 events. One season said "promising";
  two say it holds. The switch already exists (`simulate.SD_BY_RATING`).
- **Recent form** (last 8 round ratings minus rating): +0.0073 MPO, +0.0133
  FPO, both clear of zero now that early-season events can read the previous
  season. It overlaps with the record above, which measures the same lag more
  completely.
- **Combinations.** Course + form + spread by rating: MPO +0.0177, FPO +0.0235
  [+0.0058, +0.0419], and the best winner odds in both divisions. Every hole
  piece + form + spread by rating: MPO +0.0327 [+0.0172, +0.0476], the best MPO
  log score, but FPO only +0.0178 [−0.0077, +0.0419], and its winner odds are
  worse than the simpler combination's. The two grades disagree about which
  combination is best; that is the next question, not a settled one.

**What does not help:**

- **What a hole asks, as par and length describe it.** Fitted on hole scores,
  a par 4 separates the field about 1.5 times as much as a par 3 and a par 5
  about twice as much (MPO: 12.7, 19.3 and 26.3 strokes per 100 rating points
  over 18 such holes). True, and no help to a forecast: +0.0043 MPO, −0.0015
  FPO. DGPT layouts mix par 3s and 4s similarly enough that a constant rating
  slope already averages it out.
- **Hole-type specialists**, by par and length: each player's record on par 4s
  and on long holes, as contrasts (centred so that beating one's rating
  everywhere does not read as a par-4 skill): +0.0027 MPO, +0.0024 FPO, nothing.
  A first version without the centring looked strong (+0.0173 MPO); the gain was
  the overall record leaking in, which is why both now exist as separate
  candidates.
- **Course difficulty as PDGA prices it.** Round ratings price a stroke at
  about 21.1 − 0.22 × SSA rating points (corr −0.99 on the archive: 9.2 points
  at SSA 54, 7.0 at 64). Rescaling the rating gap by it: +0.0013 / +0.0027 with
  the SSA predicted from the layout, +0.0045 / −0.0002 even with the actual SSA.
- **Age.** The weight is ~0 (−0.14 strokes a round per 10 years MPO). MPO's
  gain under "+ age" (+0.0105) comes entirely from the flag "on the age list
  at all" (+0.0107 alone), and that list is of 2026 Worlds competitors,
  published 25 August: for every earlier event it carries look-ahead. It is
  probably the record-against-rating effect seen through a selected list, and
  the record measures it without peeking.
- **Rest, layoffs, travel, curvature in rating:** nothing in either division.

**The published model** is close to calibrated, a touch narrow (79% MPO and
78% FPO of totals inside its central 80%), and the refitted baseline a little
too wide (82% / 85%), because 2025 was a noisier season than 2026 (MPO sigma
4.47 fitted over both, 4.28 over 2026 alone). Worth knowing before a spread change ships: the level of sigma moves
from season to season.

**Hole attributes are ready for data that does not exist yet.**
`data/hole_attributes.csv` takes one fact per row (course, optional layout,
hole, attribute, value, source), so elevation change, the direction a hole
plays, how wooded it is, OB or water are new rows, not new code. Every hole
candidate picks up every attribute in the file: the slope gains a term for it,
and each player gains a record on it (`skill_<attribute>`). A course's facts
apply to all its layouts; a layout row overrides them.

Next, in order of what each would buy:

1. **Decide on spread by rating**, the one candidate that is clear in both
   divisions and already wired (`simulate.SD_BY_RATING`).
2. **Switch on the record against rating**, the biggest gain. Wired and off
   (2026-12-27): `simulate.RATING_RECORD = record.WEIGHT` draws every player
   at a *model rating*, their rating less 0.53 (MPO) / 0.42 (FPO) of their
   record in strokes a round, converted at 6.0 / 7.3 rating points a stroke,
   in the forecast, the projection, the side-event odds and the browser's row
   what-if. The shown rating stays official. `dgpt/record.py` computes the
   record with the lab's own loader and is held to the lab's feature by
   `tests/test_record.py`; `python -m dgpt.record` lists it by player. On the
   2027 preseason table the shift has an sd of about 4 points; the title odds
   barely move (Gannon Buhr 0.973 → 0.967 No. 1), the automatic Cup bids on
   the bubble move a lot (Kyle Klein 0.31 → 0.76, Raven Newsom 0.92 → 0.65).
   Not done: the weight is applied at the published rating slope rather than
   the lab's refitted one (6.03 / 7.77), and every archived hole counts the
   same however old it is.
3. **Fill in hole attributes** for the courses that recur (most of the tour
   returns to the same courses every year), then rerun the lab: woodedness and
   elevation are the specialisms par and length cannot see.
4. **More seasons:** `python -m dgpt.archive --season 2024 --discover`, if
   live scoring still serves them, would add a third.
5. **Weather**, which still needs a source.

## Backlog (unfleshed — one-liners to expand later)

_Add new hunches here as they come up; promote to a full section when we dig in._

- **Model the USDGC's actual qualification.** The 2027 schedule brings the
  USDGC into the MPO Powerball World Standings for the first time, so for the
  first time its field decides points. It is an invitational, and its
  invitations are not a standings cut: broadly, past champions, the previous
  year's top 10, and the top 2 at each of a menu of qualifying events — a menu
  that includes DGPT stops but is not limited to them. The 2027 projection
  (`dgpt/project.py`) models attendance there like any other US stop, which is
  the weakest single assumption on that tab and is labelled as such on the
  page. Fixing it needs the 2027 qualifier list, which is not out; it is worth
  doing once it is, because a 300-point major with a field the standings do not
  choose is exactly the kind of event a rate-based attendance model gets wrong
  in both directions — it lets in players who could not qualify, and it leaves
  out the past champion who plays nothing else. Not urgent: the tab is
  experimental and the season is a year away.

- **Model EuroTour Tour Card displacement.** The 2028 card bands are published
  (`season2027.ET_CARDS`: MPO top 6 Full / top 24 EuroTour, FPO top 3 / top
  12), but so is a displacement rule the model ignores. A European who has
  already earned a Full Tour Card through the DGPT World Standings passes their
  EuroTour Card spot down, and a Full Tour Card winner may elect to take a
  EuroTour Card instead if they expect less US travel. Both only ever push
  cards further down the standings, so today's `p_card` is a floor for anyone
  just outside a band and the page says so. Modelling it properly means
  simulating 2028 Full Tour Card qualification off the 2027 World Standings —
  which the DGPT tab already simulates — and then resolving the two races
  together, plus a behavioural guess about who elects down. The join is the
  interesting part and the guess is the reason it has not been done: the two
  tabs currently share a roster and a score model but not a season, and wiring
  them together for a rule that moves one or two spots is a lot of coupling for
  the payoff.

- **[Done, 2026-08] Consume real playoff rosters, then re-enable playoff
  registration tracking.** Shipped, though not the way this entry expected:
  `movers.REG_GATED_CLASSES` was NOT lifted. Playoff attendance stayed excluded
  because it never became a pure registration signal — `p_gmc_field` is the
  signup list unioned with the standings gate while later waves are pending, so
  crossing it still conflates "entered" with "climbed into the top 100".
  Sign-ups are reported off a separate `signed` snapshot column instead, which
  is a registration fact and nothing else. The distinction that matters is
  predictability: a waitlist move or a withdrawal can't be modelled, so it gets
  reported; a player drifting across a qualification cutline is already in the
  forecast and would be double-counted as news.
