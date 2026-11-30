"""Tests for the transport layer."""

from __future__ import annotations

import asyncio

import aiohttp
from aiohttp.test_utils import TestClient
import pytest

from aiofindpop import (
    FindPopConnection,
    FindPopConnectionError,
    FindPopDevice,
    FindPopProtocolError,
)
from aiofindpop.connection import FindPopConnection as ConnectionFromModule

from .conftest import FakeDevice


async def test_execute_json_returns_reply(
    connection: FindPopConnection, fake_device: FakeDevice
) -> None:
    """A JSON reply is decoded and the command is sent verbatim."""
    fake_device.set_info()
    payload = await connection.async_execute_json(b"/getinfo?")
    assert payload["code"] == 11
    assert fake_device.commands == [b"/getinfo?"]


async def test_base_url(connection: FindPopConnection, client: TestClient) -> None:
    """The base URL points at the fake server and has no trailing slash."""
    assert connection.base_url == (
        f"http://{client.server.host}:{client.server.port}"
    )


async def test_ipv6_host_is_bracketed() -> None:
    """IPv6 literals are bracketed in the URL."""
    async with aiohttp.ClientSession() as session:
        connection = FindPopConnection("[fd00::1]", session=session)
    assert connection.base_url == "http://[fd00::1]:80"
    assert connection.host == "fd00::1"


async def test_short_command_is_rejected(connection: FindPopConnection) -> None:
    """The firmware drops the connection for short bodies, so do not send them."""
    with pytest.raises(FindPopProtocolError, match="shorter than 3"):
        await connection.async_execute(b"ab")


async def test_http_error_raises_protocol_error(
    connection: FindPopConnection, fake_device: FakeDevice
) -> None:
    """A non-200 reply means the device answered something unexpected."""
    fake_device.status = 500
    with pytest.raises(FindPopProtocolError, match="HTTP 500"):
        await connection.async_execute(b"/getinfo?")


async def test_non_json_reply_raises_protocol_error(
    connection: FindPopConnection, fake_device: FakeDevice
) -> None:
    """A body that is not JSON cannot be a state reply."""
    fake_device.reply = b"This URI does not exist"
    with pytest.raises(FindPopProtocolError, match="non-JSON"):
        await connection.async_execute_json(b"/getinfo?")


async def test_non_object_json_reply_raises_protocol_error(
    connection: FindPopConnection, fake_device: FakeDevice
) -> None:
    """The protocol always uses a JSON object envelope."""
    fake_device.reply = b"[1, 2]"
    with pytest.raises(FindPopProtocolError, match="list"):
        await connection.async_execute_json(b"/getinfo?")


async def test_unreachable_device_raises_connection_error() -> None:
    """Connecting to nothing raises the library's connection error."""
    async with aiohttp.ClientSession() as session:
        connection = FindPopConnection(
            "127.0.0.1", session=session, port=1, timeout=1
        )
        with pytest.raises(FindPopConnectionError, match="failed"):
            await connection.async_execute(b"/getinfo?")


async def test_commands_are_serialized(
    connection: FindPopConnection, fake_device: FakeDevice
) -> None:
    """The ESP32 httpd drops overlapping requests, so the lock must serialize."""
    fake_device.delay = 0.02
    await asyncio.gather(
        *(connection.async_execute(b"/getinfo?") for _ in range(5))
    )
    assert len(fake_device.commands) == 5
    assert fake_device.max_active == 1


def test_module_exports_connection() -> None:
    """The transport is importable from the package root and its module."""
    assert FindPopConnection is ConnectionFromModule


async def test_device_builds_its_connection(
    device: FindPopDevice, client: TestClient
) -> None:
    """A device takes the host and the caller's session, like other HA libraries."""
    assert device.connection.host == client.server.host
    assert device.connection.port == client.server.port
    assert device.connection.session is client.session
    assert device.host == client.server.host
