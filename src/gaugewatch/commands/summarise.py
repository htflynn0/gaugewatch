"""``gaugewatch summarise``: record every judged gauge's state in a daily summary."""

import argparse
import sys
from pathlib import Path
from typing import Any

from gaugewatch.commands.common import Context, add_snapshots_argument, print_problems
from gaugewatch.site.build import load_input
from gaugewatch.site.history import summary_rows
from gaugewatch.site.model import build_model
from gaugewatch.summary import write_summary


def register(subparsers: Any) -> None:
    """Add the ``summarise`` sub-command."""
    parser: argparse.ArgumentParser = subparsers.add_parser(
        "summarise",
        help="record each gauge's state for each rule as a gzipped CSV",
        description=(
            "Judge the most recent snapshot with every rule and write one row per "
            "gauge and rule: its state, latest value and last reading time. Judges "
            "the same gauges as the site: level gauges at stations that aren't "
            "suspended or closed. Makes no network requests."
        ),
    )
    add_snapshots_argument(parser)
    parser.add_argument(
        "--output",
        type=Path,
        required=True,
        help="the summary file to write, such as summaries/2026-12-16.csv.gz",
    )
    parser.set_defaults(handler=run)


def run(args: argparse.Namespace, context: Context) -> int:
    """Write the summary; return 1 without a recent snapshot or a station list."""
    directory: Path = args.snapshots
    site = load_input(directory, context.clock())
    print_problems(site.problems, prefix="gaugewatch: skipped ")
    latest = site.latest
    if latest is None:
        print(
            f"gaugewatch: no snapshot from the last 14 days in {directory}; "
            "run 'gaugewatch collect' first",
            file=sys.stderr,
        )
        return 1
    if site.stations is None:
        print(
            f"gaugewatch: no station list in {directory}, so no gauge can be "
            "judged; run 'gaugewatch collect' first",
            file=sys.stderr,
        )
        return 1
    rows = summary_rows(build_model(site), latest)
    output: Path = args.output
    write_summary(output, rows)
    print(f"Wrote {len(rows):,} summary rows to {output}.")
    return 0
