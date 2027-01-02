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

**Status:** shipped 2026-12-27 (`scoremodel.SHAPE_2026`; §3 has the grades) · raised 2026-07 (mid-season hunch)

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

**Status:** retired 2026-12-28, code removed ("Refit with age" below says why; the fit's numbers live on in
`lab/horizon.py` so it can be graded again) ·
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

### Refit with age and other confounders, 2026-12-27

The archive now holds the rating each player had at every tour event since
February 2025 (`event_ratings.csv`), so drift can be measured over 3 to 12
months instead of the 3.9-month window above, and graded the way that
matters: `python -m dgpt.lab.horizon` predicts each archived event from what
was known about each player 2-4, 5-8 or 9-12 months earlier (their latest
archived event in that window, and the rating they held there) and grades it
like the rest of the lab. Report: [LAB_HORIZON.md](LAB_HORIZON.md).

*How the rating moves is not how the player plays.* Regressed on what was
known at the start, the **rating** six months on reverts (MPO −0.53 points per
10 above 1000, FPO −0.57 per 10 above 930), catches up to recent play
(+1.7 / +2.6 per 10 points of over-performance in the last 60 days), rises for
newer PDGA members, and in MPO falls with age (−1.8 per 10 years, from the 68
players with a known age). But how a player **plays** against the field six
months on, measured from the old rating, shows little of that: in MPO no
reversion and nothing that beats a constant out of sample. The forecast needs
the second.

*Graded months ahead* (log score gain over the model as it stood before
2026-12-28: the old rating, the spread by rating, at 4.2 strokes. LAB_HORIZON.md
is regenerated against what ships now, so its reference is the 4.5 below):

| | MPO 3 / 6 / 9-12 mo | FPO 3 / 6 / 9-12 mo |
|---|---|---|
| spread level refitted for the next event | +0.005 / +0.011 / +0.009 | +0.011 / +0.009 / +0.021 |
| ... + wander + PDGA number | +0.006 / +0.014 / +0.013 | +0.027 / +0.024 / +0.083 |
| December drift fit (pull + spread) | +0.007 / +0.014 / +0.016 | +0.009 / +0.011 / +0.034 |
| age, where known | -0.001 / -0.009 / -0.009 | -0.001 / -0.013 / +0.001 |
| *ceiling: the at-event rating* | +0.024 / +0.029 / +0.041 | +0.088 / +0.118 / +0.206 |

Read plainly:

- **Much of the drift's value is the spread's level, not drift.** The shipped
  spread is too narrow for the *next* event already: refitted on next-event
  data it is x1.079 [1.043, 1.121] MPO and x1.068 [1.032, 1.111] FPO, about
  4.5 strokes instead of 4.2. Over the shipped model that is clear of zero in
  MPO at every horizon ([+0.000, +0.011], [+0.002, +0.020], [+0.000, +0.018])
  and in FPO at 9-12 months ([+0.011, +0.032]); FPO at 3 and 6 months touches
  zero. It buys most of what the December fit does out to six months, and a
  little over half of it at 9-12.
- **The pull to the mean adds nothing** to how players play months later
  (December fit's pull alone: under +0.001 MPO at six months; FPO has none).
- **Age adds nothing**, at any horizon, in either division. The rating-level
  link above is real in MPO but does not make events more predictable, and
  the known ages are 116 Worlds players (survivors).
- **PDGA number, in FPO, is a real tendency and a clear forecast gain only far
  out.** Newer members out-play their rating as the months pass: per 50,000
  numbers newer, +3.9 [+2.0, +5.7] rating points at 3 months, +5.5 [+2.4, +8.3]
  at 6, +6.2 [+3.2, +9.5] at 9-12 (players resampled; MPO about +1). On top of
  the refitted spread it gains +0.017 [-0.008, +0.040], +0.014 [-0.012, +0.039]
  and **+0.058 [+0.032, +0.081]**: only the last is clear of zero. It does not
  help pick winners, and may hurt (3 months: -0.11 [-0.24, +0.04]).
- Also tried, nothing usable: the rating's move over the six months before,
  catch-up (recent over-performance; it is a next-event effect, already in the
  lag switch), layoffs, activity, volatility of round ratings.

*Two caveats on the PDGA number, from the owner.* A few numbers are misleadingly
early (Simon Lizotte, #8332: German, from numbers set aside for Europe; now
listed as US), and children of players can get a number soon after birth. Neither
drives the FPO result: without European residents the slope is +2.9 / +4.5 /
+3.9 and without likely childhood joiners +3.7 / +5.7 / +6.3, all clear of zero.
The early-number case is MPO, where the number adds almost nothing; if a drift
term ships, treat Lizotte as a one-off exception, not a rule.

*Corrected 2026-12-28.* The first version of this section measured gains
against 2026's flat-spread model while calling it today's, and gave the
PDGA-number slope an interval from resampling pairs (+4.1 to +7.0), which is too
narrow because one player contributes many pairs.

*Shipped 2026-12-28 (owner's call): the spread's level, `simulate.ROUND_SD` 4.2
to 4.5, both divisions.* Over 4.2 it gains +0.007 / +0.013 / +0.010 MPO and
+0.011 / +0.011 / +0.022 FPO at 3 / 6 / 9-12 months; MPO at 9-12 and FPO at 6
touch zero. At the **next** event the case is calibration more than accuracy:
81% of totals in the central 80% (4.2: 78%), log score +0.0056 [-0.0005,
+0.0119] MPO and +0.0009 [-0.0045, +0.0061] FPO, where 4.35 would do as well or
better. 4.5 is the width for a forecast that spends most of its year looking
months ahead. It applies to every draw, doubles teams and the play-in
included, though it was measured on singles. On the 2027 preseason table Gannon
Buhr's Cup chance is 53% (57% with the switches at 4.2, 48% under 2026's
model).

*Left.* The December drift fit has nothing clear to add over the 4.5 spread at
any horizon, so it was retired on 2026-12-28: `dgpt/ratingdrift.py` and its
switch are gone, and its row in LAB_HORIZON.md stays as the record. The FPO
PDGA-number drift is still worth having for events most of a season away
(+0.061 [+0.034, +0.085] over what ships now at 9-12 months, with the wander);
phase it in with the horizon rather than applying it to the next few months.

---

## 3. The lab (2026-12-27)

`python -m dgpt.lab` (`dgpt/lab/`) grades candidate score models on the round
archive, walking forward through every archived season: each event is
predicted by models fitted only on the events that ended before it started,
and graded on each player's total over the event's common rounds (the rounds
nearly the whole field played, so a finals cut does not choose who is graded).
The full tables are [LAB.md](LAB.md), regenerated by the command; this section
is what they said with two seasons; §8 has what changed with five. With 2025 and 2026
archived: 45 events graded per division,
4,718 MPO and 2,019 FPO player-events. A log-score gain is per player-event,
against a baseline refitted the same way; the bracket is a 95% interval from
resampling events, and a bracket that includes zero is not yet a finding.

**A correction first.** Until 2026-12-27 every grade here used look-ahead
ratings. Both seasons were archived from live scoring in December 2026, and
live scoring shows a player's rating *as of the day it is read*, not as of the
event: Kyle Klein is 1032 at all 34 of his 2025-2026 events. So a February
2025 event was "predicted" with a December 2026 rating that already knew how
each player would go on to play. The archive now keeps the rating each player
held at each event, from the event's PDGA results page (`event_ratings.csv`;
94% of 2025's archived rounds carry a different rating there), and the lab
uses it. `python -m dgpt.lab --ratings capture` reruns the old way. What
moved most: the pooled "record against rating", which was the headline (+0.0240
MPO), falls to +0.0035 in MPO. Most of it was the future rating, not the player.

**The record, taken apart** (`dgpt/lab/lag.py`). A player's strokes beyond their
rating at tour events mix two things, now measured separately:

- **Tour premium**: strokes beyond a *caught-up* rating, the one the player held
  at their first archived event 180 days or more later, which counts that
  event's rounds and the ones around it. This is "do they raise their game on
  tour". **Nothing**, in either division: MPO +0.0006 [−0.0007, +0.0017], FPO
  −0.0001 [−0.0007, +0.0004]. One limit: the caught-up rating counts tour
  rounds too, and for a touring pro most rated rounds are tour rounds, so only a
  large premium would show. A clean measure needs their non-tour rounds, which
  the archive does not hold (PDGA's per-player rating history is behind a bot
  check).
- **Rating lag**: strokes beyond the rating held at the time, by how long ago
  the event ended. Its shape is the lag's: the most recent events carry most,
  and the carry fades as the rating catches up. FPO +0.0211 [+0.0074, +0.0357],
  31 of 45 events, carrying 0.45 (under 60 days) → 0.17 (60–180) → 0.12
  (180–365) → 0.10 (over a year). MPO the same shape, much smaller: 0.26 under
  60 days, about nothing after; +0.0030, interval includes zero. The rating's
  own move over 90, 180 and 365 days adds nothing in either division.
- The two under-180-day windows alone, the shape the forecast switch uses:
  MPO +0.0038 [+0.0002, +0.0074], FPO +0.0208 [+0.0077, +0.0347] (33 of 45).
  Adding the premium beside them changes nothing.
- Recent form (last 8 round ratings minus the rating) is the same lag measured
  another way, and does as well in FPO (+0.0216).

**What helps, on honest ratings:**

- **Spread by rating** (better players more consistent): MPO +0.0117
  [+0.0033, +0.0210], FPO +0.0146 [+0.0093, +0.0194], beating the baseline in
  33 and 35 of 45 events. The clearest, steadiest finding the lab has, and
  already a switch (`simulate.SD_BY_RATING`).
- **Rating lag**, above: real in FPO, small in MPO.
- **Combinations.** Course + form + spread by rating: MPO +0.0155, FPO +0.0339
  [+0.0169, +0.0517]; slope + records + form + spread, FPO +0.0419 [+0.0242, +0.0600], the best. Lag + spread by rating: MPO +0.0145,
  FPO +0.0316.

**What does not help:**

- **The tour premium**, above.
- **Hole effects by par and length.** A par 4 separates the field about 1.5
  times as much as a par 3 and a par 5 about twice as much (MPO: 12.6, 19.1 and
  25.7 strokes per 100 rating points over 18 such holes); no help to a forecast
  (MPO +0.0022, FPO +0.0039, intervals include zero). Players by par 4: nothing.
  By length: something in MPO, below.
- **Course difficulty as PDGA prices it** (a stroke is about 21.1 − 0.22 × SSA
  rating points): −0.0002 / +0.0007, intervals include zero.
- **Age.** MPO's "+ age" (+0.0069) still comes from the flag "on the age list at
  all" (+0.0065 alone), and that list is of 2026 Worlds competitors, published
  25 August: look-ahead for every earlier event, so not a finding.
- **Rest, layoffs, travel, curvature in rating:** nothing in either division.

**The published model**, graded on honest ratings, is a little too confident:
78% (MPO) and 76% (FPO) of totals inside its central 80%. Refitted, the
spread is wider than the published 4.2 strokes per sqrt(round): 4.52 MPO, 4.66
FPO, and the rating slope flatter, 6.24 and 7.83 rating points a stroke
against the published 6.0 and 7.3. The spread's level went to 4.5 on
2026-12-28 (§2); the slopes are still the published ones.

**Hole attributes are ready for data that does not exist yet.**
`data/hole_attributes.csv` takes one fact per row (course, optional layout,
hole, attribute, value, source), so elevation change, the direction a hole
plays, how wooded it is, OB or water are new rows, not new code. Every hole
candidate picks up every attribute in the file.

### Is it worth filling in? (2026-12-28)

`python -m dgpt.lab.holeaudit` ([LAB_HOLES.md](LAB_HOLES.md)), run before any
collecting at scale, on staged facts (`data/hole_meta/staged_attributes.csv`):
`wooded` 0-3 for every hole of 15 courses, and the caddie-book flags of the 32
archived layouts whose par and lengths match a book exactly (173 since the
scraper ran).

**A second correction.** The lab read metric layouts' lengths as feet: 11 of 48
MPO events, all of Europe, looked like courses of 150-foot holes. Fixed, and
LAB.md regenerated. FPO's marginal hole-type finding (+0.0057) was that bug and
is gone (−0.0010); MPO's length skill was hidden by it. The shipped switches
use no lengths, and their grades and weights did not move.

- **Length is a real skill in MPO.** A player one SD better on long holes gains
  about 0.5 strokes a round on a layout one SD longer. Alone it earns +0.0039
  [+0.0019, +0.0063] at shrinkage 1200, and on top of the shipped shape (lag +
  spread) +0.0050 [+0.0023, +0.0081] at 800, 31 of 45 events. Most of that is
  2026 (+0.0084); 2025 alone is +0.0011 with zero inside. FPO: nothing clear.
- **`wooded`, hole by hole: real in FPO, too small in MPO, no use to the forecast
  yet.** The first try guessed one number per course and measured nothing clear
  (0.31 [−0.11, +0.47] MPO, 0.18 [−0.33, +0.45] FPO). Read hole by hole off PDGA
  Live's maps, with form, length and par 4s taken out and only different courses
  compared, a player one SD better in the trees gains 0.56 strokes a round [+0.32,
  +0.74] in FPO and 0.36 [+0.10, +0.52] in MPO on a layout one SD more wooded. The
  plain measure says 0.62 and 0.27. Neither improves a forecast: −0.0028
  [−0.0080, +0.0015] FPO and −0.0006 [−0.0014, −0.0001] MPO on annotated events at
  shrinkage 300. That does not contradict the size: a planted 0.6 on these
  courses is noticed 5 times in 20 in FPO, and averages −0.0023.
- **How the tags were made.** One reader (Claude), 31 sheets of 18 maps, 0-3 on a
  rubric fixed first: 0 open, 1 scattered trees or one side, 2 trees both sides or
  a wooded green or landing area, 3 tight corridor. The 213 holes with the same
  par and length in both years were read twice: 183 the same, none more than one
  apart, r = 0.94. That flatters it: same reader, often the same artwork, and four
  courses' 2025 maps (Shelton, New London, Maple Hill, Swenson) were read after
  their 2026 ones. Glendoveer agreed on only
  9 of 17. Where the readings differ the tag is their average. FPO layouts carry
  the MPO map's reading; Brazos 2026 has no maps and carries 2025's.
- **Hole numbers move between years** at Shelton, New London and Tallinn, and
  Swenson's A and B layouts differ, so tags are per layout, never course-wide.
- **PDGA Live has the caddie-book maps**, no PDF needed:
  `https://assets.pdga.com/{tournament}/hole-maps/{layout}/hole{N}.jpg` (403 where
  there is none). Some carry an elevation profile.
- **The size it needs to be.** With an attribute known perfectly on every
  archived hole, a planted 0.3 earns nothing (−0.0004), 0.6 earns +0.0025 and is
  noticed half the time in MPO, 0.9 earns +0.0101. So on two seasons an attribute
  is worth collecting only if its skill SD is about 0.6 strokes a round or more.
- **Four more scales off the same maps: no forecast gain either.** `ob_tight` and
  `green_ob` 0-3, `turn_right` −2..2, `carry` 0-2, same reader and holes. The bar,
  set before looking: skill clear of zero with length and par 4 taken out, and a
  gain on annotated events. None passes. Of eight tries (four scales, two
  divisions) three are real by the first half:
  - `turn_right` in MPO, 0.54 strokes a round per SD [+0.39, +0.66], the steadiest
    hole-type skill found: no course carries it (0.45 to 0.59 with one left out)
    and trees do not explain it. But courses balance their lefts and rights:
    events differ by 0.18 of a hole's SD, so it separates players by about 0.1
    strokes a round at a typical event. Gain −0.0016 [−0.0045, +0.0007]. It is
    spread evenly over players, not a few outliers. Use it hole by hole (live
    odds, matchups on one hole) if anywhere, not for a tournament.
    An outside check (the owner, 2026-12-28): Chandler Kramer, the player it rates
    best on right-bending holes, is a heavily right-hand-forehand player, whose
    throws finish right. A player's forehand share may explain the skill better
    than scores do; PDGA's throw feed does not record throw type.
  - `green_ob` 0.58 [+0.15, +0.81] and `carry` 0.56 [+0.21, +0.79] in FPO, which
    no longer clear zero once wooded holes are taken out too.
  - `ob_tight`: nothing in either division.
- **Throw data (`notes/LAB_THROWS.md`, 2026-12-28): how a player scored does not
  beat what they scored, before an event.** Every throw of 24,000 cards, both
  seasons. Splitting recent strokes beyond the rating into long game, putting and
  chance loses 0.0010 to the same strokes whole in both divisions (MPO [-0.0028,
  +0.0006], FPO [-0.0048, +0.0027]); the bar, set first, was a clear gain in one.
  The parts themselves are very real: 2025 against 2026, putting correlates 0.74
  MPO / 0.70 FPO and the long game 0.60 / 0.60, where the whole does 0.05 / 0.31.
  Once a rating is fixed the parts trade off, so they cancel in a total. Some of
  that trade is the measure's: a longer putt counts as worse putting, since the
  feed's distances cannot be used (`dgpt/throws.py`). FPO penalty avoidance is a
  skill (0.71); MPO's is mostly luck (0.23), and throw-ins are luck in both.
- **Hole traits add up, hole by hole.** Each player's wooded, right, left and long
  par 4 tendencies from earlier events on other courses, summed over a hole's
  traits, against how they then split their strokes between holes at the next
  event: slope 0.89 [+0.60, +1.18] MPO (15 events), 0.90 [+0.45, +1.32] FPO (12),
  where 1 is a perfectly sized forecast. Small, about 0.02 strokes a hole. On long
  wooded par 4s bending right it holds in MPO (2.02 [+1.16, +2.78], so undersized)
  and not in FPO (-0.67 [-2.45, +1.63]). The skill sizes used were measured on both
  seasons, a little look-ahead, and it was a one-off script. A case for single-hole
  odds, not event odds.
- **OB, water, mando, island, hazard**: no gain, on 43 MPO and 44 FPO annotated
  events since every map and book was read (14 and 8 before). None is worth more
  collecting.
- **The full scraper exists** (`dgpt/media/`, 2026-12-28): 142 of 182 archived
  layouts have PDGA hole maps, the caddie books cover 33 more. Checked against
  1,080 hand-tagged facts of six 2026 courses (1,078 match; the miss is a creek
  only labelled on Sprinkle Valley 14's drawing, kept from the hand tags), 1,815 facts read both off a
  map and out of a book (all agree), and by eye on every page read as having
  no rules (272, one wrong, now guarded).
- **Shrinkage.** 60 is far too light for hole types: length wants about 850, and
  a course-level attribute thousands, because a player's holes within one event
  share the week. Much of the harm is undone by the candidate's fitted weight.
  `holes.SKILL_SHRINK` is also the shipped lag's (`lag.SHRINK`), where 60 is
  fitted together with its weights: pass `add_skills(shrink=)`, never edit it.
- **Rating leaks into hole types.** A rating point is worth more on a par 4, but
  skills were measured against one flat slope, so every high-rated MPO player
  looked like a par-4 specialist (correlation −0.39). Priced by hole
  (`rating_lines=True`) the MPO par-4 skill halves, 0.78 to 0.42.
- **Rare flags**: 5% of holes (island) carry 95% of the flag's evidence, and those
  holes are noisier (1.03 against 0.60). Clipping at 2.5 changes nothing that matters.

Next, in order of what each would buy:

1. ~~Decide on spread by rating~~ and 2. ~~the lag switch~~: **both on since
   2026-12-27** (`simulate.SD_BY_RATING = SD_SHAPE_2026`, `simulate.RATING_RECORD
   = record.WEIGHT`). Graded the way the forecast uses them, the published
   constants plus each switch, walking forward on at-event ratings (the lag's
   two weights refitted on earlier events only at each step):

   | | MPO gain | better in | FPO gain | better in |
   |---|---|---|---|---|
   | + spread by rating | +0.0142 [+0.0056, +0.0235] | 32 of 45 | +0.0209 [+0.0117, +0.0301] | 34 of 45 |
   | + rating lag | +0.0042 [+0.0003, +0.0079] | 27 of 45 | +0.0272 [+0.0100, +0.0461] | 30 of 45 |
   | + both | +0.0176 [+0.0078, +0.0274] | 34 of 45 | +0.0427 [+0.0218, +0.0657] | 31 of 45 |

   The spread's shape was fitted on 2026's rounds; on 2025's events alone,
   which it never saw, it still gains +0.0134 MPO / +0.0197 FPO. Neither
   improves picking winners: the eventual winner's average probability moves
   from 6.3% to 6.1-6.3% MPO and 12.2-12.7% FPO. Coverage of the central 80%
   stays at 78% / 76-78%: the level of the spread is still too narrow (item 3).
   On the 2027 preseason table the spread raised Gannon Buhr's Cup odds from
   48% to 57%; the lag moved FPO Cup bids by up to 12 points and MPO almost
   nothing, since no tour event has ended in the last 60 days.
3. ~~Refit the rating slopes~~: **tested and dropped, 2026-12-28.** Over the
   live model, 6.24 / 7.83 points a stroke gains +0.0007 [-0.0022, +0.0038] MPO
   and +0.0032 [-0.0052, +0.0114] FPO, better in 21 and 23 of 45 events;
   refitted on earlier events only it is slightly worse than 6.0 / 7.3 (-0.0010,
   -0.0007), and winner-picking leans the wrong way in both.
4. **MPO length skill**: confirm on 2027's events (or an archived 2024), then
   consider it for the forecast. `wooded` has been tagged hole by hole on 15
   courses: too small in MPO, about 0.6 in FPO but no forecast gain. Rerun the
   audit once 2027 events or an archived 2024 add evidence.
5. **More seasons: archived 2026-12-28.** 2022, 2023 and 2024 are in, whole, with
   at-event ratings: 132 event-divisions, 37,241 player-rounds, no throws. The live
   model is refitted on all five (§8). LAB_HORIZON, LAB_HOLES and LAB_THROWS still
   describe 2025-2026.
6. **Weather**, which still needs a source.

## 4. The lie on the hole being played (2026-12-28)

**Built, graded, off.** Between hole scores the live forecast treats a player five
feet from the basket and one in the woods alike. `dgpt/lies.py` reads where the disc
lies from the round sheet the pipeline already fetches; `ScoreModel.remaining` puts
strokes thrown plus strokes expected from there in place of the whole hole, with that
lie's own spread. Turning it on is `lies=True` on `scoremodel.LIVE`.

**What a lie is worth.** `data/lie_strokes.csv`, fitted on 22,060 cards of 2025 and
2026 (`python -m dgpt.lies`). Strokes to hole out, MPO / FPO: circle 1 1.11 / 1.17,
circle 2 1.82 / 1.95. Further out it goes by par, throws made and hole length.

**The feet in the archive leak the outcome.** A made putt always has its distance; a
missed one usually does not. Taken at face value, MPO makes 94% of putts from 45-66 ft
in cards that never give a distance for a miss. On cards that do (judged on their other
holes) it is 16%, and by band:

| feet | 0-10 | 11-20 | 21-33 | 34-44 | 45-66 |
|---|---|---|---|---|---|
| MPO made (circle 1 to 33 ft, then circle 2) | 99% | 94% | 68% | 35% | 16% |

Anything else built on throws.csv has to respect this. The backtest uses no feet at
all, because a live putt has none until it is made (below).

**The backtest** (`python -m dgpt.liereplay`): 90 final rounds of 48 tournaments,
replayed on their tee times and frozen at 15 moments, each lie valued only from events
that ended earlier, against the live model without its rating lag. "Measured" knows the
lie of a random 23.5% of cards, about the share recorded throw by throw; "all" knows
every recorded one. Change against today, negative is better, 95% intervals from
resampling tournaments:

| measure | today | measured | all |
|---|---|---|---|
| winner, -log P | 0.6739 | -0.0052 [-0.0098, -0.0009] | -0.0295 [-0.0441, -0.0166] |
| win odds, Brier | 0.3650 | -0.0021 [-0.0046, +0.0004] | -0.0140 [-0.0216, -0.0069] |
| projected final score, RMSE, players still out | 1.7526 | -0.0387 [-0.0465, -0.0317] | -0.1614 [-0.1868, -0.1381] |

The bar, set beforehand: at "measured", the winner score better by 1% with an interval
clear of zero, and nothing else worse. The gain is real but 0.8%, so **it misses the
bar and stays off**. With every throw in time it would be 4.4%, and 12% over the last
card's final two holes. So the open question is not the model but how many throws
arrive before the hole is scored.

(The clock inside a hole was corrected once, after a run on 2026 alone: it had spaced
throws by how many the player went on to need, which gave the result away. The bar and
the model did not change.)

**How many throws arrive in time.** Throws carry database ids, which count up across
every card. On 720 holes of 40 cards sampled from both seasons, 76% of holes had their
throws numbered consecutively (entered together, almost certainly after the hole), and
24% had at least one gap (169 holes: entered as play went on, wholly or in part). It
goes by card and scorer: some cards are throw by throw all round, most not at all. In
the gapped holes every putt that dropped had its distance and none of 68 that missed
did, so the feet come with the make.

**Established about PlayerThrowStatus**, on 22,411 finished cards: it is the last throw
recorded; ThrowOrdinal counts throws; ThrowCount adds the penalties of earlier throws
(it equals the hole's score); Distance is the length of the throw just made, not what
is left. It can stop at a hole the scorer stopped recording and stay there. **Assumed**,
because no sheet was ever saved mid-hole: that it updates during a hole at all, and
that ThrowCount counts a penalty at once (if not, a first out-of-bounds is ignored
rather than misread, but a later one on a hole already penalised would read one short).

**Next, at the first live event of 2027.** The live loop saves each changed sheet in
`data/cache/flight/`. After a round, run `python -m dgpt.lies --check
data/cache/flight` where that cache is: it prints how many throws arrived before their
hole was scored, any status not understood, and any hole that finished in fewer strokes
than its lie implied. Turn `lies` on if more than about a third of the players mid-hole
have one (the gain grows about in proportion, so that is where it clears 1%) and nothing
is at odds. The caches from the 2026 season's last live rounds may still hold such
sheets; the same command would settle it sooner.

## 5. The week a player is having (2026-12-28)

**Status:** tested, missed its bar, not in the live forecast. `ScoreModel.form`
holds the formula; nothing in the live path fills it in.

A good week lasts. The variance a player's rounds share beyond their rating is
a week of about 1.6 strokes a round (1.58 MPO, 1.62 FPO), some 12-14% of the
spread in three-round results; anything course-specific is 1-3%, at most 5-6%
(the same player at the same course, 2025 against 2026). The live model counts
strokes gained and then projects from rating alone.

`python -m dgpt.formreplay` replays 90 event-divisions of 48 tournaments on real
tee times, the size of a week fitted on earlier events only. The bar, set
first: 1% off the winner score, interval clear of zero, brier and score no worse.

| change against today | winner, -log P | brier | final score, RMSE |
|---|---|---|---|
| all | +0.0082 [-0.0320, +0.0515] | +0.0076 [-0.0058, +0.0212] | -0.0771 [-0.0946, -0.0595] |
| MPO | -0.0397 [-0.0882, +0.0128] | -0.0082 [-0.0259, +0.0102] | -0.0554 [-0.0811, -0.0300] |
| FPO | +0.0562 [+0.0036, +0.1161] | +0.0234 [+0.0043, +0.0436] | -0.0988 [-0.1302, -0.0685] |

Scores improve by 2.2% and win odds do not; in FPO they get worse. Looking into
why, after the fact: form carries over for the field and not for leaders. Going
into the last round, strokes a round beyond rating:

| standing | form predicts | MPO actual | form predicts | FPO actual |
|---|---|---|---|---|
| leader (60 / 55) | -0.98 | -0.18 [-0.88, +0.55] | -0.86 | +0.38 [-0.79, +1.58] |
| 2-5 | -0.71 | -0.76 | -0.57 | -0.38 |
| 6-15 | -0.45 | -0.69 | -0.21 | -0.19 |

It could be pressure, playing safe with a lead, or chance: there are few leaders.
Projecting leaders from rating and everyone else with form does not rescue it
(all -0.0058 [-0.0311, +0.0207]; MPO -0.0430 [-0.0801, -0.0068]; FPO +0.0314
[+0.0004, +0.0656]). Where it helps is down the board: the error in expected
finishing place falls 2.1% (-0.1085 of 5.18 places [-0.1383, -0.0781]), in both
divisions. That was measured after the first run, so the next test, on 2027's
events, is form for places and points with win odds left as they are.

## 6. Small signals, together (2026-12-28)

**Status:** live for 2027 (owner's call). `scoremodel.LIVE.signals`,
`dgpt/signals.py`; grades in [LAB_SIGNALS.md](LAB_SIGNALS.md).

§2 and §3 tried these one at a time, fitted freely, and mostly found nothing. The
owner expected small positives and wanted them in. Fitted together and pulled
toward zero (a typical step worth 0.1 strokes a round unless the data say
otherwise, set before the first run), they are one: over the live model, log score
at the event / 2-4 / 5-8 / 9-12 months ahead is +0.007 / +0.008 / +0.010 / +0.011
in MPO, all clear of zero, and +0.003 / +0.013 / +0.017 / +0.030 in FPO, the last
three clear. Half and double the pull agree. With no pull, FPO's next event gets
worse: the pull is what makes them safe to use.

- MPO's is mostly the record on long holes, then the rating's trend (a rating that
  has just risen tends to give some back). FPO's is mostly PDGA number.
- par4 and style add nothing measurable alone, and course little outside FPO far
  out. They are in because they were asked for and the pull keeps them small.
- **Winners are not picked better:** the change is within noise at every distance,
  and points the wrong way at the next event (+0.025 [-0.020, +0.075] MPO, +0.031
  [-0.016, +0.072] FPO). Watch this first in 2027.
- Caveats: this is the same archive the ideas came from, so 2027 is the real test;
  a few of the ages are estimates made with evidence from after these events; the
  grades use the layouts actually played, the forecast last year's. LAB.md's row
  for the live model flatters it: these weights were fitted on the events it grades.
- Travel is out: before the week of an event it is the same for everyone.

Refit after each block of 2027 events, and regrade before trusting a new weight.
**Refitted on five seasons in §8**, which also tested these weights on 2022-24.
**par4 and style came out in §17.**

## 7. What lasts all season: wrong ratings and long absences (2026-12-28)

**Status:** live for 2027 (owner's request). `scoremodel.LIVE.season_share`,
`dgpt/availability.py`; grades in [LAB_SEASON.md](LAB_SEASON.md).

Every grade above is one event at a time, and the season forecast was far too sure
of itself in a way none of them could show. Replaying 2025 and 2026 with the real
fields, 80% ranges of final rank covered 67-68% (MPO) and 54-62% (FPO).
Forecasting 2026 from the end of 2025, who plays included: 53% and 42%.

**Wrong ratings.** A player's misses against the rating held at some date are
correlated for the rest of the season, and from any starting date. It is drawn as a
constant level (see "Not a rating that never updates" below for what that leaves out). That squares with §2: moving or
widening ratings over time earned nothing per event, because per event nothing is
wrong. It is 0.16 of the one-round spread in MPO (0.7 strokes a round) and 0.29 in
FPO; FPO ships 0.22, where the replays cover 80%, because a few players far from
their ratings pull the fit up.

**Not a rating that never updates** (2026-12-29, the owner's question). Ratings update
monthly, and the share is about the *forecast date's* rating, the only one a forecast
has. The same estimate on 2022-2026, against each date's model rating:

| share | rating held at the forecast date | rating held at each event |
|---|---|---|
| MPO | 0.19 [0.18, 0.20] | none (-0.03 [-0.05, +0.03]) |
| FPO | 0.27 [0.25, 0.29] | 0.05 [-0.03, 0.07] |

So the updates, with the lag, do their job: nothing lasting is left once the current
rating is used. Every refresh reads the current ratings and draws the level afresh
around them, and the share is as large from a forecast made in August (0.21 / 0.28) as
in March, so it is right to draw it whole each time.

It does grow with the wait: between events in the first two months 0.19 MPO / 0.25 FPO,
ten months out 0.25 / 0.35. A level that grows (fitted on the other seasons, same replays)
changes nothing worth having: 80% ranges cover 80% against 80% in MPO and 83% against 83%
in FPO, cut loss 115.0 against 115.5 and 58.4 against 59.4. The constant stays.

**Absences.** Of top MPO regulars (rated 1025+, not European), 12.5% missed most of
2026; coin flips gave that 0.4%. One "out" state, entered once in 1,000 days for 150
on average, gives 10%. Maximum likelihood on attendance alone prefers rarer (once in
1,500 days); 1,000 covers better at every stage, and 700 or 250-day absences score a
little better still by standing in for players who quit, which nothing models.

- Coming back shows no dip: the first three events after 75+ days away are within
  noise of a player's norm (MPO +0.1, +0.1, -0.3 strokes a round, se 0.35; FPO -0.3,
  +0.7, 0.0, se 0.45). No rust term.
- **Playing hurt** has no term of its own. Kyle Klein, the case raised, was 0.9
  strokes a round worse than the live model's rating over 2026 (se 0.6), and the
  rating followed him down (1044 at the end of 2025, 1032 now). A bad year like that
  is one ordinary draw of the season level; the lag and the rating pick it up as it
  shows. Nothing public says who is hurt, so there is nothing else to fit it on.
- Qualified players missed 8 of 240 playoff places and 1 of 60 Cup places in
  2025-26; the model says 5-6%. A little high, within noise.

**Refitted, and quitting added, in §8.** The numbers here are the first version's.

Caveats: two seasons; the absence lengths were chosen on the season they are graded
on; attendance is still forecast 7-14% too high; and the ranges still cover a bit
under 80% end to end. Doubles teams draw without the season level. Regrade once
2027 is under way.

## 8. Five seasons (2026-12-28)

**Status:** live for 2027. Reports: [LAB.md](LAB.md), [LAB_CORE.md](LAB_CORE.md),
[LAB_SIGNALS.md](LAB_SIGNALS.md), [LAB_SEASON.md](LAB_SEASON.md).

2022-2024 were archived after the 2027 model was built, so they were a clean test of
it first: the signal weights fitted on 2025-26 helped on 2022-24 at every distance
(MPO +0.005 to +0.009 log score, FPO +0.015 to +0.028, all clear of zero). Then
everything was refitted on all five and graded on the season left out.

- **Score model.** Points a stroke, the lag, the signals: over the old weights, on
  seasons not fitted on, +0.0041 / +0.0012 / +0.0031 / +0.0061 (MPO: at the event /
  2-4 / 5-8 / 9-12 months) and +0.0007 / +0.0052 / +0.0043 / +0.0107 (FPO). The lag and
  slopes alone: MPO +0.0042 [+0.0012, +0.0071], FPO +0.0028 [-0.0013, +0.0069]. Small.
- **There is a tour premium after all**, about a quarter of what a player has shown
  against a caught-up rating. Two seasons could not see it; it is near zero in 2022,
  which has no season before it to measure one from.
- **The spread stays 4.5.** 4.3 is a little better the week of an event and
  overconfident 9-12 months out, and one number serves both.
- **Season-long share:** 0.19 and 0.27. FPO's is the fitted value now: on five
  seasons the replays cover 83% there, so the reason for shading it to 0.22 is gone.
- **Winners:** with the signals the model picks MPO winners better 5 months out and
  beyond (-0.07, clear of zero); at the next event, and in FPO, no difference shows.

**Who does not come back.** 12-13% of players with three starts one season have none
the next, and 2 of 28 absent regulars came back the year after. It depends most on how
much they played, then, in MPO, on rating (bottom quarter 14%, top 2%). `Model.away` is
that, fitted on four offseasons. The second half of it is the rate a player with little
history is pulled toward: the whole tour's average was too high for low-rated players
and too low for the best, so it is now the average of players rated like them.

Forecast before a season, for regulars, on offseasons not fitted on, before / after:
starts log loss MPO 3.10 / 2.87, FPO 3.11 / 2.98; 80% ranges of starts cover 61% / 74%
in both; forecast over real starts 0.93 / 0.96 and 0.98 / 0.98. **It predicts who turns
up, not who finishes where:** cut loss over four seasons is 120.3 / 120.1 MPO and
60.2 / 59.8 FPO, no real change; the 80% range of final rank covers 85% / 83% and
74% / 79%.

- **Shorter absences** (once in 700 days for 75) fit attendance slightly better now
  that quitting is its own thing, but starts ranges cover less before a season. Kept.
- **First-timers were built and dropped** (then added: §11). 15-20% of a field had no start the year
  before (MPO about 19, FPO 6). They are rated about 20 / 40 points under the field and
  none of 2023-2026's finished inside a Cup field. Adding them to 2027's fields moved
  nobody's Cup chance by more than 0.9 points, which is simulation noise. So projected
  fields read about a fifth short in MPO; the odds don't mind.
- **A leak fixed:** the season lab gave every season 2026's tour-card list, which only
  names players who were still around. It is used for 2026 on, alone.

Still open: 2025 and 2026 disagree on attendance (forecast 0.91 and 1.10 of real in
MPO), so some of it is the year, not the player. Regrade on 2027.

## 9. The EuroTour on the same model (2026-12-29)

**Status:** live. The EuroTour projection runs on `project.py`, so model ratings, the
spread, course effects at the shared stops, season-long levels and absences had reached
its table already. Two gaps, both closed:

- **The outside field** at the three shared stops was drawn afresh at each one, with no
  season-long level and nobody gone for the year. It is now drawn as the DGPT projection
  draws the same players (§10 went further: it is the same draw).
- **The Turku Open** has a course: 2024 and 2025 were both played at Luolavuori.

Checked against the DGPT projection, which has the same events with everyone in its
table. Average place there, EuroTour less DGPT, was +0.13 to +0.23 places and is within
0.05. The fields were 0.6 (MPO) and 0.3 (FPO) players too big and are within 0.1 (the
sizes on the page come from the first 500 seasons, so they wobble more). No Tour Card chance moved by more than 0.6 points (20,000 seasons).

**Attendance** needs nothing of its own. Forecasting each season's European tour stops
from the season before, for Europeans (or players seen mostly in Europe): starts forecast
over real 0.99 / 1.01 / 0.96 in MPO for 2024-26, against 1.23 / 1.21 / 1.18 without
players who don't come back. FPO is noisier: 0.87 / 0.86 / 1.26.

Left alone:

- **Tampere** (European Championships). The archive has it only as half of a two-course
  event with Nokia. In FPO the pair's average is further from Tampere's own numbers than
  no adjustment is. It needs `venues` to be able to name one course of an event.
- **National championships** use the tour's chance of not coming back, though someone who
  gives up travelling may still play at home. Dropping it there moves no card chance by
  more than 1.6 points, and nothing in the archive says which is right.
- **Clashing weekends.** Five EuroTour events share a weekend with a US stop, and each
  projection gives a player their own rate there. At the Latvian Open, the same weekend
  as Idlewild, 8 MPO and 8 FPO players' two chances add to more than 100%. The others have
  5 and 1. So Europeans who tour the US are a little too present in the EuroTour.

## 10. The EuroTour's field and its Tour Cards (2026-12-30)

**Status:** live (`dgpt/eurotour.py`, `dgpt/eurofield.py`). Replaces §9's outside field
and the clashing-weekend gap. The DGPT projection's numbers did not move.

**The field.** The table held only Europeans in the DGPT World Standings: 153 MPO, 52 FPO.
Another 600 and 123 played a European A-Tier, national championship or DGPT stop in 2026
and are rated at least 930 / 800. Their starts are in `data/euro_starts.csv` (44 events,
2025-26, PDGA live scoring).

Attendance is fitted on who of the Europeans seen in 2025 played what in 2026:

| | model | check |
|---|---|---|
| A-Tiers | logistic: rating, home, same half of Europe, last season's A-Tiers, DGPT stops, nationals | each event left out: loss 0.179 against 0.247 for a flat rate (MPO), 0.276 against 0.352 (FPO) |
| European Championships | logistic: rating, rank at home, DGPT stops | one edition on file, so not checked |
| National championships | flat 0.56 / 0.63 | nothing on file beat a flat rate on a country left out |

**The cards** are data/tourcards_2028/rules.json. Both tours are now one simulated season:
the DGPT run hands over (`eurotour.Feed`) each European's level, who earned a Full Tour
Card, who was out or at a US stop in each EuroTour week, and the scores at the three shared
events. Checks:

- The rule on the final 2026 standings, with the official list of who qualified another
  way, deals exactly the 6 + 3 Full cards the DGPT did (a test).
- Europeans with a Full card from the DGPT: 18.3 MPO / 12.7 FPO a season, against 17 / 13
  on this year's official list.
- The last MPO Full card goes to the 19th European on average; in 2026 it was the 20th.
  FPO: 11th or 12th, against 7th.

**Readings of the rules** (listed in the rules file): the DGPT page's three rows headed
2026 are taken as 2027 results, and a Full card won through the EuroTour also passes its
EuroTour Card on. Without the second, the EuroTour Cards would stop 6 / 3 places sooner.

**The row what-if** follows the same rules: a click that brings a high finish at a shared
event brings a Full card, and each shared event played or skipped moves the chance through
the World Standings between what it is now and what it would be without any of them
(`p_dgpt_apart`). On 70 clicks also simulated in full, the chance of a card was 1.2 (MPO)
and 1.6 (FPO) points off on average, a Full one 1.3 and 0.9, and 8 at worst. The worst are
a player sent to two A-Tiers they rarely play, where a click says a little too much.

Left alone:

- **Newcomers.** Done in §11.
- **Which countries' championships count** (applications closed 2026-12-31): all of them
  are assumed to. Only Finland, Sweden, Norway, Estonia and Denmark ran one as an A-Tier in
  2026, which the rules require. Redo once the list is out.
- **Electing down** to a EuroTour Card would take one from someone at the bottom of the band.

## 11. The players who weren't on tour (2026-12-30)

**Status:** live (`dgpt/pool.py`, `dgpt/guests.py`). The owner's ask: everyone with a real
chance of the Cup or a card *if they started playing*, for deeper fields, down to 0.01%.

**Who.** Rated 985 / 895 or more and not in last season's standings: about 1,080 men and 140
women. At the cut, a whole season on tour makes the Cup about once in 10,000 (1010 is 1.2%,
1000 is 0.13%, 990 is 0.015%). The EuroTour adds Europeans from 960 / 860 up. An A-tier
start is not required: 18% of 2026's new MPO starters had none in 2025, and 90% of the new
faces at national championships hadn't.

**How often.** 189 men and 33 women rated that high started in 2026 without a start in 2025.
Two of three played once, two or three a year play most of the calendar. So: a share of events drawn
once a season from a Beta whose mean depends on rating, A-tiers last season, tour starts the
season before that and being European (`ENTRY`), plus a small chance of joining the tour
outright (`JOINS`, from 14 players in 2023-26). Graded on players left out of the fit:

| chance of coming at all | MPO expected / came / of | FPO |
|---|---|---|
| under 8% | 24 / 22 / 410 | 1 / 3 / 27 |
| 8-20% | 55 / 56 / 437 | 7 / 7 / 53 |
| 20-40% | 57 / 63 / 211 | 10 / 13 / 37 |
| over 40% | 52 / 48 / 94 | 15 / 10 / 26 |

Log loss of coming at all, MPO: 0.380, against 0.419 on rating and continent alone.
Ratings are today's in both, for want of last December's: a little hindsight.

**Where.** Per event, newcomers come to majors 2.8 times as often as to an elite stop,
JomezPro 2.3, DGPT+ 1.8. Europeans play their own country's stop 4-5 times as often as
another European one, a US major at about 7% of their European rate, other US stops 2%.
Never zero: a European who has hardly been to the US can finish second at Worlds.

**EuroTour.** The number of new faces is what was measured, not who: per seen starter, 0.22
(A-Tier) and 0.36 (national) in MPO, 0.07 and 0.15 in FPO, spread over everyone who could
come. In FI, EE, SE and DK none of 2026's eight champions was a new face.

**What it moved** (20k sims, same day, before / after): nobody's chance of finishing first by more than
0.2 points MPO, 1.0 FPO; Cup by 1.3 and 0.9 at most, most of that noise; pool players hold
0.39 MPO and 0.09 FPO Cup spots a season. Cards by 4 points at most, but for Kasperi
Kivimäki (+8 Full), whose 2025 starts the old field ignored. Under-990 players win 1.0 of 30
MPO cards a season, as before; the lowest real one in 2026 was 999.

**Age.** The first version had none for the pool, so a 57-year-old was drawn as the average 27. Both
halves now use it. Ages come from `python -m dgpt.ageest add` (StatMando histories, for those
with a 0.01% chance or more). How often they play: log odds -0.49 [-0.88, -0.18] per ten years in MPO,
-0.39 [-1.26, 0.12] in FPO, on top of rating and A-tiers, from 2026's newcomers and a random 200
and 70 of those who stayed home. One number for both, -0.47 (`AGE`). MPO players over 40: 21
expected without it, 12 came. The four newcomers of 2026 with eight or more starts were 23 or younger, so joining
the tour gets it too. A player with no age counts as average.

Players probably under 18 have no age on the site, by our own rule, and until now the forecast
read them as average too: 80 in the standings, 4 in the pool. It now counts them as 18
(`ageest.model_age`, off a list of PDGA numbers alone), about 2 rating points better in MPO
and half a point in FPO.

**Proj. rank** counts a season without points as one place behind the last player who scored
(`postseason.rank_sum`). With 1,000 more rows below, a favorite's few lost seasons put their
average 20 places lower; now it reads a few places better than before the pool.

Refit each offseason: `python -m dgpt.pool build <season>`, then `fit <season>`, then `python -m dgpt.ageest add`. `JOINS`,
`CLASS`, `ABROAD` and `EURO_HOME` are counts, not fitted by it.

Left alone: new European faces at A-Tiers may be a little too many, since 2026 has more events on
file than 2025, so more players count as seen.

## 12. Weather (2026-12-30)

**Status:** studied, not built. NOAA hourly observations from the nearest station (median 11 km)
joined to tee times for 97% of 58,436 singles rounds. Courses were placed by hand, to a few km.

| same holes, different rounds | scoring average | spread of scores |
|---|---|---|
| wind, per +10 mph | +2.0 [1.6, 2.5] | +3% [0, 6] |
| rain all round | +1.8 [0.9, 2.8] | +13% [6, 20] |
| 10 F warmer | -0.8 [-1.1, -0.5] | -1% [-4, 1] |

It moves everybody. Nobody is repeatably better in it (split-half 0.08 wind, 0.05 rain, 0.06
temperature, 315 players), and no pattern by rating held up. So it can only matter through who has
the worse of the draw: early against late tee times differ by a median 0.21 strokes, over 1 in 3%
of rounds, and an overnight forecast catches part of that. With the forecast, somebody's win
chance moved by over 2 points in 2% of 516 rounds, and the log score improved by 0.14% (the lie data had to clear
1%). Nothing for a season: July's tee-time weather is unknown now, and the spread already has
past weather in it. The course's usual weather is in its course numbers either way.

Trap for next time: a layout often gets a new `layout_id` when it plays differently; group by hole
lengths and pars, or the wind effect shrinks to 1.2.

## 13. The holes left in a live event (2026-12-30)

**Status:** the spread is live for MPO since 2026-12-30 (owner's call; below); the field's level (1) is not built. A replay of 202 event-divisions (2022-26) on the live model's own
ratings, edge and spread, fitted on earlier events only. Minus log of the winner's chance; lower is better.

| what the live model assumes | what happened | worth, MPO | FPO |
|---|---|---|---|
| an average player pars every hole left (`ScoreModel.expected`) | -1.19 a round MPO, +2.95 FPO | 1.0% | -0.5% |
| spread is the event's times the root of the rounds left (`spread`) | variance over the last 18 holes is 0.73 of that in MPO, 0.66 in FPO | 1.0-1.5% | nothing clear |
| every hole left is as hard | the last three play 0.3 strokes harder in all | nothing more | |
| luck is the same on every hole | 1.25 times the variance on the last three | 0.1% | |
| an edge is the same on every hole | par 3s 0.75, par 4s 1.15, par 5s 1.50 | 0.0% | |
| leaders don't fold | they don't (-0.06 strokes on 16-18) | | |

The two together, MPO: -1.8% (-0.0296 [-0.0431, -0.0162]), calibration slope 1.20 to 1.10. FPO:
+0.2%, unclear, and slightly overconfident late, though its final scores are predicted better (-0.0168, clear of
zero). Both facts hold in FPO, so start from both divisions and leave FPO out only if it gets worse. The biggest move at a moment is 2.5 points at the median,
over 5 in 12% of moments.

**The plan was,** in `ScoreModel.remaining`: (1) add the field's strokes to par per hole so far, net of
ratings and pulled toward the tour average with 200 holes' weight, times the holes left; (2) variance
= one round's times (luck x r + week x r^2), equal to today's at three rounds, so nothing jumps
when an event starts. Leave `spread_level` alone: every forecast before an event uses it.

**Take care:** 22 variants were tried, and this one was picked after seeing earlier results. The one
chosen in advance (per-hole level, today's spread) missed the 1% bar pooled: -0.4%, MPO -1.1%. Not
tested: shotgun starts, OB, doubles, withdrawals.

**The spread, live (2026-12-30).** `ScoreModel.live_spread`; to turn it off, take
`live_spread=LIVE_SPREAD` out of `scoremodel.LIVE`. `python -m dgpt.lab.livespread`;
[LAB_LIVESPREAD.md](LAB_LIVESPREAD.md): §15's replay, 108 events a division. One number, 0.74: the
variance over the last round as a share of today's. Three rounds or more left are untouched and doubles
never change. The bars were set before the first run.

| MPO, over the live model | score (higher is better) | winner (lower is better) |
|---|---|---|
| narrower spread | +0.0105 [+0.0037, +0.0172] | -0.0255 [-0.0384, -0.0116], 2.0% |
| skewed draw (§15) | +0.0206 [+0.0180, +0.0233] | -0.0197 [-0.0309, -0.0076], 1.5% |
| both | +0.0325 [+0.0270, +0.0381] | -0.0339 [-0.0582, -0.0073], 2.7% |

- **Not quite the plan's shape.** The plan kept narrowing inside the last round, to 0.77 of the spread on the last
  hole; the misses there are 0.92. Level from one round in fits scores better (+0.0025 [+0.0014, +0.0035]) and
  picks winners no worse. That was the rule for choosing, also set beforehand.
- **They add up in scores, partly in winners.** Over the skewed draw alone it is worth +0.0120 [+0.0064, +0.0175]
  in score and -0.0142 [-0.0281, +0.0010] in winners. The fit is 0.74 with either draw.
- **Players under 1%** won 2.0 events; the live model expects 4.3, narrower 3.0, both 1.7. Those at 40-70%
  won 23.0 against 19.3, 20.9 and 21.9.
- **2026 shows little:** scores level (0.0000), winners -0.008 [-0.038, +0.024]. 2022 and 2024 carry it.
- **How far it moves odds:** the biggest change to anyone at a moment is 3.4 points at the median (8.3 at the 95th
  percentile); both together, 5.8 (12.1).
- **FPO stays as it is.** Its spread is too wide too (0.64), and scores gain +0.0231, but winners do not (-0.0057
  [-0.0240, +0.0145]) and go the wrong way in the last round.

## 14. Untested ratings (2026-12-30)

**Status:** live (owner's idea). `signals.untested`; grades in [LAB_SIGNALS.md](LAB_SIGNALS.md).

The owner's "paper tiger": a high rating earned on local courses that does not hold up at
tour events. It is real in MPO. Strokes a round worse than the rating (2023-26, players
resampled), by tour rounds in the year before:

| rating | under 6 | 6-15 | 15 or more |
|---|---|---|---|
| 1020 and up | +2.35 [+1.46, +3.39] | +0.83 [+0.42, +1.22] | +0.03 [-0.04, +0.10] |
| 1010-1020 | +0.47 [+0.11, +0.91] | +0.49 [+0.18, +0.86] | -0.18 [-0.35, -0.04] |

The signal is the rating's points over 1000, per 10, divided by (1 + tour rounds in the
last year / 6), worth 0.50 strokes a round. A 1040 with no tour golf is drawn 12 points
lower; with 18 rounds, 3 lower. Over the other signals, graded walking forward: +0.0032
[+0.0018, +0.0049] log score at the event, +0.0013, +0.0010 (not clear of zero) and +0.0019
further out. Winners are not picked better. Halving at 3 or 12 rounds instead gives the same.

- **It still falls short of the truth** (miss at 1010 and up with under 15 rounds goes from
  +0.52 to +0.25 strokes a round), because the fit is pulled toward zero.
- **Few rounds alone say nothing**; it takes a high rating too. The player's own two-year
  tour record adds nothing beside it.
- **Proven players after a light year fall short as well** (1025 and up, 40 or more earlier tour
  rounds, 6-24 in the last year: +0.48, the signal says +0.42), so they get no exception. At
  1035 and up that rests on 8 players (+0.23 against +0.52): Paul McBeth's Cup chance drops 6
  points on it. Watch this one.
- **Europeans** at 1015 and up fall short by what it says (+0.69 against +0.67). Players from
  Asia and Oceania fall much further short (+2.8 at 985 and up), but that is 13 players, two of
  them about half of it, so there is no term for where a player is from.
- **FPO has it at its own weight** (owner's call), measured from 930. The effect has not shown there,
  and the smaller sample is not why: MPO cut to FPO's number of player-events, whole players at a time,
  200 times, was clear of zero every time and never as low. With no pull, and FPO read at the same place in
  the field and per the same share of its spread, MPO is +0.59 [+0.45, +0.75] and FPO +0.07 [-0.23, +0.33].
  Shallower fields may be the reason, so it is fitted and not fixed at zero, to grow if results show it.
  Beside the other signals it neither helps nor hurts FPO today. Alone it helps from two months out
  (+0.0040 to +0.0058, clear of zero): `course` already carries most of what it knows.
- **FPO is not better for borrowing from MPO.** Pulling its weights toward MPO's instead of toward zero:
  -0.0022 [-0.0038, -0.0006] log score at the event, unclear further out. MPO's age weight used outright is worse
  at every distance: an older woman falls short of her rating by about a quarter of what an older man does.
- Not capped at the 99th percentile like the others: the players it is for are past it, and
  miss by more than even the uncapped signal says.

## 15. The shape of a bad week (2026-12-30)

**Status:** live since 2026-12-30 (owner's call). `ScoreModel.skew`; to turn it off, take `skew=SKEW` out of
`scoremodel.LIVE`. Grades from `python -m dgpt.lab.tails`: [LAB_TAILS.md](LAB_TAILS.md), over the live
model with §14 in it.

The forecast draws every total from a normal. Real misses lean: over 12,229 MPO player-events, 2 were
more than three spreads better than forecast and 54 more than three worse, where a normal says 17 and
17. FPO is the same with less of it (3 and 15, against 7 and 7). Tried: a normal plus an exponential,
same mean and same spread, one new number a division, fitted on earlier events only. The bar, set
before the first run: a log score gain clear of zero, and winners picked no worse.

| over the live model | log score | winner (lower is better) | fitted |
|---|---|---|---|
| MPO | +0.0131 [+0.0086, +0.0185], 83 of 111 events | -0.024 [-0.063, +0.021] | 0.6 |
| FPO | +0.0033 [+0.0002, +0.0068], 61 of 111 | -0.029 [-0.048, -0.008] | 0.5 |

- **It is the lean.** Fat tails without one gain half as much in MPO, nothing clear in FPO, and pick
  winners worse in both. Refitting the normal's spread gains nothing clear.
- **MPO's is solid, FPO's is thin.** MPO gains in all five seasons (clear of zero in three). Before §14 it
  was +0.0083 with every miss past four spreads bad thrown out, against +0.0139. FPO's interval only just clears zero, and 2023 is slightly negative.
- **It is not only weak players.** MPO's 1030+ lean nearly as much as the rest (+0.39 and +0.44).
- **Longshots' odds are too high.** Players given under 1% by the live model won 10 MPO events against
  18.2 expected (skewed: 11.1), and 1 FPO event against 6.4 (4.1). MPO's favourite goes from 22.8% to
  27.8% and won 26.1%; FPO's from 30.0% to 33.1%, and won 37.8%. In MPO
  live odds of 10% or more won 39 against 32.8 live and 39.8 skewed.
- **Seasons do not care.** The five season replays of section 2 of LAB_SEASON, normal / skewed: 80%
  ranges cover 81% / 79% MPO and 83% / 82% FPO, cut loss 115.0 / 116.0 and 60.0 / 59.7. So a change
  for event odds and Win Cup, not Cup odds. (Run before
  §14; the season level stays normal.) With it live, LAB_SEASON's shipped rows say the same: 82% MPO and 79% FPO,
  cut loss 120.6 and 59.3, against 83%, 79%, 120.1 and 59.8 on the model of 2026-12-28.

**Caveats.** The lean was seen on these same events before the study was written, so 2027 is the real
test. The archive has only players who finished the common rounds; withdrawals would lean it further.
Four-round MPO events are also under-spread (misses 1.06 spreads, three-round 0.95), which this does
not fix. The biggest miss is no bad week: Nick Robertson, +87 on the field at 2026 Worlds, probably
penalty scores.

**What it covers.** Singles events and the Cup, before they start and over what each player has left once
they have, in the forecast, both projections, odds-only events and the browser's what-ifs (`sim.js`, held to
the full simulation in `tests/js`). Doubles, paired up or not, and the play-in stay normal.

**In progress (2026-12-30): passes too, and built the same way.** `python -m dgpt.lab.livetails`;
[LAB_LIVETAILS.md](LAB_LIVETAILS.md). An event skewed until it starts and normal once it has
would see its favourite drop about 6 points at the first tee in MPO and 2.5 in FPO (medians), which is how this was first built. A replay of 216
event-divisions (2022-26, real tee times) grades the same amount on whatever a player has left, which
removes the step. The bar, set before the first run: a score gain clear of zero, and winners no worse
before the last round or in it.

| over the live model, in progress | score | winner (lower is better) |
|---|---|---|
| MPO | +0.0232 [+0.0203, +0.0262] | -0.0254 [-0.0385, -0.0112], 2.0% |
| FPO | +0.0094 [+0.0060, +0.0129] | -0.0111 [-0.0204, -0.0009], 1.1% |

- **Holes left lean as much as events or more:** a separate fit wants 0.7 in both, more as holes run out. Growing
  the amount as independent rounds would does no better on scores. Keep the one number.
- **Most of the winner gain is §13's,** now built too, for MPO. The live spread is too wide late on, and narrowing it alone picks MPO
  winners as well as the lean does (-0.0265). With the spread right on both sides, the lean still improves
  scores (+0.0217 MPO, +0.0082 FPO) but not winners (-0.006 and +0.008, neither clear of zero).
- **Checks, run after:** at the shipped 0.6 / 0.5 winners improve 0.0199 / 0.0060, both clear of zero; scores
  still gain without misses past three spreads; and on replays drawn from the live normal the lean loses.
- **By the last few holes** it changes nothing for winners. By season, MPO winners improve clearly in
  2022, 2024 and 2025; 2026 is level (+0.005 [-0.027, +0.041]).

**Not graded:** doubles, the Cup's starting strokes, and the lean together with `lies` or `form`. Switching it
mid-event would move that event's odds, so do it between events.

**What switching both on moved,** on the 2027 forecast of 2026-12-30 (20,000 seasons, before / after): Win Cup,
Gannon Buhr 46.6% / 52.1%, Eveliina Salonen 23.7% / 25.3%, and everyone under 1% together 16.1% / 11.6% MPO and
6.6% / 5.2% FPO. No. 1 seeds move by 0.8 points at most, Cup chances by 1.7. It takes no longer to run.

## 16. Every part beside the others (2026-12-30)

**Status:** studied; trimmed by the owner's rule in §17. The numbers here are the study as first run, with
throws for 2025 and 2026 only; the report is since rerun. The owner's question: with this much added, is anything
counted twice or fitted to noise? [LAB_FACTORS.md](LAB_FACTORS.md), `python -m dgpt.lab.factors`: every number refitted
from nothing without the season it is graded on, each part alone and last in, beside 200 random traits put
through the same fit.

- **Not overfitted as a whole.** What the full model gains over a bare one (rating, one stroke value, one spread) on
  seasons it never saw is 95% of what it gains on the ones it was fitted on in MPO and 92% in FPO. Fitted only on
  earlier seasons, 95% and 82%.
- **Score accuracy is where the gain is.** +0.048 a player at the event in MPO and +0.050 in FPO; 2.3 and 4.8
  points more of the variance explained months ahead.
- **Cup odds are better, and mostly not from the ratings.** The log loss of making the points cut falls 17% MPO and 32% FPO
  from 2026's model. Over half of what the full model gains over the bare one is the season-long share (graded at its
  shipped value, which has seen every season). Absences add 5 and 15 on top, from the end of the season before.
  Players leaving for good adds nothing that shows.
- **Event winners are not picked measurably better.** The change from 2026's model is +0.033 [-0.053, +0.120] MPO and
  +0.013 [-0.081, +0.099] FPO: 114 winners a division cannot show a gain this size, or rule one out. The MPO
  odds are better matched to what happened: favorites were expected to win 32.2 and won 31, where 2026's model had
  26.5 against 29. FPO's favorites won more than any version expected (42.5 against 37.7).
- **Winning the Cup cannot be graded** (five a division). What moves it most is what to be careful of: on the
  2027 forecast, taking out the spread by rating costs Gannon Buhr 9 points of 52, the skew 6, age 5.
- **Dead weight.** Last in, these do no better than a random trait. Both divisions: long game against putting, and the
  par-4 record. MPO: the PDGA number (age has it). FPO: age (the PDGA number has it), the premium (the lag and the
  number have it), the trend, and the untested rating (the course and the number have it).
- **A trimmed model does as well.** Parts chosen without the season being graded: MPO -0.0004 and 0.0000 for the
  full model over it; FPO -0.0001 at the event and -0.0028 [-0.0044, -0.0012] months ahead, so trimmed is a little
  better. The same parts were chosen every time but for course difficulty and the stroke in MPO and the premium in
  FPO. On the 2027 forecast trimming moves MPO Cup chances by 2 points at most and FPO's by 5, Salonen's Win Cup
  from 24% to 22%.

The spread by rating is the one part with a mark against it: it gains clearly on scores in both divisions and slightly
hurts MPO's Cup cut (-2.5 [-5.6, -0.4]), one interval in some thirty, so watched rather than changed.

## 17. Two parts out, and what a retest needs (2026-12-30)

**Status:** live for 2027 (owner's call). The rule: **both divisions run the same parts, each at its own weights, and
a part goes only when it adds nothing in either.** §16's per-division trims are not made.

- **Out:** the long game against putting (`style`) and the par-4 record (`par4`). The other weights hardly move when
  refitted without them (no more than 0.02).
- **Checked on a third season first.** `style` had been judged on throws from 2025 and 2026. PDGA Live still serves
  2024's, now in the archive; with them it is no better: alone, at or below zero at every distance in both divisions
  (LAB_SIGNALS.md); last in beside the rest, -0.0001 MPO and -0.0006 FPO, and the par-4 record -0.0002 and -0.0001
  (LAB_FACTORS.md). Nothing is served for 2022 or 2023.
- **Nothing else qualifies.** Each of the ten that stay adds something in at least one division.
- **What moved** on the 2027 forecast: MPO next to nothing (Gannon Buhr 52% to win the Cup before and after). FPO
  Cup chances by 3 points at most, Eveliina Salonen's Win Cup from 25% to 22%.
- **Not one structure yet:** the narrower live spread (§13) is MPO only. FPO missed its bar on winners.

**The retest.** `signals.RETIRED` are still measured and graded whenever `python -m dgpt.lab.signals` or
`python -m dgpt.lab.factors` runs, the second ending in the rule applied to every part, in or out. What that needs, and
who keeps it:

- cards, layouts, at-event ratings: the refresh (`archive.record`), as before;
- throws: collected by hand until now, so 2027 would have had none. The daily workflow reads the new events' after
  the publish, four event-divisions a day;
- ages: files kept by hand, all tracked;
- `python -m dgpt.archive --check`, last in the daily run, is red when an event over two weeks old is missing any of the
  first two. All of 2024 to 2026 passes.

## 18. Home-field advantage (2026-12-30)

**Status:** studied, not added. [LAB_HOME.md](LAB_HOME.md), `python -m dgpt.lab.home`. The owner's question: the big
factor other sports models have and this one does not. The measures and the bar were written down before the first look.

- **Playing better: probably real in MPO, small, and no help to the forecast.** The same player scores 0.50 strokes a
  round better (-0.50 [-0.84, -0.12]) within 100 miles of home than elsewhere: about 3 rating points. More than dealt-out
  homes give (-0.33 to +0.19), and there in four seasons of five. For US players at US events alone it is 0.44, just short
  of clear of zero.
  FPO points the same way and shows nothing (-0.20 [-0.92, +0.46], from 342 starts near home).
- **Why it does not help.** One start in ten is near home, and the forecast's gain is -0.0001 MPO and -0.0003 FPO against a
  bar of 0.0005. Against the field, players near home are only 0.22 better (-0.22 [-0.51, +0.11]): some are locals
  in for one week, a little worse than their rating. Taking the player's own average distance off first, which is what the same-player
  number asks for, does no better (0.0000 and -0.0003; tried once, not in the report).
- **Its neighbors** fail too: miles, own state, another continent, hours of clock, rounds played on the course, record on
  the course. Rounds on the course comes closest in MPO (+0.0008 [-0.0000, +0.0018]) but goes
  away within a player: people who have been before are better players than their rating, wherever they play.
- **Turning up: clear, in both divisions, every season.** Tour regulars play 17-29% more of the events within 250 miles of
  home than their own rate says, and 15-22% fewer beyond 2,000. Over that rate and the event's draw, distance takes 2% off
  the log loss of who plays (MPO 0.0101 [0.0030, 0.0178], FPO 0.0123 [0.0008, 0.0254], seasons left out). The
  forecast knows a player's rate and which side of the ocean they are from, not how far they live. Once
  an event's list is out it would do nothing.
- **Worth having? No: it says which events, not how many points.** Each season of 2023-26 forecast from the end of the
  one before, distance in at a weight fitted on the other seasons. Who plays each event is guessed better in all eight
  season-divisions. The owner's bar was final points, and those are no closer: for players
  forecast 100 points or more, the average miss changes by -0.01% in MPO [-0.24%, +0.20%] and +0.20% in FPO [-0.06%, +0.47%].
  The Cup cut is no better either, a hair worse in both. A player who skips the far swing plays more of the near one, and the total comes out the same.
- **The owner's hunch, that contenders go further afield, holds in both divisions:** the pull of distance eases by 0.13 of its 0.80
  for every 10 rating points above 1010 [0.03, 0.22], and in FPO by 0.09 of its 0.63 for every 10 above 935 [0.02, 0.14]. Letting it
  ease with rating does not rescue final points: -0.10% [-0.28%, +0.07%] and +0.12% [-0.10%, +0.34%].
- **On the 2027 forecast** it moves chances of making the Cup by 0.4 points MPO and 0.5 FPO on average, where a second seed moves
  them 0.3, and by 2.2 at most (Joel Freeman, Mason Ford, Lisa Fajkus down, Simon Lizotte up 2.0). Win Cup odds do not move. (This
  bullet, the one above and the final-points intervals are from one-off scripts; the rest is in the report.)
- **One reason to look again:** hometowns are today's, so they fit 2026 best, and 2026 is MPO's best season for it (final points 0.3% closer). FPO's
  2026 is not (0.3% further off).
- **Caveats.** PDGA shows today's hometown on every past event, so anyone who has moved is misplaced: the effects are more
  likely too small than too big. One player-event in twenty has no home on the map. Hometowns stay out of the
  repo, which is public, and some of them are children's.

## 19. Events cut short (2026-12-31)

**Status:** studied, not added. [LAB_SHORTENED.md](LAB_SHORTENED.md), `python -m dgpt.lab.shortened`. The owner's hunch: a
storm takes a round from an event most seasons, and those events get unlikelier winners (Colten Montgomery, Waco 2020).
The forecast plays every future event at full length. Bars were written before the first grade, after the list of events and winners had been seen.

- **Most seasons: yes.** Seven of the ten since 2017. MPO 9 of 195 events, FPO 5 of 194; about one a season in MPO and one every
  other in FPO at 2027's length. 2017 to 2021 come from PDGA results pages (`data/event_lengths.csv`); what was cut
  is `data/shortened_events.csv`, by hand. Waco 2020 was cut by COVID, not weather, so it is a short event but not in the rate.
- **MPO more than FPO, probably.** FPO tees off about four hours earlier in every season on file (2022-26), and five events were cut for MPO alone
  against one for FPO alone (Des Moines 2021). p = 0.22, so not shown. The two rates are pulled together.
- **Unlikelier winners: yes, by about what the model already says.** Stop every full event a round early and
  the MPO leader is 1.8 rating points weaker than the eventual winner [0.3, 3.3], FPO's 1.2 [-0.4, 2.8]. Favorites lead 4 points less often than they go on to win;
  given the shorter length the model takes 6 off them. Short events are no wilder than that: misses are 0.94 of the usual size MPO and 0.92 FPO.
- **The winners themselves are mixed.** Montgomery was 39th on the odds sheet, 0.1% even over two rounds, and Kansas City 2026's winner 23rd at 0.5%. But the favorite, alone or
  tied, won five of MPO's nine (2.3 expected). That is luck too.
- **Worth having? Not before an event.** A 4% chance of one round less takes 0.2 points off a favorite. The gain in winner
  log loss is -0.0014 [-0.0042, +0.0010] MPO and -0.0001 [-0.0019, +0.0015] FPO, and even a chance that is exactly right would need some 70,000 events to show.
- **2027 moves by less than 0.25 points** for anybody's Win Cup or No. 1, against a bar of 0.5, and that is mostly simulation
  noise. Take a round off *every* event and the Cup, and Gannon Buhr goes from 52% to 47%; at the real rate that is 0.2 points, and 0.1 off No. 1.
- **In play, FPO's gain is clear and is not about cuts.** A chance that the last round is lost helps the leader, and improves FPO's
  winner log loss (-0.0086 [-0.0132, -0.0042]). Nearly all of it is there on events that *did* play the last round, where the chance can only have been wrong. Leaders there won more
  often than their odds, 70% against 59%, mostly in 2017-21 (88% against 66%), which are forecast by rating alone; 2022-26 is 61% against 56%, not clear of zero (one-off split).
  No last round has been wholly lost since Ledgestone 2021, and the leader's odds would move 0.7 points MPO and 0.35 FPO. Not added.
- **What does matter is already there.** `live_api.event_rounds` reads PDGA's round plan, so when a round is called off and the plan changes, so does the
  forecast. That took 2 to 11 points off the favorite in the 14 events here, all of it from knowing.
- **Next time:** add a row to `data/shortened_events.csv` when one is cut (the report names archived events that look cut and are not listed) and rerun. The rate would have
  to be several times higher to matter.

## 20. Disc sponsors (2027-01-02)

**Status:** studied, not added. [LAB_SPONSOR.md](LAB_SPONSOR.md), `python -m dgpt.lab.sponsor`. The owner's two questions: does a
new sponsor cost strokes until the discs are familiar, and, less likely, do some brands' players do better? The measures were
written before the first look. Sponsors are `data/sponsors.csv`: 256 players, and where two sources cover a player's season they
agree 349 times in 350.

- **Switching: no cost to be seen.** 60 switches MPO, 30 FPO. In the first five starts a player scores -0.09 strokes a round
  against their own other events in MPO [-0.58, +0.35] and +0.05 in FPO [-0.76, +0.89]. Starts six to ten look worse in both (+0.3), no
  clearer of zero, and inside what switches dealt at random give. Leaving out mixed bags brings none of it clear of zero.
- **Nor by another road.** Misses are no bigger in the first five starts, and a year on the official rating has moved as far as
  anybody else's (-0.2 points MPO, -1.8 FPO, neither clear of zero). No measure improves the forecast.
- **What it can't rule out.** About a third of a stroke a round in MPO, and most of a stroke in FPO. Nearly every switch is made in
  the winter and a player's first start in the archive is in late February or after, so a cost paid in January would not show.
- **Brands: no.** They sit 0.07 strokes a round apart in MPO and 0.10 in FPO, closer than brands dealt at random to the same players
  (0.09 and 0.13), and a brand ahead one season is not ahead the next. Latitude 64 in FPO is clear of zero by itself (-0.21), on seven
  players, one of 18 brands looked at. This is play beyond the rating: brands do sign better players, which the rating already says.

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
