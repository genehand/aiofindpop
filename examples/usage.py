"""Drive a real FindPop device: read state, then paint, dim and restore.

Usage:
    python examples/usage.py 192.168.1.x
"""

from __future__ import annotations

import asyncio
import sys

import aiohttp

from aiofindpop import FindPopDevice


async def main(host: str) -> None:
    """Print the device state and exercise the verified control path."""
    async with aiohttp.ClientSession() as session:
        device = FindPopDevice(host, session=session)

        info = await device.async_update()
        print(f"{info.name} fw {info.version} ({info.led_count} LEDs)")
        print(f"on={info.is_on} brightness={info.brightness} color={info.hex_color}")

        previous = (info.hex_color, info.brightness)

        await device.async_turn_on()
        await device.async_set_color("#1e90ff")
        await device.async_set_brightness(70)
        await asyncio.sleep(3)

        # /setb? leaves the strip on, so no power command is needed here.
        if previous[0] is not None:
            await device.async_set_color(previous[0])
        if previous[1] is not None:
            await device.async_set_brightness(previous[1])

        print("restored:", await device.async_update())


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit(f"usage: {sys.argv[0]} <host>")
    asyncio.run(main(sys.argv[1]))
