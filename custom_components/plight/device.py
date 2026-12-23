"""BLE client for a single P-Light lamp."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from datetime import datetime
import logging

from bleak.backends.device import BLEDevice
from bleak.exc import BleakError
from bleak_retry_connector import (
    BleakClientWithServiceCache,
    establish_connection,
)

from homeassistant.util import dt as dt_util

from . import protocol as p
from .const import IDLE_DISCONNECT_SECONDS, TIME_SYNC_INTERVAL

_LOGGER = logging.getLogger(__name__)

REPLY_TIMEOUT = 5.0
WRITE_GAP = 0.1
# Drop replies whose checksum doesn't match (layout confirmed on a real lamp).
VERIFY_REPLY_CHECKSUM = True


class PLightError(Exception):
    """Communication with the lamp failed."""


class PLightAuthError(PLightError):
    """The lamp rejected the PIN."""


class PLightDevice:
    """Connects on demand, authenticates, and keeps the link only while busy."""

    def __init__(self, ble_device: BLEDevice, pin: str) -> None:
        self._ble_device = ble_device
        self._pin = pin
        self._client: BleakClientWithServiceCache | None = None
        self._lock = asyncio.Lock()
        self._waiters: dict[str, asyncio.Future] = {}
        # Held here so the task can't be garbage-collected while it waits.
        self._idle_task: asyncio.Task | None = None
        self._last_time_sync: datetime | None = None
        self.status: p.Status | None = None
        # Shown in diagnostics to help debug protocol problems.
        self.last_rejected_reply: dict[str, str] | None = None
        self.last_services: dict[str, list[str]] | None = None

    @property
    def connected(self) -> bool:
        return bool(self._client and self._client.is_connected)

    @property
    def last_time_sync(self) -> datetime | None:
        return self._last_time_sync

    @property
    def address(self) -> str:
        return self._ble_device.address

    @property
    def name(self) -> str:
        return self._ble_device.name or self._ble_device.address

    def set_ble_device(self, ble_device: BLEDevice) -> None:
        """Update the BLEDevice (e.g. when another adapter/proxy sees it better)."""
        self._ble_device = ble_device

    # ---- public API -------------------------------------------------------

    async def update(self) -> p.Status:
        """Fetch the current status.

        A link opened just for this poll is closed straight away, so the phone app
        can connect between polls. A link left open by a recent command is kept.
        """
        return await self.send(linger=False)

    async def send(
        self,
        *frames: bytes,
        build: Callable[[p.Status], list[bytes]] | None = None,
        linger: bool = True,
    ) -> p.Status:
        """Send command frames, then return the refreshed status.

        ``build`` is called while holding the lock with the lamp's current status, so
        commands that depend on it (e.g. change only red) don't overwrite a change
        made by a concurrent call or in the phone app.

        With ``linger`` the link stays open for IDLE_DISCONNECT_SECONDS, since user
        commands tend to come in bursts (dragging a slider, a scene, a script).
        """
        async with self._lock:
            connected_here = False
            succeeded = False
            try:
                connected_here = await self._ensure_connected()
                if build is not None:
                    # While our link was down the phone app may have changed the lamp,
                    # so the last known status can't be trusted after a new connection.
                    if connected_here or self.status is None:
                        self.status = await self._request(p.query_status(), "status")
                    frames = (*frames, *build(self.status))
                for frame in frames:
                    await self._write(frame)
                    await asyncio.sleep(WRITE_GAP)
                status = await self._request(p.query_status(), "status")
                succeeded = True
            except PLightError:
                raise
            except (BleakError, TimeoutError) as err:
                raise PLightError(f"{self.name}: {err!r}") from err
            finally:
                if not succeeded:
                    # Any failure, including cancellation (unload, shutdown, a
                    # Home Assistant timeout), closes the link: a half-finished
                    # transaction must not leave it open with no idle timer.
                    # Shielded so a second cancel can't stop the disconnect.
                    await asyncio.shield(self._disconnect())
            if linger:
                self._schedule_idle_disconnect()
            elif connected_here:
                await self._disconnect()
        return status

    async def disconnect(self) -> None:
        """Close the link now and stop the idle timer (used on unload)."""
        async with self._lock:
            # Holding the lock means the idle task is still waiting, never halfway
            # through a disconnect that cancelling it would abort.
            task, self._idle_task = self._idle_task, None
            if task and not task.done():
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
            await self._disconnect()

    # ---- internals --------------------------------------------------------

    async def _ensure_connected(self) -> bool:
        """Connect and authenticate if needed. Return True if a new link was opened."""
        if self._client and self._client.is_connected:
            return False
        client = await self._connect()
        if client.services.get_characteristic(p.CHAR_UUID) is None:
            # Usually a stale or half-read service cache (BlueZ or a Bluetooth proxy
            # kept an incomplete list from an earlier connection). Re-read it once.
            _LOGGER.warning(
                "%s: control characteristic %s not found (lamp offers: %s); "
                "clearing the Bluetooth service cache and reconnecting",
                self.name, p.CHAR_UUID, self.last_services,
            )
            await client.clear_cache()
            await self._disconnect()
            client = await self._connect()
            if client.services.get_characteristic(p.CHAR_UUID) is None:
                raise PLightError(
                    f"{self.name}: the lamp does not offer the control characteristic "
                    f"{p.CHAR_UUID} (it offers: {self.last_services})"
                )
        await client.start_notify(p.CHAR_UUID, self._on_notify)
        if not await self._request(p.auth(self._pin), "auth"):
            raise PLightAuthError(f"{self.name}: PIN rejected")
        # Home Assistant's configured time zone, not the OS one (they differ in some
        # Docker/venv installs). The lamp clock has no time zone, so send local time.
        now = dt_util.now()
        if self._time_sync_due(now):
            await self._write(p.sync_time(now))
            await asyncio.sleep(WRITE_GAP)
            self._last_time_sync = now
        return True

    def _time_sync_due(self, now: datetime) -> bool:
        last = self._last_time_sync
        if last is None or now.utcoffset() != last.utcoffset():
            return True  # never synced, or daylight saving / the time zone changed
        # Subtracting datetimes that share a time zone compares wall clocks, which is
        # wrong across a clock change; timestamps are real elapsed time.
        return now.timestamp() - last.timestamp() > TIME_SYNC_INTERVAL.total_seconds()

    async def _connect(self) -> BleakClientWithServiceCache:
        _LOGGER.debug("%s: connecting", self.name)
        client = await establish_connection(
            BleakClientWithServiceCache,
            self._ble_device,
            self.name,
            disconnected_callback=self._on_disconnected,
        )
        self._client = client
        # Kept for diagnostics: what the lamp offered on the latest connection.
        self.last_services = {
            service.uuid: [
                f"{char.uuid} ({','.join(char.properties)})" for char in service.characteristics
            ]
            for service in client.services
        }
        return client

    async def _write(self, frame: bytes) -> None:
        # The link can drop between two writes (e.g. during WRITE_GAP), and
        # _on_disconnected then clears self._client.
        client = self._client
        if client is None or not client.is_connected:
            raise PLightError(f"{self.name}: Bluetooth connection lost")
        _LOGGER.debug("%s >> %s", self.name, frame.hex(" "))
        await client.write_gatt_char(p.CHAR_UUID, frame, response=False)

    async def _request(self, frame: bytes, kind: str):
        fut = asyncio.get_running_loop().create_future()
        self._waiters[kind] = fut
        try:
            await self._write(frame)
            async with asyncio.timeout(REPLY_TIMEOUT):
                return await fut
        finally:
            self._waiters.pop(kind, None)
            if not fut.done():
                fut.cancel()
            elif not fut.cancelled():
                # If the write failed after a lost link already failed this
                # future, mark its error as seen so asyncio doesn't log
                # "Future exception was never retrieved".
                fut.exception()

    def _resolve(self, kind: str, value) -> None:
        fut = self._waiters.get(kind)
        if fut and not fut.done():
            fut.set_result(value)

    def _on_notify(self, _char, data: bytearray) -> None:
        raw = bytes(data)
        _LOGGER.debug(
            "%s << %s (checksum %s)", self.name, raw.hex(" "), "ok" if p.checksum_ok(raw) else "MISMATCH"
        )
        msg = p.parse(raw, verify_checksum=VERIFY_REPLY_CHECKSUM)
        if isinstance(msg, p.Status):
            self.status = msg
            self._resolve("status", msg)
        elif isinstance(msg, dict) and msg.get("type") == "auth":
            self._resolve("auth", msg["ok"])
        elif isinstance(msg, dict) and msg.get("type") in ("bad_checksum", "invalid_status"):
            # Warning, not debug: if every reply lands here, the reply layout
            # assumed in protocol is wrong for this lamp.
            _LOGGER.warning("%s: ignoring corrupted reply (%s): %s", self.name, msg["type"], msg["raw"])
            self.last_rejected_reply = {
                "type": msg["type"], "raw": msg["raw"], "at": dt_util.now().isoformat()
            }

    def _on_disconnected(self, client) -> None:
        # BlueZ may report an old link's disconnect after a new one is up;
        # only react to the client that actually went away. Our own
        # _disconnect() clears self._client first, so this runs only when the
        # lamp or the radio dropped the link.
        if client is not self._client:
            return
        _LOGGER.debug("%s: connection lost", self.name)
        self._client = None
        # Fail waiting requests now instead of after REPLY_TIMEOUT.
        for fut in tuple(self._waiters.values()):
            if not fut.done():
                fut.set_exception(PLightError(f"{self.name}: Bluetooth connection lost"))

    def _schedule_idle_disconnect(self) -> None:
        """(Re)start the idle timer; the latest command resets it."""
        if self._idle_task and not self._idle_task.done():
            self._idle_task.cancel()
        self._idle_task = asyncio.get_running_loop().create_task(
            self._idle_disconnect(), name=f"plight idle disconnect {self.address}"
        )

    async def _idle_disconnect(self) -> None:
        await asyncio.sleep(IDLE_DISCONNECT_SECONDS)
        async with self._lock:
            _LOGGER.debug("%s: idle, disconnecting", self.name)
            await self._disconnect()

    async def _disconnect(self) -> None:
        client, self._client = self._client, None
        if client and client.is_connected:
            try:
                await client.disconnect()
            except (BleakError, TimeoutError) as err:
                # Never let a failed disconnect replace the result of the command.
                _LOGGER.debug("%s: disconnect error %r", self.name, err)


