"""Tests for the overview page: headline, numbers, map and flagged-gauge tables."""

import json
import re
from datetime import UTC, datetime, timedelta
from html.parser import HTMLParser
from pathlib import Path

from gaugewatch.models import Measure, Reading, StageScale, Station, StationStatus
from gaugewatch.parse import parse_stations
from gaugewatch.site import layout
from gaugewatch.site.build import ASSETS, SiteInput, render
from gaugewatch.site.map import map_summary
from gaugewatch.site.model import build_model
from gaugewatch.site.pages import overview
from gaugewatch.site.paths import gauge_path
from gaugewatch.snapshots import Snapshot

NOW = datetime(2026, 12, 15, 18, 0, tzinfo=UTC)
DATA = Path(__file__).parent / "data" / "ea"
SCALE = StageScale(0.2, 1.0, 0.0, 2.0)
PAGE_BUDGET = 300_000
VOID = {"meta", "link", "br", "hr", "img", "input", "source", "wbr"}


class _Nesting(HTMLParser):
    """Check that every element is closed, in order."""

    def __init__(self) -> None:
        super().__init__()
        self.stack: list[str] = []

    def handle_starttag(self, tag: str, attrs: object) -> None:
        if tag not in VOID:
            self.stack.append(tag)

    def handle_endtag(self, tag: str) -> None:
        assert self.stack, f"</{tag}> closes nothing"
        assert self.stack.pop() == tag, f"</{tag}> closes the wrong element"


def assert_well_formed(html: str) -> None:
    parser = _Nesting()
    parser.feed(html)
    parser.close()
    assert parser.stack == []


def _station(
    ref: str,
    label: str | None = None,
    *,
    river: str | None = "River Test",
    status: StationStatus = StationStatus.ACTIVE,
    scale: StageScale | None = SCALE,
    unit: str | None = "m",
    at: tuple[float, float] | None = (400_000.0, 300_000.0),
) -> Station:
    measure = Measure(f"http://ea/id/measures/{ref}-m", "level", 900, unit, "Stage")
    easting, northing = at if at else (None, None)
    return Station(
        ref, label or ref, river, status, (measure,), scale, None, easting, northing
    )


def _r(ref: str, age_hours: float, value: float = 1.0) -> Reading:
    return Reading(
        f"http://ea/id/measures/{ref}-m", NOW - timedelta(hours=age_hours), value
    )


def _site(
    stations: list[Station] | None,
    *readings: Reading,
    history_hours: float = 30,
    built_at: datetime = NOW,
) -> SiteInput:
    first = Snapshot(NOW - timedelta(hours=history_hours), ())
    return SiteInput(
        built_at=built_at,
        snapshots=(first, Snapshot(NOW, readings)),
        stations=tuple(stations) if stations is not None else None,
        problems=(),
    )


def _mixed() -> SiteInput:
    stations = [
        _station("ok", "Okford"),
        _station("late", "Latebury"),
        _station("quiet", "Quietham", river=None),
        _station("silent", "Silentwick", at=None),
        _station("high", "Highmoor", unit="mASD"),
        _station("low", "Lowmead", unit=None),
        _station("farstale", "Farstale"),
        _station("bad", "Badrecord", scale=StageScale(None, None, 2.0, 1.0)),
        _station("none", "Nonesuch"),
        _station("shut", "Shutdown", status=StationStatus.CLOSED),
    ]
    return _site(
        stations,
        _r("ok", 0.25),
        _r("late", 7),
        _r("quiet", 72),
        _r("silent", 24 * 30),
        _r("high", 0.25, value=3.5),
        _r("low", 0.25, value=-2.5),
        _r("farstale", 50, value=4.0),
        _r("bad", 0.25),
        _r("shut", 0.25),
    )


def _html(site: SiteInput) -> str:
    return overview.build(site)["index.html"]


def _section(html: str, heading_id: str) -> str:
    start = html.index(f'aria-labelledby="{heading_id}"')
    return html[start : html.index("</section>", start)]


def _rows(table_html: str) -> list[str]:
    return re.findall(r'<tr data-health="[^"]+">.*?</tr>', table_html)


# The page


def test_build_returns_only_the_index_page_using_the_layout() -> None:
    pages = overview.build(_mixed())
    assert list(pages) == ["index.html"]
    html = pages["index.html"]
    assert_well_formed(html)
    assert "<title>Gaugewatch</title>" in html
    assert '<a href="index.html" aria-current="page">Overview</a>' in html
    assert "not endorsed by the Environment Agency" in html


def test_the_overview_is_discovered_as_the_index_page() -> None:
    assert render(_mixed())["index.html"] == _html(_mixed())


def test_the_headline_counts_flagged_gauges_of_those_judged() -> None:
    html = _html(_mixed())
    # 8 have a reading; late, quiet, silent, high, low and farstale are flagged.
    assert (
        '<p class="gw-lede">Right now, <strong>6</strong> of the 8 river-level gauges '
        "Gaugewatch could check are flagged as silent, late or far outside their "
        "record.</p>"
    ) in html
    assert "broken" not in html.lower()
    assert "faulty" not in html.lower()


def test_a_single_flag_reads_in_the_singular() -> None:
    site = _site([_station("late", "Late")], _r("late", 7))
    assert (
        "<strong>1</strong> of the 1 river-level gauge Gaugewatch could check is "
        "flagged as silent, late or far outside its record."
    ) in _html(site)


def test_the_accuracy_note_is_visible_and_links_the_method() -> None:
    html = _html(_mixed())
    note = html[html.index("Accuracy isn&#x27;t measured yet") :]
    assert '<a href="method.html">method</a>' in note[: note.index("</aside>")]
    assert html.index("Accuracy isn") < html.index("gw-figures")


def test_the_headline_numbers() -> None:
    html = _html(_mixed())
    figures = html[html.index('<div class="gw-figures">') :]
    figures = figures[: figures.index("</div>")]
    values = re.findall(r'gw-figure-value gw-([\w-]+)">(\d+)<', figures)
    assert values == [
        ("stale", "2"),
        ("late", "1"),
        ("out-of-range", "3"),
        ("healthy", "2"),
    ]
    assert "flagged as silent: no reading for 48 hours or more." in figures


def test_unknown_not_judged_and_bad_records_are_counted_honestly() -> None:
    html = _html(_mixed())
    assert (
        "1 gauge had no reading in the latest data, so its health is unknown. "
        "1 gauge at suspended or closed stations is not judged. "
        "1 gauge has a range on record that looks wrong (the lowest isn't "
        "below the highest), so that range was not checked."
    ) in html


def test_plural_counts_and_no_bad_records() -> None:
    stations = [_station(f"s{i}") for i in range(2)] + [
        _station(f"c{i}", status=StationStatus.SUSPENDED) for i in range(2)
    ]
    html = _html(_site(stations))
    assert "2 gauges had no reading in the latest data, so their health" in html
    assert "2 gauges at suspended or closed stations are not judged." in html
    assert "range on record" not in html


# When and how much data


def test_says_when_the_data_was_collected() -> None:
    html = _html(_mixed())
    assert (
        'Data collected <time datetime="2026-12-15T18:00:00+00:00">15 Dec 2026 '
        "18:00 UTC</time>, from 9 measures."
    ) in html
    assert "before this page was built" not in html


def test_data_up_to_2_hours_old_is_not_called_out() -> None:
    html = _html(_site([], built_at=NOW + timedelta(hours=2)))
    assert "before this page was built" not in html


def test_says_plainly_when_the_data_is_over_2_hours_old() -> None:
    html = _html(_site([], built_at=NOW + timedelta(hours=5, minutes=30)))
    assert "<strong>That&#x27;s 5 hours before this page was built</strong>" not in html
    assert "<strong>That's 5 hours before this page was built</strong>" in html
    assert "may have failed" in html
    days = _html(_site([], built_at=NOW + timedelta(days=3)))
    assert "That's 3 days before this page was built" in days


def test_no_snapshot_has_a_calm_callout_and_no_map_or_tables() -> None:
    site = SiteInput(built_at=NOW, snapshots=(), stations=None, problems=())
    html = _html(site)
    assert_well_formed(html)
    assert "No data has been collected yet, so no gauge has been checked." in html
    assert "No data collected yet." in html
    assert "No data yet" in html
    assert "<svg" not in html
    assert "<table" not in html
    assert "What Gaugewatch checks" in html


def test_no_station_list_has_a_calm_callout() -> None:
    html = _html(_site(None, _r("ok", 0.25)))
    assert_well_formed(html)
    assert "The station list isn&#x27;t available yet" not in html
    assert "The station list isn't available yet" in html
    assert "No station list yet" in html
    assert "from 1 measure." in html
    assert "<svg" not in html


def test_short_history_has_a_calm_callout() -> None:
    html = _html(_site([_station("ok")], _r("ok", 0.25), history_hours=5))
    assert "Short history" in html
    assert (
        "So far the collections span 5 hours; Gaugewatch aims for at least 24" in html
    )
    single = _html(_site([_station("ok")], _r("ok", 0.25), history_hours=0))
    assert "span less than an hour;" in single
    assert "Short history" not in _html(_mixed())


def test_no_gauge_with_a_reading_says_none_could_be_checked() -> None:
    html = _html(_site([_station("a"), _station("b")]))
    assert_well_formed(html)
    assert (
        "None of the 2 river-level gauges had a reading in the latest data, so "
        "none could be checked."
    ) in html
    assert "No gauges are flagged as silent right now." in html


# The map


def test_every_gauge_with_coordinates_is_on_the_map_and_flagged_ones_link() -> None:
    site = _mixed()
    model = build_model(site)
    points = overview.map_points(model)
    assert len(points) == len(model.gauges) - 1  # Silentwick has no coordinates
    links = {p.label: p.href for p in points}
    assert links["Okford"] is None
    assert links["Nonesuch"] is None
    assert links["Latebury"] == gauge_path("http://ea/id/measures/late-m")
    assert links["Highmoor"] == "gauges/high-m.html"
    html = _html(site)
    assert f'<desc id="gw-map-desc">{map_summary(points)}</desc>' in html
    assert '<a href="gauges/high-m.html"><circle' in html
    assert "1 gauge has no coordinates, so it is not on the map." in html


def test_the_map_says_when_several_gauges_cannot_be_placed() -> None:
    site = _site(
        [_station("a", at=None), _station("b", at=None)], _r("a", 0.25), _r("b", 0.25)
    )
    assert "2 gauges have no coordinates, so they are not on the map." in _html(site)


def test_the_map_mentions_no_missing_gauges_when_all_are_placed() -> None:
    assert "no coordinates" not in _html(_site([_station("a")], _r("a", 0.25)))


# The tables


def test_silent_gauges_are_listed_longest_silent_first() -> None:
    section = _section(_html(_mixed()), "gw-stale-heading")
    assert (
        "<caption>Gauges flagged as silent, longest silent first</caption>" in section
    )
    rows = _rows(section)
    assert [re.search(r'scope="row">([^<]+)<', r)[1] for r in rows] == [  # type: ignore[index]
        "Silentwick",
        "Quietham",
    ]
    assert rows[0] == (
        '<tr data-health="stale"><th scope="row">Silentwick</th>'
        "<td>River Test</td>"
        '<td><span class="gw-badge gw-stale">Silent 48 h+</span></td>'
        '<td class="gw-num">720</td>'
        "<td>last reading 30 days ago, 15 Nov 2026 18:00 UTC</td>"
        "<td>No history yet</td>"
        '<td><a href="gauges/silent-m.html">Gauge page</a></td></tr>'
    )
    assert "<td>Not recorded</td>" in rows[1]
    assert "last reading 3 days ago, 12 Dec 2026 18:00 UTC" in rows[1]
    assert '<th scope="col" class="gw-num">Hours since last reading</th>' in section
    assert "The rule: no reading for 48 hours or more." in section


def test_far_outside_gauges_are_listed_furthest_out_first() -> None:
    section = _section(_html(_mixed()), "gw-out-of-range-heading")
    assert "furthest out first</caption>" in section
    rows = _rows(section)
    labels = [re.search(r'scope="row">([^<]+)<', r)[1] for r in rows]  # type: ignore[index]
    # Lowmead is 2.5 below a 2.0 range, Farstale 2.0 above, Highmoor 1.5 above.
    assert labels == ["Lowmead", "Farstale", "Highmoor"]
    assert '<td class="gw-num">-2.50</td>' in rows[0]
    assert "<td>-2.50, 2.50 below the lowest on record (0.00)</td>" in rows[0]
    assert (
        "<td>4.00 m, 2.00 m above the highest on record (2.00 m); last reading "
        "2 days ago, 13 Dec 2026 16:00 UTC</td>"
    ) in rows[1]
    assert '<td class="gw-num">3.50 mASD</td>' in rows[2]
    assert (
        "<td>3.50 mASD, 1.50 mASD above the highest on record (2.00 mASD)</td>"
        in rows[2]
    )
    assert all('data-health="out-of-range"' in r for r in rows)


def test_late_gauges_have_their_own_table() -> None:
    section = _section(_html(_mixed()), "gw-late-heading")
    (row,) = _rows(section)
    assert 'data-health="late"' in row
    assert '<td class="gw-num">7</td>' in row
    assert "last reading 7 hours ago, 15 Dec 2026 11:00 UTC" in row
    assert "<caption>Late gauges, longest wait first</caption>" in section


def test_tables_are_ordered_silent_then_far_outside_then_late() -> None:
    html = _html(_mixed())
    assert (
        html.index("gw-stale-heading")
        < html.index("gw-out-of-range-heading")
        < html.index("gw-late-heading")
    )


def test_empty_flag_lists_are_sentences_not_tables() -> None:
    html = _html(_site([_station("ok")], _r("ok", 0.25)))
    assert_well_formed(html)
    assert "<table" not in html
    assert "No gauges are flagged as silent right now." in html
    assert "No gauges are far outside their record right now." in html
    assert "No gauges are late right now." in html


def test_station_names_are_escaped() -> None:
    station = _station("x", "Tees <& Co>", river="<b>")
    html = _html(_site([station], _r("x", 7)))
    assert '<th scope="row">Tees &lt;&amp; Co&gt;</th>' in html
    assert "<td>&lt;b&gt;</td>" in html
    assert "<b>" not in html


def test_explains_what_gaugewatch_checks_and_links_the_style_guide() -> None:
    html = _html(_mixed())
    checks = _section(html, "gw-checks-heading")
    assert "6 hours old or more, and as silent from 48 hours" in checks
    assert "by more than 50% of the recorded range" in checks
    assert '<a href="style-guide.html">style guide</a>' in html


def _recorded_site() -> SiteInput:
    """The recorded stations, each measure with a day of hourly readings.

    The recorded readings are for other stations, so here each recorded measure gets
    its own readings: the first stage gauge far outside its record, the downstream
    gauges silent for three days, the rest healthy.
    """
    payload = json.loads((DATA / "stations-full-sample.json").read_text())
    stations, _ = parse_stations(payload)
    measures = [m for st in stations for m in st.measures if m.parameter == "level"]
    far_out = next(m.measure_id for m in measures if m.qualifier == "Stage")
    start = NOW - timedelta(hours=96)

    def reading(measure: Measure, hour: int) -> Reading:
        value = 100.0 if measure.measure_id == far_out else 0.3
        silent = measure.qualifier == overview.DOWNSTREAM
        when = start + timedelta(hours=min(hour, 24) if silent else hour)
        return Reading(measure.measure_id, when, value)

    snapshots = tuple(
        Snapshot(start + timedelta(hours=h), tuple(reading(m, h) for m in measures))
        for h in range(0, 97, 4)
    )
    return SiteInput(
        built_at=NOW, snapshots=snapshots, stations=tuple(stations), problems=()
    )


def test_builds_from_the_recorded_stations() -> None:
    site = _recorded_site()
    html = _html(site)
    assert_well_formed(html)
    model = build_model(site)
    assert model.judged == len(model.gauges) > 0
    assert f"of the {model.judged} river-level gauges" in html
    assert '<th scope="row">Bourton Dickler (downstream)</th>' in html
    assert re.search(r'data-health="out-of-range"><th scope="row">[^<(]+</th>', html)
    assert "last reading 3 days ago" in html
    assert "<svg" in html


def test_a_downstream_gauge_is_named_as_such() -> None:
    station = _station("two")
    down = Measure("http://ea/id/measures/two-d", "level", 900, "m", "Downstream Stage")
    station = Station(
        "two", "Twoford", None, StationStatus.ACTIVE, (*station.measures, down), SCALE
    )
    gauges = build_model(_site([station], _r("two", 7))).gauges
    assert sorted(overview.gauge_label(g) for g in gauges) == [
        "Twoford",
        "Twoford (downstream)",
    ]


# Size


def test_a_realistic_4000_gauge_page_stays_inside_the_budget() -> None:
    """About 10% flagged, as T04's map assumes: 6% silent, 3% late, 1% far out."""
    stations, readings = [], []
    for i in range(4_000):
        ref = f"{i:05d}TH"
        at = (130_000.0 + (i * 7_919) % 530_000, float((i * 104_729) % 650_000))
        name = f"Long station name number {i}"
        stations.append(_station(ref, name, river="River Thames", at=at))
        kind = i % 100
        if kind < 4:
            continue  # no reading
        if kind < 10:
            readings.append(_r(ref, 24 * (2 + i % 60)))
        elif kind < 13:
            readings.append(_r(ref, 8))
        elif kind < 14:
            readings.append(_r(ref, 0.25, value=5.0))
        else:
            readings.append(_r(ref, 0.25))
    site = _site(stations, *readings)
    assert len(build_model(site).flagged) == 400
    html = _html(site)
    assert_well_formed(html)
    assert len(html.encode()) < PAGE_BUDGET


# What the site script (assets/site.js) relies on


def test_the_script_names_each_health_as_the_map_key_does() -> None:
    script = (Path(str(ASSETS)) / "site.js").read_text(encoding="utf-8")
    block = script[script.index("HEALTH_WORDS = {") : script.index("};")]
    words = dict(re.findall(r'"?([\w-]+)"?: "([^"]+)"', block))
    assert set(words) == {"healthy", "late", "stale", "out-of-range", "unknown"}
    key = _section(_html(_mixed()), "gw-map-heading")
    for health, label in words.items():
        assert layout.health_badge(health, label) in key


def test_each_flagged_row_links_the_same_page_as_its_map_dot() -> None:
    html = _html(_mixed())
    map_links = re.findall(r'<a href="([^"]+)"><circle class="gw-map-dot', html)
    row_links = [
        re.search(r'<a href="([^"]+)">Gauge page</a>', row).group(1)  # type: ignore[union-attr]
        for row in _rows(html)
    ]
    assert map_links and row_links
    assert set(map_links) <= set(row_links)
