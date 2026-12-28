# PDGA API review — every call the pipeline makes, and what it costs

Offseason audit, 2026-12-09. Companion to [HARDENING.md](HARDENING.md): that file
is the incident log and the robustness backlog; this one asks a narrower
question of the same code. Is each request to PDGA worth making, and could
the code that makes it be simpler? Nothing here changes a published number.

Each finding has a recommendation (**do** / **don't** / **owner decision**)
and the risk that comes with it. Only refactors that leave the request list
unchanged have landed (listed at the end). Anything that changes what the
live loop fetches, when it fetches it, or what gets cached is written up here
and left for the owner. That is deliberate: every live-API shape variant in
the incident log was found during live play, and the fetch layer is where
they showed up.

How the numbers were got: `tests/test_fetch_inventory.py` runs one live-loop
iteration (livecheck, then `refresh --skip-projection`) over the tiny world.
It uses the real `live_api._get` and fakes only `urlopen`, so every network
request is logged. Production counts below scale that up using the real
2026 schedule (25 events) and `data/current_ratings.json` (17,390 MPO /
1,770 FPO players). Response sizes, headers and the 404 shape come from
four single requests to the public live API and the developer-program page
on 2026-12-08/09. No authenticated call was made, since there are no
credentials here.

---

## Inventory

| # | Endpoint | Auth | Code | Used for | Cached |
|---|---|---|---|---|---|
| 1 | `api.pdga.com/services/json/user/login` (POST) | creds | `pdga_api._login` | session cookie | `data/cache/pdga_session.json`, 20 h; re-login once on 401/403 |
| 2 | REST `event?tier=ES\|M\|A` for the season, 200/page | cookie | `schedule.build` | the points schedule, Jomez detection, and the listings sideodds searches | no (rebuilt every refresh) |
| 3 | REST `event?tier=XA\|XM\|NT` | cookie | `sideodds._by_name` | odds-only entries known only by name | no; **not called today**, because both entries are pinned by tid |
| 4 | REST `player-statistics?year&division_code`, 200/page | cookie | `ratings.refresh_if_stale` | current official ratings | 6 h stamp in `data/cache`; the JSON is committed |
| 5 | REST `event?start_date&end_date` (all tiers, month by month, this year and next) | cookie | `tourscan.pull` via `amplan.build` | Am planner bundle | last good pull in `data/cache/amplan_events.json` |
| 6 | live `live_results_fetch_event?TournID` | none | `live_api.fetch_event` | divisions, LatestRound, RoundsList/FinalRound, dates | per-process memo; disk only with `cache=True`, which no caller passes |
| 7 | live `live_results_fetch_round?TournID&Division&Round` | none | `live_api.fetch_round` | scores, rosters (R1), doubles Teammates | per-process memo; a completed event's sheets go permanently to `data/cache/live/`, and its finishing order to `data/cache/results/` |
| 8 | `www.pdga.com/tour/event/{tid}` (HTML) | none | `live_api.page_registrants` | playoff / play-in signups; `registered_roster` fallback | per-process memo, failures included, division-blind |
| 9 | `www.pdga.com/news/2027schedule` (HTML) | none | `tourplan` (by hand only) | 2027 schedule | tracked files under `data/tourplan/` |

Calls that go somewhere other than PDGA, included for completeness: the Disc
Golf Scene doubles registration page (`live_api.doubles_teams`), StatMando
(`validate`, validation only), and Nominatim/OSRM (`tourplan`, by hand).

Every successful live-API response passes through the flight recorder
(`data/cache/flight/`, written only when the content changed, newest 48 kept
per sheet) before the memo and before `_body` normalises it.

**Retries and timeouts.** Every request has a 30 s timeout (60 s in
tourplan). The live API throttles to 2 req/s and backs off 5/15/45 s on a
429; any other HTTP error, URLError or timeout raises at once. The REST
client re-logins on 401/403 and otherwise has **no throttle, no 429
handling and no retry**. The event-page scrape (#8) is not throttled.

**On failure** the posture holds. A REST failure in `schedule.build` crashes
the refresh: the live loop counts it, three in a row turn the run red, and
the last published bundle stays up. The ratings fetch and the amplan pull
fall back to their last good copy. Scrapes fail closed and silently, which
is HARDENING item 10 on the unmerged branch; see finding 12. Banking can't
be frozen early because permanent caching is gated on the end date plus
`event_complete` (incident 10).

**Developer-program terms** (pdga.com/dev/developer-program): free for
non-commercial use by members, authenticate for every call, **70 requests
per 10 s per IP**, and attribution plus links on every screen with PDGA data.
The site meets the last one (`docs/index.html`, `cells.js`). The terms cover
only the REST API. The live-scoring API (#6, #7) and the HTML pages are
undocumented and outside the program, so politeness there is entirely up to
us. Our only protection is the identifying User-Agent.

The same round sheets carry each card's last throw (`PlayerThrowStatus`), which
`live_field` reads as the player's lie (`dgpt/lies.py`) at no extra request. The
per-card feed, `/api/v1/feat/live-scores/{ScoreID}/throw-timelines`, is read only by
hand (`python -m dgpt.throws`, one request per card): on a 100-player field that is
100 requests a refresh, about 50 seconds at this client's pace, so it stays out of
the live loop.

## Calls per run

R is the number of upcoming events not yet staged for live scoring (about
12 mid-season). "Sheets" is the number of round sheets published so far for
a live event and division, plus any `* adv` sheet.

| | Daily run (nothing live) | Live iteration, unchanged | Live iteration, changed |
|---|---|---|---|
| Processes | 1 refresh | is_live + livecheck | is_live + livecheck + refresh |
| REST login | at most 1 per 20 h | — | at most 1 per 20 h |
| REST listings (#2) | 3 tiers, about 4 pages | — | about 4 pages |
| REST ratings (#4) | **about 96 pages** (87 MPO + 9 FPO) when the 6 h stamp has expired, which is most daily runs | about 96 pages every 6 h, **inside livecheck** | (already done by livecheck) |
| REST amplan (#5) | at least 24 month-pages, likely 100+ (not measured) | — | — |
| Live event payloads (#6) | 1 per remaining event, plus side events | 1 per live event | the livecheck reads again, plus 1 per remaining event |
| Live round sheets (#7) | R1 for every remaining event and division (**2–3× each when it 404s**), plus doubles R1 ×2 | every sheet of every live event and division (e.g. 7 at round 3 of a two-division event ≈ **720 KB**) | every livecheck sheet **again**, plus the final-round sheet for `event_complete`, plus all of the daily-run reads |
| Event pages (#8) | up to R HTML pages (no live roster → fallback) | — | up to R |
| Rough total | ~150–250 REST + ~40–60 live/HTML | ~7 (+96 REST every 6 h) | ~60–80, about half of them repeats or slow-moving data |

Within one process each URL that answers is fetched once, and the inventory
test pins that guarantee. Across processes nothing is shared, so a changed
live iteration downloads every live sheet twice.

---

## Findings, by payoff

### 1. The live loop re-reads the whole upcoming calendar every refresh — *owner decision*

Each changed live iteration runs the full `simulate.run`, and that reads,
for every upcoming event: its event payload (`simulate`'s `event_rounds`),
its R1 sheet per division (`_build_roster`, then `play_probabilities` through
`registered_roster`), and its pdga.com event page whenever the live roster
is empty (`page_registrants`). With R ≈ 12 that comes to roughly 40–50
requests and up to 12 HTML pages per refresh, every ~5 minutes, for data
that moves over days. The throttle makes it slow as well as wasteful:
about 20 s of `sleep` per refresh at 0.5 s a request.

*Recommendation:* in the live loop, give these reads of non-live upcoming
events a short disk TTL (an hour, say), keyed the same way as the flight
recorder. The live event itself must stay uncached. Alternatively, have
`--skip-projection` carry the upcoming rosters across the way it already
carries the projection bundles.
*Risk:* a registration drop announced mid-event shows up to an hour late.
The Pro Worlds re-staging (2026-08-26) happened to the **live** event, which
stays uncached, but the TTL must not reach a playoff field whose waves are
opening. Touches `simulate`/`fields`, and very likely `refresh.py` and
`live-refresh.yml`, which are files under concurrent hardening work.

### 2. Failed fetches aren't memoized, so every caller asks again — *do (deferred: changes live fetches)*

`_get` memoizes only successes. An unstaged event's R1 sheet comes back
404, and that is requested by `_build_roster`, again by `registered_field`,
and again by `registration_list` for the playoffs: **3 requests for one
URL** in the tiny world (GMC and MVP), and 2 for a division the event
doesn't carry. `event_rounds` 404s once per division. In production that is
about 3 extra requests per unstaged event per refresh. The inventory test
pins the current counts.

The live API answers an unknown or unstaged event with **HTTP 404 and body
`{"data": [], "hash": …}`** (checked 2026-12-08), so this is the normal
state for most of the calendar, not an edge case.

*Recommendation:* memoize `HTTPError` 404s per process and re-raise the
same error. Callers already treat a 404 as a definite "no sheet"
(`final_results` checks `e.code == 404`; `_live_roster` returns `{}`).
*Risk:* a sheet published partway through a refresh is seen one refresh
later. That is the staleness the memo already accepts for 200s, and it
makes one refresh's view self-consistent, which today it isn't: the roster
step can see "no list" while the attendance step sees a list. It is about
ten lines plus updated counts in `test_fetch_inventory.py`. It changes what
the live loop requests, so it is not landed here.

### 3. Live sheets download uncompressed: ask for gzip — *do (deferred: live hot path)*

The live API honours `Accept-Encoding: gzip` (it sends `Vary:
Accept-Encoding`). urllib doesn't ask for it. Measured on
`round_100195_MPO_3`: **117,968 B raw vs 13,674 B gzipped (8.6×)**. Every
idle livecheck at round 3 of a two-division event would drop from about
720 KB to about 85 KB, and the whole season's live traffic would shrink by
the same factor.

*Recommendation:* send the header in `live_api._get` and decompress when
`Content-Encoding: gzip` comes back. The memo, the flight recorder and
`_body` all see the decoded JSON, so nothing downstream changes.
*Risk:* low. A new decode step on the hot path can fail in a new way, but
it would fail loudly. Needs a test with a gzip-encoding fake `urlopen`.

### 4. Conditional requests would make unchanged sheets free — *owner decision*

The live API sends `ETag` and `Cache-Control: max-age=15, s-maxage=20`, and
answers `If-None-Match` with **304 and an empty body** (verified). Completed
rounds' sheets, which are most of what livecheck re-downloads, would then
cost a header round-trip. The two downloads per changed iteration (livecheck,
then refresh) would also collapse.

*Recommendation:* after finding 3. Keep `{url: (etag, body)}` for in-progress
sheets in `data/cache/` (it lasts the whole job) and send `If-None-Match`.
*Risk:* this adds cross-process cache state to the hot path, exactly where
a stale-cache bug would be a silent wrong number. The flight recorder
already keeps the newest body, so it may be the place to store the ETag
too. Medium payoff once gzip is in; skip it if gzip turns out to be enough.

### 5. The ratings sweep is ~96 requests to learn about ~20 irrelevant players — *owner decision*

`player-statistics` returns every player who has played in 2026: 19,160 of
them, so ~96 pages every 6 h, with no throttle. The live loop is included,
because livecheck's signature calls `ratings.signature_component()`. In the
98 days since September, `data/current_ratings.json` (200 KB on one line)
was committed **94 times**. The last daily diff: **+21 MPO players, zero
rating changes**. Each new player changes the livecheck signature, so during
an event an unknown amateur's first round sets off a full 100k-sim refresh.
This also contradicts HARDENING item 6's note that the file is rewritten
"rarely".

*Recommendation, cheapest first:* (a) build `signature_component` from
players the model can see (standings, rosters, known fields), not the whole
file. That is a livecheck-only change and kills the spurious live
re-simulations. (b) Write the file only when an **existing** rating changes
or a relevant player appears, which ends the daily 200 KB commits. (c) Pace
the sweep (and see 6) so a burst can't hit the 70/10 s limit.
*Risk:* (a) and (b) need a definition of "relevant". Too narrow, and a
first-timer added from a roster misses their official rating until the next
monthly update. The rating source itself stays the same.

### 6. The REST client has no pacing or 429 handling — *do (deferred)*

`PDGAClient._get` makes requests as fast as latency allows, and the
96-page ratings sweep and the amplan sweep (`pause=0.2`) are the long runs.
At under 140 ms latency the ratings sweep would exceed the published limit
of 70 per 10 s. A 429 or a transient 5xx then raises. For ratings and
amplan that means a silent fallback to yesterday's data. In
`schedule.build` it crashes the refresh, which is loud and correct, but a
single retry would have avoided it.

*Recommendation:* a minimum interval of about 0.15 s between REST requests
(stays under 70/10 s), plus the live API's 429 backoff, and one retry on
5xx. Put it in the new `PDGAClient._paged` / `_get` so every caller gets it.
*Risk:* the daily run slows by about 15 s; the live loop isn't affected.
Not landed only because it changes request timing, and that's the owner's
call.

### 7. A banked doubles result still depends on a live re-read — *do (owner sign-off: caching semantics)*

`standings._doubles_points` calls `doubles_teams(96416, div)` on **every
refresh**, for an event finished months ago. That is two R1 fetches, each
going on to Disc Golf Scene when `Teammates` is empty. The DGS fetch isn't
memoized either, so it repeats per division (and again in `simulate` while
the event is still upcoming).
If DGS takes the 2026 page down, or PDGA re-stages the sheet, the partners
of a banked team silently lose their points. `validate` would catch it,
after it has already been published.

*Recommendation:* freeze the pairing next to the finishing order in
`data/cache/results/` when the event banks (`final_results` already does
this for the order), and read the frozen copy afterwards.
*Risk:* a pairing that was wrong when it banked stays wrong until the cache
file is deleted. That's no worse than the frozen finishing order, which
already works this way.

### 8. Livecheck and refresh each download the same sheets — *don't (alone)*

In a changed iteration, the live sheets come down twice, seconds apart, in
two processes. A shared disk cache with a 15 s TTL (the server's own
`max-age`) would halve it, but it adds hot-path state for the gain that 3
and 4 deliver more simply. Revisit only if those don't land.

### 9. Schedule listings every live refresh — *don't*

`schedule.build` re-pulls the season's ES/M/A listings (about 4 REST pages)
on every changed live iteration. That is cheap, and the daily run stands
down while anything is live, so this is the **only** thing that picks up a
schedule change during a multi-day event. Leave it.

### 10. Shape-variant handling is already consolidated — *don't*

Each of the six live-API variants in the incident log is handled in one
place, and the fixture corpus pins each one:
- the empty `data: []` and pooled list-of-bodies shapes in `_body`;
- `FinalRound`-as-id, the playoff sheet, the `* adv` pseudo-round and the
  day cap in `_round_plan`;
- string/int/float numbers and the 999 marker in `_num` / `_wd_*`;
- `RoundtoPar` vs `ToPar` and the not-yet-teed-off rows in `live_field`.

The duplication that did exist (two copies of the sheet loop and the WD
test, five copies of the division lookup) has been factored out; see below.
Going further would mean merging `live_field` with `counted_standing`.
They read the same sheets but answer different questions, and the
difference matters: one counts holes played, the other holes every player
has completed.

### 11. A shared HTTP transport module — *don't*

`pdga_api`, `live_api`, `validate` and `tourplan` each build their own
`urllib` request. They differ in what matters: cookie auth and 401
re-login; a throttle, 429 backoff and flight recorder; and browser user
agents for third-party pages. Tests also patch at exactly
`live_api._get` / `_fetch_page` / `urlopen`. A common module would save
about 10 lines and blur all three seams. The one thing worth sharing, the
User-Agent PDGA sees, is now `config.USER_AGENT`.

### 12. Loose ends — *owner decision*

- Commit 2871aae5 (2026-08-28, "Remove dead code; log the API-vs-scrape
  audit in HARDENING") **never reached main**. Its `live_state` removal is
  done here. Its HARDENING item 10 is lost: a REST walk for an
  entrant/registration service, doubles partners, wave opening times, and
  player country, plus an invariant that turns a signup list going empty
  into a violation. Findings 1 and 7 strengthen the case. Worth restoring
  into HARDENING.
- `refresh --only-if-live` isn't used by any workflow, and it runs the
  REST-backed `schedule.build` before deciding there's nothing to do.
  Remove it, or move the check ahead of the build. (`refresh.py`, under
  concurrent edit, so not touched.)
- `doubles_teams`' DGS parser and the PDGA REST client had no tests. The
  client has pagination tests now; the parser still has none and needs a
  captured page.

---

## Landed with this review

Pure refactors. The request list is unchanged, and
`tests/test_fetch_inventory.py` proves it: its live-iteration and pagination
tests were committed first, against the old code, and pass unchanged after
each refactor.

- **`tests/test_fetch_inventory.py`.** It pins the exact requests of one
  live iteration, checks that no URL that answered is fetched twice in a
  process, and covers REST pagination and the tourscan sweep. It is the
  test findings 1–4 should update when they land.
- **`pdga_api`.** One `_paged` helper replaces three hand-written pagination
  loops (`events`, `player_statistics`, and tourscan's loop, which reached
  into the private `_get`). `events()` takes an optional `tier` and a
  per-page `pause`. The unused `player()` is gone, and `urllib.error` is
  now imported explicitly.
- **`live_api`.** `_fetch_sheets` (the shared sheet loop, which keeps both
  of the round counts its two callers use), `_withdrawn` (the three-field
  WD test), `_division` and `_label`. Removed the dead `live_state`.
- **`config.USER_AGENT`** replaces the two copies of the string.

`invariants.py` uses `live_api`'s `_live_roster`, `_real_rounds`,
`fetch_event`, `fetch_round` and `page_registrants`, all unchanged. No file
under concurrent hardening work (`refresh`, `invariants`, `snapshot`,
`validate`, workflows) was edited. Findings 1, 5(a) and 12 would touch
them.
