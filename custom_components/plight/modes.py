"""Mapping between mode options (manual / scene_N / program_X) and lamp commands.

Shared by the Mode select and the light's effects.
"""

from __future__ import annotations

from . import protocol as p
from .const import MODE_MANUAL, PROGRAM_OPTIONS, SCENE_OPTIONS


def mode_option(s: p.Status) -> str | None:
    """The option for the lamp's current mode, or None if it is unknown (e.g. demo)."""
    if s.work_mode == 0:
        return MODE_MANUAL
    if s.work_mode == 1 and s.scene is not None and 0 <= s.scene < len(SCENE_OPTIONS):
        return SCENE_OPTIONS[s.scene]
    if s.work_mode == 2 and s.program is not None and 0 <= s.program < len(PROGRAM_OPTIONS):
        return PROGRAM_OPTIONS[s.program]
    return None


def mode_frames(option: str, s: p.Status) -> list[bytes]:
    """Frames that switch the lamp to ``option``, given its current status."""
    if option in SCENE_OPTIONS:
        return [p.scene(SCENE_OPTIONS.index(option))]
    if option in PROGRAM_OPTIONS:
        return [p.program(PROGRAM_OPTIONS.index(option))]
    if option == MODE_MANUAL:
        # Re-sending the stored channel levels switches the lamp to manual mode.
        return [p.color(s.red, s.green, s.blue), p.white(s.white)]
    raise ValueError(f"unknown mode option: {option}")
