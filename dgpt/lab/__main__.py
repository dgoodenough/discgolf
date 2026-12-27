"""python -m dgpt.lab [--season 2026] [--report PATH]"""
from __future__ import annotations

import argparse
from pathlib import Path

from . import backtest, data


def main() -> None:
    ap = argparse.ArgumentParser(description="Backtest candidate score models on the round archive.")
    ap.add_argument("--season", type=int, default=2026)
    ap.add_argument("--report", type=Path, help="write the markdown report here (default: print it)")
    args = ap.parse_args()
    events = data.load(args.season)
    if not events:
        raise SystemExit(f"no archived events for {args.season} (python -m dgpt.archive --season {args.season})")
    text = backtest.report(backtest.walk_forward(events), args.season)
    if args.report:
        args.report.write_text(text + "\n", encoding="utf-8")
        print(f"wrote {args.report}")
    else:
        print(text)


if __name__ == "__main__":
    main()
