#!/usr/bin/env bash
#
# Start the live-refresh run that takes over from this one, and prove it exists.
#
# Usage:  dispatch-successor.sh [key=value ...]     (passed on as workflow inputs)
#
# Called BEFORE the current run exits: the new run waits as `pending` in the
# concurrency group and starts when this one lets go of the slot. If the cron
# had already left a run waiting there, the new one replaces it.
#
# GITHUB_TOKEN is enough. workflow_dispatch is a documented exception to the
# rule that events made with it start no workflow run; it needs `actions: write`.
#
# An accepted dispatch is not a run: on 2026-08-26 GitHub returned 204s and
# enqueued nothing. So this polls until a newer run shows up, tries once more,
# and otherwise exits 1. A run the cron mints in the meantime counts too — it
# continues the loop just as well.
#
# The SUCCESSOR_* knobs exist so the tests need not sleep. Not `set -e`: every
# failure here is handled, and the caller decides what a failed hand-off means.
set -uo pipefail

workflow="${SUCCESSOR_WORKFLOW:-live-refresh.yml}"
attempts="${SUCCESSOR_ATTEMPTS:-2}"
poll_tries="${SUCCESSOR_POLL_TRIES:-10}"
poll_secs="${SUCCESSOR_POLL_SECS:-3}"

inputs=()
for pair in "$@"; do inputs+=(-f "$pair"); done

newest_run_id() {
  gh run list --repo "$GITHUB_REPOSITORY" --workflow "$workflow" --limit 1 \
    --json databaseId --jq '.[0].databaseId' 2>/dev/null
}

# Run ids only grow. If the list cannot be read, fall back to this run's own
# id, so that this run is never mistaken for its successor.
before="$(newest_run_id)"
[[ "$before" =~ ^[0-9]+$ ]] || before="${GITHUB_RUN_ID:-0}"

for attempt in $(seq 1 "$attempts"); do
  if ! gh workflow run "$workflow" --repo "$GITHUB_REPOSITORY" --ref main "${inputs[@]}"; then
    echo "dispatch attempt $attempt: refused" >&2
    sleep "$poll_secs"
    continue
  fi
  for _ in $(seq 1 "$poll_tries"); do
    sleep "$poll_secs"
    now="$(newest_run_id)"
    if [[ "$now" =~ ^[0-9]+$ ]] && [ "$now" -gt "$before" ]; then
      echo "successor waiting: run $now"
      exit 0
    fi
  done
  echo "dispatch attempt $attempt: accepted, but no new run appeared" >&2
done

echo "::error::Could not start a successor run after $attempts attempts — unless the cron already left one waiting, live updates stop here until it next fires."
exit 1
