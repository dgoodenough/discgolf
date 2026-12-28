"""tests/conftest.py's promise: no test touches the repo's real generated
output (docs/data/) or caches (data/cache/).

Both are gitignored, so a leak is silent. A module-level path is bound when
its module is imported, before any test can patch config, so every such path
into either one must be re-rooted by _isolate (conftest.REPO_OUTPUTS). Missing
one leaked only in some test orders: dgpt.tourplan's BUNDLE pointed at the
real repo when tests/test_tourplan.py imported it first, at tmp_path when the
refresh imported it inside a world.
"""
from __future__ import annotations

import importlib
import pkgutil
from pathlib import Path

import dgpt
from tests.conftest import GUARDED

# Imported at collection, before any test runs, so each module's paths are
# bound to the real repo whatever order the suite runs in. Subpackages
# (dgpt.lab) included; a __main__ is a command, not something to import.
MODULES = [importlib.import_module(m.name)
           for m in pkgutil.walk_packages(dgpt.__path__, "dgpt.")
           if not m.name.endswith(".__main__")]


def _guarded(p: Path) -> bool:
    return any(p == root or root in p.parents for root in GUARDED)


def test_no_module_level_path_reaches_the_real_outputs():
    leaks = [f"{mod.__name__}.{name} = {value}"
             for mod in MODULES for name, value in vars(mod).items()
             if isinstance(value, Path) and _guarded(value)]
    assert not leaks, "add these to tests/conftest.py's REPO_OUTPUTS: " + ", ".join(leaks)
