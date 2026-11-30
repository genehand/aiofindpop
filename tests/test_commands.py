"""Tests for the pure command body builders."""

from __future__ import annotations

import base64
import json

import pytest

from aiofindpop import commands
from aiofindpop.const import COLOR_TEMPLATE


def test_normalize_hex_color() -> None:
    """Colors are normalized to lowercase with a leading hash."""
    assert commands.normalize_hex_color("#1E90FF") == "#1e90ff"
    assert commands.normalize_hex_color("1e90ff") == "#1e90ff"


@pytest.mark.parametrize("value", ["red", "#f00", "#12345", "", "#1234567"])
def test_normalize_hex_color_rejects_bad_input(value: str) -> None:
    """Anything that is not 6 hex digits is refused."""
    with pytest.raises(ValueError, match="color"):
        commands.normalize_hex_color(value)


def test_clamp_percentage() -> None:
    """Brightness and sensitivity stay on the device's 0-100 scale."""
    assert commands.clamp_percentage(-1) == 0
    assert commands.clamp_percentage(0) == 0
    assert commands.clamp_percentage(42) == 42
    assert commands.clamp_percentage(100) == 100
    assert commands.clamp_percentage(101) == 100


def test_color_command_uses_template_and_wrapper() -> None:
    """The color body is the app's ``changeColorFormat`` template."""
    body = commands.color_command("#FF0000")
    assert body.startswith(b"/setdata?")
    payload = json.loads(body[len(b"/setdata?") :])
    assert payload == {
        "c": COLOR_TEMPLATE,
        "e": {"c": [[[[0, [0, 1, 2]]], "#ff0000", 0]]},
    }


def test_color_command_supports_zone_rows_and_slot() -> None:
    """Zone, rows and slot are passed through as numbers."""
    payload = json.loads(
        commands.color_command("#00ff00", zone=2, rows=[3, 4], slot=1)[
            len(b"/setdata?") :
        ]
    )
    assert payload["e"]["c"] == [[[[2, [3, 4]]], "#00ff00", 1]]


@pytest.mark.parametrize(("zone", "slot"), [(-1, 0), (0, 256), (256, 0)])
def test_color_command_validates_zone_and_slot(zone: int, slot: int) -> None:
    """Zone and slot are single bytes."""
    with pytest.raises(ValueError, match="must be between 0 and 255"):
        commands.color_command("#ffffff", zone=zone, slot=slot)


def test_timer_command_is_big_endian() -> None:
    """Timers are ``HH LL HH LL`` big endian, then the clock as 4 bytes."""
    assert commands.timer_command(480, 60, 0x01020304) == (
        b"/settimer?\x01\xe0\x00\x3c\x01\x02\x03\x04"
    )


@pytest.mark.parametrize(("on_minutes", "off_minutes"), [(-1, 0), (65536, 0)])
def test_timer_command_validates_minutes(on_minutes: int, off_minutes: int) -> None:
    """Timer minutes have to fit in a big endian uint16 each."""
    with pytest.raises(ValueError, match="must be between 0 and 65535"):
        commands.timer_command(on_minutes, off_minutes)


def test_pattern_command_is_little_endian() -> None:
    """Pattern indices travel as a little endian uint16."""
    assert commands.pattern_command(0x0102) == b"/setp?\x02\x01"


def test_pattern_command_validates_index() -> None:
    """Pattern indices are 16 bit."""
    with pytest.raises(ValueError, match="must be between 0 and 65535"):
        commands.pattern_command(0x10000)


def test_playlist_command_accepts_mapping_and_string() -> None:
    """A playlist entry can be pre-serialized or a mapping."""
    entry = {"name": "Ghost", "type": "example"}
    assert commands.playlist_command(entry) == (
        b'/setp?{"name":"Ghost","type":"example"}'
    )
    assert commands.playlist_command('{"name":"Ghost"}') == b'/setp?{"name":"Ghost"}'


def test_name_command_rejects_non_ascii() -> None:
    """The firmware expects ASCII names."""
    with pytest.raises(ValueError, match="ASCII"):
        commands.name_command("カーテン")


def test_pixels_command_wraps_frame() -> None:
    """A pixel frame is ``base64(type 3 + RGB24)`` inside the effect body."""
    rgb = bytes([1, 2, 3] * 4)
    body = commands.pixels_command(rgb)
    assert body.startswith(b"/setD?")
    payload = json.loads(body[len(b"/setD?") :])
    assert base64.b64decode(payload["a"][0]) == bytes([3, 0, 0, 0]) + rgb
    assert payload["c"] == [[[[0, [0, 1, 2]]], "#ffffff", 0]]
