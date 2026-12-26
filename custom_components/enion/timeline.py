"""Draw a one-day state timeline as SVG."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from html import escape

WIDTH = 480
HEIGHT = 64
_X0 = 16
_X1 = 464
_BAR_Y = 38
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

    def text(x: float, y: float, size: int, fill: str, content: str, extra: str = "") -> str:
        return (
            f'<text x="{x:.1f}" y="{y}" font-family="{_FONT}" font-size="{size}" '
            f'fill="{fill}" {extra}>{escape(content)}</text>'
        )

    heading = title
    if legend and current in styles:
        heading = f"{title}: {styles[current].label.lower()}"
    out = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {WIDTH} {HEIGHT}" '
        f'width="{WIDTH}" height="{HEIGHT}">',
        f'<rect width="{WIDTH}" height="{HEIGHT}" rx="10" fill="#1b2028"/>',
        text(_X0, 20, 15, "#ffffff", heading),
    ]

    x = float(_X1)
    for state in reversed(legend):
        style = styles[state]
        x -= 6.6 * len(style.label)
        out.append(text(x, 20, 12, "#c3cbd6", style.label))
        x -= 14
        if style.color:
            out.append(f'<circle cx="{x + 5:.1f}" cy="16" r="4.5" fill="{style.color}"/>')
        else:
            out.append(f'<path d="M{x - 1:.1f} 16h11" stroke="{style.line}" stroke-width="2"/>')
        x -= 10
    if not legend:
        style = styles.get(current or "")
        out.append(
            text(
                _X1, 20, 14, (style.color if style and style.color else "#c3cbd6"),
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
    for hour in (0, 6, 12, 18, 24):
        anchor = {0: "start", 24: "end"}.get(hour, "middle")
        out.append(
            text(
                _X0 + (_X1 - _X0) * hour / 24, 59, 11, "#8d96a3", str(hour),
                f'text-anchor="{anchor}"',
            )
        )
    out.append("</svg>")
    return "".join(out)
