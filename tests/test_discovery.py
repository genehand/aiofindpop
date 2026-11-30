"""Tests for UDP discovery."""

from __future__ import annotations

import asyncio
import base64
from collections.abc import AsyncIterator

import pytest

from aiofindpop import DiscoveredDevice, async_discover_devices, parse_mac
from aiofindpop.discovery import format_mac

MAC = bytes.fromhex("c82e18a4efe2")
MAC_TEXT = "c8:2e:18:a4:ef:e2"


class _FakeDevice(asyncio.DatagramProtocol):
    """Answer discovery probes with a MAC address."""

    def __init__(self) -> None:
        """Initialize without a transport."""
        self.transport: asyncio.DatagramTransport | None = None
        self.probes: list[bytes] = []

    def connection_made(self, transport: asyncio.BaseTransport) -> None:
        """Keep the transport for replies."""
        self.transport = transport  # type: ignore[assignment]

    def datagram_received(self, data: bytes, addr: tuple[str, int]) -> None:
        """Reply to every probe with the raw MAC."""
        self.probes.append(data)
        assert self.transport is not None
        self.transport.sendto(MAC, addr)


@pytest.fixture
async def advertiser() -> AsyncIterator[tuple[str, int, _FakeDevice]]:
    """Run a fake device that answers discovery probes on loopback."""
    loop = asyncio.get_running_loop()
    protocol = _FakeDevice()
    transport, _ = await loop.create_datagram_endpoint(
        lambda: protocol, local_addr=("127.0.0.1", 0)
    )
    port = transport.get_extra_info("sockname")[1]
    yield "127.0.0.1", port, protocol
    transport.close()


def test_format_mac() -> None:
    """MAC addresses are lowercase and colon separated."""
    assert format_mac(MAC) == MAC_TEXT


def test_parse_mac_raw() -> None:
    """Firmware answers with six raw bytes."""
    assert parse_mac(MAC) == MAC_TEXT


def test_parse_mac_base64() -> None:
    """Some builds base64 encode the reply."""
    assert parse_mac(base64.b64encode(MAC)) == MAC_TEXT


@pytest.mark.parametrize(
    "payload",
    [b"", b"1", b"\x00" * 5, b"\x00" * 7, b"not base64!", b"MQ=="],
)
def test_parse_mac_rejects_other_replies(payload: bytes) -> None:
    """Anything that is not a six byte MAC or its base64 is ignored."""
    assert parse_mac(payload) is None


async def test_discovery_finds_device(
    advertiser: tuple[str, int, _FakeDevice],
) -> None:
    """A reply maps the MAC to the address it came from."""
    host, port, protocol = advertiser
    devices = await async_discover_devices(
        timeout=0.2, port=port, broadcast_address=host
    )
    assert dict(devices) == {
        MAC_TEXT: DiscoveredDevice(mac=MAC_TEXT, host=host),
    }
    assert devices[MAC_TEXT].unique_id == MAC_TEXT
    assert b"1" in protocol.probes
    assert b"MQ==" in protocol.probes


async def test_discovery_probes_extra_addresses(
    advertiser: tuple[str, int, _FakeDevice],
) -> None:
    """Unicast addresses can be probed alongside the broadcast."""
    host, port, _ = advertiser
    devices = await async_discover_devices(
        timeout=0.2,
        port=port,
        broadcast_address="127.0.0.2",
        addresses=[host],
    )
    assert MAC_TEXT in devices


async def test_discovery_times_out_to_empty() -> None:
    """Nothing listening means an empty mapping, not an error."""
    devices = await async_discover_devices(
        timeout=0.05, port=1, broadcast_address="127.0.0.1"
    )
    assert dict(devices) == {}
