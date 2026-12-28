"""The live loop's hand-off: .github/dispatch-successor.sh and the loop in
live-refresh.yml that calls it.

The loop's shell is taken from the workflow file and run as Actions runs it
(`bash -e`), with `gh`, `python`, `git`, `sleep` and `date` stubbed on PATH.
`sleep` moves a fake clock that `date` reads, so 5.5 hours pass in a second.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import textwrap
from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent
SCRIPT = ROOT / ".github" / "dispatch-successor.sh"

STUBS = {
    # `newest` is the newest run id; a dispatch adds one unless told not to
    "gh": """
echo "$*" >> "$W/gh.log"
case "$1 $2" in
  "run list") cat "$W/newest" 2>/dev/null ;;
  "workflow run")
    if [ -f "$W/refuse_once" ]; then rm "$W/refuse_once"; exit 1; fi
    [ -f "$W/drop" ] || echo $(( $(cat "$W/newest" 2>/dev/null || echo 1000) + 1 )) > "$W/newest" ;;
esac
exit 0""",
    "python": """
case "$*" in
  *any_live*)
    # live_rc, then live_rc_then once the clock passes then_from
    if [ "$(cat "$W/now")" -ge "$(cat "$W/then_from")" ]; then exit "$(cat "$W/live_rc_then")"; fi
    exit "$(cat "$W/live_rc")" ;;
  *livecheck*)
    [ "$(cat "$W/now")" -lt "$(cat "$W/crash_from")" ] || { echo boom; exit 1; }
    cat "$W/status" ;;
  *dgpt.validate*) touch "$W/validated" ;;
  *dgpt.refresh*) echo "$*" >> "$W/refresh.log"; mkdir -p data/cache; cp "$W/violations" data/cache/invariant_violations.txt ;;
esac""",
    "sleep": 'echo $(( $(cat "$W/now") + ${1%.*} )) > "$W/now"',
    "date": 'if [ "$1" = "+%s" ]; then cat "$W/now"; else echo now; fi',
    "git": "exit 0",
    "pip": "exit 0",
}


@pytest.fixture
def world(tmp_path):
    bindir = tmp_path / "bin"
    bindir.mkdir()
    for name, body in STUBS.items():
        (bindir / name).write_text("#!/bin/bash\n" + body.strip() + "\n", encoding="utf-8")
        (bindir / name).chmod(0o755)
    repo = tmp_path / "repo"
    (repo / ".github").mkdir(parents=True)
    shutil.copy(SCRIPT, repo / ".github")
    publish = repo / ".github" / "publish-site.sh"
    publish.write_text("#!/bin/bash\n", encoding="utf-8")
    publish.chmod(0o755)
    for name, value in {"now": "0", "newest": "1000", "live_rc": "0", "status": "unchanged",
                        "crash_from": "999999", "then_from": "999999", "live_rc_then": "0",
                        "violations": "", "gh.log": ""}.items():
        (tmp_path / name).write_text(value, encoding="utf-8")
    return tmp_path


def _run(world, cmd, **env):
    return subprocess.run(
        cmd, cwd=world / "repo", capture_output=True, text=True, timeout=60,
        env={**os.environ, "PATH": f"{world / 'bin'}:{os.environ['PATH']}", "W": str(world),
             "GITHUB_REPOSITORY": "o/r", "GITHUB_RUN_ID": "1000", "AFTER_FAILURE": "false",
             "HANDOFF_TEST": "false", **env})


def _dispatches(world):
    return [ln for ln in (world / "gh.log").read_text(encoding="utf-8").splitlines()
            if ln.startswith("workflow run")]


def handoff(world, *inputs):
    return _run(world, [str(world / "repo" / ".github" / SCRIPT.name), *inputs])


def loop(world, **env):
    text = (ROOT / ".github" / "workflows" / "live-refresh.yml").read_text(encoding="utf-8")
    step = text.split("- name: Drive the live refresh loop", 1)[1].split("run: |\n", 1)[1]
    body = []
    for line in step.splitlines():
        if line.strip() and not line.startswith(" " * 10):
            break
        body.append(line)
    (world / "loop.sh").write_text(textwrap.dedent("\n".join(body)), encoding="utf-8")
    return _run(world, ["bash", "-e", str(world / "loop.sh")], **env)


# --- the script ---

def test_dispatches_and_confirms_the_new_run(world):
    p = handoff(world, "after_failure=true")
    assert p.returncode == 0 and "run 1001" in p.stdout
    assert _dispatches(world) == [
        "workflow run live-refresh.yml --repo o/r --ref main -f after_failure=true"]


def test_an_accepted_dispatch_with_no_run_is_a_failure(world):
    """GitHub, 2026-08-26: 204s, nothing enqueued."""
    (world / "drop").touch()
    p = handoff(world)
    assert p.returncode == 1 and "::error::" in p.stdout
    assert len(_dispatches(world)) == 2


def test_a_refused_dispatch_is_retried(world):
    (world / "refuse_once").touch()
    assert handoff(world).returncode == 0
    assert len(_dispatches(world)) == 2


def test_this_run_is_never_taken_for_its_own_successor(world):
    """The run list fails to load, then shows only this run."""
    (world / "newest").unlink()
    (world / "drop").touch()
    gh = world / "bin" / "gh"
    gh.write_text(gh.read_text(encoding="utf-8").replace(
        '"workflow run")', '"workflow run") echo 1000 > "$W/newest"'), encoding="utf-8")
    assert handoff(world).returncode == 1


# --- the loop ---

def test_the_yield_hands_off_and_stays_green(world):
    p = loop(world)
    assert p.returncode == 0, p.stdout + p.stderr
    assert "yielding to the successor" in p.stdout
    assert int((world / "now").read_text()) >= 330 * 60
    assert len(_dispatches(world)) == 1 and "after_failure" not in _dispatches(world)[0]


def test_a_yield_with_no_successor_is_red(world):
    (world / "drop").touch()
    p = loop(world)
    assert p.returncode == 1 and "Could not start a successor" in p.stdout


def test_nothing_live_ends_the_loop_without_a_successor(world):
    (world / "live_rc").write_text("3")
    assert loop(world).returncode == 0
    assert not _dispatches(world)


def test_a_crash_is_red_and_restarts_the_loop(world):
    (world / "crash_from").write_text("0")
    assert loop(world).returncode == 1
    assert len(_dispatches(world)) == 1 and "after_failure=true" in _dispatches(world)[0]


def test_a_crash_that_persists_into_the_restart_stops(world):
    (world / "crash_from").write_text("0")
    p = loop(world, AFTER_FAILURE="true")
    assert p.returncode == 1 and "not restarting again" in p.stdout
    assert not _dispatches(world)


def test_a_restart_that_ran_well_may_restart_again(world):
    (world / "crash_from").write_text("3600")
    assert loop(world, AFTER_FAILURE="true").returncode == 1
    assert len(_dispatches(world)) == 1


def test_an_invariant_alert_restarts_and_the_restart_does_not_alert_again(world):
    (world / "status").write_text("changed")
    (world / "violations").write_text("MPO 1: impossible score\n")
    first = loop(world)
    assert first.returncode == 1 and "impossible score" in first.stdout
    assert len(_dispatches(world)) == 1
    second = loop(world, AFTER_FAILURE="true")   # data/cache carried over
    assert second.returncode == 0 and "impossible score" not in second.stdout


def test_the_day_before_an_event_it_waits_and_a_fresh_run_takes_the_event(world):
    (world / "live_rc").write_text("4")
    (world / "status").write_text("changed")
    (world / "then_from").write_text("7200")
    p = loop(world)
    assert p.returncode == 0 and p.stdout.count("waiting for it") == 1
    assert "handing over to a fresh run" in p.stdout
    assert 7200 <= int((world / "now").read_text()) < 7800
    assert len(_dispatches(world)) == 1
    assert not (world / "refresh.log").exists()          # nothing published from the old checkout


def test_a_wait_longer_than_one_job_is_handed_on(world):
    (world / "live_rc").write_text("4")
    p = loop(world)
    assert p.returncode == 0 and "the successor waits on" in p.stdout
    assert len(_dispatches(world)) == 1


def test_with_no_fresh_run_to_be_had_the_waiting_one_takes_the_event(world):
    (world / "live_rc").write_text("4")
    (world / "status").write_text("changed")
    (world / "then_from").write_text("600")
    (world / "drop").touch()
    loop(world)
    assert (world / "refresh.log").exists()


def test_an_event_that_ends_the_day_before_the_next_is_still_validated(world):
    (world / "status").write_text("changed")
    (world / "live_rc_then").write_text("4")
    (world / "then_from").write_text("900")
    p = loop(world)
    assert p.returncode == 0 and (world / "validated").exists()
    assert len(_dispatches(world)) == 1                  # and someone is waiting for the next


def test_the_handoff_can_be_tried_without_an_event(world):
    p = loop(world, HANDOFF_TEST="true")
    assert p.returncode == 0 and "Hand-off test passed" in p.stdout and len(_dispatches(world)) == 1
    (world / "drop").touch()
    assert loop(world, HANDOFF_TEST="true").returncode == 1


def test_the_loop_waits_for_an_event_that_starts_tomorrow():
    import datetime as dt

    from dgpt import schedule
    day = dt.date.today()
    rows = [{"tournament_id": n, "start_date": (day + dt.timedelta(days=n)).isoformat(),
             "end_date": (day + dt.timedelta(days=n + 2)).isoformat(), "completed": False} for n in range(3)]
    assert [r["tournament_id"] for r in schedule.starting_soon(rows)] == [1]
    assert schedule.starting_soon([{**rows[1], "placeholder": True}]) == []   # nothing on the PDGA to watch
