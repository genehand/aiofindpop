"""The transport: the only code that talks to a device.

This is the "authentication" layer of a Home Assistant library. FindPop devices have
no credentials, so the class holds the session, the host, and a lock instead of a
token: the ESP32 httpd drops connections when requests overlap, so every command is
serialized.

The `aiohttp.ClientSession` belongs to the caller (Home Assistant shares one).
"""

from __future__ import annotations

import asyncio
import json
from typing import Any

from aiohttp import ClientError, ClientResponse, ClientSession, ClientTimeout

from .const import COMMAND_PATH, DEFAULT_PORT, DEFAULT_TIMEOUT, MIN_COMMAND_LENGTH
from .exceptions import FindPopConnectionError, FindPopProtocolError

__all__ = ["FindPopConnection"]


class FindPopConnection:
    """Execute command frames against one device's HTTP endpoint."""

    def __init__(
        self,
        host: str,
        *,
        session: ClientSession,
        port: int = DEFAULT_PORT,
        timeout: float = DEFAULT_TIMEOUT,
    ) -> None:
        """Initialize the connection.

        Args:
            host: IP address or hostname of the device, for example ``192.168.1.x``.
            session: The caller's aiohttp session; it is never closed by this class.
            port: HTTP port. Devices only listen on 80.
            timeout: Request timeout in seconds.
        """
        self.session = session
        self.host = host.strip("[]")
        self.port = port
        self.timeout = timeout
        self._lock = asyncio.Lock()

    def __repr__(self) -> str:
        """Return a readable representation."""
        return f"<FindPopConnection {self.base_url}>"

    @property
    def base_url(self) -> str:
        """Return the URL commands are posted to, without a trailing slash."""
        host = f"[{self.host}]" if ":" in self.host else self.host
        return f"http://{host}:{self.port}"

    async def async_request(
        self, method: str, path: str, **kwargs: Any
    ) -> ClientResponse:
        """Make a request to the device.

        Command traffic should go through :meth:`async_execute` instead: this generic
        entry point does not serialize with it and does not read the response body.
        """
        kwargs.setdefault("timeout", ClientTimeout(total=self.timeout))
        try:
            return await self.session.request(
                method,
                f"{self.base_url}/{path.lstrip('/')}",
                **kwargs,
            )
        except (ClientError, TimeoutError) as err:
            raise FindPopConnectionError(
                f"Request to {self.host} failed: {err}"
            ) from err

    async def async_execute(self, command: bytes) -> bytes:
        """Send one command body to ``POST /kbd`` and return the raw reply.

        Raises:
            FindPopProtocolError: the body is too short, or the device answered with a
                status other than 200.
            FindPopConnectionError: the device could not be reached.
        """
        if len(command) < MIN_COMMAND_LENGTH:
            raise FindPopProtocolError(
                f"Refusing to send {command!r}: the firmware drops bodies shorter "
                f"than {MIN_COMMAND_LENGTH} bytes"
            )

        async with self._lock:
            try:
                async with self.session.post(
                    f"{self.base_url}/{COMMAND_PATH}",
                    data=command,
                    timeout=ClientTimeout(total=self.timeout),
                    headers={"Content-Type": "application/octet-stream"},
                ) as response:
                    if response.status != 200:
                        raise FindPopProtocolError(
                            f"Device answered HTTP {response.status} to "
                            f"{command[:24]!r}"
                        )
                    return await response.read()
            except (ClientError, TimeoutError) as err:
                raise FindPopConnectionError(
                    f"Command {command[:24]!r} to {self.host} failed: {err}"
                ) from err

    async def async_execute_json(self, command: bytes) -> dict[str, Any]:
        """Send a command and decode the reply as a JSON object."""
        raw = await self.async_execute(command)
        try:
            payload = json.loads(raw)
        except ValueError as err:
            raise FindPopProtocolError(
                f"Device returned a non-JSON reply to {command[:24]!r}: {raw[:64]!r}"
            ) from err
        if not isinstance(payload, dict):
            raise FindPopProtocolError(
                f"Device returned JSON {type(payload).__name__} for "
                f"{command[:24]!r}, expected an object"
            )
        return payload
