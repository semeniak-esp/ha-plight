"""Per-channel brightness sliders (percent). Changing one switches to manual mode."""

from __future__ import annotations

from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.const import PERCENTAGE
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import protocol as p
from .coordinator import PLightConfigEntry, PLightCoordinator
from .entity import PLightEntity

CHANNELS = ("red", "green", "blue", "white")


async def async_setup_entry(
    hass: HomeAssistant, entry: PLightConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    async_add_entities(PLightChannel(entry.runtime_data, ch) for ch in CHANNELS)


class PLightChannel(PLightEntity, NumberEntity):
    _attr_native_min_value = 0
    _attr_native_max_value = 100
    _attr_native_step = 1
    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_mode = NumberMode.SLIDER

    def __init__(self, coordinator: PLightCoordinator, channel: str) -> None:
        super().__init__(coordinator, f"channel_{channel}")
        self._channel = channel
        self._attr_translation_key = channel

    @property
    def native_value(self) -> int:
        return getattr(self.coordinator.data, self._channel)

    async def async_set_native_value(self, value: float) -> None:
        v = int(round(value))
        if self._channel == "white":
            await self.coordinator.async_send(p.white(v))
            return

        def build(s: p.Status) -> list[bytes]:
            rgb = {"red": s.red, "green": s.green, "blue": s.blue, self._channel: v}
            return [p.color(rgb["red"], rgb["green"], rgb["blue"])]

        await self.coordinator.async_send(build=build)
