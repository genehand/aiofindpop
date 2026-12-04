"""The device object: state plus the commands that change it."""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from typing import Any

from aiohttp import ClientSession

from . import commands
from .connection import FindPopConnection
from .const import (
    COLOR_ROWS,
    COMMAND_GET_INFO,
    DEFAULT_FRAME_DELAY_MS,
    DEFAULT_FRAME_HOLD,
    DEFAULT_PORT,
    DEFAULT_TIMEOUT,
    INFO_SUCCESS_CODE,
)
from .exceptions import FindPopProtocolError
from .models import FindPopInfo

__all__ = ["FindPopDevice"]


class FindPopDevice:
    """A FindPop / KBD curtain light on the local network.

    Create one per device with a caller-owned session, then read state with
    :meth:`async_update` and change it with the ``async_set_*`` methods::

        device = FindPopDevice(host, session=async_get_clientsession(hass))
        info = await device.async_update()
        if info.is_on:
            await device.async_set_brightness(40)
            await device.async_set_color("#ff0000")

    The library does not poll and does not update :attr:`info` from write commands;
    the caller decides when to refresh.
    """

    def __init__(
        self,
        host: str,
        *,
        session: ClientSession,
        port: int = DEFAULT_PORT,
        timeout: float = DEFAULT_TIMEOUT,
    ) -> None:
        """Initialize the device.

        Args:
            host: IP address or hostname of the device.
            session: The caller's aiohttp session, shared by Home Assistant.
            port: HTTP port. Devices only listen on 80.
            timeout: Request timeout in seconds.
        """
        self.connection = FindPopConnection(
            host, session=session, port=port, timeout=timeout
        )
        #: The last :class:`FindPopInfo` read, or ``None`` before the first update.
        self.info: FindPopInfo | None = None

    def __repr__(self) -> str:
        """Return a readable representation."""
        return f"<FindPopDevice {self.connection.base_url}>"

    @property
    def host(self) -> str:
        """Return the host the device is reached at."""
        return self.connection.host

    @property
    def is_on(self) -> bool | None:
        """Return whether the strip is lit, or ``None`` before the first update."""
        return None if self.info is None else self.info.is_on

    async def async_update(self) -> FindPopInfo:
        """Fetch ``/getinfo?`` and return the new snapshot.

        Raises:
            FindPopProtocolError: the device answered with a code other than 11.
            FindPopConnectionError: the device could not be reached.
        """
        raw_data = await self.connection.async_execute_json(COMMAND_GET_INFO)
        code = raw_data.get("code")
        if code != INFO_SUCCESS_CODE:
            raise FindPopProtocolError(
                f"Device rejected /getinfo? with code {code}: {raw_data!r}"
            )
        self.info = FindPopInfo(raw_data)
        return self.info

    async def async_set_power(self, on: bool) -> None:
        """Turn the strip on or off."""
        await self.connection.async_execute(commands.power_command(on))

    async def async_turn_on(self) -> None:
        """Turn the strip on, restoring the last color it was given."""
        await self.async_set_power(True)

    async def async_turn_off(self) -> None:
        """Turn the strip off."""
        await self.async_set_power(False)

    async def async_set_brightness(self, brightness: int) -> None:
        """Set brightness on the device's 0-100 scale.

        Out of range values are clamped. The firmware leaves the strip on, so there
        is no need (and it is wrong) to send a power command afterwards.
        """
        await self.connection.async_execute(commands.brightness_command(brightness))

    async def async_set_color(
        self,
        hex_color: str,
        *,
        zone: int = 0,
        rows: Sequence[int] = COLOR_ROWS,
        slot: int = 0,
    ) -> None:
        """Paint a solid ``#rrggbb`` color.

        This is the verified path: it sends the app's color template via
        ``/setdata?``. The device stays on afterwards. It also switches the device out
        of effect/image mode, which is why ``hexColor`` is readable again afterwards.
        """
        await self.connection.async_execute(
            commands.color_command(hex_color, zone=zone, rows=rows, slot=slot)
        )

    async def async_set_sensitivity(self, sensitivity: int) -> None:
        """Set microphone sensitivity (0-100, clamped)."""
        await self.connection.async_execute(commands.sensitivity_command(sensitivity))

    async def async_set_mirror(self, mirror: bool) -> None:
        """Mirror the layout."""
        await self.connection.async_execute(commands.mirror_command(mirror))

    async def async_set_name(self, name: str) -> None:
        """Rename the device (ASCII only)."""
        await self.connection.async_execute(commands.name_command(name))

    async def async_cancel_effect(self, cancel: bool = True) -> None:
        """Ask the device to cancel the running effect."""
        await self.connection.async_execute(commands.cancel_command(cancel))

    async def async_set_timer(
        self,
        on_minutes: int,
        off_minutes: int,
        current_time: int = 0,
    ) -> None:
        """Set the device's on/off timers, in minutes.

        ``current_time`` is the device clock in seconds; leave it at 0 if unknown.
        """
        await self.connection.async_execute(
            commands.timer_command(on_minutes, off_minutes, current_time)
        )

    async def async_play_pattern(self, index: int, *, power_on: bool = True) -> None:
        """Play a built-in pattern by index.

        The index is a little endian ``uint16``; the app's factory screen enumerates
        them one by one. ``/setp?`` clears ``power``, so the strip is switched back on
        unless ``power_on`` is ``False``.

        Warning:
            Some indices start sequences that are hard to cancel: neither ``/canc?``
            nor ``/showoff?`` stopped them, only a power cycle did. Probe deliberately.
        """
        await self.connection.async_execute(commands.pattern_command(index))
        if power_on:
            await self.async_turn_on()

    async def async_send_playlist(
        self, entry: Mapping[str, Any] | str, *, power_on: bool = True
    ) -> None:
        """Send one playlist entry definition.

        The playlist lives in the app, not on the device: this hands over a single
        entry (``{name, type, param: {a, c}, requirements, model, ...}``), so an
        animated playlist has to be pushed entry by entry. As with
        :meth:`async_play_pattern`, the strip is switched back on unless ``power_on``
        is ``False``.
        """
        await self.connection.async_execute(commands.playlist_command(entry))
        if power_on:
            await self.async_turn_on()

    async def async_set_pixels(
        self,
        rgb: bytes | bytearray | memoryview | Sequence[bytes],
        *,
        frame_index: int = 0,
        frame_delay_ms: int = DEFAULT_FRAME_DELAY_MS,
        frame_repeat: int = 1,
        frame_hold: int = DEFAULT_FRAME_HOLD,
        repeat: bool = False,
        setdata: bool = False,
        template: str | Sequence[str] | None = None,
        power_on: bool = True,
    ) -> None:
        """Push raw RGB24 pixel frames.

        ``rgb`` is row-major data, 441 * 3 bytes for the CL441 curtain, or a sequence
        of frames for an animation. The frames are wrapped in the app's **type 5**
        container and sent in a full effect packet (``c``/``e``/``a``/``mer``/``d``/
        ``nd``/``ns``/``time``/``ho``/``rp``), see
        :func:`~aiofindpop.commands.pixels_command`.

        Verified on firmware 2.1.13: a solid colour panel sent this way lights the
        strip, and a top-red / bottom-blue frame comes out that way round. Several
        frames in one call loop on their own, and ``frame_hold`` sets the pace: the
        interval is roughly :data:`~aiofindpop.const.FRAME_TICK_MS` times that byte
        (2 ≈ 45 ms, 4 ≈ 95 ms). The device ignores ``ns`` and ``dl``, so
        ``frame_repeat`` is only for stretching further, at a frame per repeat on the
        wire.

        Raises:
            ValueError: If the frames add up to a body over
                :data:`~aiofindpop.const.MAX_BODY_BYTES`, which the device would accept
                with ``200 OK`` and then ignore.
        """
        await self.connection.async_execute(
            commands.pixels_command(
                rgb,
                frame_index=frame_index,
                frame_delay_ms=frame_delay_ms,
                frame_repeat=frame_repeat,
                frame_hold=frame_hold,
                repeat=repeat,
                setdata=setdata,
                template=template,
            )
        )
        if power_on:
            await self.async_turn_on()

    async def async_set_masks(
        self,
        masks: Sequence[Iterable[int]] | Iterable[int],
        *,
        colors: Any = None,
        frame_repeat: int = 1,
        frame_hold: int = DEFAULT_FRAME_HOLD,
        repeat: bool = False,
        template: str | Sequence[str] | None = None,
        power_on: bool = True,
    ) -> None:
        """Light a set of LEDs, or animate several sets, from 1-bit masks.

        Each frame is an iterable of LED indices (``x + y * 21``, top left first) and
        the device takes its colour from ``colors``, a slot list. One frame is a still
        image; several loop.

        ``frame_hold`` sets the pace: the interval is roughly
        :data:`~aiofindpop.const.FRAME_TICK_MS` times that byte (2 ≈ 45 ms, 4 ≈ 95 ms),
        and the vendor's effects advertise their own value there, so pass it through
        when replaying one. ``frame_repeat`` stretches a frame further at a frame per
        repeat on the wire.
        This is the cheapest way to draw: 56 bytes per frame instead of 1323, which is
        how the app's own bundled effects are built. See
        :func:`~aiofindpop.commands.mask_command`.

        ``power_on`` re-asserts power afterwards, since a frame command does not switch
        the strip on by itself.

        Raises:
            ValueError: If ``masks`` is empty, a set, or names an LED outside the panel.
        """
        await self.connection.async_execute(
            commands.mask_command(
                masks,
                colors=colors,
                frame_repeat=frame_repeat,
                frame_hold=frame_hold,
                repeat=repeat,
                template=template,
            )
        )
        if power_on:
            await self.async_turn_on()

    async def async_set_layers(
        self,
        containers: Sequence[bytes],
        *,
        colors: Any = None,
        template: str | Sequence[str] | None = None,
        repeat: bool = False,
        color_slots: bool = True,
        setdata: bool = False,
        power_on: bool = True,
    ) -> None:
        """Draw a stack of layers, one frame container each.

        The app's bundled effects are stacks: Wreath is a green ring layer and a red
        bow layer, and both are pushed in one packet with one colour program per
        layer. Build the containers with :func:`~aiofindpop.commands.mask_container`
        or :func:`~aiofindpop.commands.rgb_container`, each with its own ``frame_hold``
        and its own frame count, then pass them here in drawing order with the
        ``template`` programs -- a sequence, one per layer, which the device receives
        as the ``c`` array the app sends.

        Verified on fw 2.1.13 with Wreath: one container paints the ring, the full
        stack paints the ring and its bow.

        ``color_slots=False`` is for RGB24 layers, which carry their own colour; mask
        layers of a bundled effect pass ``colors=[]`` so the effect's own programs paint
        instead of a slot. ``power_on`` re-asserts power afterwards, since a frame
        command does not switch the strip on by itself.

        Raises:
            ValueError: If ``containers`` is empty, a template is not a device program,
                or the body would exceed
                :data:`~aiofindpop.const.MAX_BODY_BYTES`.
        """
        await self.connection.async_execute(
            commands.layers_command(
                containers,
                colors=colors,
                template=template,
                repeat=repeat,
                color_slots=color_slots,
                setdata=setdata,
            )
        )
        if power_on:
            await self.async_turn_on()

    async def async_show_demo(self, show: bool = True) -> None:
        """Show or hide the device's demo/scene overlay."""
        await self.connection.async_execute(commands.show_command(show))

    async def async_configure_wifi(self, ssid: str, password: str) -> None:
        """Provision Wi-Fi credentials over the local network."""
        await self.connection.async_execute(commands.wifi_command(ssid, password))
