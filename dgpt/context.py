"""What one refresh knows, read once and handed to every stage.

The refresh used to let each stage re-read the schedule for itself: 22 reads of
the schedule CSV and 7 of the odds-only file in one run, and simulate.run
recomputed the standings refresh had just computed. Now refresh builds one
Context right after schedule.build and passes it down. A stage called on its
own (a test, a command-line tool) builds one from the files on disk with
Context.from_disk(), so every stage still works without a refresh around it.

A Context holds facts, not behaviour: the points schedule, the odds-only
events, which of each is live, the season's roles, and each division's
standings table, computed the first time a stage asks for it. Stages read it;
nothing writes into it.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from functools import cached_property

from . import schedule, season, sideodds, standings


@dataclass
class Context:
    schedule: list[dict]          # the points schedule, as schedule.load() reads it
    side: list[dict]              # odds-only events (sideodds), healed once
    _tables: dict[str, list[dict]] = field(default_factory=dict, repr=False)

    @classmethod
    def from_disk(cls) -> "Context":
        return cls(schedule=schedule.load(), side=sideodds.load_healed())

    @cached_property
    def live(self) -> list[dict]:
        """Points events in progress, by schedule.live_events (grace day included)."""
        return schedule.live_events(self.schedule)

    @cached_property
    def live_tids(self) -> set[int]:
        return {r["tournament_id"] for r in self.live}

    @cached_property
    def side_live(self) -> list[dict]:
        """Odds-only events in progress, by the same window."""
        return schedule.live_events(self.side)

    @cached_property
    def roles(self) -> season.Roles:
        """The season's roles in this schedule. Raises SeasonError when the
        schedule does not fit the spec, the first time it is asked for."""
        return season.roles(self.schedule)

    def standings(self, division: str) -> list[dict]:
        """The division's standings table, computed once per Context."""
        if division not in self._tables:
            self._tables[division] = standings.compute(division, self.schedule)
        return self._tables[division]
