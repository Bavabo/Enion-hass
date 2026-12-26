"""Image platform: one-day timelines of the battery and the relays."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta

from homeassistant.components.image import ImageEntity, ImageEntityDescription
from homeassistant.components.recorder import get_instance, history
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import dt as dt_util

from .const import DOMAIN, PORT_ENERGY, PORT_LOAD, PORT_RELAY
from .coordinator import EnionCoordinator
from .sensor import _make_device_info, _parse_relay_schedule
from .timeline import Change, PowerBins, Style, render, render_power

_REDRAW_INTERVAL = timedelta(minutes=5)

_YELLOW = "#f9e04c"
_RELAY_STYLES = {"on": Style("Päällä", _YELLOW), "off": Style("Pois", line=_YELLOW)}
_BATTERY_STYLES = {
    "CHARGE": Style("Lataa", "#4caf50"),
    "CHARGE_AND_PROTECT": Style("Lataa", "#4caf50"),
    "NET_ZERO": Style("Käyttää itse", _YELLOW),
    "DISCHARGE": Style("Purkaa", "#ff8a50"),
    "OVERRIDE": Style("Käsiohjaus", "#b388ff"),
    "AVOID_SELL": Style("Odottaa"),
}


@dataclass(frozen=True, kw_only=True)
class EnionTimelineDescription(ImageEntityDescription):
    """Describe a timeline image."""

    title: str
    source_platform: str
    source_key: str
    styles: dict[str, Style] = field(default_factory=dict)
    legend: tuple[str, ...] = ()
    port_sub: str | None = None  # relay number, or None for the battery


DESCRIPTIONS: tuple[EnionTimelineDescription, ...] = (
    EnionTimelineDescription(
        key="enion_battery_timeline",
        name="Enion Battery Timeline",
        title="Akku",
        source_platform="sensor",
        source_key="enion_battery_optimizer_state",
        styles=_BATTERY_STYLES,
        legend=("CHARGE", "NET_ZERO", "AVOID_SELL"),
    ),
    EnionTimelineDescription(
        key="enion_relay_4_timeline",
        name="Enion Relay 4 Timeline",
        title="Lämmitysrajoitus",
        source_platform="binary_sensor",
        source_key="enion_relay_3",
        styles=_RELAY_STYLES,
        port_sub="3",
    ),
    EnionTimelineDescription(
        key="enion_relay_5_timeline",
        name="Enion Relay 5 Timeline",
        title="Veden lisälämmitys",
        source_platform="binary_sensor",
        source_key="enion_relay_4",
        styles=_RELAY_STYLES,
        port_sub="4",
    ),
)

METER_DESCRIPTION = EnionTimelineDescription(
    key="enion_meter_timeline",
    name="Enion Meter Timeline",
    title="Kulutus",
    source_platform="sensor",
    source_key="enion_energy_meter_power",
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up the timeline images."""
    coordinator: EnionCoordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities(
        [
            *(
                EnionTimelineImage(hass, coordinator, entry, description)
                for description in DESCRIPTIONS
            ),
            EnionPowerImage(hass, coordinator, entry, METER_DESCRIPTION),
        ]
    )


class EnionTimelineImage(CoordinatorEntity[EnionCoordinator], ImageEntity):
    """Today's states so far, followed by the plan for the rest of the day."""

    entity_description: EnionTimelineDescription
    _attr_content_type = "image/svg+xml"

    def __init__(
        self,
        hass: HomeAssistant,
        coordinator: EnionCoordinator,
        entry: ConfigEntry,
        description: EnionTimelineDescription,
    ) -> None:
        CoordinatorEntity.__init__(self, coordinator)
        ImageEntity.__init__(self, hass)
        self.entity_description = description
        self._attr_unique_id = f"{entry.entry_id}_{description.key}"
        self._attr_device_info = _make_device_info(coordinator, entry)
        self._source_unique_id = f"{entry.entry_id}_{description.source_key}"
        self._history: list[Change] = []
        self._drawn: tuple | None = None
        self._attr_image_last_updated = dt_util.utcnow()

    async def async_added_to_hass(self) -> None:
        """Load today's history, then follow live changes."""
        await super().async_added_to_hass()
        self._history = await self._async_load_history()
        self._record()
        self.async_on_remove(
            async_track_time_interval(self.hass, self._handle_timer, _REDRAW_INTERVAL)
        )

    async def _async_load_history(self) -> list[Change]:
        entity_id = er.async_get(self.hass).async_get_entity_id(
            self.entity_description.source_platform, DOMAIN, self._source_unique_id
        )
        if entity_id is None or "recorder" not in self.hass.config.components:
            return []
        states = await get_instance(self.hass).async_add_executor_job(
            lambda: history.state_changes_during_period(
                self.hass,
                dt_util.as_utc(dt_util.start_of_local_day()),
                entity_id=entity_id,
                no_attributes=True,
                include_start_time_state=True,
            )
        )
        return [
            (
                state.last_changed,
                None if state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN) else state.state,
            )
            for state in states.get(entity_id, [])
        ]

    def _current(self) -> str | None:
        sub = self.entity_description.port_sub
        if sub is None:
            return self.coordinator.get_optimizer_state()[0]
        port_id = self.coordinator.find_port_by_prefix(PORT_RELAY, sub)
        is_on = None if port_id is None else self.coordinator.get_port_values(port_id).get("is_on")
        return None if is_on is None else ("on" if is_on else "off")

    def _plan(self) -> list[Change]:
        sub = self.entity_description.port_sub
        if sub is None:
            events = [
                (event["time"], event["state"])
                for event in self.coordinator.get_optimizer_state()[2]
            ]
        else:
            port_id = self.coordinator.find_port_by_prefix(PORT_LOAD, sub)
            values = {} if port_id is None else self.coordinator.get_port_values(port_id)
            events = [
                (event["time"], "on" if event["is_on"] else "off")
                for event in _parse_relay_schedule(values)
            ]
        return [(datetime.fromisoformat(time.replace("Z", "+00:00")), state) for time, state in events]

    @callback
    def _record(self) -> None:
        """Append the current state and drop changes that ended before today."""
        current = self._current()
        if not self._history or self._history[-1][1] != current:
            self._history.append((dt_util.utcnow(), current))
        start = dt_util.start_of_local_day()
        while len(self._history) > 1 and self._history[1][0] <= start:
            self._history.pop(0)

    @callback
    def _handle_timer(self, _now: datetime) -> None:
        self._record()
        self._attr_image_last_updated = dt_util.utcnow()
        self.async_write_ha_state()

    @callback
    def _handle_coordinator_update(self) -> None:
        """Redraw only when the state or the plan changed; other data arrives constantly."""
        self._record()
        drawn = (self._current(), tuple(self._plan()))
        if drawn == self._drawn:
            return
        self._drawn = drawn
        self._attr_image_last_updated = dt_util.utcnow()
        self.async_write_ha_state()

    async def async_image(self) -> bytes | None:
        """Return the timeline as SVG."""
        start = dt_util.start_of_local_day()
        end = dt_util.start_of_local_day(start.date() + timedelta(days=1))
        return render(
            self.entity_description.title,
            self.entity_description.styles,
            self._history,
            self._plan(),
            self._current(),
            start,
            dt_util.now(),
            end,
            self.entity_description.legend,
        ).encode()


class EnionPowerImage(EnionTimelineImage):
    """Today's meter power as a line of 5-minute averages."""

    def __init__(
        self,
        hass: HomeAssistant,
        coordinator: EnionCoordinator,
        entry: ConfigEntry,
        description: EnionTimelineDescription,
    ) -> None:
        super().__init__(hass, coordinator, entry, description)
        self._bins = PowerBins()

    async def _async_load_history(self) -> list[Change]:
        start = dt_util.start_of_local_day()
        for moment, state in await super()._async_load_history():
            try:
                power = None if state is None else float(state)
            except ValueError:
                power = None
            self._bins.add(max(moment, start), power)
        return []

    @callback
    def _record(self) -> None:
        port_id = self.coordinator.find_port_by_prefix(PORT_ENERGY)
        power = None if port_id is None else self.coordinator.get_port_values(port_id).get("power")
        self._bins.add(dt_util.utcnow(), power)
        self._bins.prune(dt_util.start_of_local_day())

    @callback
    def _handle_coordinator_update(self) -> None:
        """Only record: the picture shows averages, so the timer redraws often enough."""
        self._record()

    async def async_image(self) -> bytes | None:
        """Return the power line as SVG."""
        start = dt_util.start_of_local_day()
        end = dt_util.start_of_local_day(start.date() + timedelta(days=1))
        return render_power(
            self.entity_description.title, self._bins, start, dt_util.now(), end
        ).encode()
