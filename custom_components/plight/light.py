"""Main light entity: power, master brightness, RGBW channels, and scenes/programs as effects."""

from __future__ import annotations

from typing import Any

from homeassistant.components.light import (
    ATTR_BRIGHTNESS,
    ATTR_EFFECT,
    ATTR_RGBW_COLOR,
    EFFECT_OFF,
    ColorMode,
    LightEntity,
    LightEntityFeature,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import protocol as p
from .const import MODE_MANUAL, PROGRAM_OPTIONS, SCENE_OPTIONS
from .coordinator import PLightConfigEntry
from .entity import PLightEntity
from .modes import mode_frames, mode_option


def _to_pct(v: int) -> int:
    return max(0, min(100, round(v * 100 / 255)))


def _to_255(v: int) -> int:
    return max(0, min(255, round(v * 255 / 100)))


async def async_setup_entry(
    hass: HomeAssistant, entry: PLightConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    async_add_entities([PLightLight(entry.runtime_data, "light")])


class PLightLight(PLightEntity, LightEntity):
    _attr_name = None
    _attr_translation_key = "lamp"  # effect names are translated in strings.json
    _attr_color_mode = ColorMode.RGBW
    _attr_supported_color_modes = {ColorMode.RGBW}
    _attr_supported_features = LightEntityFeature.EFFECT
    # "off" = manual mode (the RGBW channels); the rest are the lamp's scenes/programs.
    _attr_effect_list = [EFFECT_OFF, *SCENE_OPTIONS, *PROGRAM_OPTIONS]

    @property
    def is_on(self) -> bool:
        return self.coordinator.data.power

    @property
    def brightness(self) -> int:
        return _to_255(self.coordinator.data.brightness)

    @property
    def rgbw_color(self) -> tuple[int, int, int, int]:
        s = self.coordinator.data
        return (_to_255(s.red), _to_255(s.green), _to_255(s.blue), _to_255(s.white))

    @property
    def effect(self) -> str | None:
        option = mode_option(self.coordinator.data)
        if option is None:
            return None  # unknown lamp mode (e.g. demo)
        return EFFECT_OFF if option == MODE_MANUAL else option

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {"mode": self.coordinator.data.mode_name}

    async def async_turn_on(self, **kwargs: Any) -> None:
        def build(s: p.Status) -> list[bytes]:
            """Built from the lamp's current status, which the phone app may have changed."""
            frames: list[bytes] = []
            if not s.power:
                frames.append(p.power(True))
            if ATTR_BRIGHTNESS in kwargs:
                frames.append(p.brightness(max(1, _to_pct(kwargs[ATTR_BRIGHTNESS]))))
            if ATTR_RGBW_COLOR in kwargs:
                r, g, b, w = (_to_pct(v) for v in kwargs[ATTR_RGBW_COLOR])
                # Setting channels switches the lamp to manual mode.
                frames += [p.color(r, g, b), p.white(w)]
            effect = kwargs.get(ATTR_EFFECT)
            # A colour already switches to manual, so "off" with a colour needs nothing more.
            if effect is not None and not (effect == EFFECT_OFF and ATTR_RGBW_COLOR in kwargs):
                # Sent last, so a scene/program given together with a colour wins.
                frames += mode_frames(MODE_MANUAL if effect == EFFECT_OFF else effect, s)
            return frames or [p.power(True)]

        await self.coordinator.async_send(build=build)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.coordinator.async_send(p.power(False))
