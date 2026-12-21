"""A page for each flagged gauge: what the rule found, the evidence, and the station.

Each page lives at :func:`gaugewatch.site.paths.gauge_path` of its measure. Pages
read the site model and never judge gauges themselves; the rule thresholds shown
come from the constants in :mod:`gaugewatch.rules`.
"""

from datetime import datetime, timedelta
from html import escape
from urllib.parse import quote

from gaugewatch.models import Station
from gaugewatch.rules import (
    LATE_AFTER,
    OUT_OF_RANGE_MARGIN,
    STALE_AFTER,
    RangeJudgement,
    scale_for,
)
from gaugewatch.site import charts, layout
from gaugewatch.site.build import SiteInput
from gaugewatch.site.history import SiteHistory, build_history
from gaugewatch.site.model import GaugeHealth, Health, build_model
from gaugewatch.site.paths import gauge_path
from gaugewatch.snapshots import WINDOW
from gaugewatch.summary import Rule

PATH_TO_ROOT = "../"
CHART_ID = "gw-gauge-chart"
STATION_API = "https://environment.data.gov.uk/flood-monitoring/id/stations/"
WINDOW_DAYS = WINDOW.days

BADGE_LABELS = {
    Health.LATE: "Late",
    Health.STALE: "Flagged as silent",
    Health.OUT_OF_RANGE: "Far outside its record",
}
SCALE_NAMES = {"Stage": "stage", "Downstream Stage": "downstage"}


def build(site: SiteInput) -> dict[str, str]:
    """Return one page per flagged gauge, by its site path."""
    model = build_model(site)
    history = build_history(site, model)
    return {
        gauge_path(gauge.measure_id): gauge_page(gauge, history)
        for gauge in model.flagged
    }


def gauge_page(gauge: GaugeHealth, history: SiteHistory | None = None) -> str:
    """Return the complete HTML page for one gauge."""
    history = history or SiteHistory(available=False)
    label = gauge_name(gauge)
    body = "\n".join(
        (
            f'<p><a href="{PATH_TO_ROOT}index.html">Back to the overview</a></p>',
            f"<h1>{escape(label)}</h1>",
            f"<p>{badge(gauge.health)}</p>",
            f'<p class="gw-lede">{escape(finding(gauge))}</p>',
            f"<p>{escape(started(gauge, history))}</p>",
            accuracy_note(),
            '<section class="gw-section">',
            f"<h2>The last {WINDOW_DAYS} days</h2>",
            chart_section(gauge),
            "</section>",
            '<section class="gw-section">',
            "<h2>Evidence</h2>",
            evidence(gauge),
            "</section>",
            '<section class="gw-section">',
            "<h2>Station details</h2>",
            station_details(gauge.station),
            "</section>",
        )
    )
    return layout.page(
        label,
        body,
        description=f"Gaugewatch's evidence for the river gauge at {label}.",
        path_to_root=PATH_TO_ROOT,
    )


def badge(health: Health) -> str:
    """The health badge for a gauge's page."""
    return layout.health_badge(health.value, badge_label(health))


def badge_label(health: Health) -> str:
    """The badge text for a health, in the site's careful wording."""
    return BADGE_LABELS.get(health, health.value.replace("-", " ").capitalize())


def finding(gauge: GaugeHealth) -> str:
    """One plain sentence saying what the rule found (not yet escaped)."""
    if gauge.health is Health.OUT_OF_RANGE and gauge.range is not None:
        return range_finding(gauge.range, gauge.measure.unit)
    if gauge.freshness is None:
        return "This gauge has no reading in the latest collection."
    ago = format_age(gauge.freshness.age)
    if gauge.health is Health.STALE:
        return f"This gauge has been flagged as silent: its last reading was {ago}."
    return f"This gauge's latest reading is late: it was {ago}."


# Each rule's problem, as the gauge page words it. By rule, not state: a gauge
# that was late and is now silent has one freshness problem, since it went late.
_PROBLEM_NAMES = {
    Rule.FRESHNESS: "Without a recent reading",
    Rule.RANGE: "Far outside its record",
}


def started(gauge: GaugeHealth, history: SiteHistory) -> str:
    """Say since when the gauge has been flagged, from the daily history."""
    if not history.available:
        return "The daily history isn't available, so it isn't known when this started."
    sentences = []
    for problem in history.current(gauge.measure_id):
        days = _plural(problem.days_unhealthy, "day")
        span = f"at least {days}" if problem.uncertain else days
        day = f"{problem.since.day} {problem.since:%b %Y}"
        sentences.append(f"{_PROBLEM_NAMES[problem.rule]} for {span}, since {day}.")
    return " ".join(sentences)


def range_finding(judged: RangeJudgement, unit: str | None) -> str:
    """Say how far a reading lies outside its record, such as ``0.4 m above``."""
    if judged.value > judged.record_high:
        gap, where = judged.value - judged.record_high, "above the highest"
    else:
        gap, where = judged.record_low - judged.value, "below the lowest"
    return (
        "Its latest reading is far outside its record: "
        f"{with_unit(judged.value, unit)}, {with_unit(gap, unit)} {where} "
        "it has recorded."
    )


def accuracy_note() -> str:
    """The visible caveat that the flags' accuracy isn't measured yet."""
    return layout.callout(
        "<p>Gaugewatch hasn't yet measured how often its flags are right. A flag "
        "means the gauge's readings matched a rule, not that the gauge is faulty. "
        f'<a href="{PATH_TO_ROOT}method.html">How the rules work</a>.</p>',
        title="Accuracy isn't measured yet",
    )


def chart_section(gauge: GaugeHealth) -> str:
    """The chart with its caption and data table, or a note if history is short."""
    points = gauge.series
    if len(points) < 2:
        return (
            '<p class="gw-muted">Insufficient history: there are fewer than two '
            f"readings from this gauge in the last {WINDOW_DAYS} days, so there is "
            "no chart yet.</p>"
        )
    unit = gauge.measure.unit
    band = record_band(gauge)
    title = f"Readings at {gauge_name(gauge)}, last {WINDOW_DAYS} days"
    if band is None:
        band_text = "No range on record for this gauge, so no band is shown."
    else:
        band_text = (
            "The shaded band is the range on record, "
            f"{with_unit(band[0], unit)} to {with_unit(band[1], unit)}: the lowest "
            "and highest levels the Environment Agency has recorded here."
        )
    caption = (
        f"Hourly readings over the last {WINDOW_DAYS} days, in UTC. {band_text} "
        "The dot marks the latest reading."
    )
    svg = charts.line_chart(
        points,
        title=title,
        description=caption,
        band=band,
        latest=points[-1],
        unit=unit,
        chart_id=CHART_ID,
    )
    table = charts.data_table(points, caption=title, unit=unit)
    return (
        f'<figure class="gw-chart-figure">\n{svg}\n'
        f"<figcaption>{escape(caption)}</figcaption>\n"
        "<details><summary>Show the readings as a table</summary>\n"
        f'<div class="gw-table-wrap">{table}</div>\n</details>\n</figure>'
    )


def record_band(gauge: GaugeHealth) -> tuple[float, float] | None:
    """The lowest and highest on record, the range the rule judges against."""
    scale = scale_for(gauge.station, gauge.measure)
    if scale is None or scale.min_on_record is None or scale.max_on_record is None:
        return None
    return scale.min_on_record, scale.max_on_record


def gauge_name(gauge: GaugeHealth) -> str:
    """The station's name, saying when this is its downstream gauge.

    A station can have a main and a downstream gauge, each with its own page.
    """
    if gauge.measure.qualifier == "Downstream Stage":
        return f"{gauge.station.label}, downstream gauge"
    return gauge.station.label


def evidence(gauge: GaugeHealth) -> str:
    """The evidence behind the flag, as a description list."""
    unit = gauge.measure.unit
    rows = [
        ("Last reading", last_reading(gauge)),
        ("Range on record", record_range(gauge)),
        ("Rule", rule_text(gauge.health)),
        ("Thresholds", thresholds()),
    ]
    if gauge.range is not None:
        rows.insert(1, ("Value judged", with_unit(gauge.range.value, unit)))
    return description_list(rows)


def last_reading(gauge: GaugeHealth) -> str:
    """When the last reading was, its value, and its age."""
    fresh = gauge.freshness
    if fresh is None:
        return "No reading in the latest collection"
    values = [value for when, value in gauge.series if when == fresh.last_reading]
    value = f", {with_unit(values[-1], gauge.measure.unit)}" if values else ""
    return (
        f"{format_time(fresh.last_reading)}{value} "
        f"({format_age(fresh.age)} when the data was collected)"
    )


def record_range(gauge: GaugeHealth) -> str:
    """The lowest and highest on record, and which scale they come from."""
    scale = scale_for(gauge.station, gauge.measure)
    low = scale.min_on_record if scale else None
    high = scale.max_on_record if scale else None
    if low is None or high is None:
        return "Not recorded for this measure"
    unit = gauge.measure.unit
    name = SCALE_NAMES.get(gauge.measure.qualifier or "", "stage")
    return (
        f"{with_unit(low, unit)} to {with_unit(high, unit)} "
        f"(from the station's {name} scale)"
    )


def rule_text(health: Health) -> str:
    """Which rule flagged the gauge, with its threshold."""
    if health is Health.OUT_OF_RANGE:
        return (
            "Far outside its record: the latest reading lies beyond the range on "
            f"record by more than {OUT_OF_RANGE_MARGIN:.0%} of that range."
        )
    if health is Health.STALE:
        return f"Flagged as silent: no new reading for {hours(STALE_AFTER)} hours."
    return f"Late: no new reading for {hours(LATE_AFTER)} hours."


def thresholds() -> str:
    """Every rule's threshold, read from the rules module."""
    return (
        f"Late after {hours(LATE_AFTER)} hours without a reading; flagged as silent "
        f"after {hours(STALE_AFTER)} hours; far outside its record when beyond it by "
        f"more than {OUT_OF_RANGE_MARGIN:.0%} of its range."
    )


def station_details(station: Station) -> str:
    """The station's river, place, status and a link to the EA's own record."""
    rows = [("Station", station.label), ("Reference", station.reference)]
    if station.river:
        rows.append(("River", station.river))
    if station.easting is not None and station.northing is not None:
        rows.append(
            (
                "Grid reference",
                (
                    f"Easting {station.easting:.0f}, northing {station.northing:.0f} "
                    "(British National Grid)"
                ),
            )
        )
    rows.append(("Status", station.status.value.capitalize()))
    link = (
        f'<a href="{escape(station_url(station))}">The Environment Agency\'s record '
        "for this station</a>"
    )
    return description_list(rows) + f"\n<p>{link}</p>"


def station_url(station: Station) -> str:
    """The station's own record in the EA's flood-monitoring API."""
    return STATION_API + quote(station.reference, safe="")


def description_list(rows: list[tuple[str, str]]) -> str:
    """A ``<dl>`` of plain-text terms and values, all escaped."""
    items = "".join(
        f"<dt>{escape(term)}</dt><dd>{escape(value)}</dd>" for term, value in rows
    )
    return f"<dl>{items}</dl>"


def with_unit(value: float, unit: str | None) -> str:
    """A value to at most three decimals, with its unit if known."""
    text = f"{value:.3f}".rstrip("0").rstrip(".")
    text = "0" if text == "-0" else text
    return f"{text} {unit}" if unit else text


def format_time(when: datetime) -> str:
    """A reading time as ``2026-12-15 18:00 UTC``."""
    return f"{when:%Y-%m-%d %H:%M} UTC"


def format_age(age: timedelta) -> str:
    """An age in words: whole hours below two days, whole days from then."""
    total_hours = int(age.total_seconds() // 3600)
    if total_hours < 48:
        return _plural(max(total_hours, 0), "hour") + " ago"
    return _plural(total_hours // 24, "day") + " ago"


def hours(span: timedelta) -> int:
    """A threshold in whole hours."""
    return int(span.total_seconds() // 3600)


def _plural(count: int, noun: str) -> str:
    return f"{count} {noun}" if count == 1 else f"{count} {noun}s"
