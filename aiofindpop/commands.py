"""Build the command bodies sent to ``POST /kbd``.

Each function returns a complete body: the ASCII command followed by its raw
arguments. They are pure functions, so they are cheap to test against captures.
"""

from __future__ import annotations

import base64
from collections.abc import Mapping, Sequence
import json
import re
from typing import Any

from .const import (
    COLOR_ROWS,
    COLOR_TEMPLATE,
    COMMAND_BRIGHTNESS,
    COMMAND_CANCEL,
    COMMAND_COLOR,
    COMMAND_EFFECT,
    COMMAND_MIRROR,
    COMMAND_NAME,
    COMMAND_PATTERN,
    COMMAND_POWER,
    COMMAND_SENSITIVITY,
    COMMAND_SHOW_OFF,
    COMMAND_SHOW_ON,
    COMMAND_TIMER,
    COMMAND_WIFI,
    POWER_OFF,
    POWER_ON,
)

_HEX_COLOR_RE = re.compile(r"^#?(?P<hex>[0-9a-fA-F]{6})$")

#: Sentinel appended to a few commands (``/sets?``). The app always sends it.
_ARG_TERMINATOR = b"\x01"


def _json_bytes(payload: Any) -> bytes:
    """Serialize a payload the way the app does: compact, no spaces."""
    return json.dumps(payload, separators=(",", ":")).encode()


def _u8(value: int, name: str) -> int:
    """Return ``value`` as an unsigned byte, or raise :class:`ValueError`."""
    value = int(value)
    if not 0 <= value <= 0xFF:
        raise ValueError(f"{name} must be between 0 and 255, got {value}")
    return value


def _u16(value: int, name: str) -> int:
    """Return ``value`` as an unsigned 16 bit integer."""
    value = int(value)
    if not 0 <= value <= 0xFFFF:
        raise ValueError(f"{name} must be between 0 and 65535, got {value}")
    return value


def _u32(value: int, name: str) -> int:
    """Return ``value`` as an unsigned 32 bit integer."""
    value = int(value)
    if not 0 <= value <= 0xFFFFFFFF:
        raise ValueError(f"{name} must be between 0 and 4294967295, got {value}")
    return value


def clamp_percentage(value: int) -> int:
    """Clamp ``value`` to the 0-100 range the device uses for brightness and mics."""
    return max(0, min(100, int(value)))


def normalize_hex_color(hex_color: str) -> str:
    """Return ``#rrggbb`` for a 6 digit hex color with or without the hash."""
    match = _HEX_COLOR_RE.match(hex_color.strip())
    if match is None:
        raise ValueError(f"Expected a #rrggbb color, got {hex_color!r}")
    return f"#{match.group('hex').lower()}"


def power_command(on: bool) -> bytes:
    """Turn the strip on or off.

    ``/lightp?`` takes the *inverted* byte: 0x01 lights the strip.
    """
    return COMMAND_POWER + (POWER_ON if on else POWER_OFF)


def brightness_command(brightness: int) -> bytes:
    """Set brightness (0-100).

    The firmware clamps at 100 and leaves the strip on (``power`` becomes 0).
    """
    return COMMAND_BRIGHTNESS + bytes([clamp_percentage(brightness)])


def sensitivity_command(sensitivity: int) -> bytes:
    """Set microphone sensitivity (0-100)."""
    return (
        COMMAND_SENSITIVITY
        + bytes([clamp_percentage(sensitivity)])
        + _ARG_TERMINATOR
    )


def mirror_command(mirror: bool) -> bytes:
    """Mirror (``True``) or unmirror (``False``) the layout."""
    return COMMAND_MIRROR + bytes([1 if mirror else 0])


def name_command(name: str) -> bytes:
    """Rename the device. The firmware expects ASCII."""
    try:
        encoded = name.encode("ascii")
    except UnicodeEncodeError as err:
        raise ValueError(f"Device names must be ASCII, got {name!r}") from err
    return COMMAND_NAME + encoded


def color_command(
    hex_color: str,
    *,
    zone: int = 0,
    rows: Sequence[int] = COLOR_ROWS,
    slot: int = 0,
) -> bytes:
    """Paint a solid color.

    Sends the app's ``changeColorFormat`` template: the opaque
    :data:`~aiofindpop.const.COLOR_TEMPLATE` blob plus an ``e`` wrapper holding the
    color slots. ``/edit?`` looks like the right command but only updates the
    reported ``hexColor`` without touching the LEDs, so it is not used here.

    The command leaves the strip powered on.
    """
    payload = {
        "c": COLOR_TEMPLATE,
        "e": {
            "c": [
                [
                    [[_u8(zone, "zone"), [int(row) for row in rows]]],
                    normalize_hex_color(hex_color),
                    _u8(slot, "slot"),
                ]
            ]
        },
    }
    return COMMAND_COLOR + _json_bytes(payload)


def cancel_command(cancel: bool = True) -> bytes:
    """Cancel (or re-enable) the running effect."""
    return COMMAND_CANCEL + bytes([1 if cancel else 0])


def timer_command(
    on_minutes: int,
    off_minutes: int,
    current_time: int = 0,
) -> bytes:
    """Set the on/off timers.

    Wire format is 10 bytes: ``HH LL HH LL`` big endian, then the device's current
    clock as a 4 byte big endian value.
    """
    return (
        COMMAND_TIMER
        + _u16(on_minutes, "on_minutes").to_bytes(2, "big")
        + _u16(off_minutes, "off_minutes").to_bytes(2, "big")
        + _u32(current_time, "current_time").to_bytes(4, "big")
    )


def pattern_command(index: int) -> bytes:
    """Select a built-in pattern by index (little endian ``uint16``)."""
    return COMMAND_PATTERN + _u16(index, "index").to_bytes(2, "little")


def playlist_command(entry: Mapping[str, Any] | str) -> bytes:
    """Send one playlist entry definition as JSON.

    The playlist itself lives in the app, not on the device: the app pushes entries
    one at a time. ``entry`` may be a mapping or a pre-serialized JSON string.
    """
    body = entry.encode() if isinstance(entry, str) else _json_bytes(entry)
    return COMMAND_PATTERN + body


def show_command(show: bool) -> bytes:
    """Show (``True``) or hide (``False``) the demo/scene overlay."""
    return COMMAND_SHOW_ON if show else COMMAND_SHOW_OFF


def wifi_command(ssid: str, password: str) -> bytes:
    """Provision Wi-Fi credentials as a two element JSON array."""
    return COMMAND_WIFI + _json_bytes([ssid, password])


def pixels_command(
    rgb: bytes,
    *,
    colors: Any = None,
) -> bytes:
    """Build a pixel frame command (``/setD?``).

    ``rgb`` is row-major RGB24 data, 1323 bytes for the 21x21 curtain. The frame is
    wrapped as ``base64([0x03, 0, 0, 0] + rgb)``.

    Warning:
        This path is **unverified** on firmware 2.1.13: the device returns 200 and
        clears ``hexColor``, but no frame sent this way has been observed to light
        the strip. The color path needed the opaque template and an ``e`` wrapper;
        frames probably need an equivalent the app only sends over UDP.
    """
    frame = bytes((3, 0, 0, 0)) + bytes(rgb)
    if colors is None:
        colors = [[[[0, list(COLOR_ROWS)]], "#ffffff", 0]]
    payload = {
        "c": colors,
        "a": [base64.b64encode(frame).decode("ascii")],
    }
    return COMMAND_EFFECT + _json_bytes(payload)
