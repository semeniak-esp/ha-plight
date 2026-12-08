"""Mode selector: manual, built-in scenes, or timer programs."""

from __future__ import annotations

from homeassistant.components.select import SelectEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import MODE_OPTIONS
from .coordinator import PLightConfigEntry
from .entity import PLightEntity
from .modes import mode_frames, mode_option


async def async_setup_entry(
    hass: HomeAssistant, entry: PLightConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    async_add_entities([PLightModeSelect(entry.runtime_data, "mode")])


class PLightModeSelect(PLightEntity, SelectEntity):
    _attr_translation_key = "mode"
    _attr_options = MODE_OPTIONS

    @property
    def current_option(self) -> str | None:
        return mode_option(self.coordinator.data)

    async def async_select_option(self, option: str) -> None:
        # Built under the device lock: "manual" re-sends the latest channel levels.
        await self.coordinator.async_send(build=lambda s: mode_frames(option, s))
