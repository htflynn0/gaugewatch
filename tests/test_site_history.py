"""Tests for history on the site: the overview's changes and gauge pages' dates."""

from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest

from gaugewatch.cli import main
from gaugewatch.history import Change
from gaugewatch.models import Measure, Reading, StageScale, Station, StationStatus
from gaugewatch.site.build import SiteInput, load_input
from gaugewatch.site.history import SiteHistory, build_history
from gaugewatch.site.model import build_model
from gaugewatch.site.pages import gauge, overview
from gaugewatch.site.paths import gauge_path
from gaugewatch.snapshots import Snapshot, write_snapshot
from gaugewatch.summary import Rule, SummaryRow, write_summary

NOW = datetime(2026, 12, 15, 18, 0, tzinfo=UTC)
TODAY = NOW.date()
SCALE = StageScale(0.2, 1.0, 0.0, 2.0)
F, R = Rule.FRESHNESS, Rule.RANGE


def mid(ref: str) -> str:
    return f"http://ea/id/measures/{ref}-m"


def station(ref: str) -> Station:
    measure = Measure(mid(ref), "level", 900, "m", "Stage")
    return Station(
        ref,
        ref.title(),
        "River Test",
        StationStatus.ACTIVE,
        (measure,),
        SCALE,
        None,
        400_000.0,
        300_000.0,
    )


def reading(ref: str, age_hours: float, value: float = 1.0) -> Reading:
    return Reading(mid(ref), NOW - timedelta(hours=age_hours), value)


def row(ref: str, state: str, rule: Rule = F) -> SummaryRow:
    return SummaryRow(mid(ref), rule, state, 1.0, NOW, NOW)


STATIONS = tuple(station(ref) for ref in ("ok", "silent", "late", "deep", "fixed"))
READINGS = (
    reading("ok", 0.25),
    reading("silent", 72),
    reading("late", 7),
    reading("deep", 0.25, value=4.0),
    reading("fixed", 0.25),
)
SUMMARIES = {
    date(2026, 12, 13): [row("silent", "stale"), row("fixed", "stale")],
    date(2026, 12, 14): [
        row("ok", "fresh"),
        row("silent", "stale"),
        row("late", "fresh"),
        row("fixed", "stale"),
        row("deep", "within", R),
    ],
    # A summary already written today is replaced by the current snapshot.
    TODAY: [row("ok", "stale")],
}


def site(
    summaries: dict[date, list[SummaryRow]] | None = SUMMARIES,
    *,
    stations: tuple[Station, ...] | None = STATIONS,
    readings: tuple[Reading, ...] | None = READINGS,
) -> SiteInput:
    snapshots = (
        (Snapshot(NOW - timedelta(hours=30), ()), Snapshot(NOW, readings))
        if readings is not None
        else ()
    )
    return SiteInput(
        built_at=NOW,
        snapshots=snapshots,
        stations=stations,
        problems=(),
        summaries=summaries,
    )


def history_of(given: SiteInput) -> SiteHistory:
    return build_history(given, build_model(given))


def page(given: SiteInput) -> str:
    return overview.build(given)["index.html"]


def changes(html: str) -> str:
    start = html.index('aria-labelledby="gw-changes-heading"')
    return html[start : html.index("</section>", start)]


# The history


def test_new_ongoing_and_resolved_from_the_current_snapshot() -> None:
    history = history_of(site())
    assert (history.available, history.today, history.previous, history.gap) == (
        True,
        TODAY,
        date(2026, 12, 14),
        False,
    )
    assert {(p.measure_id, p.change) for p in history.problems} == {
        (mid("silent"), Change.ONGOING),
        (mid("late"), Change.NEW),
        (mid("deep"), Change.NEW),
        (mid("fixed"), Change.RESOLVED),
    }
    assert [p.measure_id for p in history.new] == [mid("deep"), mid("late")]
    assert [p.measure_id for p in history.ongoing] == [mid("silent")]
    assert [p.measure_id for p in history.resolved] == [mid("fixed")]
    (silent,) = history.current(mid("silent"))
    assert (silent.since, silent.days_unhealthy, silent.uncertain) == (
        date(2026, 12, 13),
        3,
        True,
    )
    assert history.current(mid("fixed")) == ()
    assert history.current(mid("ok")) == ()


@pytest.mark.parametrize(
    "given",
    [
        site(None),
        site(readings=None),
        site(stations=None),
    ],
    ids=["no summaries given", "no snapshot", "no station list"],
)
def test_history_is_unavailable_without_its_inputs(given: SiteInput) -> None:
    history = history_of(given)
    assert history == SiteHistory(available=False)
    assert not history.gap
    assert history.current(mid("silent")) == ()


def test_a_missing_day_is_a_gap() -> None:
    history = history_of(site({date(2026, 12, 12): [row("silent", "stale")]}))
    assert (history.previous, history.gap) == (date(2026, 12, 12), True)


# The overview


def test_the_overview_lists_changes_since_yesterday() -> None:
    section = changes(page(site()))
    assert '<h2 id="gw-changes-heading">Changes since yesterday</h2>' in section
    assert (
        "Since the daily summary of 14 Dec 2026: <strong>2</strong> new problems, "
        "<strong>1</strong> resolved and <strong>1</strong> ongoing." in section
    )
    assert "<caption>New problems</caption>" in section
    assert (
        f'<tr><th scope="row"><a href="{gauge_path(mid("late"))}">Late</a></th>'
        "<td>Late</td><td>1 day, since 15 Dec</td></tr>" in section
    )
    assert "<td>Far outside its record</td>" in section
    assert "<caption>Resolved problems</caption>" in section
    assert '<th scope="col">It lasted</th>' in section
    assert (
        '<tr><th scope="row">Fixed</th><td>Flagged as silent</td>'
        "<td>at least 2 days, since 13 Dec</td></tr>" in section
    )
    assert "no daily summary between" not in section


def test_the_flag_tables_say_how_long_each_flag_has_lasted() -> None:
    html = page(site())
    assert "<td>at least 3 days, since 13 Dec</td>" in html
    assert '<th scope="col">Flagged for</th>' in html


def test_one_new_problem_reads_in_the_singular() -> None:
    summaries = {date(2026, 12, 14): [row("silent", "stale"), row("deep", "within", R)]}
    readings = (reading("silent", 72), reading("deep", 0.25, value=4.0))
    section = changes(page(site(summaries, readings=readings)))
    assert "<strong>1</strong> new problem," in section
    assert "Resolved problems" not in section


def test_no_changes_means_no_tables() -> None:
    summaries = {date(2026, 12, 14): [row("ok", "fresh")]}
    section = changes(page(site(summaries, readings=(reading("ok", 0.25),))))
    assert "<strong>0</strong> new problems" in section
    assert "<table>" not in section


def test_after_a_missing_day_the_overview_says_so() -> None:
    section = changes(page(site({date(2026, 12, 12): [row("silent", "stale")]})))
    assert '<h2 id="gw-changes-heading">Changes since 12 Dec</h2>' in section
    assert "no daily summary between 12 Dec 2026 and today" in section


def test_on_the_first_day_changes_show_from_tomorrow() -> None:
    html = page(site({}))
    assert "daily history starts today" in changes(html)
    assert "<td>at least 1 day, since 15 Dec</td>" in html


def test_without_history_the_overview_still_builds_and_says_so() -> None:
    html = page(site(None))
    assert "The daily history wasn't available for this build" in changes(html)
    assert "<td>No history yet</td>" in html


# Gauge pages


def test_a_gauge_page_says_since_when() -> None:
    pages = gauge.build(site())
    silent = pages[gauge_path(mid("silent"))]
    assert (
        "<p>Without a recent reading for at least 3 days, since 13 Dec 2026.</p>"
        in (silent)
    )
    deep = pages[gauge_path(mid("deep"))]
    assert "<p>Far outside its record for 1 day, since 15 Dec 2026.</p>" in deep


def test_a_gauge_page_without_history_says_so() -> None:
    silent = gauge.build(site(None))[gauge_path(mid("silent"))]
    assert "it isn&#x27;t known when this started" in silent


# Loading summaries for a build


def test_load_input_reads_the_summaries_folder(tmp_path: Path) -> None:
    folder = tmp_path / "summaries"
    write_summary(folder / "2026-12-14.csv.gz", [row("silent", "stale")])
    (folder / "2026-12-13.csv.gz").write_bytes(b"broken")
    loaded = load_input(tmp_path / "snapshots", NOW, folder)
    assert loaded.summaries == {date(2026, 12, 14): [row("silent", "stale")]}
    assert [p.item_id for p in loaded.problems] == ["2026-12-13.csv.gz"]
    assert load_input(tmp_path / "snapshots", NOW).summaries is None
    assert load_input(tmp_path / "snapshots", NOW, tmp_path / "none").summaries == {}


def test_build_site_takes_a_summaries_folder(tmp_path: Path) -> None:
    write_snapshot(tmp_path / "snap", NOW, [reading("ok", 0.25)])
    out = tmp_path / "site"
    args = ["build-site", "--snapshots", str(tmp_path / "snap"), "--output", str(out)]
    assert (
        main([*args, "--summaries", str(tmp_path / "summaries")], clock=lambda: NOW)
        == 0
    )
    assert (out / "index.html").is_file()


def test_a_gauge_with_two_problems_shows_each() -> None:
    # Silent since yesterday, and now also far outside its record: it's listed as
    # far outside, so its table row gives that problem's age, and its page both.
    stations = (*STATIONS, station("both"))
    summaries = {
        date(2026, 12, 13): [row("both", "fresh")],
        date(2026, 12, 14): [row("both", "stale"), row("both", "within", R)],
    }
    given = site(summaries, stations=stations, readings=(reading("both", 72, 4.0),))
    html = page(given)
    out_of_range = html[html.index('aria-labelledby="gw-out-of-range-heading"') :]
    assert (
        "<td>1 day, since 15 Dec</td>" in out_of_range[: out_of_range.index("</table>")]
    )
    both = gauge.build(given)[gauge_path(mid("both"))]
    assert (
        "<p>Without a recent reading for 2 days, since 14 Dec 2026. "
        "Far outside its record for 1 day, since 15 Dec 2026.</p>" in both
    )
