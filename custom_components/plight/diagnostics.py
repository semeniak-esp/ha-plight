"""Diagnostics for P-Light (Settings → Devices & services → P-Light → Download diagnostics)."""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.core import HomeAssistant

from .const import CONF_PIN
from .coordinator import PLightConfigEntry

TO_REDACT = {CONF_PIN}


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: PLightConfigEntry
) -> dict[str, Any]:
    coordinator = entry.runtime_data
    device = coordinator.device
    status = coordinator.data

    status_info: dict[str, Any] | None = None
    if status is not None:
        status_info = asdict(status) | {"raw": status.raw.hex(" "), "mode_name": status.mode_name}

    sync = device.last_time_sync
    return {
        "entry": async_redact_data(entry.as_dict(), TO_REDACT),
        "device": {
            "name": device.name,
            "connected": device.connected,
            "last_time_sync": sync.isoformat() if sync else None,
            "last_rejected_reply": device.last_rejected_reply,
            "services": device.last_services,
        },
        "coordinator": {
            "last_update_success": coordinator.last_update_success,
            "consecutive_poll_failures": coordinator.poll_failures,
            "update_interval_seconds": coordinator.update_interval.total_seconds()
            if coordinator.update_interval
            else None,
        },
        "status": status_info,
    }
