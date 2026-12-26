"""Draw a one-day state timeline as SVG."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from html import escape

WIDTH = 480
HEIGHT = 60
_X0 = 16
_X1 = 464
_BAR_Y = 35
_FONT = "Roboto,Arial,sans-serif"


@dataclass(frozen=True)
class Style:
    """How a state is drawn. States without a colour are drawn as a thin line."""

    label: str
    color: str | None = None
    line: str = "#8d96a3"


Change = tuple[datetime, str | None]


def segments(
    history: list[Change],
    plan: list[Change],
    start: datetime,
    now: datetime,
    end: datetime,
) -> list[tuple[datetime, datetime, str, bool]]:
    """Return (from, to, state, is_planned) segments, merging equal neighbours.

    The past comes only from history and the future only from the plan.
    A state of None means that nothing is known, and leaves a gap.
    """
    result: list[tuple[datetime, datetime, str, bool]] = []
    for changes, low, high, planned in (
        (history, start, now, False),
        (plan, now, end, True),
    ):
        ordered = sorted(changes, key=lambda change: change[0])
        for index, (begin, state) in enumerate(ordered):
            stop = ordered[index + 1][0] if index + 1 < len(ordered) else high
            begin, stop = max(begin, low), min(stop, high)
            if state is None or stop <= begin:
                continue
            last = result[-1] if result else None
            if last and last[1] == begin and last[2:] == (state, planned):
                result[-1] = (last[0], stop, state, planned)
            else:
                result.append((begin, stop, state, planned))
    return result


def _text(x: float, y: float, size: int, fill: str, content: str, extra: str = "") -> str:
    return (
        f'<text x="{x:.1f}" y="{y}" font-family="{_FONT}" font-size="{size}" '
        f'fill="{fill}" {extra}>{escape(content)}</text>'
    )


def _frame(title: str) -> list[str]:
    return [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {WIDTH} {HEIGHT}" '
        f'width="{WIDTH}" height="{HEIGHT}">',
        f'<rect width="{WIDTH}" height="{HEIGHT}" rx="10" fill="#1b2028"/>',
        _text(_X0, 18, 15, "#ffffff", title),
    ]


def _hours() -> list[str]:
    return [
        _text(
            _X0 + (_X1 - _X0) * hour / 24, 55, 11, "#8d96a3", str(hour),
            f'text-anchor="{ {0: "start", 24: "end"}.get(hour, "middle") }"',
        )
        for hour in (0, 6, 12, 18, 24)
    ]


def render(
    title: str,
    styles: dict[str, Style],
    history: list[Change],
    plan: list[Change],
    current: str | None,
    start: datetime,
    now: datetime,
    end: datetime,
    legend: tuple[str, ...] = (),
) -> str:
    """Return the timeline of one day as an SVG document."""
    day = (end - start).total_seconds()

    def pos(moment: datetime) -> float:
        return _X0 + (_X1 - _X0) * (moment - start).total_seconds() / day

    heading = title
    if legend and current in styles:
        heading = f"{title}: {styles[current].label.lower()}"
    out = _frame(heading)

    x = float(_X1)
    for state in reversed(legend):
        style = styles[state]
        x -= 6.6 * len(style.label)
        out.append(_text(x, 18, 12, "#c3cbd6", style.label))
        x -= 14
        if style.color:
            out.append(f'<circle cx="{x + 5:.1f}" cy="14" r="4.5" fill="{style.color}"/>')
        else:
            out.append(f'<path d="M{x - 1:.1f} 14h11" stroke="{style.line}" stroke-width="2"/>')
        x -= 10
    if not legend:
        style = styles.get(current or "")
        out.append(
            _text(
                _X1, 18, 14, (style.color if style and style.color else "#c3cbd6"),
                style.label if style else "Ei tietoa",
                'text-anchor="end" font-weight="700"',
            )
        )

    for begin, stop, state, planned in segments(history, plan, start, now, end):
        style = styles.get(state, Style(state))
        a, b = pos(begin), pos(stop)
        opacity = "0.55" if planned else "1"
        out.append(
            f'<path d="M{a:.1f} {_BAR_Y}H{b:.1f}" stroke="{style.color or style.line}" '
            f'stroke-width="2" opacity="{opacity}"/>'
        )
        if style.color:
            width = max(b - a, 3)
            out.append(
                f'<rect x="{a:.1f}" y="{_BAR_Y - 6}" width="{width:.1f}" height="12" '
                f'rx="{min(6, width / 2):.1f}" fill="{style.color}" opacity="{opacity}"/>'
            )

    x = pos(now)
    out.append(f'<path d="M{x:.1f} {_BAR_Y - 9}v18" stroke="#ffffff" stroke-width="2"/>')
    out.extend(_hours())
    out.append("</svg>")
    return "".join(out)


class PowerBins:
    """Time-weighted average power in fixed slots."""

    def __init__(self, slot: timedelta = timedelta(minutes=5)) -> None:
        self.slot_seconds = slot.total_seconds()
        self._bins: dict[float, tuple[float, float]] = {}
        self._last: tuple[float, float | None] | None = None

    def add(self, moment: datetime, power: float | None) -> None:
        """Record that the power changed to this value; None means unknown."""
        now = moment.timestamp()
        if self._last is not None:
            begin, value = self._last
            while value is not None and begin < now:
                slot = begin - begin % self.slot_seconds
                stop = min(slot + self.slot_seconds, now)
                total, seconds = self._bins.get(slot, (0.0, 0.0))
                self._bins[slot] = (total + value * (stop - begin), seconds + stop - begin)
                begin = stop
        self._last = (now, power)

    def prune(self, start: datetime) -> None:
        """Forget slots that began before the given time."""
        low = start.timestamp()
        self._bins = {slot: value for slot, value in self._bins.items() if slot >= low}

    def averages(self) -> list[tuple[float, float]]:
        """Return (slot start as a timestamp, average power) in time order."""
        return [
            (slot, total / seconds)
            for slot, (total, seconds) in sorted(self._bins.items())
            if seconds > 0
        ]


def render_power(
    title: str, bins: PowerBins, start: datetime, now: datetime, end: datetime
) -> str:
    """Return one day of power as a line; feed-in goes below the zero line."""
    low, high = start.timestamp(), end.timestamp()
    values = [(slot, power) for slot, power in bins.averages() if low <= slot < high]
    peak = max((power for _, power in values), default=0.0)
    # At least 1 kW of scale, so that a small load does not look like a big one.
    top = max(peak, 1000.0)
    bottom = max(-min((power for _, power in values), default=0.0), 0.0)
    per_watt = 20 / (top + bottom)
    zero = 23 + top * per_watt

    def pos(moment: float) -> float:
        return _X0 + (_X1 - _X0) * (moment - low) / (high - low)

    out = _frame(title)
    summary = f"huippu {max(peak, 0) / 1000:.1f} kW".replace(".", ",") if values else "Ei tietoa"
    out.append(_text(_X1, 18, 13, "#c3cbd6", summary, 'text-anchor="end"'))
    out.append(f'<path d="M{_X0} {zero:.1f}H{_X1}" stroke="#8d96a3" stroke-width="1" opacity="0.6"/>')

    # Break the line where slots are missing, so that a gap in data stays visible.
    runs: list[list[tuple[float, float]]] = []
    previous = None
    for slot, power in values:
        if previous is None or slot - previous > bins.slot_seconds:
            runs.append([])
        middle = min(slot + bins.slot_seconds / 2, max(now.timestamp(), slot))
        runs[-1].append((pos(middle), zero - power * per_watt))
        previous = slot
    for run in runs:
        line = "L".join(f"{x:.1f} {y:.1f}" for x, y in run)
        out.append(
            f'<path d="M{run[0][0]:.1f} {zero:.1f}L{line}L{run[-1][0]:.1f} {zero:.1f}Z" '
            'fill="#f9e04c" opacity="0.18"/>'
        )
        out.append(
            f'<path d="M{line}" fill="none" stroke="#f9e04c" stroke-width="2" '
            'stroke-linejoin="round" stroke-linecap="round"/>'
        )
    x = pos(now.timestamp())
    out.append(f'<path d="M{x:.1f} 22v22" stroke="#ffffff" stroke-width="2"/>')
    out.extend(_hours())
    out.append("</svg>")
    return "".join(out)
