"""Polling coordinator for P-Light lamps."""

from __future__ import annotations

from collections.abc import Callable
import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed, HomeAssistantError
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .const import DOMAIN, POLL_FAILURES_BEFORE_UNAVAILABLE, UPDATE_INTERVAL
from .device import PLightAuthError, PLightDevice, PLightError
from .protocol import Status

_LOGGER = logging.getLogger(__name__)

type PLightConfigEntry = ConfigEntry[PLightCoordinator]


class PLightCoordinator(DataUpdateCoordinator[Status]):
    """Polls the lamp status and runs commands."""

    config_entry: PLightConfigEntry

    def __init__(self, hass: HomeAssistant, entry: PLightConfigEntry, device: PLightDevice) -> None:
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"{DOMAIN} {device.name}",
            update_interval=UPDATE_INTERVAL,
        )
        self.device = device
        self._poll_failures = 0

    @property
    def poll_failures(self) -> int:
        """Failed polls in a row (shown in diagnostics)."""
        return self._poll_failures

    async def _async_update_data(self) -> Status:
        try:
            status = await self.device.update()
        except PLightAuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except PLightError as err:
            self._poll_failures += 1
            # Before the first success there is nothing to show; fail at once.
            if self.data is None or self._poll_failures >= POLL_FAILURES_BEFORE_UNAVAILABLE:
                raise UpdateFailed(str(err)) from err
            _LOGGER.debug(
                "Poll %d/%d failed, keeping last state: %s",
                self._poll_failures, POLL_FAILURES_BEFORE_UNAVAILABLE, err,
            )
            return self.data
        self._poll_failures = 0
        return status

    async def async_send(
        self, *frames: bytes, build: Callable[[Status], list[bytes]] | None = None
    ) -> None:
        """Send commands and push the resulting status to entities.

        Use ``build`` for commands derived from the current channel values; it runs
        under the device lock so concurrent calls don't undo each other.
        """
        try:
            status = await self.device.send(*frames, build=build)
        except PLightAuthError as err:
            self.config_entry.async_start_reauth(self.hass)
            raise HomeAssistantError(f"P-Light rejected the PIN: {err}") from err
        except PLightError as err:
            raise HomeAssistantError(f"P-Light command failed: {err}") from err
        self._poll_failures = 0
        self.async_set_updated_data(status)
