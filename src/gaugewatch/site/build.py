"""Build the static site from the snapshot window and the station list.

Pages are discovered, not registered: every module in :mod:`gaugewatch.site.pages`
that defines ``build(site: SiteInput) -> dict[str, str]`` contributes the files it
returns (path relative to the site root, and its text). Everything under
``site/assets/`` is copied to ``assets/`` unchanged. So a new page is a new file,
and parallel work on different pages never edits the same file.
"""

import importlib
import pkgutil
import shutil
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from importlib.resources import files
from pathlib import Path, PurePosixPath
from types import ModuleType

from gaugewatch.history import load_summaries
from gaugewatch.models import Problem, Station
from gaugewatch.site import pages
from gaugewatch.snapshots import Snapshot, load_window
from gaugewatch.stations import load_stations
from gaugewatch.summary import SummaryRow

ASSETS = files("gaugewatch.site") / "assets"

PageBuilder = Callable[["SiteInput"], dict[str, str]]


@dataclass(frozen=True)
class SiteInput:
    """Everything a page may draw on. Pages must not read files or the network.

    ``summaries`` holds the daily summaries by day, or None if no summaries folder
    was given (so the site can say the history wasn't available).
    """

    built_at: datetime
    snapshots: tuple[Snapshot, ...]
    stations: tuple[Station, ...] | None
    problems: tuple[Problem, ...]
    summaries: Mapping[date, Sequence[SummaryRow]] | None = None

    @property
    def latest(self) -> Snapshot | None:
        """The newest snapshot in the window, if any."""
        return self.snapshots[-1] if self.snapshots else None


class SiteError(Exception):
    """The site can't be built, for example two pages claim the same path."""


def load_input(
    directory: Path, now: datetime, summaries: Path | None = None
) -> SiteInput:
    """Read the window and the stored station list from the snapshot folder.

    Args:
        directory: The snapshot folder.
        now: When the site is being built.
        summaries: A folder of daily summaries, such as ``summaries/`` in a clone
            of the ``data`` branch. A missing folder means no history yet.
    """
    snapshots, problems = load_window(directory, now)
    stored = load_stations(directory)
    days, skipped = load_summaries(summaries) if summaries else (None, [])
    return SiteInput(
        built_at=now,
        snapshots=tuple(snapshots),
        stations=tuple(stored[0]) if stored else None,
        problems=tuple(problems)
        + (tuple(stored[1]) if stored else ())
        + tuple(skipped),
        summaries=days,
    )


def page_modules() -> list[ModuleType]:
    """Return every page module, in name order."""
    found = []
    for info in sorted(pkgutil.iter_modules(pages.__path__), key=lambda i: i.name):
        module = importlib.import_module(f"{pages.__name__}.{info.name}")
        if callable(getattr(module, "build", None)):
            found.append(module)
    return found


def render(
    site: SiteInput, builders: list[PageBuilder] | None = None
) -> dict[str, str]:
    """Run every page builder and return all page files by path.

    Raises:
        SiteError: If two builders produce the same path, or a path escapes the site.
    """
    if builders is None:
        builders = [module.build for module in page_modules()]
    out: dict[str, str] = {}
    for builder in builders:
        for path, text in builder(site).items():
            _check_path(path)
            if path in out:
                msg = f"two pages produce {path}"
                raise SiteError(msg)
            out[path] = text
    return out


def write_site(rendered: dict[str, str], output: Path) -> int:
    """Write the pages and copy the assets into ``output``; return the file count.

    Files already in ``output`` are overwritten but never deleted, so build into an
    empty folder.
    """
    count = 0
    for path, text in sorted(rendered.items()):
        target = output / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
        count += 1
    if ASSETS.is_dir():
        with_assets = Path(str(ASSETS))
        sources = (
            p
            for p in with_assets.rglob("*")
            if p.is_file() and not p.name.startswith(".")
        )
        for source in sorted(sources):
            target = output / "assets" / source.relative_to(with_assets)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, target)
            count += 1
    return count


def _check_path(path: str) -> None:
    pure = PurePosixPath(path)
    if pure.is_absolute() or ".." in pure.parts or not pure.parts:
        msg = f"page path must stay inside the site: {path!r}"
        raise SiteError(msg)
