"""Shared fixtures: an aiohttp fake device that records ``/kbd`` bodies."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
import json
from typing import Any

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
import pytest

from aiofindpop import FindPopConnection, FindPopDevice

#: A real ``/getinfo?`` reply, captured from firmware 2.1.13.
INFO_REPLY: dict[str, Any] = {
    "code": 11,
    "ssid": "(#_#)",
    "ip": "127.0.0.1",
    "leds": [441],
    "model": [2, 0],
    "brightness": 50,
    "sens": 70,
    "power": 1,
    "hexColor": "#1e90ff",
    "mirror": 1,
    "rR": 1,
    "wr": -1,
    "runT": 84906449,
    "onT": 480,
    "offT": 480,
    "version": "2.1.13",
    "heap1": 56367,
    "heap2": 4035919,
    "sv": 20,
    "name": "Curtain",
    "mqtt_connected": True,
    "check_sum": "7e3cf08dc456611abb93c36daba98a58",
    "cs": 1,
}


class FakeDevice:
    """Stand-in for the device's HTTP endpoint."""

    def __init__(self) -> None:
        """Initialize an empty recorder."""
        self.commands: list[bytes] = []
        self.reply: bytes | None = None
        self.status = 200
        self.delay = 0.0
        self.active = 0
        self.max_active = 0

    async def handle(self, request: web.Request) -> web.Response:
        """Record the body and answer like the firmware would."""
        self.commands.append(await request.read())
        self.active += 1
        self.max_active = max(self.max_active, self.active)
        try:
            if self.delay:
                await asyncio.sleep(self.delay)
        finally:
            self.active -= 1
        if self.status != 200:
            return web.Response(status=self.status)
        return web.Response(body=self.reply or b"")

    def set_info(self, **changes: Any) -> None:
        """Set the reply to a ``/getinfo?`` document with ``changes`` applied."""
        self.reply = json.dumps(INFO_REPLY | changes).encode()


@pytest.fixture
def fake_device() -> FakeDevice:
    """Return a fake device."""
    return FakeDevice()


@pytest.fixture
async def client(fake_device: FakeDevice) -> AsyncIterator[TestClient]:
    """Run a fake device on a local test server."""
    app = web.Application()
    app.router.add_post("/kbd", fake_device.handle)
    test_client = TestClient(TestServer(app))
    await test_client.start_server()
    yield test_client
    await test_client.close()


@pytest.fixture
def connection(client: TestClient) -> FindPopConnection:
    """Return a connection pointing at the fake device."""
    return FindPopConnection(
        client.server.host, session=client.session, port=client.server.port
    )


@pytest.fixture
def device(client: TestClient) -> FindPopDevice:
    """Return a device backed by the fake device."""
    return FindPopDevice(
        client.server.host, session=client.session, port=client.server.port
    )
