"""The history the pages show: new, ongoing and resolved problems, and since when.

The site is rebuilt hourly but summaries are written daily, so "today" is the current
snapshot: its judgements become today's summary rows (replacing any summary already
written today) and are tracked against the earlier daily summaries with
:func:`gaugewatch.history.track`. The overview's changes then agree with the rest of
the page.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date

from gaugewatch.history import Change, ProblemHistory, track
from gaugewatch.site.build import SiteInput
from gaugewatch.site.model import SiteModel
from gaugewatch.snapshots import Snapshot
from gaugewatch.summary import SummaryRow, summarise


def summary_rows(model: SiteModel, latest: Snapshot) -> list[SummaryRow]:
    """Return the summary rows for the model's judged gauges, from ``latest``."""
    return summarise(
        latest.readings,
        latest.taken_at,
        [g.freshness for g in model.gauges if g.freshness is not None],
        [g.range for g in model.gauges if g.range is not None],
    )


@dataclass(frozen=True)
class SiteHistory:
    """The problems' history as of the newest snapshot.

    Attributes:
        available: False if no summaries were supplied to the build, or there's no
            snapshot or station list to judge today from.
        today: The day of the newest snapshot (UTC), if any.
        previous: The nearest earlier day with a summary, if any.
        problems: Every new, ongoing and resolved problem, by measure and rule.
    """

    available: bool
    today: date | None = None
    previous: date | None = None
    problems: tuple[ProblemHistory, ...] = ()
    _by_measure: Mapping[str, tuple[ProblemHistory, ...]] = field(
        default_factory=dict, repr=False, compare=False
    )

    @property
    def new(self) -> tuple[ProblemHistory, ...]:
        """Problems flagged today but not on the previous day."""
        return self._with(Change.NEW)

    @property
    def ongoing(self) -> tuple[ProblemHistory, ...]:
        """Problems flagged today and on the previous day."""
        return self._with(Change.ONGOING)

    @property
    def resolved(self) -> tuple[ProblemHistory, ...]:
        """Problems flagged on the previous day but not today."""
        return self._with(Change.RESOLVED)

    @property
    def gap(self) -> bool:
        """Whether the previous summary is older than yesterday."""
        if self.today is None or self.previous is None:
            return False
        return (self.today - self.previous).days > 1

    def current(self, measure_id: str) -> tuple[ProblemHistory, ...]:
        """The measure's problems flagged today (new or ongoing)."""
        return tuple(
            p
            for p in self._by_measure.get(measure_id, ())
            if p.change is not Change.RESOLVED
        )

    def _with(self, change: Change) -> tuple[ProblemHistory, ...]:
        return tuple(p for p in self.problems if p.change is change)


def build_history(site: SiteInput, model: SiteModel) -> SiteHistory:
    """Track today's problems, from the newest snapshot, against the summaries."""
    latest = site.latest
    if site.summaries is None or latest is None or not model.has_stations:
        return SiteHistory(available=False)
    today = latest.taken_at.astimezone(UTC).date()
    days: dict[date, Sequence[SummaryRow]] = {
        day: rows for day, rows in site.summaries.items() if day < today
    }
    days[today] = summary_rows(model, latest)
    problems = tuple(track(days, today))
    by_measure: dict[str, tuple[ProblemHistory, ...]] = {}
    for problem in problems:
        by_measure[problem.measure_id] = (
            *by_measure.get(problem.measure_id, ()),
            problem,
        )
    earlier = [day for day in days if day < today]
    return SiteHistory(
        available=True,
        today=today,
        previous=max(earlier) if earlier else None,
        problems=problems,
        _by_measure=by_measure,
    )
