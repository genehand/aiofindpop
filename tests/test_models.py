"""Tests for the `/getinfo?` data model."""

from __future__ import annotations

import pytest

from aiofindpop import FindPopInfo

from .conftest import INFO_REPLY


def test_fields_follow_the_device() -> None:
    """Values are exposed raw, with abbreviated fields spelled out."""
    info = FindPopInfo(INFO_REPLY)
    assert info.code == 11
    assert info.name == "Curtain"
    assert info.version == "2.1.13"
    assert info.ip == "127.0.0.1"
    assert info.ssid == "(#_#)"
    assert info.leds == [441]
    assert info.led_count == 441
    assert info.model == [2, 0]
    assert info.brightness == 50
    assert info.sensitivity == 70
    assert info.power == 1
    assert info.hex_color == "#1e90ff"
    assert info.mirror == 1
    assert info.run_time == 84906449
    assert info.on_timer == 480
    assert info.off_timer == 480
    assert info.mqtt_connected is True


@pytest.mark.parametrize(("power", "is_on"), [(0, True), (1, False), (None, None)])
def test_power_is_inverted(power: int | None, is_on: bool | None) -> None:
    """`power == 0` means the strip is lit."""
    info = FindPopInfo(INFO_REPLY | {"power": power})
    assert info.is_on is is_on


def test_hex_color_can_be_missing() -> None:
    """Effect and image modes drop `hexColor` from the reply."""
    info = FindPopInfo(INFO_REPLY | {"hexColor": None})
    assert info.hex_color is None


def test_missing_optional_fields() -> None:
    """A minimal reply does not raise; unknown values are None."""
    info = FindPopInfo({"code": 11})
    assert info.leds == []
    assert info.led_count is None
    assert info.brightness is None
    assert info.is_on is None
    assert info.hex_color is None


def test_raw_data_is_a_copy() -> None:
    """The snapshot owns a copy, so later mutation of the reply is not visible."""
    raw = dict(INFO_REPLY)
    info = FindPopInfo(raw)
    raw["name"] = "Changed"
    assert info.name == "Curtain"
    assert info.raw_data["name"] == "Curtain"


def test_repr_mentions_identity() -> None:
    """The repr is useful in Home Assistant logs."""
    text = repr(FindPopInfo(INFO_REPLY))
    assert "Curtain" in text
    assert "2.1.13" in text
