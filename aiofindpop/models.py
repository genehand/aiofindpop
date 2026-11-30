"""Data models for the state a FindPop device reports."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from .const import POWER_ON_VALUE

__all__ = ["FindPopInfo"]


class FindPopInfo:
    """A snapshot of ``/getinfo?``.

    Field names follow the device JSON, except for the two abbreviated ones:
    ``sens`` is exposed as :attr:`sensitivity` and ``runT`` as :attr:`run_time`.
    Nothing is converted: values are exactly what the firmware reported, in the
    firmware's range (brightness 0-100, not Home Assistant's 0-255).

    The device has no push channel; take a new snapshot with
    :meth:`FindPopDevice.async_update`.
    """

    def __init__(self, raw_data: Mapping[str, Any]) -> None:
        """Initialize the snapshot from the device's JSON reply."""
        self.raw_data: dict[str, Any] = dict(raw_data)

    def __repr__(self) -> str:
        """Return a readable representation."""
        return (
            f"<FindPopInfo name={self.name!r} version={self.version!r} "
            f"power={self.power!r} brightness={self.brightness!r}>"
        )

    @property
    def code(self) -> int | None:
        """Return the reply code. 11 marks a successful info reply."""
        return self.raw_data.get("code")

    @property
    def name(self) -> str | None:
        """Return the configured device name."""
        return self.raw_data.get("name")

    @property
    def version(self) -> str | None:
        """Return the firmware version, for example ``2.1.13``."""
        return self.raw_data.get("version")

    @property
    def ip(self) -> str | None:
        """Return the IP address the device reports for itself."""
        return self.raw_data.get("ip")

    @property
    def ssid(self) -> str | None:
        """Return the network SSID the device is on, or its AP SSID."""
        return self.raw_data.get("ssid")

    @property
    def leds(self) -> list[int]:
        """Return the LED counts per layout, 441 for the CL441 curtain."""
        leds = self.raw_data.get("leds") or []
        return [int(value) for value in leds]

    @property
    def led_count(self) -> int | None:
        """Return the LED count of the first layout, if reported."""
        leds = self.leds
        return leds[0] if leds else None

    @property
    def model(self) -> list[int]:
        """Return the raw model tuple, ``[2, 0]`` for the CL441 curtain."""
        model = self.raw_data.get("model") or []
        return [int(value) for value in model]

    @property
    def brightness(self) -> int | None:
        """Return brightness on the device's 0-100 scale."""
        value = self.raw_data.get("brightness")
        return None if value is None else int(value)

    @property
    def sensitivity(self) -> int | None:
        """Return microphone sensitivity (0-100), reported as ``sens``."""
        value = self.raw_data.get("sens")
        return None if value is None else int(value)

    @property
    def power(self) -> int | None:
        """Return the raw ``power`` field.

        Warning:
            The field is **inverted**: 0 means the strip is lit, 1 means it is dark.
            Use :attr:`is_on` to avoid getting this wrong.
        """
        value = self.raw_data.get("power")
        return None if value is None else int(value)

    @property
    def is_on(self) -> bool | None:
        """Return whether the strip is lit, from the inverted ``power`` field."""
        power = self.power
        return None if power is None else power == POWER_ON_VALUE

    @property
    def hex_color(self) -> str | None:
        """Return the last color set, or ``None`` in effect/image mode."""
        return self.raw_data.get("hexColor")

    @property
    def mirror(self) -> int | None:
        """Return the raw mirror flag (1 = mirrored), or ``None``."""
        value = self.raw_data.get("mirror")
        return None if value is None else int(value)

    @property
    def run_time(self) -> int | None:
        """Return the uptime in milliseconds, reported as ``runT``."""
        value = self.raw_data.get("runT")
        return None if value is None else int(value)

    @property
    def on_timer(self) -> int | None:
        """Return the on-timer value, reported as ``onT``."""
        value = self.raw_data.get("onT")
        return None if value is None else int(value)

    @property
    def off_timer(self) -> int | None:
        """Return the off-timer value, reported as ``offT``."""
        value = self.raw_data.get("offT")
        return None if value is None else int(value)

    @property
    def mqtt_connected(self) -> bool | None:
        """Return whether the vendor cloud link is up. Irrelevant for local control."""
        value = self.raw_data.get("mqtt_connected")
        return None if value is None else bool(value)
