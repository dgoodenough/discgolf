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
tab wiring. Everything else lives in `js/`:

| module | owns |
|---|---|
| `core.js` | `state`, the `$` helper, every display formatter, `loadDiv` |
| `tooltip.js` | the scrub `probe()` and the `data-tip` marks |
| `cells.js` | the shared render layer: sparklines, links, counting caps, the live-event window |
| `sim.js` | the client-side Monte Carlo: the cutline replay, the per-event points draws, and the 2027 drop-in |
| `movers.js` | the biggest-movers panel |
| `forecast.js` | the standings table, player search and contenders filter, column guide, expanded row, what-if |
| `theme.js` | the Dark / Light control (standalone; see above) |
| `possible.js` | the "what's left" panels (six, or five with one event left) |
| `race.js` | the event-odds chart and table |
| `projection.js` | the two experimental tables (2027, EuroTour) |
| `whatif.js` | the What-if tab: sliders for an invented player, dropped into the 2027 field |
| `tourplan.js` | the Tour planner tab: controls, worker plumbing and rendering, over `data/tourplan.json` |
| `amplan.js` | the Am planner tab (alpha): every sanctioned amateur event, one home at a time, estimated drive times; reuses `tourplan-search` |
| `tourplan-search.js` | the planner's search (events played within weekends on the road, per home town); no imports, so it also runs in `tourplan-worker.js` |

**The import graph is layered and must stay acyclic.** `core` imports nothing;
each layer only reaches downward:

```
core <- tooltip <- cells <- sim <- movers <- {forecast, possible, race, projection} <- app
                                                                   ^-- whatif <-'
```

`tourplan` imports only `core`, `tooltip` and `tourplan-search`, and is
imported only by `app`; it reads its own bundle (`dgpt/tourplan.py` writes it,
not `export.py`) and shares nothing with the forecast. `tourplan-search`
imports nothing and touches no DOM, because `tourplan-worker.js` (not
preloaded, not part of the graph above) loads it off the main thread: ranking
every home is up to a few seconds at generous settings.

`amplan` imports `core`, `tooltip` and `tourplan-search` and reads
`data/amplan.json` (`dgpt/amplan.py`). The trip formatters both planners share
(`dateRange`, `hm`, `hrs`, `esc`, `plural`) live in `core`.

`whatif` sits one layer above `projection` because it reuses `loadProj` — the
two tabs read the same 2027 bundle, and fetching it twice would be a second
copy of the caching rule as well as a second request.

A helper earns a place in `core` or `cells` once a *second* module needs it.
One with a single caller stays next to that caller — that is why `monthDay`
and `pendingWaves` sit in `cells` (only `playoffNote` uses them) rather than in
`core`.

Adding a module means adding a `<link rel="modulepreload">` to `index.html`, or
its fetch waits an extra round trip behind whatever imports it.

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

Bundle fields come from `dgpt/export.py`; that file is the schema. Code
defensively against older bundles where a field may be missing — the site is
served from the last published bundle, which can predate a field by a refresh
cycle. There are several existing fallbacks of this shape (`liveThru`,
`liveEvents`, the movers back-compat branch); follow them rather than assuming
a field is there.
