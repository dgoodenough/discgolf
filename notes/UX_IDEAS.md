# UX ideas — a feedback round on the site

Companion to [MODEL_IDEAS.md](MODEL_IDEAS.md) (model levers) and
[HARDENING.md](HARDENING.md) (pipeline engineering). This one is the **read
side**: the site, the phone, the story. Nothing here is scheduled; it's a
capture of what four different readers noticed, and the short list they
argued their way to at the end.

Method: a moderated conversation between four personas, each given the live
site, the repo, and the published MPO bundle. Numbers quoted below are
measured against `origin/site` as of 2026-09-04 19:57Z, three events left
in the season.

**Status.** Recommendations 1–5, 7, 9, 10 and the URL half of 6, the two
unanimous cheap items, the two answered open questions and Q5's acronym
treatment are implemented — see [The short list](#the-short-list) for what
shipped and what is still open. Recommendation 8 and the per-player social
card from 6 are held.

**The room**

- **Reese** — touring MPO pro, third season, rated ~1012, currently living on
  the auto-bid bubble. Reads the site on a phone in a rental car.
- **Nadia** — product designer, data-dense interfaces (trading, logistics).
  Has never watched a round of disc golf.
- **Kwame** — mathematician (stochastic processes). Also has never watched a
  round of disc golf. Read `simulate.py` before reading the site.
- **Trav** — the fan. Watches every Jomez and GK post, runs a 12-person
  fantasy league, has opinions about the 2026 points structure.

---

## 1. First contact, on a phone

**Trav:** I love this. I've been arguing with my league about whether Reese
makes the Cup for a month and this just... answers it. The header line —
"24 of 32 spots effectively locked, 45 still in contention" — that's the
whole season in one sentence. That should be a graphic people can post.

**Nadia:** Agreed on the header. Then I turned my phone to portrait and the
site quietly deleted its best feature. At 560px the responsive tiers strip
everything past `Cup` and `Win Cup` — which means the **finish distribution
and starting-strokes sparklines are gone on every phone.** The signature
visual, the thing that separates this from a standings page, only exists on
desktop.

**Reese:** I never knew those existed. I've only ever seen this on my phone.

**Nadia:** That's the finding. And it gets worse: every explanation on this
site is a hover. The column headers carry `title=` attributes with genuinely
good copy — "P(earns a Cup spot via a top-4 MVP Open finish, outside the
standings cut)" — and on touch, `title` never fires. So the phone reader gets
a column labeled **MVP Bid** with no way, ever, to find out what it means.
Same for the five panels in "What's left": the cloud, the cutline ticks, the
leverage grid, the race chart all say "hover for the exact odds." On a phone
that's an instruction you cannot follow.

**Kwame:** I'll add the version of that complaint from someone who does read
it on a laptop: the tooltips are where the model lives. `title` text is
carrying the actual definitions — what counts, what the caps are, what the
seed ladder does. That's load-bearing documentation hidden behind a mouse.

**Trav:** Also — MPO, FPO, GMC, MVP, DGPT, NT. I know all of them. Nadia and
Kwame didn't know any.

**Nadia:** I guessed MVP was a most-valuable-player award. It's a disc
company.

**Kwame:** I assumed GMC was a truck.

---

## 2. Finding one player

**Reese:** Here's my actual use, every time: I want *my row*. On my phone I
scroll. And scroll. How many players are in this table?

**Nadia:** 560 rendered rows, out of 690 in the bundle. And 45 of those 560
are in contention for anything.

**Reese:** So I scroll past 500 people to find out whether I should book
Idlewild. There's no search box.

**Nadia:** There's no search box, no filter, no jump-to-me, no "contenders
only" toggle. The `Auto / All columns / Advanced` segmented control is the
only tool over the table, and all three of those options make the table
*wider*, not shorter. On mobile the wide mode is the one that helps least.

**Trav:** I want to compare two players side by side. My whole league is
"Reese vs. the 28th spot." Right now I open the row, read it, close it, open
another row, and hold the first one in my head.

**Reese:** There's a permalink though — someone sent me `#mpo-75412` once and
it opened straight to my row, expanded. That was great.

**Nadia:** That's the one deep link that exists, and it's a good one. But the
view and the division and the sort aren't in the URL. So you cannot share
"look at the Event odds tab," or "the FPO cutline panel," or "sorted by Win
Cup." Trav's league is going to paste screenshots forever because the app
can't address its own states.

**Trav:** I paste screenshots forever.

**Nadia:** And the social card is a single static `card.png` for every link.
A player permalink deserves a generated card — name, rank, Cup odds, the
sparkline. That's the single highest-leverage growth change on the list and
it's a build-step change, not a design change.

---

## 3. Kwame reads the model

**Kwame:** I want to say first that the honesty here is unusual. There's a
`predictions/` directory that snapshots every forecast so it can be graded,
a validator that diffs against StatMando and fails CI on drift, and a
calibration module that refit against 6,667 player-rounds. Most sports
models publish a number and no scorecard. This one built the scorecard
first.

**Trav:** So what's wrong with it?

**Kwame:** Nothing *wrong*. Three things I'd want visible, and one I'd want
answered.

Visible, first: **the scorecard is not on the site.** `python -m
dgpt.evaluate` grades Brier and calibration at season's end, locally. A
reader has no way to see whether the model has been any good. Ship a
calibration page — a reliability curve, the running Brier score against a
naive baseline, "when this site said 40%, it happened 38% of the time." That
is what converts a stranger into a believer, and right now it exists only as
a command in a README.

Second: **the noise term is a single constant.** `ROUND_SD = 4.2`, applied
identically to a 1050-rated player and a 950-rated one. MODEL_IDEAS.md
already logs the hunch that variance falls with rating and has measured it —
about 0.8 strokes across the rating range, monotone in MPO — so I'm not
raising anything new. I'm raising it as a *reader-facing* issue: the tails
are where a forecast like this earns its keep, and the site presents win
probabilities to three significant figures on top of a variance assumption
the repo itself considers provisional. Say that out loud on the page.

**Nadia:** You want an uncertainty disclosure in the UI.

**Kwame:** I want the leverage grid's note — "figures carry about a point of
Monte Carlo noise" — to be the house style everywhere, not one panel's
footnote. `>99.9%` and `<0.1%` are already handled beautifully. It's the
middle of the range that oversells.

Third: **the linear rating-to-strokes map.** Six rating points per stroke in
MPO, 7.3 in FPO, one slope for everyone. Fine as a first model, and the fit
is honest. But a reader who sees "Rating" as a column and a win probability
in the next column will infer a precision the linear fit doesn't have.

And the question I actually can't answer from the outside: the what-if
toggles replay a single player against **25,000 frozen per-simulation
cutlines** in under 100ms, which is a lovely trick. But a frozen cutline is
the cutline *from the world where that player did what the model expected.*
If Reese wins Idlewild, she takes points that would otherwise have gone to
whoever the cutline is made of. How large is that error? The repo should
know — it's a comparison against a full re-sim for a handful of players —
and the answer belongs in a footnote either way.

**Reese:** If I win Idlewild the guy at 28 doesn't win Idlewild, yeah.

**Kwame:** That's exactly the term. It's probably small at the bubble and
largest for a favorite. But "probably" is doing work there.

---

## 4. Trav wants a story

**Trav:** Can I do wishes now?

**Nadia:** Please.

**Trav:** The **Event odds** tab is the best thing on the site and it's the
third tab. During a round that chart is the show — you can see who led it and
lost it. Two things it needs. One: I want it to be the *default* tab while an
event is live. Two: the biggest hole of the tournament. You have win
probability on a holes-played axis, so you already have the deltas — tell me
"Hole 14, Reese went from 22% to 61%." Baseball has had win probability added
for twenty years and disc golf has nothing like it. That's a leaderboard I
would check every night: **biggest single-hole swings of the season.**

**Kwame:** That's a defensible statistic and it's free — it's a diff over a
series you already store.

**Trav:** Next: notify me. If someone's Cup odds move 15 points during a
round I want my phone to buzz. You're already recomputing every five minutes
during play.

**Nadia:** That's a real product decision, not a small one — push means
service workers, subscriptions, a sender. There's a cheap intermediate:
publish a JSON feed and an RSS feed of movers. Anyone who wants a buzz can
wire it up themselves, and it costs you a file in the build.

**Trav:** I'd take that. Last one: FPO. The division toggle is there and it
works, but every headline on the page is written from MPO's numbers by
default, and the FPO bundle is 40% smaller because fewer players have
points. It reads like the B side. Whatever you do, do it for both, and
consider whether the default should be "whichever division has an event on
right now."

**Reese:** Seconded, and not just on principle — the FPO bubble is usually
the more interesting race because the field is smaller.

---

## 5. Reese wants a decision

**Reese:** Everything on this site tells me what will happen. Nothing tells
me what to do. Those are different products.

**Nadia:** Say more.

**Reese:** The leverage grid is the closest — swing in auto-bid odds per
event, per player. That's genuinely the most useful number on the site for
me and it's buried in the fifth panel of the second tab, in a grid I can't
read on a phone because it needs a hover. Turn that around. Put it in my
row: "Idlewild is worth ±19 points of auto-bid odds to you. GMC is worth ±4.
If you can only afford one flight, take Idlewild."

**Trav:** That's a caddie.

**Reese:** That's a caddie. And go one further — instead of me toggling
events to see what happens, solve it backwards. **"What's the cheapest path
to 90%?"** Tell me: top 10 at Idlewild and you're at 88%; top 5 and you're
in. Right now I have to hunt for that by flipping checkboxes.

**Kwame:** You want the inverse problem. Given a target probability, find the
minimum-effort set of finishes that reaches it. That's a real optimization
but a small one at this scale — you have the machinery already, it's a search
over the replay you can already do in 100ms.

**Reese:** Two more from the road. One: I'm at events with no signal, in
fields, in the woods. If the page loaded once this morning I want it to load
again in the parking lot. Right now every page load appends a cache-busting
query string, so it re-downloads the entire 1.07 MB bundle every single time
and shows nothing at all when the bars are gone.

**Nadia:** That one's a genuine tension, not an oversight — the comment in
`app.js` explains it. GitHub Pages caches the JSON at the edge for ten
minutes, so without the buster the site could show data ten minutes older
than what it just published. The fix isn't to drop the buster, it's to stop
paying for it with the whole payload: cache the last good bundle in a service
worker, render it instantly with a "showing 08:41, reconnecting" banner, and
swap when the fresh fetch lands. Stale-while-revalidate. You get both.

**Reese:** Two: on a bad connection, 1.07 MB.

**Nadia:** And most of it isn't what you're looking at. 150 KB of that file
is a 25,000-entry cutline array that only the what-if replay and one panel
use. Another 169 KB is per-player finish and seed distributions for all 690
players, when maybe 70 rows ever get expanded. Split the bundle: a light
table payload for first paint, the heavy tail fetched when someone opens a
row or the "What's left" tab. First paint could be well under 200 KB.

---

## 6. Where they disagreed

Worth recording, because these are the calls the site's author has to make,
not consensus items.

**Density.** Nadia wanted mobile to become cards — one player, one card,
stacked. Reese and Trav both refused: they want a table, because a table lets
you compare down a column, and comparing is the point. Kwame sided with the
table. Nadia's fallback — the one all four accepted — is **a table with a
sticky first column and horizontal scroll on the data columns**, so `Player`
stays put while you swipe through `Cup / Win Cup / Auto Bid / MVP Bid`.
Nothing gets deleted at 375px; it moves sideways instead. This replaces the
current tier-hiding approach on phones.

**How many rows.** Reese wanted contenders only. Trav wanted all 690 —
"finding an unrated nobody at 0.2% is half the fun." Compromise: default to
the contenders (`p_champ >= 0.1%` or in a live field — 122 rows today), with
a "show all 560" at the bottom, plus search. Search resolves it either way.

**Light mode.** Kwame asked for it (reads on a bright porch). Nadia noted
`tokens.css` already ships a `.ledger-light` newsprint variant, fully
defined, and *nothing in the app ever applies it* — no toggle, no
`prefers-color-scheme` query. So this is a two-line change to expose a
variant that already exists and is already styled. Trav said dark is the
brand. Recommendation: respect `prefers-color-scheme`, add a toggle,
remember the choice.

**Precision.** Kwame wanted fewer significant figures on mid-range
probabilities. Trav wanted more decimals, not fewer, because his league
argues about tenths. Unresolved; leaning Kwame with a hover for the exact
value, since the point of a forecast is not to be quoted to a tenth.

---

## 7. Blue sky — the ideas nobody costed

Kept deliberately unfiltered.

- **Seed ladder as a tee-off graphic.** Starting strokes are the most novel
  thing in this whole forecast and they're currently a bar chart. Draw the
  actual ladder: eight rungs from −7 to E, players sitting on the rung
  they're projected to tee off from, sliding as the season moves.
- **Read it to me.** A "top 10, spoken" mode for the drive between events.
  The copy on this site is already written in sentences; it would narrate
  well.
- **Pick'em against the model.** Let a reader lock in their own Cup field of
  32 before the playoffs and grade them against the model's Brier score at
  season's end. The grading harness already exists.
- **Rivalry pages.** `#mpo-75412-vs-98283` — two players, both distributions
  overlaid, "who finishes ahead" as one number, head-to-head over the season.
- **Time machine.** `predictions/history_{div}.csv` already holds every
  snapshot. A date slider over the season — "what did the model think in
  June?" — is a read-side feature over data that's already written, and it's
  the single best answer to "why should I trust this."
- **A public API.** `data/*.json` is already static and public; documenting
  it as an API with a stable schema costs a page and invites other people to
  build things. Fantasy tools, bots, overlays.
- **Course fit.** The model is rating-only. Wooded vs. open is the loudest
  disc golf argument there is; even a crude per-course variance multiplier
  would be a story ("Idlewild rewards the field, not the favorites").
- **Broadcast overlay mode.** A URL that renders one giant win-probability
  chart on a dark background, nothing else — for anyone doing a watch-along
  stream.
- **"Why did this move?" per player.** The movers panel answers it for the
  top movers. Put a one-sentence generated version in every expanded row:
  "up 6 points this week: +11 rating, and Nybo entered GMC."

---

## The short list

Ten recommendations. Ordered by (value ÷ effort) as the room saw it, with
the surface each one affects.

| # | Recommendation | Surface | Status | Why it's high on the list |
|---|---|---|---|---|
| 1 | **Make every tooltip touch-accessible.** Tap-to-reveal on sparklines, charts, and column headers; convert `title=` header copy into a tappable glossary sheet. | mobile | **shipped** | The site's documentation is currently invisible to every phone reader. Nothing else on this list changes as many readers' experience. |
| 2 | **Add a search / jump-to-player box, and default the table to contenders** with "show all" beneath it. | both | **shipped** | 560 rendered rows for a 45-player race; the pro's primary use case is "find my row." |
| 3 | **Stop deleting the sparklines on phones.** Replace tier-hiding with a sticky `Player` column and horizontally scrollable data columns. | mobile | **shipped** | The signature visual is absent at exactly the width most people read at. |
| 4 | **Split the bundle.** Light table payload for first paint; cutline array (150 KB) and per-player distributions (169 KB) fetched on demand. | both | **shipped** 2026-12-08 | 1.07 MB → under ~200 KB for first paint, on tour-site connections. |
| 5 | **Service-worker cache with stale-while-revalidate**, and a visible "showing 08:41, reconnecting" state. | mobile | **shipped** 2026-12-08 | Keeps both properties: no edge-stale data, and a site that works in a parking lot. |
| 6 | **Put the whole app state in the URL** — view, division, sort — and generate a per-player social card at build time. | web | **URL state shipped** 2026-12-08; social card held | Makes the app shareable and quotable; the permalink already proves the pattern works. |
| 7 | **Ship the scorecard.** A public calibration page: reliability curve, running Brier vs. a naive baseline, "when we said 40%." | web | **shipped** | The strongest trust asset in the repo is currently a local command. |
| 8 | **Surface leverage in the player row** — "Idlewild is worth ±19 pts of auto-bid odds to you" — instead of only in a hover-only grid on tab two. | both | held | Turns a forecast into a decision, which is what the pro actually needs. |
| 9 | **Default to the live tab during play**, and add biggest-hole win-probability swings (per event, and a season leaderboard). | both | **shipped** | Free from a series already stored; the most postable statistic on the site. |
| 10 | **Light mode.** Honor `prefers-color-scheme`, add a toggle, persist it. | both | **shipped** | `.ledger-light` is already written and styled in `tokens.css` and never applied. |

Plus two that are cheap and were unanimous: **make row expansion keyboard
accessible** (`tabindex`, `role="button"`, `aria-expanded` — the SVGs already
carry `role="img"` and good `aria-label`s, so the table is the gap), and
**publish a movers JSON/RSS feed** so notifications can be built by anyone
who wants them.

## The open questions — answered

Answered by the author on 2026-09-04. Q1, Q2 and Q5 are implemented; Q3 and
Q4 stay open.

**Q1. How wrong is the frozen cutline?** — *"I intended the what-if to be as
lightweight as possible. If it doesn't add render time, I want it to be more
correct; if it adds render time, I'm OK fudging the numbers."*

Measured, then implemented, because it turned out to be free. Three findings:

1. The **self-exclusion** half of the question was already handled: the bundle
   ships two cutline arrays (the cut-th and (cut+1)-th season totals) and the
   replay weights them by `p_cut`. That weight is also correct as-is — it is
   the probability the player held a top-`cut` place in the *base* simulation,
   which the what-if toggles do not change.
2. The weighting was applied in the wrong place. It blended the two thresholds
   and tested the total against the blend; an indicator is not linear, so a
   season total landing between the two cutlines counted as a certain miss
   rather than a partial one — and that band is where bubble players live. It
   now counts against each cutline and weights the two counts, which is the
   expectation the blend was reaching for. **Cost: none** — 50.6ms against the
   old 52.0ms over 25,000 sims, since it trades a multiply-add for a compare.
   Measured over 18 bubble players, 7 runs each: mean difference **+0.07pp**
   against a **0.51pp** run-to-run noise floor, i.e. invisible today, because a
   player's remaining-season spread is hundreds of points wide while the two
   cutlines differ by ~18 (mean; median 12.8, p90 40.0). It stops being
   invisible in a one-event-left finish, and it cost nothing to be right in
   advance.
3. Stratified resampling was tried as a free variance reduction and
   **rejected**: run-to-run sd 0.60pp stratified against 0.62pp random, i.e. no
   improvement, so the added complexity buys nothing. The noise is not coming
   from the resampling.

What remains genuinely approximate, and is now stated in the code and the
changelog: the **zero-sum** term. A player who wins takes points that would
have gone to the players the cutline is made of. Correcting that needs a
re-simulation of the field, which a row expander cannot do in 100ms.

**Q2. Should mid-range probabilities be quoted to a tenth of a percent?** —
*agreed with the mathematician wholeheartedly.* Implemented. Above 10% the
display is a whole percent; below 10% a tenth stays, because there 2.1% vs
2.9% is a 40% relative difference rather than a rounding artifact. The
`>99.9%` / `<0.1%` / exact-`100%` handling is untouched. The unrounded figures
did not go away — they are the first line of any expanded row, to two
decimals. The what-if swing readout moved to whole percents too and now
reports "no move" below 1pp, since it carries ~0.5pp of noise.

**Q3. Is FPO a first-class division or a toggle?** — **open.** No answer yet.

**Q4. On a phone, is this for the fan or the pro?** — **open.** No answer yet.
Worth noting the two hold up rec 2 and rec 8 between them.

**Q5. Glossary, or inline first-use expansion?** — both, implemented
2026-12-08. The column guide shipped with rec 1 stays the one glossary
(MPO/FPO/DGPT/GMC/MVP Open/PDGA); inline first-use expansion now covers the
rest — see [What shipped, 2026-12-08](#what-shipped-2026-12-08).

---

## What shipped, 2026-09-04

**Recommendation 1 — every readout works without a mouse.**

- One `probe()` helper replaces five ad-hoc `mousemove` blocks (row
  sparklines, possibility cloud, cutline, leverage grid, race chart). A mouse
  hovers as before; a finger presses and drags. `touch-action: pan-y` on the
  probe surfaces is what makes both possible — the browser keeps vertical page
  scrolling and hands over the horizontal drags, which is the axis every chart
  here reads along.
- `tipAttrs()` gives 38 inline `title` sites a `data-tip` alongside, so every
  explanation is tappable. The `title` stays for hover and assistive tech.
- A **column guide** (`<details>`, so it is keyboard- and screen-reader-
  operable with no script) renders every column definition from
  `forecastCols` itself, plus a names block. No second copy of the copy.
- The floating tip is now viewport-clamped (it used to run off the right edge)
  and wraps (`pre-line`), since it now carries full sentences.
- Panels that said "hover any cell" now say "tap or hover".

Two bugs found only by driving a real touch browser, both of which would have
made the feature look broken on a phone while passing any static review:

- **Chromium follows every touch tap with compatibility mouse events, ending
  in `mouseleave`.** Taken at face value that dismissed the readout the tap had
  just produced, so no chart could be read on a phone even with the pointer
  handlers in place. `probe` now ignores `mouseleave` when the readout came
  from touch.
- **A tap on an explanation mark also toggled its row.** The delegated
  handler's `stopPropagation` runs on `document`, far too late — the row's own
  listener has already seen the event. The row listener now ignores clicks that
  originate on a link or a `[data-tip]` mark, and `probe` stops clicks on chart
  surfaces.

**The two unanimous cheap items.**

- **Keyboard row expansion.** `tabindex="0"` plus `aria-expanded` on the row —
  which is valid ARIA on `role="row"`, so the table keeps its structure rather
  than being relabelled a button — with Enter/Space handling and a focus ring.
- **Movers feed.** `dgpt/feed.py` writes `docs/data/movers.xml` (RSS 2.0) from
  the movers JSON the app already reads, linked from the site footer. Guids are
  `{div}-{pdga}-{window}-{date}`, so a player's daily item *updates* through a
  tournament instead of notifying every five minutes. 19 tests cover guid
  stability, XML escaping, ordering, and that a missing or corrupt input can
  never fail a publish.

Verified in a real touch browser (Playwright, 390×844 with `hasTouch`), 28
checks: every probe surface reads out on tap, marks toggle, the tip stays in
the viewport, row expansion works from the keyboard and reports its state, the
rounding rule holds in both bands, and desktop hover is unchanged.

**Still to do from this round:** recommendation 8, the social card from 6,
Q3 and Q4.

---

## What shipped, 2026-12-08

Offseason, measured against `origin/site` as of 2026-12-08 00:31Z: the MPO
bundle has 559 rendered rows, 32 of them contenders (the Cup field, all at
100%); FPO 195 and 20.

**Recommendation 2 — find a player; contenders by default.**

- A search box over the table, a real combobox (`role="combobox"`, listbox,
  `aria-activedescendant`): type, arrow, Enter; Escape closes then clears.
  Matches every word typed against the name, accent-folded ("jarvi" finds
  Järvi), or a PDGA number by prefix; word-starts rank above buried matches,
  then standings order. Each hit shows rank, PDGA number and Cup odds. It
  searches the division on screen, and a miss says to try the other one.
- Picking a player does what `#mpo-<pdga>` does — expand the row, centre it —
  and focuses the row, which on a phone also puts the keyboard away.
- The table opens on the contenders: `p_champ >= 0.1%` or in a live field,
  as §6 proposed. A player found by search, or reached by permalink, joins
  that view at their sorted place ("plus 1 you looked up") — a permalink to a
  deep-field player would otherwise have found no row. "Show all N players"
  sits under the table; "Contenders only" clears the looked-up rows.

**Recommendation 3 — nothing is deleted on a phone.**

- The forecast table no longer uses the tiers. Below 940px it sits in its own
  scroll box, a viewport tall, with Player pinned (`position: sticky`) and
  the rest swiping under it, so the starting-strokes sparkline and all four
  bid columns are there at 375px. The box scrolls both ways because a
  horizontal scroller cannot hand its sticky header to the page; this way the
  header sticks inside it. The rank column scrolls away under the name.
- An expanded row pins to the box's left edge and takes the box's width
  (container query units), so a row opened mid-swipe shows its breakdown
  rather than the far end of an empty, table-wide cell.
- Found only by driving a touch browser: a swipe that *starts on a sparkline*
  did not move the table — the probe's `touch-action: pan-y` swallowed it.
  Inside the box the sparklines now take `pan-x pan-y`, the bargain the
  event-odds chart already strikes: drag scrolls, tap reads out.
- The column control is **Standard / Advanced**. "All columns" existed to
  undo the tiers, and with nothing hidden it meant only "wider"; Advanced
  keeps the full-viewport breakout on a desktop. A stale `all` reads as
  Standard. Desktop at 1280px shows the same columns as before.
- The 2027/EuroTour, event-odds and tour-planner tables still drop by tier;
  moving them to the same box is the follow-up.

**Recommendation 10 — light mode.** `.ledger-light` goes on `<html>`, chosen
before first paint by an inline head script (stored choice, else
`prefers-color-scheme`), so there is no dark flash; `js/theme.js` wires a
Dark / Light control on both pages, persists to `localStorage`, and keeps
following the system for anyone who never chose. `color-scheme` turns the
native scrollbars and the search field over too. `tokens.css` is untouched.
Every view was screenshotted in both themes; the one fix needed was the
leverage grid's fill, which used `--pend` (a dark ochre text colour in
newsprint, under a black figure) and now uses `--pend-solid`. The race and
fork-line palettes already had newsprint variants. The "What's left" panels
render nothing in the offseason, so they were reviewed from their CSS, not
seen — worth a look in light mode at the first in-season refresh.

**Q5 — acronyms.** The header spells out DGPT, MPO, FPO and PDGA on every
tab; the table's footnote expands DGPT, names GMC and the MVP Open as the
playoffs, and links to the column guide's names block (opening it) rather
than repeating it. How it works expands DGPT, MPO, FPO and PDGA in its first
paragraph, GMC, MVP Open and USDGC where they first appear, and points at the
column guide for the full list.

Verified with Playwright against the real bundle, desktop 1280 and a 390×844
`hasTouch` phone, each in both themes — 141 checks: no console errors, no
page-level horizontal scroll on any tab, Player and its header pinned after
a real touch swipe (from a number cell and from a sparkline), header sticky in
the box, a sparkline tap still reads out, keyboard search finds the last-placed
MPO player (560th) and expands, centres and focuses his row, pointer search,
FPO search by PDGA number, show all / contenders, Advanced, a cold permalink to
a non-contender, and the theme choice surviving reloads ahead of first paint.

**Recommendation 4 — the bundle is split.** `export.write_bundle` writes each
division three ways: `<div>.core.json` (first paint), `<div>.detail.json`
(cutlines plus every player's finish and starting-strokes distributions,
keyed by PDGA number), and the unchanged whole `<div>.json`, which the
Python readers (movers, feed) and any page still running the previous script
keep using. The core also drops the event name and class repeated on every
banked result — at 358 KB the biggest block in the file, which the review
had not counted — into one `event_names` map the client folds back in.
`tests/test_bundle_split.py` holds that core + detail merge back to the
whole bundle exactly.

First-paint bytes for MPO (raw / gzip, as Pages serves it):

| bundle | whole `mpo.json` | `mpo.core.json` | `mpo.detail.json` |
|---|---|---|---|
| 2026-08-11, in season (from main's history) | 959 KB / 147 KB | **368 KB / 40 KB** | 447 KB / 102 KB |
| 2026-12-08, season over | 1,091 KB / 48 KB | **422 KB / 37 KB** | 477 KB / 8 KB |

FPO in season: 574 KB / 124 KB → 137 KB / 17 KB. The offseason gzip numbers
flatter the whole bundle — with nothing left to simulate, the 25,000 cutlines
are one repeated value — so the in-season row is the one that matters: first
paint drops to ~27% of the transferred bytes and ~38% of the bytes to parse.

The detail is fetched once per bundle, only when something needs it: a row
expanded (the what-if replay), the "What's left" tab, or the sparkline
columns — and those only when visible, so on a phone in Auto columns it is
never fetched at all for the table. One finding the review did not have: the
distributions *are* first-paint data on desktop, where the table draws a
sparkline per row. Those cells paint empty and are drawn in place
(`fillSparks`) when the detail lands a moment later, rather than re-rendering
a table the reader may already be using.

**Recommendation 5 — service worker, stale-while-revalidate.** `docs/sw.js`.
Data is fetched exactly as the page asks, cache-buster included, so the
ten-minute edge cache stays bypassed; the worker only keeps the last good
copy of each file. The page races the network against that copy: if the
network has not answered in 600 ms it paints the copy with "Showing 8:41 PM —
reconnecting…", and swaps the fresh bundle in (open row and scroll kept) when
it lands. A fast connection never sees the copy, so the banner does not flash
on every load. With no connection at all the banner says "Offline", every
tab that has been opened before still works, and the page revalidates on the
`online` event. Code is network-first, not stale-while-revalidate: online the
worker is a pass-through, so a deploy is never one visit late and a page can
never be assembled from an old cached module and a new fetched one.

**Recommendation 6 — app state in the URL** (the social card is still held).
`#fpo/race`, `#mpo?sort=p_cut.asc`, `#mpo-75412?sort=p_cut.asc`; the
original `#mpo-75412` permalink is unchanged. Tab and division changes push
history, so Back and Forward walk them; sorting and opening a row replace it.

Verified in Chromium (Playwright) at 1280×900 and on a 390×844 touch phone,
against both the current bundle and the 2026-08-11 in-season one: 44 checks,
including first paint fetching only the core, the detail fetching on row
expand / "What's left" / "All columns" (and not otherwise on the phone), an
in-season what-if moving on the lazily loaded cutlines, the URL round-trip
through reload, Back and Forward, an offline reload painting the cached copy
with the banner, a throttled network painting the copy first and swapping, a
pre-split bundle (core and detail 404) working unchanged, a detail from a
different refresh being refused for the whole bundle, no console errors, and
no horizontal scroll at phone width on any season view.

---

## What shipped, 2026-12-09

**Recommendation 7 — the scorecard.** A Scorecard tab, per division, built on
`dgpt/evaluate.py`'s own functions and republished every refresh by
`dgpt/scorecard.py` as `docs/data/scorecard.json`.

- **Outcomes are recorded, not rebuilt.** Once a market is decided the
  pipeline writes who it happened for to `predictions/outcomes.json` (tracked)
  and never rewrites it — next season's bundle knows nothing about 2026, and
  the snapshot history alone cannot say who won the Cup. Standings markets
  resolve from the final bundle; the GMC and MVP Open fields are read back
  from the history, where the pipeline pinned `p_gmc`/`p_mvp` to 0/1 the day
  each signup list was final. The 2026 outcomes were recorded from the
  published `site` bundle (no PDGA credentials needed).
- **Only open forecasts are graded.** Through the deciding event's end date
  for the standings markets, and strictly before the field was published for
  the playoff fields. Grading the post-decision snapshots would have scored
  the model on answers it had already been given.
- **The yardstick is the table.** Skill is measured against "if the season
  ended today" — 100% for everyone inside the cut on that day's standings —
  because the base rate (spots ÷ players) is beaten by 76–97% in every
  qualification market by anything with a
  standings column in it. Base rate is still reported, in a note.
- **Sample size is on the page.** The reliability curve pools 76 (MPO) / 70
  (FPO) daily snapshots, so every bin shows forecasts *and* distinct players,
  the 0% and 100% calls are counted separately ("said 0% 39,568 times, none
  happened"), and the Cup-win market says outright that one winner a year is
  one outcome.

2026 headline (Brier skill vs "if the season ended today"; snapshots from
2026-07-04, when recording began):

| market | MPO | FPO |
|---|---|---|
| Powerball Cup field | 33% better | 46% better |
| Automatic Cup bid | 41% better | 81% better |
| GMC field | 57% better | 39% better |
| MVP Open field | 31% better | 30% better |
| Win the Cup | naive was perfect (Buhr, #1 seed, won) | 62% better |

Worth a look from the model side (`notes/MODEL_IDEAS.md`): the curves are not
flat. MPO Cup-field forecasts of 50–80% happened only 27–44% of the time
(about 10 players per band), and FPO's 30–50% bubble calls landed 4–7% while
everything above 60% landed ~100% — over-confident in the middle, under-
confident at the top. Few players per band, so luck explains some of it; the
page says so.

**Recommendation 9 — live play.**

- **Event odds is the default while an event is live** (a points event, or
  an odds-only one the race payload marks live). Only as a default: a
  permalink, a `view=` in the URL, or any tab click already decided, and only
  the first full render may switch. Verified with the Cup's live flag forced
  on in the bundle.
- **Biggest single-hole swings**, as a panel on the Event odds tab with
  *This event* / *Season* views. Computed per player on their *own* holes
  played (`thru` in `data/live_odds.csv`), not off the chart's field-mean x,
  so a swing is the move across exactly one of that player's holes; steps that
  straddle two holes are skipped (~2% at the live cadence) rather than pinned
  on one. The page says what a swing includes: everything that moved the odds
  while they played it, the rest of the field included.
- **Season leaderboard: the capture question, answered.** `live_odds.csv`
  keeps only the newest two events, so a season board cannot be rebuilt from
  it. `dgpt/swings.py` now keeps each event's top ten swings in
  `data/hole_swings.csv` (tracked, ~10 rows per event and division),
  recomputed while the event is still in the live history and kept once it is
  pruned. 2026 was backfilled from the git history of `live_odds.csv`, which
  starts at Worlds' final round (2026-08-29): Idlewild, GMC, MVP Open, the
  USDGC, Throw Pink and the Cup are complete; the first half of the season was
  never recorded and is not on the board.
- **One feed artifact found and handled.** The 2026 Cup MPO feed listed
  players only once they teed off, so its first hour priced the race among the
  early wave alone (Mason Ford "fell" from 61% to 20% on hole 2 without
  playing a shot as the top seeds appeared). Swings now start only once every
  player first seen at thru ≤ 1 has appeared. The race chart itself still
  draws that first hour as recorded.

Verified in Playwright at 1280×900 and 390×844 with touch (40 checks): no
console errors beyond the blocked analytics script, no page-level horizontal
scroll on Forecast, Scorecard or Event odds, reliability and Brier readouts by
hover and by tap, market and division switching, the swings panel in both
views, the movers driver tags and their tips, and the live default with its
three overrides (click, permalink, `?view=`).


## What shipped, 2026-12-19 — the season dropdown and the 2026 archive

The owner's call: switch the live forecast to 2027 now, lose nothing from
2026, and put past seasons behind "a historical tab that drops down and has
years on it".

- **A Season dropdown** leads the header controls: `2027 · live` (default) and
  `2026 · final`. A native `<select>` rather than another segmented control —
  it is the one control that grows every year, and the platform picker is the
  right one on a phone. It switches the whole site, not one tab.
- **2026 opens as it ended.** Forecast shows the final standings and the odds
  as they closed; What's left says the season is over and where to look
  instead; Event odds keeps every recorded race chart and the hole-swing
  board; Scorecard grades 2026. The header says "2026 DGPT Season · Final",
  "Who made the 2026 Powerball Cup?" and "archived Dec 18, 2026" in place of
  the freshness flag, and a banner links back to live. The tabs about seasons
  to come (2027, What if, EuroTour, the planners) are hidden rather than shown
  empty, and a link into one lands on the table.
- **Rules by season.** The live how-it-works now describes 2027: the
  announced changes stated as fact (USDGC joins MPO points; Ivy Hill and
  Kansas City are the playoffs; GMC and The Classic at Maple Hill are DGPT+),
  2026's rules marked **assumed** everywhere the DGPT hasn't spoken, and the
  2026 wave table, purse and Heinola/USDGC exceptions gone. 2026's page is
  frozen beside its bundles and the archive links to it.
- **Labels follow the bundle.** "GMC", "MVP", "MVP Bid" were 2026's playoff
  names baked into column headers, the column guide, the as-is tags and the
  What's left copy. They now come from `meta.playoffs` when the bundle carries
  it, so a 2027 bundle reads "Ivy Hill", "KC", "KC Bid" (or whatever `short`
  it ships) with no site change; the archive keeps 2026's words.
- **Links.** No year in the hash means live, so every link shared before the
  archive still opens the live forecast. `#2026`, `#2026/fpo/race`,
  `#2026/mpo-75412` address the archive. Back and Forward walk season changes
  like tab changes.
- **Offline.** The service worker keeps archive files cache-first (they never
  change), keyed by a per-season `rev`, in a cache apart from the live data,
  so a season once opened reopens with no signal and no season's file can
  answer for another's.

Open: the **2027** tab (next-season projection) still reads "2027" while
2027 is live; it should be rekeyed to 2028 or hidden by the pipeline's
rollover (SEASON_ROLLOVER §4.2 step 8). A reader who is offline at rollover,
having never loaded a 2027 bundle, still gets the cached 2026 live copy under
an "Offline — showing …" banner (the header's year is the bundle's, so it
reads 2026 rather than mislabelling it).

Verified in Playwright (89 checks) at 1280×900 and 390×844 with touch, dark
and light: switching seasons both ways and through the banner link; deep
links with and without a year, a live-year and an unknown year (both
rewritten to live), a view the archive lacks (rewritten to the table); Back
and Forward across season changes; offline reloads of live and of 2026's
Forecast, Event odds and Scorecard; no page-level horizontal scroll; no
console errors beyond the blocked analytics host and the stand-in bundle's
missing `core.json`. A hand-made 2027-shaped bundle (`meta.playoffs`, no
`gmc_*`/`mvp_*`, `players[].playoffs`) rendered the new labels and values
with no errors.

