"""Config flow for P-Light lamps."""

from __future__ import annotations

from collections.abc import Mapping
import logging
from typing import Any

from bleak.backends.device import BLEDevice
import voluptuous as vol

from homeassistant.components import bluetooth
from homeassistant.config_entries import ConfigFlow, ConfigFlowResult
from homeassistant.const import CONF_ADDRESS

from .const import CONF_PIN, DOMAIN
from .device import PLightAuthError, PLightDevice, PLightError
from .protocol import DEFAULT_PIN, NAME_PREFIXES

_LOGGER = logging.getLogger(__name__)


def _title(name: str | None, address: str) -> str:
    """'PY4C-Big Tank' -> 'Big Tank'."""
    if not name:
        return f"P-Light {address[-5:]}"
    for prefix in sorted(NAME_PREFIXES, key=len, reverse=True):
        if name.startswith(prefix):
            rest = name[len(prefix) :].lstrip("-_ ")
            return rest or name
    return name


def _pin_ok(pin: str) -> bool:
    # isascii: isdigit alone also accepts characters like "²".
    return pin.isascii() and pin.isdigit() and 1 <= len(pin) <= 8


class PLightConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    def __init__(self) -> None:
        self._discovery: bluetooth.BluetoothServiceInfoBleak | None = None
        self._discovered: dict[str, bluetooth.BluetoothServiceInfoBleak] = {}

    async def _validate(self, ble_device: BLEDevice, pin: str) -> str | None:
        """Return an error key, or None on success."""
        if not _pin_ok(pin):
            return "invalid_pin"
        device = PLightDevice(ble_device, pin)
        try:
            await device.update()
        except PLightAuthError:
            return "invalid_auth"
        except PLightError as err:
            _LOGGER.debug("Validation failed: %s", err)
            return "cannot_connect"
        finally:
            await device.disconnect()
        return None

    async def async_step_bluetooth(
        self, discovery_info: bluetooth.BluetoothServiceInfoBleak
    ) -> ConfigFlowResult:
        await self.async_set_unique_id(discovery_info.address.upper())
        self._abort_if_unique_id_configured()
        self._discovery = discovery_info
        self.context["title_placeholders"] = {
            "name": _title(discovery_info.name, discovery_info.address)
        }
        return await self.async_step_bluetooth_confirm()

    async def async_step_bluetooth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        assert self._discovery
        info = self._discovery
        title = _title(info.name, info.address)
        errors: dict[str, str] = {}
        if user_input is not None:
            pin = user_input[CONF_PIN]
            if not (error := await self._validate(info.device, pin)):
                return self.async_create_entry(
                    title=title, data={CONF_ADDRESS: info.address.upper(), CONF_PIN: pin}
                )
            errors["base"] = error
        return self.async_show_form(
            step_id="bluetooth_confirm",
            data_schema=vol.Schema({vol.Required(CONF_PIN, default=DEFAULT_PIN): str}),
            description_placeholders={"name": title},
            errors=errors,
        )

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            info = self._discovered[user_input[CONF_ADDRESS]]
            address = info.address.upper()
            await self.async_set_unique_id(address, raise_on_progress=False)
            self._abort_if_unique_id_configured()
            pin = user_input[CONF_PIN]
            if not (error := await self._validate(info.device, pin)):
                return self.async_create_entry(
                    title=_title(info.name, address), data={CONF_ADDRESS: address, CONF_PIN: pin}
                )
            errors["base"] = error

        configured = self._async_current_ids(include_ignore=False)
        for info in bluetooth.async_discovered_service_info(self.hass, connectable=True):
            if (
                info.name
                and info.name.startswith(NAME_PREFIXES)
                and info.address.upper() not in configured
            ):
                self._discovered[info.address] = info
        if not self._discovered:
            return self.async_abort(reason="no_devices_found")

        return self.async_show_form(
            step_id="user",
            data_schema=self._user_schema(),
            errors=errors,
        )

    def _user_schema(self) -> vol.Schema:
        return vol.Schema(
            {
                vol.Required(CONF_ADDRESS): vol.In(
                    {addr: f"{_title(i.name, addr)} ({addr})" for addr, i in self._discovered.items()}
                ),
                vol.Required(CONF_PIN, default=DEFAULT_PIN): str,
            }
        )

    async def async_step_reauth(self, entry_data: Mapping[str, Any]) -> ConfigFlowResult:
        """The lamp rejected the stored PIN (e.g. it was changed in the phone app)."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        entry = self._get_reauth_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            pin = user_input[CONF_PIN]
            ble_device = bluetooth.async_ble_device_from_address(
                self.hass, entry.data[CONF_ADDRESS].upper(), connectable=True
            )
            if ble_device is None:
                errors["base"] = "cannot_connect"
            elif not (error := await self._validate(ble_device, pin)):
                return self.async_update_reload_and_abort(entry, data_updates={CONF_PIN: pin})
            else:
                errors["base"] = error
        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=vol.Schema({vol.Required(CONF_PIN): str}),
            description_placeholders={"name": entry.title},
            errors=errors,
        )
