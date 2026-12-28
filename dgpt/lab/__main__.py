"""python -m dgpt.lab [--seasons 2025 2026] [--report PATH] [--ratings capture]"""
from __future__ import annotations

import argparse
from pathlib import Path

from . import backtest, data


def main() -> None:
    ap = argparse.ArgumentParser(description="Backtest candidate score models on the round archive.")
    ap.add_argument("--seasons", type=int, nargs="*",
                    help="seasons to walk through (default: every archived one)")
    ap.add_argument("--report", type=Path, help="write the markdown report here (default: print it)")
    ap.add_argument("--ratings", choices=("event", "capture"), default=data.RATINGS,
                    help="event: the rating held at each event (default); capture: the "
                         "rating when the sheet was archived, look-ahead, for comparison only")
    args = ap.parse_args()
    years = args.seasons or data.seasons()
    events = data.load(years, ratings=args.ratings)
    if not events:
        raise SystemExit(f"no archived events for {years} (python -m dgpt.archive --season YEAR)")
    text = backtest.report(backtest.walk_forward(events), years)
    if args.report:
        args.report.write_text(text + "\n", encoding="utf-8")
        print(f"wrote {args.report}")
    else:
        print(text)


if __name__ == "__main__":
    main()
