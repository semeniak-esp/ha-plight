"""Fixtures for P-Light tests."""

from __future__ import annotations

import asyncio
from dataclasses import replace
from unittest.mock import MagicMock, patch

import pytest

from custom_components.plight import protocol as p

ADDRESS = "78:9C:E7:12:34:56"
NAME = "PY4C-Big Tank"

pytest_plugins = ["pytest_homeassistant_custom_component"]


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    yield


@pytest.fixture(autouse=True)
def mock_bluetooth_deps():
    """Avoid real Bluetooth stack setup for the bluetooth_adapters dependency."""
    with (
        patch("homeassistant.components.bluetooth.async_setup", return_value=True),
        patch("homeassistant.components.bluetooth_adapters.async_setup", return_value=True),
    ):
        yield


def base_status() -> p.Status:
    return p.Status(
        power=True, brightness=100, speed=0, work_mode=1, scene=0, program=None,
        red=0, green=0, blue=100, white=0, raw=b"",
    )


class FakeLamp:
    """Simulates the lamp: applies frames to a Status like the real one did in testing."""

    # Set to True (e.g. with monkeypatch) to make newly created lamps unreachable.
    default_unreachable = False

    def __init__(self, ble_device, pin):
        self.address = ADDRESS
        self.name = NAME
        self.pin = pin
        self.status = base_status()
        self.sent: list[bytes] = []
        self.fail_auth = pin != p.DEFAULT_PIN
        self.unreachable = FakeLamp.default_unreachable
        self.ble_device = ble_device
        # Read by diagnostics.
        self.connected = False
        self.last_time_sync = None
        self.last_rejected_reply = None
        self.last_services = None

    def set_ble_device(self, dev):
        self.ble_device = dev

    async def update(self):
        return await self.send()

    async def send(self, *frames, build=None):
        from custom_components.plight.device import PLightAuthError, PLightError

        # Yield like a real BLE round trip would, so concurrent calls interleave.
        await asyncio.sleep(0)
        if self.fail_auth:
            raise PLightAuthError("PIN rejected")
        if self.unreachable:
            raise PLightError("lamp busy (phone app connected)")
        if build is not None:
            frames = (*frames, *build(self.status))
        s = self.status
        for f in frames:
            self.sent.append(f)
            code, a, b, c = f[2], f[3], f[4], f[5]
            if code == p.CMD_POWER:
                s = replace(s, power=bool(a))
            elif code == p.CMD_BRIGHTNESS:
                s = replace(s, brightness=a)
            elif code == p.CMD_COLOR:
                s = replace(s, red=a, green=b, blue=c, work_mode=0, scene=None, program=None)
            elif code == p.CMD_PWM and b == p.WHITE_CHANNEL:
                s = replace(s, white=a, work_mode=0, scene=None, program=None)
            elif code == p.CMD_SCENE:
                s = replace(s, work_mode=1, scene=a, program=None)
            elif code == p.CMD_PROGRAM:
                s = replace(s, work_mode=2, scene=None, program=a if a < 128 else a - 125)
        self.status = s
        return s

    async def disconnect(self):
        pass


def service_info(name: str = NAME, address: str = ADDRESS):
    from homeassistant.components.bluetooth import BluetoothServiceInfoBleak

    dev = MagicMock()
    dev.address = address
    dev.name = name
    return BluetoothServiceInfoBleak(
        name=name, address=address, rssi=-60, manufacturer_data={}, service_data={},
        service_uuids=[p.SERVICE_UUID], source="local", device=dev, advertisement=None,
        connectable=True, time=0, tx_power=None,
    )
