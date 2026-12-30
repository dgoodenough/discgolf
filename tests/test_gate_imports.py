"""The workflows ask "is anything live, has anything changed?" before pip
install: on the standard library alone. An import of numpy anywhere under
those checks stops every refresh (it did on 2026-12-30: ratings -> pool)."""
import subprocess
import sys

import pytest

from dgpt import config

ALONE = "import sys; sys.modules['numpy'] = None\n"
# livecheck's signature hashes the ratings, sweeping them first when they are old
SWEEP = """
import pathlib
from dgpt import livecheck, pdga_api, poolnames, ratings
to = pathlib.Path(sys.argv[1])
poolnames.PATH, ratings.RATINGS_FILE, ratings.FETCH_STAMP = to / "pool.csv", to / "ratings.json", to / "stamp"
ratings.MIN_PLAYERS = 1
class Client:
    def player_statistics(self, **k):
        return [{"pdga_number": "7", "rating": "1010", "first_name": "Ann", "last_name": "Li", "country": "Sweden"}]
pdga_api.PDGAClient = Client
assert ratings.signature_component()
assert poolnames.load() == {7: ("Ann Li", "SE")}
"""


@pytest.mark.parametrize("code", ["from dgpt import sideodds", SWEEP], ids=["is anything live", "has anything changed"])
def test_the_gate_needs_nothing_installed(code, tmp_path):
    done = subprocess.run([sys.executable, "-c", ALONE + code, str(tmp_path)], cwd=config.REPO_ROOT,
                          capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr + done.stdout
