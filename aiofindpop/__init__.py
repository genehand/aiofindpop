"""Async client for FindPop / KBD "CL441" curtain lights.

The library speaks the device's local HTTP protocol: every command is a body posted
to ``/kbd`` on port 80. It is async, uses the caller's ``aiohttp.ClientSession``, and
raises its own exceptions so an integration can tell an offline device from a device
that answered something unexpected.

Example:
    >>> import aiohttp
    >>> from aiofindpop import FindPopDevice
    >>> async with aiohttp.ClientSession() as session:
    ...     device = FindPopDevice("192.168.1.x", session=session)
    ...     info = await device.async_update()
    ...     print(info.name, info.version, info.is_on)
    ...     await device.async_set_color("#1e90ff")

Protocol notes, including the inverted ``power`` field and the color template the
device needs, are in the project README.
"""

from __future__ import annotations

from .connection import FindPopConnection
from .const import (
    COMMAND_PATH,
    DEFAULT_PORT,
    DEFAULT_TIMEOUT,
    DISCOVERY_PORT,
    INFO_SUCCESS_CODE,
    MIN_COMMAND_LENGTH,
)
from .device import FindPopDevice
from .discovery import DiscoveredDevice, async_discover_devices, parse_mac
from .exceptions import (
    FindPopConnectionError,
    FindPopError,
    FindPopProtocolError,
)
from .models import FindPopInfo

__all__ = [
    "COMMAND_PATH",
    "DEFAULT_PORT",
    "DEFAULT_TIMEOUT",
    "DISCOVERY_PORT",
    "INFO_SUCCESS_CODE",
    "MIN_COMMAND_LENGTH",
    "DiscoveredDevice",
    "FindPopConnection",
    "FindPopConnectionError",
    "FindPopDevice",
    "FindPopError",
    "FindPopInfo",
    "FindPopProtocolError",
    "async_discover_devices",
    "parse_mac",
]
