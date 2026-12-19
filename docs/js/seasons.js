/* The season manifest: which season is live, and which finished seasons the
   site keeps as read-only archives.

   This is the only place a year is listed. Rolling the live forecast to a new
   season is: freeze the final published bundles under `archive/<year>/`
   (docs/CLAUDE.md, "Archived seasons"), add an entry here, bump LIVE. Nothing
   else in the site branches on a year.

   Imports nothing and touches no DOM, so it sits beside `core` at the bottom
   of the import graph; `core` and `app` read it.

   Each archived season:
     season  the year, as it appears in the URL (#2026/fpo/race)
     label   the dropdown's text
     base    where its files live, relative to the site root; its bundles are
             `${base}data/<file>.json`, the same file names the live site reads
     rev     bump to bust every cached copy of the archive (the service worker
             keeps archive files cache-first, keyed by `?v=<rev>`): only needed
             if a frozen file is ever corrected
     split   false = whole bundles only (`<div>.json`), no core/detail pair;
             the loader goes straight to the whole file rather than 404 first
     views   the tabs that apply to a finished season; the rest are hidden
     how     the frozen rules page for that season */
const LIVE = 2027;

const ARCHIVE = [
  { season: 2026, label: "2026 · final", base: "archive/2026/", rev: 1, split: false,
    views: ["forecast", "possible", "race", "scorecard"],
    how: "archive/2026/how-it-works.html" },
];

const archived = (year) => ARCHIVE.find((s) => s.season === +year) || null;

export { ARCHIVE, LIVE, archived };
