# docs/ — the site

Vanilla ES modules, no build step, no framework, no dependencies. What is in
this directory is what GitHub Pages serves. Edit a file, reload, done.

`index.html` loads `app.js` as `<script type="module">` and preloads the whole
import graph. `how-it-works.html` is a standalone page whose only JavaScript
is the theme (the inline head script and `js/theme.js`). `js/theme.js` is
outside the import graph below: no imports, nothing imports it, each page
loads it with its own `<script type="module">`.

## Modules

`app.js` is the entry point and owns the shell — page header, freshness flag,
season dropdown, tab wiring. Everything else lives in `js/`:

| module | owns |
|---|---|
| `seasons.js` | the season manifest: which year is live (`LIVE`) and which finished seasons are archived (`ARCHIVE`); imports nothing |
| `core.js` | `state`, the `$` helper, every display formatter, the bundle loaders (`loadDiv`, `loadDetail`), the season store (`setSeason`, `src`), `playoffNames`, and the URL hash (`readHash`, `writeHash`) |
| `tooltip.js` | the scrub `probe()` and the `data-tip` marks |
| `cells.js` | the shared render layer: sparklines, links, counting caps, the live-event window |
| `sim.js` | the client-side Monte Carlo: the cutline replay, the per-event points draws, the EuroTour rows' what-if (`cardSeason`, `cardOdds`), and the 2027 drop-in. Draws a player at `drawRating(p)`, `players[].model_rating` when the bundle has one (the score model moves ratings), else `rating`, plus `players[].course_shift[event]` when present, with spread `roundSd(meta, r)`, the shape in `meta.sd_shape` when the bundle has one, else `meta.round_sd`, and `expected()` for the strokes: the browser's one copy of `dgpt/scoremodel.py`. `meta.season_share` of that spread lasts all season (`seasonPart`): `samplePoints` returns draws ordered by the player's season, so take one season's events with one `seasonIndex(n)`, never independent picks. `meta.skew`, absent from older bundles and archived seasons (a plain normal), makes bad draws run further: draw with `noise(k)` and take chances from `below(k)`, never `randn` and `PHI`, for a player's score |
| `movers.js` | the biggest-movers panel |
| `rookies.js` | the Rookies tab: odds of ending the season as the top rookie, over `players[].roy` and `meta.roy` (`dgpt/rookies.py`); writes its own headline. Live season only |
| `forecast.js` | the standings table, player search and contenders filter, column guide, expanded row, what-if |
| `theme.js` | the Dark / Light control (standalone; see above) |
| `possible.js` | the "what's left" panels (six, or five with one event left) |
| `race.js` | the event-odds chart and table, and the dropdown of the season's events: `data/odds/index.json` says which have recorded odds, `data/odds/<tid>-<div>.json` is each one's race (`dgpt/pastodds.py`), fetched when picked |
| `swings.js` | the biggest single-hole swings panel on the event-odds tab (this event / season), over its own `data/swings.json` |
| `projection.js` | the EuroTour table and its rows' what-if. A click settles one event and the rest keep the forecast's chance, unlike the forecast tab's, whose events are mostly settled by registration |
| `scorecard.js` | the Scorecard tab: the reliability curve (its own market dropdown and MPO / FPO checkboxes, pooled in the browser) and Brier-by-day per market, over `data/scorecard.json` (`dgpt/scorecard.py`); writes its own header |
| `whatif.js` | the What-if tab: sliders for an invented player, dropped into the 2027 field |
| `tourplan.js` | the Tour planner tab: controls, worker plumbing and rendering, over `data/tourplan.json`; the "+ Likely repeats" mode plays its `likely` events |
| `amplan.js` | the Am planner tab (alpha): every sanctioned event in the world, for an amateur or a pro, one home at a time, estimated travel times; reuses `tourplan-search`; the "+ Likely repeats" mode adds its `likely` rows |
| `tourplan-search.js` | the planner's search (events played within weekends on the road, per home town); no imports, so it also runs in `tourplan-worker.js`. With A-tiers in play a trip has exact counts of tour events and A-tiers, and `clampQuery` gives the tour events the weekends first |
| `geo.js` | the projection the planners' map is drawn in and the offline look-up behind the home finder (ZIP codes, towns, addresses read for their ZIP or "Town, ST"), over `geo/*.json`; no imports, no DOM |
| `tourplan-fly.js` | flying, for both planners: door-to-door estimates from `geo/airports.json`, the travel matrix that takes the quicker of flying and driving, and what an itinerary says about each leg; no DOM |
| `planstars.js` | starred and skipped events, for both planners: the lists (this browser's storage), their rows in the controls, the star and "skip" beside an event |
| `planweeks.js` | the weekends a reader can travel, for both planners: the per-season list of those that are off (this browser's storage), the From / To menus and the calendar |
| `homefind.js` | the home finder both planners share: one combobox for a ZIP, town or address, plus "Use my location"; `wireCombo` is the combobox alone |
| `planmap.js` | the planners' SVG map: home, the open trip as a numbered route, the events in play, the Tour planner's home bases; "Set home on map"; a second map when the trip goes overseas |

**The import graph is layered and must stay acyclic.** `core` imports nothing;
each layer only reaches downward:

```
core <- tooltip <- cells <- sim <- movers <- {forecast, possible, race, projection} <- app
                                                                   ^-- whatif <-'
```

`seasons` imports nothing and is imported only by `app`, which hands
`core.setSeason` the entry for the season on screen — so `core` still imports
nothing.

`tourplan` imports `core`, `tooltip`, `tourplan-search` and the planners'
shared modules below, and is
imported only by `app`; it reads its own bundle (`dgpt/tourplan.py` writes it,
not `export.py`) and shares nothing with the forecast. `tourplan-search`
imports nothing and touches no DOM, because `tourplan-worker.js` (not
preloaded, not part of the graph above) loads it off the main thread: ranking
every home is up to a few seconds at generous settings.

`swings` imports `core`, `tooltip` and `cells` and is imported only by
`race`; it fetches `data/swings.json` itself, after the race has drawn, so a
missing file is no panel rather than a broken tab. `scorecard` imports only
`core` and `tooltip` and is imported only by `app`; it reads
`data/scorecard.json` and nothing of the live bundle.

`rookies` imports `core`, `tooltip` and `cells` and is imported only by `app`; it
reads the season bundle.

`amplan` imports `core`, `tooltip` and `tourplan-search` and reads
`data/amplan.json` (`dgpt/amplan.py`). The trip formatters both planners share
(`dateRange`, `hm`, `hrs`, `esc`, `plural`) live in `core`.

`geo` imports nothing; `homefind` imports `core` and `geo`; `planmap`
imports `core`, `tooltip` and `geo`; `tourplan-fly` imports `core`, `geo` and
`tourplan-search`. `planstars` imports `core` and
`homefind`; `planweeks` imports `core`. Both planners import `homefind`,
`planmap`, `planstars`, `planweeks` and `tourplan-fly`, and nothing else does.

**`docs/geo/` is tracked static data**, not a per-run bundle: built once by
`python -m dgpt.geodata`, carried onto `site` with the pages. It is fetched
lazily: `outline.json` (~70 KB gzipped) with the first map, `towns.json`
(~200 KB) the first time a home box takes focus, and `zips.json` (~100 KB)
only once digits are typed, `airports.json` (~30 KB) with the Am planner,
or once someone picks Fly + rental in the Tour planner, and `world.json` (~55 KB) once a map goes overseas. The service worker treats it as code
(network-first, last copy kept). The whole point of shipping it is that **a
home never leaves the reader's device**: the finder searches the table in
the page, and the map draws its own outlines, with no tiles and no
geocoder. Keep it that way: a feature that sends a typed address or a home's
coordinates anywhere needs the owner's say-so. Canadian postal codes are
not in the table (no openly licensed source); Canadians type a town.

The map is SVG over pre-projected outlines (Albers equal-area, km; the
parameters come from `outline.json`, so `geo.albers` and
`dgpt/geodata.project` cannot drift). It zooms between three fixed views
(trip, region, all) rather than panning, so it never captures a scroll
gesture on a phone. Unarmed, a tap opens a stop's details (`data-tip`) or
plans from a ringed home base; "Set home on map" arms exactly one tap that
places home wherever it lands. Its height follows its box: 0.62 × width on a
phone, capped at 440 px.

**Flying is a different matrix, not a different search.** Drive mode uses the
bundle as it is. "Fly + rental" builds a view of it (`inPlay` in `tourplan`,
`near` in `amplan`) whose minutes are, leg by leg, the quicker of the road and
an estimated flight, and hands that to the same search. There are no fares or
timetables (no open source has them), so flights are always "~" and nothing
may present one as bookable. Three rules hold it together:

- A *land* (`dgpt/lands.py`) is what a car can get around. Two lands have no
  road between them (`NO_ROAD`), so the straight-line fit never drives over
  the sea. Overseas events are apart in both bundles (`europe`, `more`), which
  is also what keeps a page cached from before them working.
- On *Home base*, two events more than 5,000 km from home and at most two
  weekends apart are joined directly (`staysOut`): nobody flies home from
  Norway for the week. That would let an overseas home win the ranking by
  never going home from the US, so `rank` skips `sea` venues; one can still
  be the reader's own home.
- In the Am planner something near home is nearly always the least travel, so
  "Where to" (a country, state or province) is what makes flying worth having.

**A starred event is a constraint on the search, not a filter on its answers.**
`pin` in `tourplan-search` marks which events can start, end and follow what,
so that the only chains left play every star; the searches themselves know
nothing else about it. Stars override the event set, the tiers and "Where to",
never who may enter. Two on one weekend, or too far apart in time, is said
(`clashHtml`), not resolved by dropping one, and one that needs flying says
that in its chip. `maxFit` counts by weekends spanned for this: a longest
chain that starts before the first star is no use to a trip that can't.

A skipped event is just left out of the pool. Starring one un-skips it and the
other way round, so no event is ever on both lists.

A weekend that is off takes its events out of the pool too, **stars included**:
the star's chip then says "not on your weekends". Narrowing the weekends
clamps the sliders, so `refit` in each planner remembers what they were set to
and starts from that at every change; without it, picking weekends one by one
from none would stick at two events.

A trip that leaves North America gets a second map of where it lands, from
`world.json`, projected in the page around its stops (`geo.around`). Stops
keep their numbers across the two, and a leg is drawn only where both ends are
on the same map.

**GeoNames needs credit (CC-BY 4.0).** Both planners write it into
`#pdga-attribution` with the Census and Natural Earth credits; keep it
wherever the finder or the map is shown. OurAirports is public domain; it is
credited there anyway.

Both planners mark a likely repeat (`dgpt/repeats.py`: held the last two
years, not listed yet, still could be) the same way: a dashed yellow `.tp-likely` tag, "≈"
before its dates, and its name linked to the last edition's PDGA page. A
Tour planner venue marked `est` has no OSRM times; `isHome` in
`tourplan-search` keeps it out of the home bases unless likely repeats are in
play, so the sanctioned ranking never sees it, and its legs show "~".

A Tour planner home that is not a routed town (`cfg.custom`) is one more
venue appended client-side by `homeGeom`: each leg is the cheaper of the
long straight-line fit (`meta.drive`) and a short hop (`meta.near`, fitted
on legs under 150 km) to one of the three nearest routed towns plus that
town's real road time. Its legs show "~", and the ranking (which only ever
ranks routed towns) is untouched; the itinerary says where the custom home
would rank. A pick within 1 km of a routed town *is* that town.

`whatif` sits one layer above `projection` because it reuses `loadProj`, the
loader and cache for both projection bundles (`2027_<div>`, which only the
what-if reads, and `et_<div>`, the EuroTour tab's).

The site has two sides, the pro tour forecast and the trip planners, chosen in
`#side-nav` across the top (`app.js` `sideOf`). A tab belongs to one side and
shows only there; the season dropdown and the forecast's footer lines
(`.pro-only`) go with the forecast. A new tool that is not about the pro
season goes on the planners' side.

The tabs sit above the title, so nothing a view writes in the header moves them.

On a phone the tabs marked `class="more"` in `index.html` sit behind the
`#view-more` button (`app.js` `syncViewSeg`), which keeps the first players on
the first screen. It has no `data-view`: select tabs with `VIEW_BTNS`.

A helper earns a place in `core` or `cells` once a *second* module needs it.
One with a single caller stays next to that caller — that is why `monthDay`
and `pendingWaves` sit in `cells` (only `playoffNote` uses them) rather than in
`core`.

Adding a module means adding a `<link rel="modulepreload">` to `index.html`, or
its fetch waits an extra round trip behind whatever imports it. It also puts
the module in the service worker's install-time cache, which reads its file
list off those tags.

`sw.js` is the service worker (registered by `app.js`, not part of the import
graph). It is a fallback, never a source of truth: **code is network-first**
(online it is a pass-through, so it can never pin a reader to a stale release
or a mix of two), and **data is fetched exactly as asked, cache-buster and
all**, with the last good copy of each `data/*.json` kept for when the network
fails. The one cache-first path is `archive/**`, a finished season's frozen
files, in a cache of its own (see "Archived seasons"). Its header comment is the rationale; bump its `VERSION` when the
caching rules change, and retire it by shipping a self-unregistering `sw.js`,
never by deleting the file.

**App state lives in the URL hash** — season, division, view, the table's
sort and the open row: `#fpo/race`, `#fpo/race?event=96417`, `#mpo?sort=p_cut.asc`, the original
player permalink `#mpo-75412` unchanged, and an archived season as a leading
year: `#2026`, `#2026/fpo/race`, `#2026/mpo-75412`. No year means live, so
every pre-archive link still opens the live forecast; a year that is not
archived (the live one included) is rewritten to live, and a view the season
lacks to the table. `core.js` documents the grammar. Tab, division and season
changes push a history entry (Back undoes them); sorting and opening a row
replace it. Anything that changes one of those must call `writeHash()`.
Standard / Advanced is not in the hash, so a sort on a column only Advanced
has opens Advanced (`advOnly` in `forecast.js`), and leaving Advanced resets
such a sort to the default.

## Conventions that are load-bearing

- **Every explanation must work without a mouse.** A bare `title` attribute
  never fires on touch, and this site is read on phones. Use `tipAttrs(text)`
  for an inline mark (it emits the `title` *and* the `data-tip`), and
  `probe(el, resolve)` for anything scrubbable. The one exception is a sortable
  column header, which keeps a bare `title` because tapping it has to sort —
  its copy is surfaced through the column guide instead.
- **PDGA attribution is required, not decorative.** Player names link to the
  PDGA profile and event names to the PDGA event page —
  `playerLink()` and `eventLink()` in `cells.js`. This is a condition of the
  developer program (pdga.com/dev/developer-program); do not render a bare
  name where a link belongs.
- **Colour carries meaning, greyscale carries structure.** The palette is
  Ledger (`tokens.css`, vendored from github.com/dgoodenough/style — pin a
  copy, don't edit it in place): green = positive/have/happened, red =
  negative/missing/never, yellow = pending/upcoming. `probClass()` is the one
  place that maps a probability onto that scale.
- **The forecast table never deletes a column for width.** Below 940px it
  sits in its own scroll box (`.fc-wrap`): Player (`.c-name`) is
  `position: sticky` on the left, everything else swipes sideways under it,
  and the box is a viewport tall so the header stays sticky inside it. A row
  sparkline inside that box takes `touch-action: pan-x pan-y`, or a swipe that
  starts on one is swallowed by its probe. The column control is
  Standard / Advanced; Advanced adds columns and breaks out to the full
  viewport on a desktop (`.cols-all`). A new forecast column just appears —
  no tier to choose.
- **The secondary tables still drop by tier** (2027/EuroTour, event odds, tour
  planner): a cell marked `t1`…`t4` is hidden `t4` first (≤940px) through `t1`
  last (≤560px). That is legacy, not the model to copy — moving them to the
  forecast table's scroll box is the open follow-up.
- The page must not scroll horizontally at phone width. Wide tables and charts
  each go in their own scroll container (`.pv-scroll`, `.fc-wrap`).
- **Flags come from a vendored font, not the platform.** Windows has no
  flag-emoji glyphs, so `.flag` lists `fonts/TwemojiCountryFlags.woff2` first
  (`@font-face` in `style.css`, `unicode-range` limited to flag code points so
  no other text changes). The art is Twemoji, CC-BY 4.0 — the footer credit is
  the attribution the licence requires; keep it.
- **Both themes are first-class.** `tokens.css`'s `.ledger-light` goes on
  `<html>` — set before first paint by an inline script in each page's head,
  toggled and persisted (`localStorage.theme`) by `js/theme.js`, else
  `prefers-color-scheme`. Colour only through tokens; a hard-coded hue needs a
  `.ledger-light` counterpart (see `.rc-c*`, `.fk-c*`). Never fix a light-mode
  problem in `tokens.css` — override in `style.css`.

## Data

`docs/data/` is **gitignored** — it is generated by `dgpt/export.py` and
published to the `site` branch. A fresh checkout has the pages and no bundle,
so the site will render empty until you fetch one.

To work against real data locally:

```
git fetch origin site
git restore --source=origin/site --worktree -- docs/data
python3 -m http.server 8099 --directory docs
```

ES modules will not load over `file://`, so a server is required — opening
`index.html` directly will fail.

**Each division ships three ways** (`export.write_bundle`):

| file | what | who reads it |
|---|---|---|
| `<div>.core.json` | everything but the heavy blocks; banked results carry no `event`/`cls`, which sit once in `event_names` | first paint |
| `<div>.detail.json` | `cutline`, `cutline2`, and `hist` / `strokes` keyed by PDGA number, stamped with the core's `generated` | `loadDetail`, on demand |
| `<div>.json` | the whole bundle, unchanged | the fallback; `movers.py`, `feed.py` |

`loadDiv` paints from the core and rehydrates it, so no view knows the bundle
was split. Anything that reads `d.cutline`, `p.hist` or `p.strokes` on the
season bundle must `await loadDetail(d)` first (it resolves with the same
object, now carrying them; one fetch per bundle). Today that is the row
expander's what-if, the "What's left" tab, and the sparkline columns — which
are drawn into in place by `fillSparks` once visible (which, since the table
stopped hiding columns on phones, is straight after first paint). A detail whose stamp does not match its core (a
refresh landed in between) is refused for the whole `<div>.json`, and a newer
bundle found that way replaces the one on screen. A publish from before the
split has no core: `loadDiv` falls back to `<div>.json`, which already has
everything.

**A slow or absent network paints the cached copy.** If the network has not
answered within `GRACE_MS` (600 ms), `loadDiv` paints from the service
worker's copy, sets `state.stale[div]`, and the header shows "Showing 8:41 PM
— reconnecting…" (or "Offline — …" once the fetch fails); the fresh bundle
replaces it via a `dgpt:bundle` event when it lands, keeping the open row and
the scroll position. A fast connection never sees the copy.

`players[].tour_card` (`{status, reason}`) and `meta.tour_card` (`{season,
source, as_of, counts, untracked}`) come from `dgpt/tourcards.py`. The forecast
table draws them as the dot before a name (`cardDot` in `cells.js`, opted into
by passing `meta` to `nameCell`); a bundle without them draws no dot and no
guide line.

`players[].age` (`{lo, hi, mid, known, basis}`) is the Advanced view's Age
column (`ageCell` in `forecast.js`): a published age (`known`) as a plain
number, an estimate as its range in italics, `basis` in the tap-tip, sorted
by `mid`. A player without one shows a dash (the pipeline leaves out estimates
for players who are probably under 18, `ageest.ADULT`), and a bundle where no player has
one gets no column. A column whose `get` returns `null` sorts that row last
in either direction.

## Tests

`tests/js/` tests the site against bundles the real pipeline writes for a small
made-up 2027 season, at three moments: `preseason`, `live` (an event in
progress) and `playoffs`. So a field renamed in `dgpt/export.py` but not here,
or the other way round, fails. Two steps, ~40s and ~60s:

```
export SITE_BUNDLES=/tmp/site-bundles
python -m pytest tests/js/make_bundles.py -q
node --test tests/js/*.test.mjs
```

Node 22.7 or later. The browser tests need Playwright: an installed one, or
`npm ci --prefix tests/js` with `BROWSER_CHANNEL=chrome` to drive your own
Chrome. `structure.test.mjs` needs that install too, for its two parsing
packages. The site itself still has no dependencies.

| file | holds |
|---|---|
| `site.test.mjs` | every tab, both divisions, desktop and phone, live season and 2026 archive: no errors, no `undefined` / `NaN` on the page, no sideways scroll, no request to another site. Then what readers do: search, sort, Back, old links, the row's what-if, sliders, planner, theme, offline |
| `sim.test.mjs` | `sim.js` against `dgpt/scoremodel.py`, and its what-ifs against the forecast's own odds |
| `core.test.mjs` | number formats, the URL hash, the split bundle, counting caps |
| `planner.test.mjs` | the trip search against trying every trip, A-tiers counted apart and stays overseas too; flight estimates; starred and skipped events, weekends that are off; the home finder |
| `structure.test.mjs` | the import graph, exports, the `modulepreload` list, and that no module uses a name nothing defines (`acorn` + `eslint-scope`) |

A new tab goes in `VIEWS` in `site.test.mjs`. A new table column needs nothing:
"no column is empty" reads the headers, and wants a reason in `SAME` for one
that says the same thing for every player.

## Archived seasons

The **Season** dropdown (`app.js` `buildSeasonSel`) switches the whole site
between the live season and the finished ones `js/seasons.js` lists. An
archive is **tracked on main**, under `docs/archive/<year>/` — unlike
`docs/data/` it is source: written once, never regenerated — so
`publish-site.sh`'s `add --all docs` carries it onto every `site` publish
with no step of its own (and the script refuses to publish if a listed
season's bundles are missing; `PUBLISH_DRY_RUN=1` lists the tree it would
push and stops).

```
docs/archive/2026/
  data/mpo.json fpo.json        the final published whole bundles, byte for byte
  data/movers.json liveodds.json
  data/odds/                    every recorded race (`python -m dgpt.pastodds --season 2026 --out …`)
  data/scorecard.json swings.json  generated from the repo's 2026 history
  how-it-works.html             the rules page as it stood, links pointed ../../
```

Whole bundles only (`split: false`): the loader reads `<div>.json` straight,
which already carries the detail, so no core/detail pair is stored. They
compress to ~65KB in git, once. An archived season shows only the views its
entry lists (Forecast, What's left, Event odds, Scorecard); the projections,
What if and the planners are about seasons to come and stay on the live site.
Its header reads "Final" and "archived <date>" with no freshness flag, and a
banner links back to live.

`core.js` keeps a separate in-memory store per season (`setSeason` swaps
`state.data`, `stale`, `movers`, `race`), and every bundle read goes through
`src(path)`: `data/x.json?t=…` live, `archive/<year>/data/x.json?v=<rev>`
archived. `scorecard.js` and `swings.js` key their caches by `storeKey()`. The
service worker keeps `archive/**` **cache-first** in its own cache, keyed by
the whole URL: those files never change, and `rev` in the manifest is the
escape hatch if one is ever corrected.

**Archiving a season** (next: 2027, after its Cup): copy the final published
`mpo.json`, `fpo.json`, `movers.json`, `liveodds.json`, `scorecard.json` and
`swings.json` and the `odds/` folder from `origin/site` into `docs/archive/<year>/data/`, freeze
`how-it-works.html` into `docs/archive/<year>/` (prefix its relative links with
`../../`), add an `ARCHIVE` entry and bump `LIVE` in `js/seasons.js`.

**Season-specific copy reads the bundle.** The header's year is
`meta.season`; the playoff columns and copy take their names from
`playoffNames(meta)` (`core.js`): `meta.playoffs` (`[{ role: "playoff1" |
"playoff2", tid, short, name, cut, field_set }]`) when the bundle has it, else
2026's GMC / MVP Open. Per-player playoff numbers read the flat 2026 fields
(`p_gmc`, `p_mvp_cut`, `reg_gmc`, …) first, then `players[].playoffs[role]`
(`{ p_field, p_cut, reg }`); a bundle with neither `gmc_tid` nor
`meta.playoffs` drops the playoff columns.

Bundle fields come from `dgpt/export.py`; that file is the schema. Code
defensively against older bundles where a field may be missing — the site is
served from the last published bundle, which can predate a field by a refresh
cycle. There are several existing fallbacks of this shape (`liveThru`,
`liveEvents`, the movers back-compat branch, the core -> whole-bundle fallback);
follow them rather than assuming a field is there.

To exercise the split locally against a published bundle that predates it,
split it with the real code (`docs/data` stays uncommitted):

```
python3 -c "import json; from pathlib import Path; from dgpt import export
for div in ('mpo', 'fpo'):
    d = Path('docs/data'); core, det = export.split_bundle(json.loads((d / f'{div}.json').read_text()), div)
    (d / f'{div}.core.json').write_text(json.dumps(core, separators=(',', ':')))
    (d / f'{div}.detail.json').write_text(json.dumps(det, separators=(',', ':')))"
```
