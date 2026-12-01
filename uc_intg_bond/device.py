"""Bond hub device."""

import asyncio
import logging
from typing import Any

from ucapi_framework import DeviceEvents, PollingDevice

from uc_intg_bond.client import BondClient, BondError
from uc_intg_bond.config import BondConfig

_LOG = logging.getLogger(__name__)


class BondDevice(PollingDevice):
    def __init__(self, device_config: BondConfig, **kwargs: Any) -> None:
        try:
            interval = max(10, min(300, int(device_config.polling_interval)))
        except (TypeError, ValueError):
            interval = 30
        super().__init__(device_config, poll_interval=interval, **kwargs)
        self._device_config = device_config
        self._client = BondClient(device_config.host, device_config.token)
        self._connect_lock = asyncio.Lock()
        self._client_lock = asyncio.Lock()
        self._state = "UNAVAILABLE"
        self.remote_on = True

    @property
    def identifier(self) -> str:
        return self._device_config.identifier

    @property
    def name(self) -> str:
        return self._device_config.name

    @property
    def address(self) -> str:
        return self._device_config.host

    @property
    def log_id(self) -> str:
        return f"{self.name} ({self.address})"

    @property
    def state(self) -> str:
        return self._state

    @property
    def has_token(self) -> bool:
        return bool(self._device_config.token)

    async def connect(self) -> bool:
        async with self._connect_lock:
            return await super().connect()

    async def establish_connection(self) -> None:
        await self._refresh()

    async def poll_device(self) -> None:
        await self._refresh()

    async def _refresh(self) -> None:
        error: BondError | None = None
        async with self._client_lock:
            for _ in range(2):
                try:
                    await self._client.get_version()
                    error = None
                    break
                except BondError as err:
                    error = err
        if error is None:
            self._set_reachable()
        else:
            if self._state != "UNAVAILABLE":
                _LOG.warning("[%s] Unreachable: %s", self.log_id, error)
                self.events.emit(DeviceEvents.DISCONNECTED, self.identifier)
            self._state = "UNAVAILABLE"
        self.push_update()

    def _set_reachable(self) -> None:
        if self._state == "UNAVAILABLE":
            _LOG.info("[%s] Reachable", self.log_id)
        self._state = "ON"

    async def execute_action(self, device_id: str, action: str, argument: Any = None) -> bool:
        try:
            await self._client.execute_action(device_id, action, argument)
        except BondError as err:
            _LOG.error("[%s] Action %s on %s failed: %s", self.log_id, action, device_id, err)
            return False
        if self._state == "UNAVAILABLE":
            self._set_reachable()
            self.push_update()
        return True

    def set_remote_power(self, on: bool) -> None:
        self.remote_on = on
        self.push_update()

    async def disconnect(self) -> None:
        async with self._connect_lock:
            async with self._client_lock:
                await self._client.close()
            self._state = "UNAVAILABLE"
            await super().disconnect()
