"""``gaugewatch build-site``: build the static site from the snapshot window."""

import argparse
from pathlib import Path
from typing import Any

from gaugewatch.commands.common import Context, add_snapshots_argument, print_problems
from gaugewatch.site.build import load_input, render, write_site

DEFAULT_OUTPUT = Path("_site")


def register(subparsers: Any) -> None:
    """Add the ``build-site`` sub-command."""
    parser: argparse.ArgumentParser = subparsers.add_parser(
        "build-site",
        help="build the static website from the snapshot window",
        description=(
            "Build Gaugewatch's static website from the snapshot window, the "
            "stored station list and, if given, the daily summaries. Makes no "
            "network requests. Build into an empty folder: existing files are "
            "overwritten but never deleted."
        ),
    )
    add_snapshots_argument(parser)
    parser.add_argument(
        "--output",
        type=Path,
        default=DEFAULT_OUTPUT,
        help=f"folder to write the site into (default: {DEFAULT_OUTPUT})",
    )
    parser.add_argument(
        "--summaries",
        type=Path,
        help=(
            "folder of daily summaries (summaries/ on the data branch), for the "
            "history of each problem; without it the site says there's no history"
        ),
    )
    parser.set_defaults(handler=run)


def run(args: argparse.Namespace, context: Context) -> int:
    """Build the site. With no data yet it still builds, and the pages say so."""
    site = load_input(args.snapshots, context.clock(), args.summaries)
    if site.problems:
        print_problems(site.problems, prefix="gaugewatch: note: ")
    count = write_site(render(site), args.output)
    print(f"Wrote {count} file(s) to {args.output}.")
    return 0
