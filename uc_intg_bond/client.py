"""Bond Local API client."""

import json
import logging
from typing import Any

import aiohttp

_LOG = logging.getLogger(__name__)

_TIMEOUT = aiohttp.ClientTimeout(total=15, connect=8)


class BondError(Exception):
    """Raised when the Bond hub cannot be reached or rejects a request."""


class BondClient:
    def __init__(self, host: str, token: str = "") -> None:
        self._host = host
        self._token = token
        self._session: aiohttp.ClientSession | None = None

    async def _get_session(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession(
                connector=aiohttp.TCPConnector(force_close=True),
                timeout=_TIMEOUT,
                headers={"User-Agent": "UC-Bond-Integration"},
            )
        return self._session

    async def _request(self, method: str, path: str, **kwargs: Any) -> Any:
        headers = dict(kwargs.pop("headers", {}))
        if self._token:
            headers["BOND-Token"] = self._token
        url = f"http://{self._host}{path}"
        try:
            session = await self._get_session()
            async with session.request(method, url, headers=headers, **kwargs) as response:
                if not 200 <= response.status < 300:
                    raise BondError(f"{method} {path} failed: HTTP {response.status}")
                body = await response.text()
                return json.loads(body) if body.strip() else {}
        except BondError:
            raise
        except (aiohttp.ClientError, TimeoutError, ValueError, OSError) as err:
            raise BondError(f"{method} {path} failed: {err}") from err

    async def get_version(self) -> dict[str, Any]:
        return await self._request("GET", "/v2/sys/version") or {}

    async def get_token(self) -> dict[str, Any]:
        return await self._request("GET", "/v2/token") or {}

    async def unlock_with_pin(self, pin: str) -> None:
        await self._request("PATCH", "/v2/token", json={"locked": 0, "pin": pin})

    async def get_devices(self) -> dict[str, Any]:
        return await self._request("GET", "/v2/devices") or {}

    async def get_device(self, device_id: str) -> dict[str, Any]:
        return await self._request("GET", f"/v2/devices/{device_id}") or {}

    async def execute_action(self, device_id: str, action: str, argument: Any = None) -> None:
        data: dict[str, Any] = {}
        if argument is not None:
            data["argument"] = argument
        await self._request("PUT", f"/v2/devices/{device_id}/actions/{action}", json=data)

    async def close(self) -> None:
        if self._session and not self._session.closed:
            await self._session.close()
        self._session = None
