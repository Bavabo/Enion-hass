"""Tests for the one-day timelines."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from xml.etree import ElementTree

import pytest
from homeassistant.util import dt as dt_util

from custom_components.enion.image import DESCRIPTIONS, EnionTimelineImage
from custom_components.enion.timeline import PowerBins, Style, render, render_power, segments

START = datetime(2026, 12, 26, tzinfo=timezone.utc)
END = START + timedelta(days=1)


def at(hour: float) -> datetime:
    return START + timedelta(hours=hour)


def test_past_comes_from_history_and_future_from_plan():
    history = [(at(-2), "off"), (at(6), "on"), (at(8), "off")]
    plan = [(at(9.5), "on"), (at(11), "off"), (at(23), "on")]
    assert segments(history, plan, START, at(10), END) == [
        (START, at(6), "off", False),
        (at(6), at(8), "on", False),
        (at(8), at(10), "off", False),
        (at(10), at(11), "on", True),
        (at(11), at(23), "off", True),
        (at(23), END, "on", True),
    ]


def test_unknown_leaves_a_gap_and_equal_neighbours_merge():
    history = [(at(1), "on"), (at(2), "on"), (at(3), None), (at(4), "on")]
    assert segments(history, [], START, at(5), END) == [
        (at(1), at(3), "on", False),
        (at(4), at(5), "on", False),
    ]


@pytest.mark.parametrize("legend", [(), ("on", "off")])
def test_render_is_valid_svg_and_escapes_text(legend):
    styles = {"on": Style("Päällä", "#fff000"), "off": Style("Pois")}
    svg = render("A & B", styles, [(at(1), "on")], [(at(5), "off")], "on", START, at(5), END, legend)
    root = ElementTree.fromstring(svg)
    texts = [node.text for node in root.iter("{http://www.w3.org/2000/svg}text")]
    assert ("A & B: päällä" if legend else "A & B") in texts
    assert "Päällä" in texts


def test_render_without_data_says_so():
    svg = render("Akku", {}, [], [], None, START, at(5), END)
    assert "Ei tietoa" in svg


class _Coordinator:
    def __init__(self):
        self.is_on = False

    def find_port_by_prefix(self, prefix, sub="0"):
        return f"{prefix}/{sub}"

    def get_port_values(self, port_id):
        if port_id == "3/3":
            return {"is_on": self.is_on}
        return {"schedule": [["2026-12-26T17:00:00Z", {"name": "is_on", "value": 100}]]}


async def test_image_records_changes_and_drops_old_ones(hass):
    image = object.__new__(EnionTimelineImage)
    image.coordinator = _Coordinator()
    image.entity_description = next(d for d in DESCRIPTIONS if d.port_sub == "3")
    start = dt_util.start_of_local_day()
    image._history = [
        (start - timedelta(hours=9), "on"),
        (start - timedelta(hours=5), "off"),
    ]
    image._record()
    assert image._history == [(start - timedelta(hours=5), "off")]
    image.coordinator.is_on = True
    image._record()
    image._record()
    assert [state for _, state in image._history] == ["off", "on"]
    assert image._plan() == [(datetime(2026, 12, 26, 17, tzinfo=timezone.utc), "on")]
    ElementTree.fromstring(await image.async_image())


def test_power_bins_are_time_weighted_and_split_at_slot_edges():
    bins = PowerBins(timedelta(minutes=15))
    bins.add(at(1), 1000)
    bins.add(at(1) + timedelta(minutes=5), 4000)
    bins.add(at(1) + timedelta(minutes=20), None)
    bins.add(at(3), 500)
    assert bins.averages() == [
        (at(1).timestamp(), pytest.approx(3000)),
        (at(1.25).timestamp(), pytest.approx(4000)),
    ]
    bins.prune(at(1.25))
    assert [slot for slot, _ in bins.averages()] == [at(1.25).timestamp()]


def test_power_render_draws_a_line_broken_at_gaps():
    bins = PowerBins()
    bins.add(at(1), 3240)
    bins.add(at(2), None)
    bins.add(at(3), -1500)
    bins.add(at(4), 0)
    svg = render_power("Kulutus", bins, START, at(4), END)
    root = ElementTree.fromstring(svg)
    lines = [
        node.get("d")
        for node in root.iter("{http://www.w3.org/2000/svg}path")
        if node.get("fill") == "none"
    ]
    assert len(lines) == 2
    assert [line.count("L") for line in lines] == [11, 11]
    assert "huippu 3,2 kW" in svg


def test_power_render_without_data():
    assert "Ei tietoa" in render_power("Mittari", PowerBins(), START, at(4), END)
