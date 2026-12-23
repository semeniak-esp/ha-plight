"""Tests for PLightDevice against a fake BLE client (no Home Assistant entities)."""

from __future__ import annotations

import asyncio
from datetime import datetime
from unittest.mock import AsyncMock, MagicMock, patch
from zoneinfo import ZoneInfo

import pytest
from bleak.exc import BleakError

from custom_components.plight import device as device_mod, protocol as p
from custom_components.plight.device import PLightAuthError, PLightDevice

PIN = p.DEFAULT_PIN


class FakeChar:
    def __init__(self, uuid: str) -> None:
        self.uuid = uuid
        self.properties = ["write-without-response", "notify"]


class FakeService:
    def __init__(self, uuid: str, chars: list[str]) -> None:
        self.uuid = uuid
        self.characteristics = [FakeChar(c) for c in chars]


class FakeServices:
    """Like BleakGATTServiceCollection: iterable, with get_characteristic."""

    def __init__(self, services: list[FakeService]) -> None:
        self._services = services

    def __iter__(self):
        return iter(self._services)

    def get_characteristic(self, uuid: str):
        for service in self._services:
            for char in service.characteristics:
                if char.uuid == uuid:
                    return char
        return None


FULL_SERVICES = [
    FakeService("00001800-0000-1000-8000-00805f9b34fb", ["00002a00-0000-1000-8000-00805f9b34fb"]),
    FakeService(p.SERVICE_UUID, [p.CHAR_UUID]),
]
# What a stale cache looks like: the generic service only, the lamp's own one missing.
STALE_SERVICES = FULL_SERVICES[:1]


class FakeClient:
    """Answers auth and status queries the way the lamp does; applies colour frames."""

    def __init__(self, pin: str = PIN) -> None:
        self.is_connected = True
        self.connects = 0
        self.corrupt_next = False
        self.pin = pin
        self.rgbw = [0, 0, 100, 0]
        self.written: list[bytes] = []
        self._notify = None
        self.services = FakeServices(FULL_SERVICES)
        # Services each connect sees after the cache is cleared.
        self.services_after_clear = FakeServices(FULL_SERVICES)
        self.cache_cleared = 0
        # Set by _connect_to: the device's disconnected_callback.
        self.on_disconnect = None
        # "auth" / "status": drop the link instead of answering that query.
        self.drop_on: str | None = None
        # Don't answer status queries (the request then waits).
        self.silent = False
        # Drop the link right after this frame is written.
        self.drop_after: bytes | None = None
        # When set, start_notify waits for it (a slow connection setup).
        self.notify_gate: asyncio.Event | None = None

    def drop(self) -> None:
        """The lamp or the radio drops the link."""
        self.is_connected = False
        self.on_disconnect(self)

    async def clear_cache(self) -> bool:
        self.cache_cleared += 1
        self.services = self.services_after_clear
        return True

    async def start_notify(self, _uuid, callback) -> None:
        if self.notify_gate is not None:
            await self.notify_gate.wait()
        self._notify = callback

    async def write_gatt_char(self, _uuid, frame: bytes, response: bool = False) -> None:
        self.written.append(frame)
        if frame == self.drop_after:
            self.drop()
            return
        await asyncio.sleep(0)  # let concurrent callers run, like a real radio round trip
        if frame[:3] == bytes([p.GET, 0x06, p.Q_AUTH]):
            if self.drop_on == "auth":
                self.drop()
                return
            ok = frame == p.auth(self.pin)
            self._reply([p.GET, 0x06, p.R_AUTH, 1 if ok else 0, 0xFF, 0xFF, 0xFF, 0xFF])
        elif frame == p.query_status():
            if self.drop_on == "status":
                self.drop()
                return
            if self.silent:
                return
            self._reply([p.GET, 0x0A, p.R_STATUS, 1, 100, 0, 0, 0, *self.rgbw])
        elif frame[2] == p.CMD_COLOR and frame[0] == p.SET:
            self.rgbw[:3] = frame[3:6]

    async def disconnect(self) -> None:
        self.is_connected = False

    def _reply(self, data: list[int]) -> None:
        """Send a reply in the lamp's real layout: head len code ... checksum."""
        frame = bytearray(data + [p.checksum(data)])
        if self.corrupt_next:
            self.corrupt_next = False
            frame[-1] ^= 0xFF
        self._notify(None, frame)


@pytest.fixture
def no_gap(monkeypatch):
    monkeypatch.setattr(device_mod, "WRITE_GAP", 0)


def _connect_to(client: FakeClient):
    async def connect(*_args, **kwargs):
        client.on_disconnect = kwargs["disconnected_callback"]
        client.is_connected = True
        client.connects += 1
        return client

    return patch.object(device_mod, "establish_connection", AsyncMock(side_effect=connect))


def _device() -> PLightDevice:
    return PLightDevice(MagicMock(address="AA", name="PY4C-x"), PIN)


async def test_poll_closes_the_link_it_opened(no_gap) -> None:
    client = FakeClient()
    dev = _device()
    with _connect_to(client):
        await dev.update()
    assert not client.is_connected
    assert dev._client is None
    assert dev._idle_task is None


async def test_command_link_lingers_then_idles_out(no_gap, monkeypatch) -> None:
    monkeypatch.setattr(device_mod, "IDLE_DISCONNECT_SECONDS", 0.01)
    client = FakeClient()
    dev = _device()
    with _connect_to(client):
        await dev.send(p.power(True))
        assert client.is_connected
        assert isinstance(dev._idle_task, asyncio.Task)
        await asyncio.sleep(0.05)
    assert not client.is_connected
    assert dev._idle_task.done()


async def test_poll_reuses_and_keeps_a_command_link(no_gap) -> None:
    client = FakeClient()
    dev = _device()
    with _connect_to(client):
        await dev.send(p.power(True))
        idle = dev._idle_task
        await dev.update()
    assert client.connects == 1
    assert client.is_connected
    assert dev._idle_task is idle and not idle.done()

    await dev.disconnect()  # unload: cancels and awaits the idle task
    assert idle.done()
    assert not client.is_connected


async def test_corrupted_status_is_ignored(no_gap, caplog) -> None:
    client = FakeClient()
    client.rgbw = [0, 0, 200, 0]  # 200 % cannot come from a real lamp
    dev = _device()
    with _connect_to(client), patch.object(device_mod, "REPLY_TIMEOUT", 0.05):
        with pytest.raises(device_mod.PLightError):
            await dev.update()
    assert dev.status is None
    assert "invalid_status" in caplog.text


async def test_stale_disconnect_callback_keeps_current_client() -> None:
    dev = PLightDevice(MagicMock(address="AA", name="PY4C-x"), PIN)
    old, new = object(), object()
    dev._client = new
    dev._on_disconnected(old)
    assert dev._client is new
    dev._on_disconnected(new)
    assert dev._client is None


async def test_concurrent_builds_see_each_others_changes(no_gap) -> None:
    client = FakeClient()
    dev = PLightDevice(MagicMock(address="AA", name="PY4C-x"), PIN)
    with _connect_to(client):
        await dev.update()

        def set_channel(i: int, v: int):
            def build(s: p.Status) -> list[bytes]:
                rgb = [s.red, s.green, s.blue]
                rgb[i] = v
                return [p.color(*rgb)]
            return build

        await asyncio.gather(dev.send(build=set_channel(0, 10)), dev.send(build=set_channel(1, 20)))
    assert client.rgbw[:3] == [10, 20, 100]
    await dev.disconnect()


async def test_time_sync_uses_home_assistant_time(no_gap) -> None:
    client = FakeClient()
    dev = PLightDevice(MagicMock(address="AA", name="PY4C-x"), PIN)
    fixed = datetime(2026, 3, 29, 3, 15, 42)
    with _connect_to(client), patch.object(device_mod.dt_util, "now", return_value=fixed):
        await dev.update()
    assert client.written[0] == p.auth(PIN)
    assert client.written[1] == p.sync_time(fixed)
    await dev.disconnect()


async def test_wrong_pin_raises_auth_error(no_gap) -> None:
    client = FakeClient(pin="11112222")
    dev = PLightDevice(MagicMock(address="AA", name="PY4C-x"), PIN)
    with _connect_to(client), pytest.raises(PLightAuthError):
        await dev.update()
    assert not client.is_connected
    await dev.disconnect()


async def test_reply_with_bad_checksum_is_ignored(no_gap, caplog) -> None:
    client = FakeClient()
    client.corrupt_next = True  # the auth reply arrives garbled
    dev = _device()
    with _connect_to(client), patch.object(device_mod, "REPLY_TIMEOUT", 0.05):
        with pytest.raises(device_mod.PLightError):
            await dev.update()
    assert "bad_checksum" in caplog.text


async def test_build_queries_status_first_on_a_fresh_device(no_gap) -> None:
    client = FakeClient()
    dev = _device()
    seen: list[p.Status] = []

    def build(s: p.Status) -> list[bytes]:
        seen.append(s)
        return [p.color(1, 2, 3)]

    with _connect_to(client):
        await dev.send(build=build)
    assert seen and seen[0].blue == 100  # built from the lamp's real state, not None
    assert client.rgbw[:3] == [1, 2, 3]
    await dev.disconnect()


async def test_bluetooth_write_error_becomes_plight_error(no_gap) -> None:
    client = FakeClient()
    dev = _device()
    with _connect_to(client):
        await dev.update()

        async def broken_write(*_args, **_kwargs):
            raise BleakError("link lost")

        client.write_gatt_char = broken_write
        with pytest.raises(device_mod.PLightError, match="link lost"):
            await dev.send(p.power(True))
    assert dev._client is None


async def test_disconnect_error_is_swallowed(no_gap) -> None:
    client = FakeClient()
    dev = _device()
    with _connect_to(client):
        await dev.send(p.power(True))

    async def broken_disconnect():
        raise BleakError("already gone")

    client.disconnect = broken_disconnect
    await dev.disconnect()
    assert dev._client is None


async def test_rejected_reply_is_kept_for_diagnostics(no_gap) -> None:
    client = FakeClient()
    client.corrupt_next = True
    dev = _device()
    with _connect_to(client), patch.object(device_mod, "REPLY_TIMEOUT", 0.05):
        with pytest.raises(device_mod.PLightError):
            await dev.update()
    assert dev.last_rejected_reply["type"] == "bad_checksum"
    assert dev.last_rejected_reply["raw"].startswith("bd 06 8a")
    assert not dev.connected


async def test_missing_characteristic_clears_cache_and_reconnects(no_gap, caplog) -> None:
    client = FakeClient()
    client.services = FakeServices(STALE_SERVICES)
    dev = _device()
    with _connect_to(client):
        status = await dev.update()
    assert status.blue == 100
    assert client.cache_cleared == 1
    assert client.connects == 2
    assert "clearing the Bluetooth service cache" in caplog.text
    assert p.SERVICE_UUID in dev.last_services


async def test_lamp_without_control_characteristic_fails_clearly(no_gap) -> None:
    client = FakeClient()
    client.services = FakeServices(STALE_SERVICES)
    client.services_after_clear = FakeServices(STALE_SERVICES)
    dev = _device()
    with _connect_to(client):
        with pytest.raises(device_mod.PLightError, match="does not offer the control characteristic"):
            await dev.update()
    assert client.cache_cleared == 1
    assert not client.is_connected
    assert dev._client is None
    assert list(dev.last_services) == ["00001800-0000-1000-8000-00805f9b34fb"]


@pytest.mark.parametrize("query", ["auth", "status"])
async def test_link_lost_mid_request_fails_at_once(no_gap, monkeypatch, query) -> None:
    """A dropped link fails the waiting request now, not after REPLY_TIMEOUT."""
    monkeypatch.setattr(device_mod, "REPLY_TIMEOUT", 30)
    client = FakeClient()
    client.drop_on = query
    dev = _device()
    with _connect_to(client):
        async with asyncio.timeout(1):
            with pytest.raises(device_mod.PLightError, match="connection lost"):
                await dev.send(p.power(True))
    assert dev._client is None
    assert dev._waiters == {}
    assert dev._idle_task is None


async def test_reconnects_after_link_was_lost(no_gap) -> None:
    client = FakeClient()
    client.drop_on = "status"
    dev = _device()
    with _connect_to(client):
        with pytest.raises(device_mod.PLightError):
            await dev.update()
        client.drop_on = None
        status = await dev.update()
    assert status.blue == 100
    assert client.connects == 2
    # Authenticated again on the new link.
    assert client.written.count(p.auth(PIN)) == 2


async def test_cancel_during_request_closes_the_link(no_gap) -> None:
    client = FakeClient()
    client.silent = True
    dev = _device()
    with _connect_to(client):
        task = asyncio.create_task(dev.send(p.power(True)))
        while p.query_status() not in client.written:
            await asyncio.sleep(0)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    assert not client.is_connected
    assert dev._client is None
    assert dev._idle_task is None
    assert not dev._lock.locked()


async def test_cancel_during_connection_setup_leaves_no_client(no_gap) -> None:
    client = FakeClient()
    client.notify_gate = asyncio.Event()  # never set: setup hangs in start_notify
    dev = _device()
    with _connect_to(client):
        task = asyncio.create_task(dev.update())
        while not client.connects:
            await asyncio.sleep(0)
        await asyncio.sleep(0)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    assert not client.is_connected
    assert dev._client is None


async def test_unexpected_error_closes_the_link(no_gap) -> None:
    client = FakeClient()
    dev = _device()

    def broken_build(_status):
        raise ValueError("bug in a command builder")

    with _connect_to(client):
        with pytest.raises(ValueError):
            await dev.send(build=broken_build)
    assert not client.is_connected
    assert dev._client is None
    assert dev._idle_task is None


async def test_disconnect_callback_of_old_link_fails_nothing(no_gap) -> None:
    dev = _device()
    current = object()
    dev._client = current
    fut = asyncio.get_running_loop().create_future()
    dev._waiters["status"] = fut
    dev._on_disconnected(object())
    assert not fut.done()
    assert dev._client is current
    dev._on_disconnected(current)
    assert isinstance(fut.exception(), device_mod.PLightError)


async def test_connection_does_not_pass_deprecated_callback(no_gap) -> None:
    client = FakeClient()
    dev = _device()
    with _connect_to(client) as connect:
        await dev.update()
    assert "ble_device_callback" not in connect.call_args.kwargs


async def test_link_lost_between_command_and_status_query(no_gap) -> None:
    """Dropped after a command is written: a PLightError, not an AssertionError."""
    client = FakeClient()
    client.drop_after = p.power(True)
    dev = _device()
    with _connect_to(client):
        with pytest.raises(device_mod.PLightError, match="connection lost"):
            await dev.send(p.power(True))
    assert p.query_status() not in client.written
    assert dev._client is None
    assert dev._waiters == {}


async def test_link_lost_before_clock_sync(no_gap) -> None:
    client = FakeClient()
    dev = _device()

    # Answer the PIN check, then drop before the clock-sync write.
    original = client.write_gatt_char

    async def write(uuid, frame, response=False):
        if frame == p.auth(PIN):
            client.written.append(frame)
            client._reply([p.GET, 0x06, p.R_AUTH, 1, 0xFF, 0xFF, 0xFF, 0xFF])
            client.drop()
            return
        await original(uuid, frame, response)

    client.write_gatt_char = write
    with _connect_to(client):
        with pytest.raises(device_mod.PLightError, match="connection lost"):
            await dev.update()
    assert dev._client is None


async def test_failed_write_leaves_no_unretrieved_future(no_gap) -> None:
    """The lost-link error set on a waiting request is consumed, not leaked."""
    client = FakeClient()
    dev = _device()
    with _connect_to(client):
        await dev.update()
        dev._client = client
        client.is_connected = True
        futures = []
        real_create = asyncio.get_running_loop().create_future

        def track():
            fut = real_create()
            futures.append(fut)
            return fut

        async def write(_uuid, frame, response=False):
            # The link drops during the write: the callback fails the waiter,
            # then the write itself errors.
            client.drop()
            raise BleakError("write failed")

        client.write_gatt_char = write
        with patch.object(asyncio.get_running_loop(), "create_future", track):
            with pytest.raises(BleakError):
                await dev._request(p.query_status(), "status")
    assert len(futures) == 1
    fut = futures[0]
    assert fut.done()
    # Retrieved: asyncio won't log "Future exception was never retrieved".
    assert fut._log_traceback is False


async def test_command_uses_status_read_after_connecting(no_gap) -> None:
    """A change made in the phone app between polls must not be undone."""
    client = FakeClient()
    dev = _device()
    with _connect_to(client):
        await dev.update()
        client.rgbw = [10, 80, 30, 0]  # the phone app
        await dev.send(build=lambda s: [p.color(50, s.green, s.blue)])
        assert client.rgbw == [50, 80, 30, 0]

        # On a link that stayed open the status is current: no extra query.
        client.written.clear()
        await dev.send(build=lambda s: [p.color(60, s.green, s.blue)])
    assert client.written == [p.color(60, 80, 30), p.query_status()]
    await dev.disconnect()


@pytest.mark.parametrize("error", [TimeoutError(), BleakError("boom")])
async def test_failed_disconnect_keeps_the_result(no_gap, error) -> None:
    client = FakeClient()
    client.disconnect = AsyncMock(side_effect=error)
    dev = _device()
    with _connect_to(client):
        status = await dev.update()
    client.disconnect.assert_awaited_once()
    assert status.blue == 100


async def test_unload_does_not_abort_an_idle_disconnect(no_gap, monkeypatch) -> None:
    monkeypatch.setattr(device_mod, "IDLE_DISCONNECT_SECONDS", 0)
    client = FakeClient()
    started = asyncio.Event()

    async def slow_disconnect() -> None:
        started.set()
        await asyncio.sleep(0.02)
        client.is_connected = False

    client.disconnect = slow_disconnect
    dev = _device()
    with _connect_to(client):
        await dev.send(p.power(True))
        await started.wait()
        await dev.disconnect()
    assert not client.is_connected


async def test_clock_syncs_hourly_and_when_the_utc_offset_changes(no_gap, monkeypatch) -> None:
    tz = ZoneInfo("America/New_York")
    start = datetime(2026, 11, 1, 1, 30, tzinfo=tz).timestamp()  # clocks go back at 02:00 EDT
    client = FakeClient()
    dev = _device()
    synced = []
    with _connect_to(client):
        for minute in range(0, 121, 10):
            now = datetime.fromtimestamp(start + minute * 60, tz)
            monkeypatch.setattr(device_mod.dt_util, "now", lambda now=now: now)
            client.written.clear()
            await dev.update()
            if p.sync_time(now) in client.written:
                synced.append(minute)
    # First connection, the change at 02:00, then more than an hour later.
    assert synced == [0, 30, 100]
