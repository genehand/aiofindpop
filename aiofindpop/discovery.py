"""UDP discovery of FindPop devices.

The app broadcasts a one byte probe to ``255.255.255.255:8160`` and every device
answers with its six raw MAC bytes, sent from the same port. Home Assistant only
needs the address to add a device, so use :func:`async_discover_devices` during the
config flow and keep a short timeout.
"""

from __future__ import annotations

import asyncio
import base64
import binascii
from collections.abc import Iterable
from dataclasses import dataclass

from .const import (
    DISCOVERY_BROADCAST,
    DISCOVERY_PORT,
    DISCOVERY_PROBES,
)
from .exceptions import FindPopConnectionError

__all__ = ["DiscoveredDevice", "async_discover_devices", "format_mac", "parse_mac"]

_MAC_LENGTH = 6


def format_mac(raw: bytes) -> str:
    """Return a colon separated, lowercase MAC address."""
    return ":".join(f"{byte:02x}" for byte in raw[:_MAC_LENGTH])


def parse_mac(payload: bytes) -> str | None:
    """Return the MAC address in a discovery reply, or ``None`` if it is not one.

    Firmware answers with six raw bytes; some builds base64 encode them, so both
    forms are accepted.
    """
    if len(payload) == _MAC_LENGTH:
        return format_mac(payload)

    try:
        decoded = base64.b64decode(payload.strip(), validate=True)
    except (binascii.Error, ValueError):
        return None
    if len(decoded) == _MAC_LENGTH:
        return format_mac(decoded)
    return None


@dataclass(frozen=True, slots=True)
class DiscoveredDevice:
    """A device that answered a discovery probe."""

    mac: str
    host: str

    @property
    def unique_id(self) -> str:
        """Return an identifier that survives IP address changes."""
        return self.mac


class _DiscoveryProtocol(asyncio.DatagramProtocol):
    """Collect discovery replies into a MAC keyed mapping."""

    def __init__(self, devices: dict[str, DiscoveredDevice]) -> None:
        self.devices = devices
        self.transport: asyncio.DatagramTransport | None = None

    def connection_made(self, transport: asyncio.BaseTransport) -> None:
        """Keep the transport so the caller can close it."""
        self.transport = transport  # type: ignore[assignment]

    def datagram_received(self, data: bytes, addr: tuple[str, int]) -> None:
        """Record one reply."""
        mac = parse_mac(data)
        if mac is None:
            return
        self.devices[mac] = DiscoveredDevice(mac=mac, host=addr[0])

    def error_received(self, exc: Exception) -> None:
        """Ignore ICMP style errors; discovery is best effort."""


async def async_discover_devices(
    timeout: float = 2.0,
    *,
    port: int = DISCOVERY_PORT,
    broadcast_address: str = DISCOVERY_BROADCAST,
    addresses: Iterable[str] | None = None,
    probes: Iterable[bytes] = DISCOVERY_PROBES,
) -> dict[str, DiscoveredDevice]:
    """Discover devices and return them keyed by MAC address.

    Args:
        timeout: Seconds to wait for replies.
        port: UDP port to probe; devices answer from the same port.
        broadcast_address: Address the probes are sent to.
        addresses: Extra hosts to probe directly, for example a DHCP reservation.
        probes: Payloads to send. Firmware answers the raw byte ``1`` and its base64
            encoding.

    Returns:
        A mapping of MAC address to :class:`DiscoveredDevice`. Empty when nothing
        answers; discovery never blocks longer than ``timeout`` plus socket setup.

    Raises:
        FindPopConnectionError: the discovery socket could not be created, for
            example because broadcasting is not permitted.
    """
    loop = asyncio.get_running_loop()
    devices: dict[str, DiscoveredDevice] = {}
    targets = {broadcast_address, *(addresses or ())}
    transport: asyncio.DatagramTransport | None = None

    try:
        protocol = _DiscoveryProtocol(devices)
        transport, _ = await loop.create_datagram_endpoint(
            lambda: protocol,
            local_addr=("0.0.0.0", 0),
            allow_broadcast=True,
        )
        for probe in probes:
            for target in targets:
                transport.sendto(probe, (target, port))
        await asyncio.sleep(timeout)
    except OSError as err:
        raise FindPopConnectionError(f"Discovery failed: {err}") from err
    finally:
        if transport is not None:
            transport.close()

    return devices
