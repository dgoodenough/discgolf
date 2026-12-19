"""Repo hygiene that is cheap to regress silently (notes/HARDENING.md item 9).

Text checks over the workflow files and requirements, no YAML dependency: every
action is pinned to a full commit SHA with its version alongside, Python
dependencies are pinned exactly, and the results cache is never again keyed
per run.
"""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WORKFLOWS = sorted((ROOT / ".github" / "workflows").glob("*.yml"))


def _uses_lines():
    for wf in WORKFLOWS:
        for n, line in enumerate(wf.read_text(encoding="utf-8").splitlines(), 1):
            m = re.match(r"\s*(?:-\s*)?uses:\s*(\S+)(.*)$", line)
            if m:
                yield wf.name, n, m.group(1), m.group(2)


def test_there_are_workflows_to_check():
    assert WORKFLOWS and any(True for _ in _uses_lines())


def test_every_action_is_pinned_to_a_commit_sha_with_its_version():
    bad = []
    for name, n, ref, rest in _uses_lines():
        if ref.startswith("./"):
            continue  # a local action is pinned by the checkout itself
        _, _, sha = ref.partition("@")
        if not re.fullmatch(r"[0-9a-f]{40}", sha) or not re.search(r"#\s*v\d", rest):
            bad.append(f"{name}:{n} {ref}{rest}")
    assert not bad, "unpinned actions:\n" + "\n".join(bad)


def test_requirements_are_pinned_exactly():
    reqs = [ln.split("#")[0].strip()
            for ln in (ROOT / "requirements.txt").read_text(encoding="utf-8").splitlines()]
    reqs = [r for r in reqs if r]
    assert reqs
    assert all(re.fullmatch(r"[A-Za-z0-9_.\-\[\]]+==[\w.]+", r) for r in reqs), reqs


def test_the_results_cache_is_never_keyed_per_run():
    for wf in WORKFLOWS:
        text = wf.read_text(encoding="utf-8")
        assert "pdga-cache-2026-${{ github.run_id }}" not in text, wf.name
        if "path: data/cache" in text:
            # restored and saved under the week's key, replaced in place
            assert "%G-W%V" in text and "gh cache delete" in text, wf.name


def test_the_clock_shift_job_covers_the_backlogged_offsets():
    text = (ROOT / ".github" / "workflows" / "clock-shift.yml").read_text(encoding="utf-8")
    for shift in ("+7d", "+30d", "+120d"):
        assert f'"{shift}"' in text
    assert "faketime" in text
