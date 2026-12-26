"""Tests for sensor.py helpers."""
from __future__ import annotations

import pytest

from custom_components.enion.sensor import (
    SENSOR_DESCRIPTIONS,
    EnionPortSensor,
    EnionRelayPlanSensor,
    _parse_battery_status,
    _parse_relay_schedule,
)


class TestParseBatteryStatus:
    """Unit tests for _parse_battery_status."""

    def test_ok_status_returns_human_readable(self):
        assert _parse_battery_status({"status": "SPP_ENERGYSTORAGE_INFO_STATUS_OK"}) == "OK"

    def test_comm_failure_returns_human_readable(self):
        assert _parse_battery_status({"status": "SPP_ENERGYSTORAGE_INFO_STATUS_COMM_FAILURE"}) == "Communication Failure"

    def test_unknown_status_returned_as_is(self):
        assert _parse_battery_status({"status": "SPP_ENERGYSTORAGE_INFO_STATUS_SOMETHING_NEW"}) == "SPP_ENERGYSTORAGE_INFO_STATUS_SOMETHING_NEW"

    def test_missing_status_returns_none(self):
        assert _parse_battery_status({}) is None

    def test_none_status_returns_none(self):
        assert _parse_battery_status({"status": None}) is None


def _change(time, value):
    return [time, {"name": "is_on", "reason": "REASON_PRICE", "value": value}]


class _Coordinator:
    def __init__(self, ports):
        self._ports = ports

    def find_port_by_prefix(self, prefix, sub="0"):
        key = f"{prefix}/{sub}"
        return key if key in self._ports else None

    def get_port_values(self, port_id):
        return self._ports[port_id]


def _sensor(cls, key, ports):
    sensor = object.__new__(cls)
    sensor.coordinator = _Coordinator(ports)
    sensor.entity_description = next(d for d in SENSOR_DESCRIPTIONS if d.key == key)
    return sensor


class TestRelayPlan:
    """Relay plans come from the load controller ports."""

    def test_schedule_is_sorted_and_malformed_entries_are_skipped(self):
        values = {"schedule": [
            _change("2026-12-26T19:00:00Z", 0),
            ["bad"],
            _change("2026-12-26T17:45:00Z", 100),
        ]}
        assert _parse_relay_schedule(values) == [
            {"time": "2026-12-26T17:45:00Z", "is_on": True},
            {"time": "2026-12-26T19:00:00Z", "is_on": False},
        ]

    def test_state_follows_latest_past_change(self):
        ports = {"211/3": {"schedule": [
            _change("2020-01-01T00:00:00Z", 0),
            _change("2020-01-02T00:00:00Z", 100),
            _change("2999-01-01T00:00:00Z", 0),
        ]}}
        sensor = _sensor(EnionRelayPlanSensor, "enion_relay_4_plan", ports)
        assert sensor.native_value == "on"
        assert len(sensor.extra_state_attributes["schedule"]) == 3

    def test_missing_port_is_unknown(self):
        sensor = _sensor(EnionRelayPlanSensor, "enion_relay_5_plan", {})
        assert sensor.native_value is None
        assert sensor.extra_state_attributes == {"schedule": []}


def test_solar_power_reads_port_107_0():
    ports = {"107/0": {"power": 1234, "energy": 22668965}, "107/1": {}}
    assert _sensor(EnionPortSensor, "enion_solar_power", ports).native_value == 1234
    assert _sensor(EnionPortSensor, "enion_solar_energy", ports).native_value == 22668965
