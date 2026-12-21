"""The overview page (``index.html``): the headline, the map and the flagged gauges.

Everything comes from :class:`~gaugewatch.site.model.SiteModel`; this module never
judges a gauge itself. The wording stays careful until accuracy is measured (M3): a
gauge is "flagged as silent", "late" or "far outside its record", never "broken".
"""

from datetime import date, datetime, timedelta
from html import escape

from gaugewatch.history import ProblemHistory
from gaugewatch.rules import LATE_AFTER, OUT_OF_RANGE_MARGIN, STALE_AFTER, Freshness
from gaugewatch.site import layout
from gaugewatch.site.build import SiteInput
from gaugewatch.site.history import SiteHistory, build_history
from gaugewatch.site.map import MapPoint, gauge_map, map_summary
from gaugewatch.site.model import (
    MIN_HISTORY_HOURS,
    GaugeHealth,
    Health,
    SiteModel,
    build_model,
)
from gaugewatch.site.paths import gauge_path

PATH = "index.html"
DOWNSTREAM = "Downstream Stage"
# Data older than this when the site is built is called out as old.
OLD_DATA_AFTER = timedelta(hours=2)

_LATE_HOURS = int(LATE_AFTER.total_seconds() // 3600)
_STALE_HOURS = int(STALE_AFTER.total_seconds() // 3600)
_MARGIN_PERCENT = round(OUT_OF_RANGE_MARGIN * 100)

# The short rule in each table row's badge; kept short, as it repeats on every row.
_FLAG_LABELS = {
    Health.STALE: f"Silent {_STALE_HOURS} h+",
    Health.LATE: f"Late {_LATE_HOURS} h+",
    Health.OUT_OF_RANGE: "Far outside record",
}
_RULES = {
    Health.STALE: f"no reading for {_STALE_HOURS} hours or more",
    Health.LATE: f"no reading for {_LATE_HOURS} hours or more",
    Health.OUT_OF_RANGE: (
        "the latest reading lies beyond the record by more than "
        f"{_MARGIN_PERCENT}% of the recorded range"
    ),
}


def build(site: SiteInput) -> dict[str, str]:
    """Return ``index.html``, the overview of every judged level gauge."""
    latest = site.latest
    model = build_model(site)
    body = overview_body(
        model,
        built_at=site.built_at,
        measures_read=len(latest.readings) if latest else 0,
        history=build_history(site, model),
    )
    return {PATH: layout.page(layout.SITE_NAME, body, current=PATH)}


def overview_body(
    model: SiteModel,
    *,
    built_at: datetime,
    measures_read: int = 0,
    history: SiteHistory | None = None,
) -> str:
    """Return the overview's ``<main>`` contents.

    Args:
        model: The site model.
        built_at: When the site is being built, to say how old the data is.
        measures_read: How many measures the latest collection read, of every kind.
        history: The problems' history; None or unavailable if there's none.
    """
    history = history or SiteHistory(available=False)
    parts = [
        '<span class="gw-kicker">England\'s river gauges</span>',
        "<h1>Which river gauges can we trust right now?</h1>",
        f'<p class="gw-lede">{headline(model)}</p>',
        accuracy_note(),
        collected(model, built_at=built_at, measures_read=measures_read),
        *data_callouts(model),
    ]
    if model.gauges:
        parts += [
            figures(model),
            coverage(model),
            gauge_map_section(model),
            changes_section(model, history),
            flag_section(model, Health.STALE, history),
            flag_section(model, Health.OUT_OF_RANGE, history),
            flag_section(model, Health.LATE, history),
        ]
    parts += [what_we_check(), _style_guide_link()]
    return "\n".join(parts)


# The headline and the notes around it


def headline(model: SiteModel) -> str:
    """Return the one headline sentence, as HTML."""
    if model.taken_at is None:
        return "No data has been collected yet, so no gauge has been checked."
    if not model.has_stations:
        return (
            "The station list isn't available yet, so no gauge can be named or checked."
        )
    if not model.judged:
        return (
            f"None of the {_count(len(model.gauges), 'river-level gauge')} had a "
            "reading in the latest data, so none could be checked."
        )
    flagged = len(model.flagged)
    verb, its = _agree(flagged, "is", "are"), _agree(flagged, "its", "their")
    return (
        f"Right now, <strong>{flagged:,}</strong> of the "
        f"{_count(model.judged, 'river-level gauge')} Gaugewatch could check "
        f"{verb} flagged as silent, late or far outside {its} record."
    )


def accuracy_note() -> str:
    """Return the visible note that the flags' accuracy isn't measured yet."""
    return layout.callout(
        "<p>A flag means a gauge's data looks silent, late or far outside its "
        "record. It isn't proof of a fault: readings can be delayed on the way, and "
        "records can be incomplete. How often the flags are right hasn't been "
        'measured yet. The <a href="method.html">method</a> explains the checks.</p>',
        title="Accuracy isn't measured yet",
    )


def collected(model: SiteModel, *, built_at: datetime, measures_read: int) -> str:
    """Say when the data was collected, and plainly if that's over 2 hours ago."""
    if model.taken_at is None:
        return '<p class="gw-muted">No data collected yet.</p>'
    text = (
        f"Data collected {_time(model.taken_at)}, "
        f"from {_count(measures_read, 'measure')}."
    )
    age = built_at - model.taken_at
    if age > OLD_DATA_AFTER:
        text += (
            f" <strong>That's {_duration(age)} before this page was built</strong>, "
            "so the latest hourly collections may have failed. The flags describe "
            "the gauges as they were then."
        )
    return f'<p class="gw-muted">{text}</p>'


def data_callouts(model: SiteModel) -> list[str]:
    """Return calm callouts for missing or thin data; empty when all is well."""
    if model.taken_at is None:
        return [
            layout.callout(
                "<p>Gaugewatch collects readings every hour. This page fills in "
                "after the first collection.</p>",
                title="No data yet",
            )
        ]
    if not model.has_stations:
        return [
            layout.callout(
                "<p>Readings were collected, but the list of stations wasn't "
                "available, so the readings can't be matched to named gauges. It is "
                "fetched again with the next collection.</p>",
                title="No station list yet",
            )
        ]
    if model.short_history:
        history = timedelta(hours=model.history_hours)
        return [
            layout.callout(
                f"<p>So far the collections span {_duration(history)}; Gaugewatch "
                f"aims for at least {MIN_HISTORY_HOURS} hours. The "
                "checks use each gauge's latest reading, so the flags still apply, "
                "but each gauge's history is short until more collections "
                "arrive.</p>",
                title="Short history",
            )
        ]
    return []


# Numbers and the map


def figures(model: SiteModel) -> str:
    """Return the headline numbers: silent, late, far outside, healthy."""
    numbers = [
        (
            model.stale,
            f"flagged as silent: no reading for {_STALE_HOURS} hours or more.",
            "stale",
        ),
        (model.late, f"late: no reading for {_LATE_HOURS} hours or more.", "late"),
        (model.out_of_range, "far outside their record.", "out-of-range"),
        (model.healthy, "healthy: a recent reading and nothing flagged.", "healthy"),
    ]
    items = "\n".join(
        layout.headline_number(f"{value:,}", label, health=health)
        for value, label, health in numbers
    )
    return f'<div class="gw-figures">\n{items}\n</div>'


def coverage(model: SiteModel) -> str:
    """Say honestly which gauges weren't judged, or had no reading."""
    sentences = [
        (
            f"{_count(model.unknown, 'gauge')} had no reading in the latest data, "
            f"so {_agree(model.unknown, 'its', 'their')} health is unknown."
        ),
        (
            f"{_count(model.not_judged, 'gauge')} at suspended or closed stations "
            f"{_agree(model.not_judged, 'is', 'are')} not judged."
        ),
    ]
    if bad := model.bad_records:
        sentences.append(
            f"{_count(bad, 'gauge')} {_agree(bad, 'has', 'have')} a range on "
            "record that looks wrong (the lowest isn't below the highest), so "
            f"{_agree(bad, 'that range was', 'those ranges were')} not checked."
        )
    return f'<p class="gw-muted">{" ".join(sentences)}</p>'


def map_points(model: SiteModel) -> list[MapPoint]:
    """Return a map point for every gauge with coordinates; flagged ones link."""
    flagged = {g.measure_id for g in model.flagged}
    return [
        MapPoint(
            easting=g.station.easting,
            northing=g.station.northing,
            health=g.health.value,
            label=gauge_label(g),
            href=gauge_path(g.measure_id) if g.measure_id in flagged else None,
        )
        for g in model.gauges
        if g.station.easting is not None and g.station.northing is not None
    ]


def gauge_map_section(model: SiteModel) -> str:
    """Return the map with its caption, a key and the count of unplaced gauges."""
    points = map_points(model)
    svg = gauge_map(
        points,
        title="Map of river-level gauges by health",
        description=map_summary(points),
    )
    unplaced = len(model.gauges) - len(points)
    missing = ""
    if unplaced:
        missing = (
            f" {_count(unplaced, 'gauge')} {_agree(unplaced, 'has', 'have')} no "
            f"coordinates, so {_agree(unplaced, 'it is', 'they are')} not on the map."
        )
    key = " ".join(
        layout.health_badge(health.value, label)
        for health, label in (
            (Health.HEALTHY, "Healthy"),
            (Health.LATE, "Late"),
            (Health.STALE, "Flagged as silent"),
            (Health.OUT_OF_RANGE, "Far outside its record"),
            (Health.UNKNOWN, "No reading"),
        )
    )
    return f"""<section class="gw-section" aria-labelledby="gw-map-heading">
<h2 id="gw-map-heading">Where the gauges are</h2>
<figure>
{svg}
<figcaption>Each dot is a gauge. Flagged gauges are drawn larger, on top, and
link to their own page.{missing}</figcaption>
</figure>
<p>{key}</p>
</section>"""


# The flagged gauges


def flagged_rows(model: SiteModel, health: Health) -> list[GaugeHealth]:
    """Return the gauges with this health: longest silent or furthest out first."""
    gauges = [g for g in model.gauges if g.health is health]
    if health is Health.OUT_OF_RANGE:
        return sorted(gauges, key=lambda g: -g.range.beyond if g.range else 0.0)
    return sorted(
        gauges, key=lambda g: -g.freshness.age if g.freshness else timedelta()
    )


# Each flag's heading, its table's order, and the sentence when no gauge has it.
_SECTIONS = {
    Health.STALE: (
        "Gauges flagged as silent",
        "longest silent first",
        "No gauges are flagged as silent right now.",
    ),
    Health.OUT_OF_RANGE: (
        "Gauges far outside their record",
        "furthest out first",
        "No gauges are far outside their record right now.",
    ),
    Health.LATE: (
        "Late gauges",
        "longest wait first",
        "No gauges are late right now.",
    ),
}
_NUMBER_HEADINGS = {
    Health.STALE: "Hours since last reading",
    Health.OUT_OF_RANGE: "Latest reading",
    Health.LATE: "Hours since last reading",
}


def flag_section(
    model: SiteModel, health: Health, history: SiteHistory | None = None
) -> str:
    """Return a heading and a table of the gauges with this flag, or a sentence."""
    title, order, none = _SECTIONS[health]
    anchor = f"gw-{health.value}-heading"
    gauges = flagged_rows(model, health)
    if gauges:
        content = flag_table(
            gauges, health, caption=f"{title}, {order}", history=history
        )
    else:
        content = f"<p>{none}</p>"
    return f"""<section class="gw-section" aria-labelledby="{anchor}">
<h2 id="{anchor}">{title}</h2>
<p>The rule: {_RULES[health]}.</p>
{content}
</section>"""


def flag_table(
    gauges: list[GaugeHealth],
    health: Health,
    *,
    caption: str,
    history: SiteHistory | None = None,
) -> str:
    """Return a table of flagged gauges, one row each, in the given order."""
    history = history or SiteHistory(available=False)
    rows = "\n".join(flag_row(g, history) for g in gauges)
    return f"""<div class="gw-table-wrap">
<table>
<caption>{escape(caption)}</caption>
<thead><tr><th scope="col">Station</th><th scope="col">River</th>
<th scope="col">Rule</th><th scope="col" class="gw-num">{_NUMBER_HEADINGS[health]}</th>
<th scope="col">Evidence</th><th scope="col">Flagged for</th>
<th scope="col">Gauge page</th></tr></thead>
<tbody>
{rows}
</tbody>
</table>
</div>"""


def flag_row(gauge: GaugeHealth, history: SiteHistory | None = None) -> str:
    """Return one table row for a flagged gauge, with ``data-health`` for scripts."""
    history = history or SiteHistory(available=False)
    label = escape(gauge_label(gauge))
    river = escape(gauge.station.river) if gauge.station.river else "Not recorded"
    badge = layout.health_badge(gauge.health.value, _FLAG_LABELS[gauge.health])
    # The row header gives the link its context, so the text can be short.
    link = f'<a href="{escape(gauge_path(gauge.measure_id))}">Gauge page</a>'
    return (
        f'<tr data-health="{gauge.health.value}"><th scope="row">{label}</th>'
        f"<td>{river}</td><td>{badge}</td>"
        f'<td class="gw-num">{escape(number_cell(gauge))}</td>'
        f"<td>{escape(evidence(gauge))}</td>"
        f"<td>{escape(flagged_for(gauge, history))}</td><td>{link}</td></tr>"
    )


def flagged_for(gauge: GaugeHealth, history: SiteHistory) -> str:
    """Return how long the gauge's flag has lasted, such as "3 days, since 12 Dec"."""
    if not history.available:
        return "No history yet"
    wanted = "range" if gauge.health is Health.OUT_OF_RANGE else "freshness"
    for problem in history.current(gauge.measure_id):
        if problem.rule.value == wanted:
            return lasted(problem)
    return "No history yet"  # pragma: no cover - a flagged gauge always has one


def lasted(problem: ProblemHistory) -> str:
    """Return how long a problem lasted, such as "at least 2 days, since 9 Dec"."""
    days = _count(problem.days_unhealthy, "day")
    since = f"since {short_day(problem.since)}"
    return f"at least {days}, {since}" if problem.uncertain else f"{days}, {since}"


# Changes since the previous daily summary

# What each flagged state is called in the changes tables.
STATE_LABELS = {
    "late": "Late",
    "stale": "Flagged as silent",
    "out-of-range": "Far outside its record",
}


def changes_section(model: SiteModel, history: SiteHistory) -> str:
    """Return the new and resolved problems since the previous daily summary."""
    heading = "Changes since yesterday"
    if not history.available:
        body = (
            "<p>The daily history wasn't available for this build, so changes "
            "since yesterday can't be shown.</p>"
        )
    elif history.previous is None:
        body = (
            "<p>Gaugewatch's daily history starts today, so changes since "
            "yesterday will show from tomorrow.</p>"
        )
    else:
        if history.gap:
            heading = f"Changes since {short_day(history.previous)}"
        body = _changes(model, history, history.previous)
    return f"""<section class="gw-section" aria-labelledby="gw-changes-heading">
<h2 id="gw-changes-heading">{heading}</h2>
{body}
</section>"""


def _changes(model: SiteModel, history: SiteHistory, previous: date) -> str:
    new, resolved, ongoing = history.new, history.resolved, history.ongoing
    noun = _agree(len(new), "problem", "problems")
    counts = (
        f"<p>Since the daily summary of {long_day(previous)}: "
        f"<strong>{len(new):,}</strong> new {noun}, "
        f"<strong>{len(resolved):,}</strong> resolved and "
        f"<strong>{len(ongoing):,}</strong> ongoing.</p>"
    )
    parts = [counts]
    if history.gap:
        parts.append(
            f"<p>There's no daily summary between {long_day(previous)} and today, "
            "for example after a failed run, so a new problem may have started "
            "on a missing day.</p>"
        )
    names = {g.measure_id: gauge_label(g) for g in model.gauges}
    if new:
        parts.append(_change_table(new, names, caption="New problems", linked=True))
    if resolved:
        parts.append(
            _change_table(resolved, names, caption="Resolved problems", linked=False)
        )
    return "\n".join(parts)


def _change_table(
    problems: tuple[ProblemHistory, ...],
    names: dict[str, str],
    *,
    caption: str,
    linked: bool,
) -> str:
    """Return a table of new problems (linking their pages) or resolved ones."""
    rows = []
    for problem in problems:
        name = escape(names.get(problem.measure_id, problem.measure_id))
        label = STATE_LABELS[problem.state]
        if linked:
            href = escape(gauge_path(problem.measure_id))
            name = f'<a href="{href}">{name}</a>'
        rows.append(
            f'<tr><th scope="row">{name}</th><td>{label}</td>'
            f"<td>{escape(lasted(problem))}</td></tr>"
        )
    lasted_heading = "Flagged for" if linked else "It lasted"
    return f"""<div class="gw-table-wrap">
<table>
<caption>{caption}</caption>
<thead><tr><th scope="col">Station</th><th scope="col">Problem</th>
<th scope="col">{lasted_heading}</th></tr></thead>
<tbody>
{chr(10).join(rows)}
</tbody>
</table>
</div>"""


def short_day(day: date) -> str:
    """Return a day such as "9 Dec"."""
    return f"{day.day} {day:%b}"


def long_day(day: date) -> str:
    """Return a day such as "9 Dec 2026"."""
    return f"{day.day} {day:%b %Y}"


def gauge_label(gauge: GaugeHealth) -> str:
    """Return the station's name, marking a downstream gauge so two rows differ.

    Such as "Bourton Dickler (downstream)" for a "Downstream Stage" measure.
    """
    if gauge.measure.qualifier == DOWNSTREAM:
        return f"{gauge.station.label} (downstream)"
    return gauge.station.label


def number_cell(gauge: GaugeHealth) -> str:
    """Return the numeric cell: the latest value if out of range, else hours silent."""
    if gauge.health is Health.OUT_OF_RANGE and gauge.range is not None:
        return _value(gauge.range.value, gauge.measure.unit)
    age = gauge.freshness.age if gauge.freshness else timedelta()
    return f"{int(age.total_seconds() // 3600):,}"


def evidence(gauge: GaugeHealth) -> str:
    """Return the plain-text evidence for a flag.

    Such as "last reading 3 days ago, 14 Dec 2026 09:00 UTC" or "0.92 m, 0.10 m
    above the highest on record (0.82 m)".
    """
    fresh = gauge.freshness
    last = (
        f"last reading {_duration(fresh.age)} ago, {_plain_time(fresh.last_reading)}"
        if fresh
        else "no reading"
    )
    judged = gauge.range
    if gauge.health is not Health.OUT_OF_RANGE or judged is None:
        return last
    unit = gauge.measure.unit
    if judged.value > judged.record_high:
        side = (
            f"{_value(judged.value - judged.record_high, unit)} above the highest "
            f"on record ({_value(judged.record_high, unit)})"
        )
    else:
        side = (
            f"{_value(judged.record_low - judged.value, unit)} below the lowest "
            f"on record ({_value(judged.record_low, unit)})"
        )
    text = f"{_value(judged.value, unit)}, {side}"
    if fresh and fresh.freshness is not Freshness.FRESH:
        text += f"; {last}"
    return text


def what_we_check() -> str:
    """Return the short explanation of what Gaugewatch checks."""
    return f"""<section class="gw-section" aria-labelledby="gw-checks-heading">
<h2 id="gw-checks-heading">What Gaugewatch checks</h2>
<p>Every hour, Gaugewatch reads the latest value from each Environment Agency
river-level gauge. It flags a gauge as late when its latest reading is
{_LATE_HOURS} hours old or more, and as silent from {_STALE_HOURS} hours. It flags a
reading as far outside its record when it lies beyond the highest or lowest level on
record by more than {_MARGIN_PERCENT}% of the recorded range.</p>
</section>"""


def _style_guide_link() -> str:
    return (
        '<p class="gw-small gw-muted">How the site looks is set out in the '
        '<a href="style-guide.html">style guide</a>.</p>'
    )


# Small formatting helpers


def _count(n: int, noun: str) -> str:
    return f"{n:,} {_agree(n, noun, noun + 's')}"


def _agree(n: int, one: str, many: str) -> str:
    """Return the word that agrees with ``n``: ``one`` for exactly 1, else ``many``."""
    return one if n == 1 else many


def _duration(span: timedelta) -> str:
    """Round down to whole hours under 2 days, else to whole days."""
    hours = int(span.total_seconds() // 3600)
    if hours < 1:
        return "less than an hour"
    if hours < 48:
        return _count(hours, "hour")
    return _count(hours // 24, "day")


def _plain_time(when: datetime) -> str:
    return f"{when.day} {when:%b %Y %H:%M} UTC"


def _time(when: datetime) -> str:
    return f'<time datetime="{when.isoformat()}">{_plain_time(when)}</time>'


def _value(value: float, unit: str | None) -> str:
    return f"{value:,.2f} {unit}" if unit else f"{value:,.2f}"
