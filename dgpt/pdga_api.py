"""Authenticated client for the official PDGA REST API.

Docs: pdga.com/dev/api/rest/v1/auth and /services. Session-cookie auth;
sessions are cached to disk and refreshed on 401/403.
"""
from __future__ import annotations

import json
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

from . import config

BASE = "https://api.pdga.com"
UA = config.USER_AGENT
PAGE = 200   # the API's maximum page size
SESSION_CACHE = config.CACHE_DIR / "pdga_session.json"


class PDGAClient:
    def __init__(self) -> None:
        env = config.load_env()
        self.username = env.get("PDGA_USERNAME")
        self.password = env.get("PDGA_PASSWORD")
        if not (self.username and self.password):
            raise RuntimeError("Set PDGA_USERNAME / PDGA_PASSWORD in .env (see .env.example)")
        self._cookie: str | None = None

    # -- session ---------------------------------------------------------
    def _login(self) -> None:
        body = json.dumps({"username": self.username, "password": self.password}).encode()
        req = urllib.request.Request(
            f"{BASE}/services/json/user/login",
            data=body,
            headers={"Content-Type": "application/json", "User-Agent": UA},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=30) as r:
            data = json.load(r)
        self._cookie = f"{data['session_name']}={data['sessid']}"
        SESSION_CACHE.parent.mkdir(parents=True, exist_ok=True)
        SESSION_CACHE.write_text(json.dumps({"cookie": self._cookie, "ts": time.time()}))

    def _ensure_session(self) -> str:
        if self._cookie:
            return self._cookie
        if SESSION_CACHE.exists():
            cached = json.loads(SESSION_CACHE.read_text())
            if time.time() - cached.get("ts", 0) < 20 * 3600:
                self._cookie = cached["cookie"]
                return self._cookie
        self._login()
        return self._cookie

    # -- requests --------------------------------------------------------
    def _get(self, path: str, **params: Any) -> dict:
        url = f"{BASE}/services/json/{path}?" + urllib.parse.urlencode(params)
        for attempt in (1, 2):
            req = urllib.request.Request(
                url, headers={"Cookie": self._ensure_session(), "User-Agent": UA}
            )
            try:
                with urllib.request.urlopen(req, timeout=30) as r:
                    return json.load(r)
            except urllib.error.HTTPError as e:
                if e.code in (401, 403) and attempt == 1:
                    self._cookie = None
                    SESSION_CACHE.unlink(missing_ok=True)
                    continue
                raise
        raise RuntimeError("unreachable")

    def _paged(self, path: str, key: str, *, pause: float = 0.0, **params: Any) -> list[dict]:
        """Every record of a listing, PAGE at a time until a short page.

        `pause` sleeps after each page, for long sweeps (tourscan/amplan).
        """
        out: list[dict] = []
        offset = 0
        while True:
            batch = self._get(path, **params, limit=PAGE, offset=offset).get(key) or []
            out.extend(batch)
            if pause:
                time.sleep(pause)
            if len(batch) < PAGE:
                return out
            offset += PAGE

    def events(self, *, start_date: str, end_date: str, tier: str | None = None,
               pause: float = 0.0, **extra: Any) -> list[dict]:
        """All events (of one tier, or every tier) within a date range."""
        if tier is not None:
            extra = {"tier": tier, **extra}
        return self._paged("event", "events", pause=pause,
                           **extra, start_date=start_date, end_date=end_date)

    def players(self, pdga_numbers: list[int]) -> list[dict]:
        """Player records (incl. `country`, unless private) for up to 200
        PDGA numbers in one request (the API takes a comma-separated list)."""
        if not pdga_numbers:
            return []
        if len(pdga_numbers) > PAGE:
            raise ValueError(f"at most {PAGE} pdga numbers per request")
        data = self._get("players", pdga_number=",".join(str(int(p)) for p in pdga_numbers),
                         limit=PAGE)
        return data.get("players") or []

    def player_history(self, pdga_number: int) -> list[dict]:
        """Season stats for one player: a record per year and division played
        (dgpt/ageest.py reads its year and division_code)."""
        return self._paged("player-statistics", "players", pdga_number=int(pdga_number))

    def player_statistics(self, *, year: int, division_code: str) -> list[dict]:
        """Season stats (incl. current rating) for every player in a division."""
        return self._paged("player-statistics", "players",
                           year=year, division_code=division_code)
