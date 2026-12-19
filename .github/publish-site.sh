#!/usr/bin/env bash
#
# Publish docs/ to the `site` branch as a single parentless commit.
#
# The published bundle is ~1.6MB of JSON (docs/data/mpo.json alone is ~950KB,
# one line) and it changes every few minutes during play. Committing it to
# main stored a fresh copy of the entire payload in history on every refresh:
# 48 of the last 50 commits on main were machine output, and .git had grown an
# order of magnitude larger than the source it was supposed to be tracking.
#
# `git commit-tree` with no -p makes a parentless commit, force-pushed over the
# branch each time, so `site` always holds exactly one commit: the current site
# and nothing before it. Main keeps only source and the cross-run state the
# pipeline reads back (data/live_signature.txt, data/current_ratings.json,
# predictions/history_*.csv).
#
# ONE-TIME SETUP, AND THE ORDER MATTERS — `site` has to exist before the Pages
# settings dropdown will offer it, and nothing creates it until this script has
# run once:
#
#   1. Actions -> "Refresh forecast" -> Run workflow. Its publish step calls
#      this script, and the force-push below creates the ref, so there is no
#      branch to make by hand and nothing to seed it with.
#   2. Settings -> Pages -> Build and deployment -> Deploy from a branch ->
#      `site` / docs. The dropdown does not list `site` until step 1 has run.
#
# Between the two steps Pages keeps serving main/docs, so the site freezes at
# the last bundle committed there rather than breaking visibly — which is why
# step 2 is easy to forget and worth confirming.
#
# A temporary index is used so the working tree and the real index are never
# touched — the live-refresh loop commits pipeline state to main around these
# calls and must not see staged changes appear underneath it.
set -euo pipefail

# git commit-tree is plumbing: it will not invent a committer, and it fails
# with `fatal: empty ident name` if the caller has not run `git config
# user.name/user.email` first. Depending on that ordering is a trap — the
# publish step runs before the state-commit step that used to set it, and a
# local shell has an identity configured so the gap never shows up until CI.
# Supply one here so the script is self-contained wherever it is called from.
export GIT_AUTHOR_NAME="${GIT_AUTHOR_NAME:-github-actions[bot]}"
export GIT_AUTHOR_EMAIL="${GIT_AUTHOR_EMAIL:-41898282+github-actions[bot]@users.noreply.github.com}"
export GIT_COMMITTER_NAME="$GIT_AUTHOR_NAME"
export GIT_COMMITTER_EMAIL="$GIT_AUTHOR_EMAIL"

branch="${1:-site}"

# PUBLISH_DRY_RUN=1 builds the exact tree that would be published, lists what
# is in it, and stops before the commit and the push — the way to check
# locally that a change (an archived season, a new page) lands on `site`
# without touching origin.
dry_run="${PUBLISH_DRY_RUN:-}"

# Refuse to publish a site with no data. main does not track docs/data any
# more, so a fresh checkout has the static pages and nothing else — and this
# script force-pushes, so publishing that tree would replace the live bundle
# with nothing and leave the page loading forever against a 404. The refresh
# workflows generate the bundle before calling this; publish-docs.yml carries
# the published one across. Either way it must be here by now.
for required in docs/data/mpo.json docs/data/fpo.json; do
  if [ ! -s "$required" ]; then
    echo "refusing to publish: $required is missing or empty — the site would" >&2
    echo "go up without its data. Run a refresh first, or carry the published" >&2
    echo "bundle across (see .github/workflows/publish-docs.yml)." >&2
    exit 1
  fi
done

# Archived seasons (docs/js/seasons.js) are tracked on main under
# docs/archive/<year>/ — unlike docs/data, they are source, frozen once — so
# `add --all` below carries them across like any page. Check each season the
# manifest lists is actually here: publishing without one would leave the
# dropdown offering a year whose bundles 404.
for base in $(grep -o 'base: "archive/[^"]*"' docs/js/seasons.js | sed 's/base: "\(.*\)"/\1/'); do
  for required in "docs/${base}data/mpo.json" "docs/${base}data/fpo.json"; do
    if [ ! -s "$required" ]; then
      echo "refusing to publish: $required is missing or empty, but docs/js/seasons.js" >&2
      echo "lists that season as archived." >&2
      exit 1
    fi
  done
done

index="$(mktemp -u "${TMPDIR:-/tmp}/publish-index.XXXXXX")"
trap 'rm -f "$index"' EXIT

# --force because docs/data is gitignored on main and still must be published
GIT_INDEX_FILE="$index" git add --force --all docs

# ...but not the agent instructions. docs/CLAUDE.md is source, and `add --all`
# would serve it from the published site as /CLAUDE.md. Nothing secret — the
# repo is public — just not part of the site. The glob covers a nested one
# (docs/js/CLAUDE.md) as well, since --ignore-unmatch makes both harmless when
# absent.
GIT_INDEX_FILE="$index" git rm --cached -q --ignore-unmatch \
  'docs/CLAUDE.md' ':(glob)docs/**/CLAUDE.md'

tree="$(GIT_INDEX_FILE="$index" git write-tree)"

if [ -n "$dry_run" ]; then
  echo "dry run: would publish tree $tree to $branch; nothing committed or pushed"
  git ls-tree -r -l "$tree" | awk '{ printf "%10s  %s\n", $4, $5 }'
  exit 0
fi
commit="$(git commit-tree "$tree" -m "Publish site ($(date -u +'%F %H:%MZ'))")"

for backoff in 0 2 4 8 16; do
  # announced before the wait, so the log never promises a retry that the
  # last iteration is not going to make
  [ "$backoff" = 0 ] || { echo "push to $branch failed; retrying in ${backoff}s" >&2; sleep "$backoff"; }
  if git push --force origin "$commit:refs/heads/$branch"; then
    echo "published tree $tree to $branch as $commit"
    exit 0
  fi
done

echo "could not publish to $branch after retries" >&2
exit 1
