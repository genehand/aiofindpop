"""Tests for command bodies sent by :class:`FindPopDevice`."""

from __future__ import annotations

import base64
import json

import pytest

from aiofindpop import FindPopDevice, FindPopProtocolError, commands
from aiofindpop.const import COLOR_TEMPLATE, DEVICE_TEMPLATE_MAGIC

from .conftest import FakeDevice


async def test_update_reads_info(
    device: FindPopDevice, fake_device: FakeDevice
) -> None:
    """`async_update` sends `/getinfo?` and stores the snapshot."""
    fake_device.set_info(power=0)
    info = await device.async_update()
    assert fake_device.commands == [b"/getinfo?"]
    assert info.is_on is True
    assert device.info is info
    assert device.is_on is True
    assert info.name == "Curtain"
    assert info.version == "2.1.13"
    assert info.led_count == 441


async def test_update_rejects_error_code(
    device: FindPopDevice, fake_device: FakeDevice
) -> None:
    """A reply with a code other than 11 is a protocol error."""
    fake_device.reply = b'{"code":14}'
    with pytest.raises(FindPopProtocolError, match="code 14"):
        await device.async_update()
    assert device.info is None


async def test_power_commands(device: FindPopDevice, fake_device: FakeDevice) -> None:
    """Power bytes are inverted: 0x01 lights the strip."""
    await device.async_turn_on()
    await device.async_turn_off()
    await device.async_set_power(True)
    assert fake_device.commands == [
        b"/lightp?\x01",
        b"/lightp?\x00",
        b"/lightp?\x01",
    ]


async def test_brightness_is_clamped(
    device: FindPopDevice, fake_device: FakeDevice
) -> None:
    """Brightness is one byte on the device's 0-100 scale."""
    await device.async_set_brightness(150)
    await device.async_set_brightness(-5)
    await device.async_set_brightness(73)
    assert fake_device.commands == [
        b"/setb?\x64",
        b"/setb?\x00",
        b"/setb?\x49",
    ]


async def test_color_command_paints(
    device: FindPopDevice, fake_device: FakeDevice
) -> None:
    """The color command carries the opaque template and the color slot."""
    await device.async_set_color("#FF0000")
    body = fake_device.commands[0]
    assert body.startswith(b"/setdata?")
    payload = json.loads(body[len(b"/setdata?") :])
    assert payload["c"] == COLOR_TEMPLATE
    assert payload["e"]["c"] == [[[[0, [0, 1, 2]]], "#ff0000", 0]]


async def test_color_command_rejects_bad_hex(
    device: FindPopDevice, fake_device: FakeDevice
) -> None:
    """An invalid color fails before anything is sent."""
    with pytest.raises(ValueError, match="color"):
        await device.async_set_color("red")
    assert fake_device.commands == []


async def test_sensitivity(device: FindPopDevice, fake_device: FakeDevice) -> None:
    """Sensitivity is clamped and terminated with 0x01."""
    await device.async_set_sensitivity(120)
    assert fake_device.commands == [b"/sets?\x64\x01"]


async def test_mirror(device: FindPopDevice, fake_device: FakeDevice) -> None:
    """Mirror is a single boolean byte."""
    await device.async_set_mirror(True)
    await device.async_set_mirror(False)
    assert fake_device.commands == [b"/mirror?\x01", b"/mirror?\x00"]


async def test_rename(device: FindPopDevice, fake_device: FakeDevice) -> None:
    """Names travel as ASCII."""
    await device.async_set_name("Curtain")
    assert fake_device.commands == [b"/setname?Curtain"]


async def test_rename_rejects_non_ascii(device: FindPopDevice) -> None:
    """Non-ASCII names would be sent as unknown bytes, so refuse them."""
    with pytest.raises(ValueError, match="ASCII"):
        await device.async_set_name("カーテン")


async def test_cancel_effect(device: FindPopDevice, fake_device: FakeDevice) -> None:
    """Cancel takes a boolean byte."""
    await device.async_cancel_effect()
    await device.async_cancel_effect(False)
    assert fake_device.commands == [b"/canc?\x01", b"/canc?\x00"]


async def test_timer(device: FindPopDevice, fake_device: FakeDevice) -> None:
    """The timer payload is 10 bytes, big endian."""
    await device.async_set_timer(480, 60, 0x01020304)
    assert fake_device.commands == [b"/settimer?\x01\xe0\x00\x3c\x01\x02\x03\x04"]


async def test_play_pattern_reasserts_power(
    device: FindPopDevice, fake_device: FakeDevice
) -> None:
    """`/setp?` clears `power`, so the strip is switched back on."""
    await device.async_play_pattern(3)
    assert fake_device.commands == [b"/setp?\x03\x00", b"/lightp?\x01"]


async def test_play_pattern_can_skip_power(
    device: FindPopDevice, fake_device: FakeDevice
) -> None:
    """Callers may handle power themselves."""
    await device.async_play_pattern(3, power_on=False)
    assert fake_device.commands == [b"/setp?\x03\x00"]


async def test_send_playlist_entry(
    device: FindPopDevice, fake_device: FakeDevice
) -> None:
    """Playlist entries are compact JSON followed by a power command."""
    await device.async_send_playlist({"name": "Ghost", "type": "example"})
    assert fake_device.commands == [
        b'/setp?{"name":"Ghost","type":"example"}',
        b"/lightp?\x01",
    ]


async def test_set_pixels(device: FindPopDevice, fake_device: FakeDevice) -> None:
    """A pixel frame is base64 of a type 5 header plus RGB24 data."""
    rgb = bytes([255, 0, 0] * 441)
    await device.async_set_pixels(rgb)
    body = fake_device.commands[0]
    assert body.startswith(b"/setD?")
    payload = json.loads(body[len(b"/setD?") :])
    assert base64.b64decode(payload["a"][0]) == bytes([5, 1, 2]) + rgb
    assert payload["mer"] == [21, 21, 1, 0, 0, 0, 441, 0]
    assert payload["nd"] == 1
    # the opaque template is what makes the device render the frames
    assert payload["c"] == COLOR_TEMPLATE
    assert "e" not in payload  # RGB frames need no colour slot
    # /setD? does not switch the strip on, so power is re-asserted
    assert fake_device.commands[1] == b"/lightp?\x01"


async def test_set_masks(device: FindPopDevice, fake_device: FakeDevice) -> None:
    """Masks are indices, packed LSB first, one plane per frame."""
    await device.async_set_masks([range(21), range(420, 441)])
    body = fake_device.commands[0]
    payload = json.loads(body[len(b"/setD?") :])
    frame = base64.b64decode(payload["a"][0])
    assert frame[:3] == bytes([1, 2, 2])
    assert frame[3:] == commands.mask_plane(range(21)) + commands.mask_plane(
        range(420, 441)
    )
    assert payload["c"] == COLOR_TEMPLATE
    assert payload["e"] == {"c": [[[[0, [0, 1, 2]]], "#ffffff", 0]]}  # masks use slots
    assert fake_device.commands[1] == b"/lightp?\x01"


async def test_set_masks_passes_frame_hold(
    device: FindPopDevice, fake_device: FakeDevice
) -> None:
    """The hold reaches the wire, so a vendor effect keeps its own speed."""
    await device.async_set_masks([range(21)], frame_hold=4)
    payload = json.loads(fake_device.commands[0][len(b"/setD?") :])
    assert base64.b64decode(payload["a"][0])[:3] == bytes([1, 1, 4])


async def test_set_pixels_passes_frame_hold(
    device: FindPopDevice, fake_device: FakeDevice
) -> None:
    """RGB24 containers honour the same pacing byte."""
    await device.async_set_pixels(bytes(441 * 3), frame_hold=100)
    payload = json.loads(fake_device.commands[0][len(b"/setD?") :])
    assert base64.b64decode(payload["a"][0])[:3] == bytes([5, 1, 100])


async def test_show_demo(device: FindPopDevice, fake_device: FakeDevice) -> None:
    """The demo overlay has separate show and hide commands."""
    await device.async_show_demo()
    await device.async_show_demo(False)
    assert fake_device.commands == [b"/showon?", b"/showoff?"]


async def test_configure_wifi(device: FindPopDevice, fake_device: FakeDevice) -> None:
    """Wi-Fi provisioning sends a two element JSON array."""
    await device.async_configure_wifi("ssid", "password")
    assert fake_device.commands == [b'/configwifi?["ssid","password"]']


async def test_is_on_before_update(device: FindPopDevice) -> None:
    """`is_on` is unknown until the first snapshot arrives."""
    assert device.is_on is None


async def test_set_layers(device: FindPopDevice, fake_device: FakeDevice) -> None:
    """Every layer container goes into one `a` array with its own program in `c`."""
    ring = commands.mask_container([commands.mask_plane(range(21))])
    bow = commands.mask_container([commands.mask_plane(range(42, 63))])
    first = base64.b64encode(DEVICE_TEMPLATE_MAGIC + b"ring").decode()
    second = base64.b64encode(DEVICE_TEMPLATE_MAGIC + b"bow").decode()

    await device.async_set_layers([ring, bow], colors=[], template=[first, second])

    payload = json.loads(fake_device.commands[0][len(b"/setD?") :])
    assert payload["a"] == [
        base64.b64encode(ring).decode(),
        base64.b64encode(bow).decode(),
    ]
    assert payload["c"] == [first, second]
    assert payload["e"] == {"c": []}  # the effect's own programs paint
    assert fake_device.commands[1] == b"/lightp?\x01"


async def test_set_layers_can_skip_power(
    device: FindPopDevice, fake_device: FakeDevice
) -> None:
    """`power_on=False` leaves the strip alone, e.g. when it is already lit."""
    await device.async_set_layers(
        [commands.mask_container([commands.mask_plane([0])])], power_on=False
    )
    assert len(fake_device.commands) == 1
