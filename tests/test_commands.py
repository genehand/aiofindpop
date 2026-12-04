"""Tests for the pure command body builders."""

from __future__ import annotations

import base64
import json
import zlib

import pytest

from aiofindpop import commands
from aiofindpop.const import (
    CANVAS_CELLS,
    COLOR_TEMPLATE,
    DEVICE_TEMPLATE_MAGIC,
    MAX_BODY_BYTES,
)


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


def test_pixels_command_uses_type_5_container() -> None:
    """A pixel frame is a type 5 RGB24 plane carrying the opaque c template."""
    rgb = bytes([1, 2, 3] * 441)
    body = commands.pixels_command(rgb)
    assert body.startswith(b"/setD?")
    payload = json.loads(body[len(b"/setD?") :])
    assert base64.b64decode(payload["a"][0]) == bytes([5, 1, 2]) + rgb
    assert payload["c"] == COLOR_TEMPLATE
    # RGB24 frames carry their own colour: no e wrapper, no slot to race them
    assert "e" not in payload


def test_effect_packet_fields() -> None:
    """The packet carries mer/d/nd/ns/time/ho/rp as documented in FRAMES.md §4."""
    rgb = bytes(441 * 3)
    packet = commands.effect_packet(
        commands.rgb_container([rgb]), frame_index=3, now=1700000000.5
    )
    assert packet["mer"] == [21, 21, 1, 0, 0, 0, 441, 0]
    assert packet["nd"] == 1
    assert packet["d"] == (3 << 8) | 1
    assert packet["ns"] == 300
    assert packet["time"] == 1700000000
    assert packet["ho"] == 0
    assert packet["rp"] is False
    assert packet["c"] == COLOR_TEMPLATE
    assert packet["e"] == {"c": [[[[0, [0, 1, 2]]], "#ffffff", 0]]}  # color_slots=True
    assert packet["a"] == [base64.b64encode(commands.rgb_container([rgb])).decode()]
    assert "dl" not in packet


def test_effect_packet_can_omit_color_slots() -> None:
    """Mask effects need the e wrapper; RGB24 frames do not and should not send it."""
    frame = commands.rgb_container([bytes(441 * 3)])
    assert "e" not in commands.effect_packet(frame, color_slots=False)
    assert "e" in commands.effect_packet(frame)


def test_mask_plane_packs_least_significant_bit_first() -> None:
    """Verified on the device: LED n is bit (n % 8) of byte (n // 8)."""
    assert commands.mask_plane([0])[0] == 0x01
    assert commands.mask_plane([7])[0] == 0x80
    assert commands.mask_plane([8])[1] == 0x01
    # index 440 is the last LED of the panel, the last used bit of the last byte
    plane = commands.mask_plane([440])
    assert len(plane) == 56
    assert plane[55] == 0x01
    assert commands.mask_plane([]) == bytes(56)
    # a whole row is three bytes, and the row does not spill into the next one
    row = commands.mask_plane(range(21))
    assert row[:3] == b"\xff\xff\x1f"
    assert row[3:] == bytes(53)


def test_mask_plane_rejects_out_of_range() -> None:
    """Indices past the panel are a caller bug, not a silently dropped LED."""
    with pytest.raises(ValueError, match=r"outside 0\.\.440"):
        commands.mask_plane([441])
    with pytest.raises(ValueError, match=r"outside 0\.\.440"):
        commands.mask_plane([-1])


def test_mask_command_single_frame() -> None:
    """A flat iterable of indices is one still frame."""
    body = commands.mask_command([0, 21, 220, 440])
    assert body.startswith(b"/setD?")
    payload = json.loads(body[len(b"/setD?") :])
    assert base64.b64decode(payload["a"][0]) == bytes([1, 1, 2]) + commands.mask_plane(
        [0, 21, 220, 440]
    )
    assert payload["nd"] == 1
    assert payload["c"] == COLOR_TEMPLATE


def test_mask_command_animation() -> None:
    """Several frames share one type 1 container and loop on their own."""
    body = commands.mask_command([range(21), range(420, 441)])
    payload = json.loads(body[len(b"/setD?") :])
    frame = base64.b64decode(payload["a"][0])
    assert frame[:3] == bytes([1, 2, 2])
    assert frame[3:] == commands.mask_plane(range(21)) + commands.mask_plane(
        range(420, 441)
    )
    assert payload["nd"] == 2
    assert payload["d"] == 2
    assert "dl" not in payload


def test_mask_command_validates_frames() -> None:
    """Frames must be ordered (a set would be packed in a random order)."""
    with pytest.raises(ValueError, match="ordered iterable"):
        commands.mask_command({0, 1})  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="At least one frame"):
        commands.mask_command([])


def test_pixels_command_supports_animation() -> None:
    """Several frames share one type 5 container and set nd."""
    frames = [bytes([255, 0, 0] * 441), bytes([0, 0, 255] * 441)]
    body = commands.pixels_command(frames, repeat=True)
    payload = json.loads(body[len(b"/setD?") :])
    frame = base64.b64decode(payload["a"][0])
    assert frame[:3] == bytes([5, 2, 2])
    assert frame[3:] == b"".join(frames)
    assert payload["nd"] == 2
    assert payload["d"] == 2
    assert payload["rp"] is True
    # dl was tried on the device: every packet carrying it was ignored.
    assert "dl" not in payload


def test_pixels_command_can_target_setdata() -> None:
    """Both URIs take the same body; only the path differs."""
    rgb = bytes(441 * 3)
    assert (
        commands.pixels_command(rgb)[len(b"/setD?") :]
        == commands.pixels_command(rgb, setdata=True)[len(b"/setdata?") :]
    )
    assert commands.pixels_command(rgb, setdata=True).startswith(b"/setdata?")


def test_pixels_command_rejects_wrong_frame_size() -> None:
    """Frames have to fit the configured panel exactly."""
    with pytest.raises(ValueError, match="bytes of RGB24 per frame"):
        commands.pixels_command(bytes(10))
    with pytest.raises(ValueError, match="bytes of RGB24 per frame"):
        commands.pixels_command(bytes(441 * 3), width=21, height=42)


def test_mask_container_is_type_1() -> None:
    """Type 1 is ``[1, frameCount, hold]`` plus one packed plane per frame."""
    plane = bytes([0x80]) + bytes(55)
    assert commands.mask_container([plane, plane]) == bytes([1, 2, 2]) + plane * 2


def test_rgb_container_is_type_5() -> None:
    """Type 5 is ``[5, frameCount, hold]`` plus RGB24 planes."""
    frame = bytes(3)
    assert commands.rgb_container([frame]) == bytes([5, 1, 2]) + frame


@pytest.mark.parametrize("builder", [commands.mask_container, commands.rgb_container])
@pytest.mark.parametrize("hold", [1, 2, 4, 100, 255])
def test_frame_containers_pass_the_hold_byte(builder: object, hold: int) -> None:
    """The third header byte is the frame-hold field, passed through verbatim."""
    frame = bytes(3)
    container = builder([frame], frame_hold=hold)  # type: ignore[operator]
    assert container[2] == hold
    assert container[3:] == frame  # only the speed changes, never the payload


@pytest.mark.parametrize("builder", [commands.mask_container, commands.rgb_container])
@pytest.mark.parametrize("hold", [0, 256, -1])
def test_frame_containers_validate_the_hold(builder: object, hold: int) -> None:
    """Zero would be a zero-length frame and the header field is one byte."""
    with pytest.raises(ValueError, match="Frame hold must be between 1 and 255"):
        builder([bytes(3)], frame_hold=hold)  # type: ignore[operator]


def test_canvas_container_is_type_3() -> None:
    """Type 3 is the three step parameters followed by the canvas cells."""
    cells = bytes(CANVAS_CELLS)
    assert commands.canvas_container([1, 2, 3], cells) == bytes([3, 1, 2, 3]) + cells


def test_canvas_container_validates_steps() -> None:
    """Exactly three step parameters are allowed."""
    with pytest.raises(ValueError, match="3 step parameters"):
        commands.canvas_container([0, 0], b"")
    with pytest.raises(ValueError, match="must be between 0 and 255"):
        commands.canvas_container([0, 0, 256], b"")


@pytest.mark.parametrize("builder", [commands.mask_container, commands.rgb_container])
def test_frame_containers_require_frames(builder: object) -> None:
    """A container without frames would have nd == 0."""
    with pytest.raises(ValueError, match="between 1 and 255"):
        builder([])  # type: ignore[operator]


@pytest.mark.parametrize("builder", [commands.mask_container, commands.rgb_container])
def test_frame_containers_cap_at_one_byte(builder: object) -> None:
    """The count lives in one header byte, so 255 is the last workable frame count."""
    frame = bytes(3)
    assert builder([frame] * 255)[1] == 255  # type: ignore[operator]
    with pytest.raises(ValueError, match="between 1 and 255"):
        builder([frame] * 256)  # type: ignore[operator]


def test_pixels_command_accepts_bytes_like() -> None:
    """A buffer is one frame, not a sequence of 1323 integers."""
    expected = commands.pixels_command(bytes(441 * 3))
    assert commands.pixels_command(bytearray(441 * 3)) == expected
    assert commands.pixels_command(memoryview(bytes(441 * 3))) == expected


def test_compress_uses_zlib_and_length_header() -> None:
    """``myCompress`` is a length header plus zlib, not raw deflate."""
    body = b"/setD?" + bytes(400)
    compressed = commands.compress(body)
    assert compressed[0] == 0
    length = int.from_bytes(compressed[1:4], "big")
    assert length == len(compressed) - 4
    assert zlib.decompress(compressed[4:]) == body


def test_maybe_compress_keeps_the_shorter_form() -> None:
    """Small bodies stay plain; compressible ones lose the header overhead."""
    assert commands.maybe_compress(b"/getinfo?") == b"/getinfo?"
    body = b"/setD?" + bytes(400)
    assert commands.maybe_compress(body) == commands.compress(body)


def test_pixels_command_is_never_compressed() -> None:
    """A compressed effect body is applied as the template colour and paints nothing.

    Compression itself works (``/getinfo?`` answers normally when wrapped) — it just
    must not be used for effect bodies, so there is no option to turn it on.
    """
    body = commands.pixels_command(bytes(441 * 3))
    assert body[0] == ord("/")


def test_frame_repeat_stretches_animation() -> None:
    """The device ignores ns and dl, so duplicating frames is how time is stretched."""
    one, two = bytes(441 * 3), bytes([1] * 441 * 3)
    body = commands.pixels_command([one, two], frame_repeat=3)
    payload = json.loads(body[len(b"/setD?") :])
    frame = base64.b64decode(payload["a"][0])
    assert frame[:3] == bytes([5, 6, 2])  # 2 frames x 3
    assert frame[3:] == one * 3 + two * 3
    assert payload["nd"] == 6


def test_frame_repeat_validates() -> None:
    """Zero would produce an empty container."""
    with pytest.raises(ValueError, match="frame_repeat must be 1 or more"):
        commands.mask_command([0], frame_repeat=0)


def test_mask_command_frame_repeat() -> None:
    """Mask frames stretch the same way, which is how an effect is slowed down."""
    body = commands.mask_command([range(0, 21), range(420, 441)], frame_repeat=2)
    payload = json.loads(body[len(b"/setD?") :])
    frame = base64.b64decode(payload["a"][0])
    assert frame[:3] == bytes([1, 4, 2])
    assert payload["nd"] == 4


def test_mask_command_forwards_frame_hold() -> None:
    """A vendor effect's own hold reaches the container header unchanged."""
    body = commands.mask_command([range(0, 21)], frame_hold=4)
    payload = json.loads(body[len(b"/setD?") :])
    assert base64.b64decode(payload["a"][0])[:3] == bytes([1, 1, 4])


def test_pixels_command_forwards_frame_hold() -> None:
    """Colour frames are paced by the same header byte, so it forwards too."""
    body = commands.pixels_command(bytes(441 * 3), frame_hold=8)
    payload = json.loads(body[len(b"/setD?") :])
    assert base64.b64decode(payload["a"][0])[:3] == bytes([5, 1, 8])


def test_oversized_body_is_refused() -> None:
    """A body the device would ignore is refused here instead.

    Measured on fw 2.1.13: 115 RGB24 frames render, 116 do not — the firmware answers
    200 and drops the packet, leaving the previous animation playing.
    """
    frame = bytes(441 * 3)
    commands.pixels_command([frame] * 115)  # 203 233 bytes of body: accepted
    with pytest.raises(ValueError, match=f"over the {MAX_BODY_BYTES} byte limit"):
        commands.pixels_command([frame] * 116)


def test_mask_frames_never_reach_the_body_limit() -> None:
    """The whole 255 frame mask ceiling is a fifth of what the device accepts."""
    bodies = [commands.mask_command([range(21)] * frames) for frames in (1, 0xFF)]
    assert max(len(body) for body in bodies) < MAX_BODY_BYTES // 4


def test_effect_packet_defaults_to_the_colour_template() -> None:
    """`c` is the shipped colour template unless the caller supplies one."""
    packet = commands.effect_packet(b"\x01\x01\x02")
    assert packet["c"] == COLOR_TEMPLATE


def test_effect_packet_takes_the_effects_own_template() -> None:
    """A vendor effect carries its own device-side program in `c`.

    The bundled effects ship a `0x55` template next to their frames and get an
    animated colour out of it, where `COLOR_TEMPLATE`'s `0x51` paints one flat slot.
    """
    bundle = base64.b64encode(DEVICE_TEMPLATE_MAGIC + b"\x55\xa2\x08\x22").decode()
    packet = commands.effect_packet(b"\x01\x01\x02", template=bundle)
    assert packet["c"] == bundle
    assert base64.b64decode(packet["c"]).startswith(DEVICE_TEMPLATE_MAGIC)


@pytest.mark.parametrize(
    ("template", "match"),
    [
        ("not base64 !", "not base64"),
        (base64.b64encode(b"abcd").decode(), "device template magic"),
    ],
)
def test_effect_packet_rejects_a_template_the_device_cannot_run(
    template: str, match: str
) -> None:
    """Anything that is not a `6e2b51` program is refused before the wire."""
    with pytest.raises(ValueError, match=match):
        commands.effect_packet(b"\x01\x01\x02", template=template)


def test_mask_and_pixels_commands_forward_the_template() -> None:
    """Both frame builders put the caller's template in `c`."""
    bundle = base64.b64encode(DEVICE_TEMPLATE_MAGIC + b"\x55").decode()
    mask_body = commands.mask_command(range(21), template=bundle)
    pixel_body = commands.pixels_command(bytes(441 * 3), template=bundle)
    for body in (mask_body, pixel_body):
        assert json.loads(body[len(b"/setD?") :])["c"] == bundle


def test_effect_packet_carries_one_container_per_layer() -> None:
    """The app sends `a` as an array; a layered effect needs every container."""
    ring = commands.mask_container([commands.mask_plane(range(21))])
    bow = commands.mask_container([commands.mask_plane(range(42, 63))])
    packet = commands.effect_packet([ring, bow])
    assert packet["a"] == [
        base64.b64encode(ring).decode(),
        base64.b64encode(bow).decode(),
    ]
    assert packet["nd"] == 1


def test_effect_packet_reads_nd_from_the_first_container() -> None:
    """`nd`/`d` describe the packet, so the first layer's frame count is used."""
    first = commands.mask_container(
        [commands.mask_plane([0]), commands.mask_plane([1])]
    )
    second = commands.mask_container([commands.mask_plane([2])])
    packet = commands.effect_packet([first, second])
    assert packet["nd"] == 2
    assert packet["d"] & 0xFF == 2


def test_effect_packet_rejects_no_containers() -> None:
    """An empty layer list would be an empty packet."""
    with pytest.raises(ValueError, match="container"):
        commands.effect_packet([])


def test_templates_accept_one_per_layer() -> None:
    """`c` is a bare string for one program and an array for a stack of layers."""
    first = base64.b64encode(DEVICE_TEMPLATE_MAGIC + b"one").decode()
    second = base64.b64encode(DEVICE_TEMPLATE_MAGIC + b"two").decode()
    assert commands.effect_packet(bytes([1, 1, 2]), template=first)["c"] == first
    layered = commands.effect_packet(bytes([1, 1, 2]), template=[first, second])
    assert layered["c"] == [first, second]


def test_templates_reject_an_empty_stack() -> None:
    """A layer stack without a program is a caller bug, not a silent default."""
    with pytest.raises(ValueError, match="template"):
        commands.effect_packet(bytes([1, 1, 2]), template=[])


def test_templates_validate_every_program() -> None:
    """A slot list is not a program: the magic header is checked per layer."""
    good = base64.b64encode(DEVICE_TEMPLATE_MAGIC + b"ok").decode()
    junk = base64.b64encode(b"junk").decode()
    with pytest.raises(ValueError, match="magic"):
        commands.effect_packet(bytes([1, 1, 2]), template=[good, junk])
    with pytest.raises(ValueError, match="base64"):
        commands.effect_packet(bytes([1, 1, 2]), template=[good, "not base64!"])


def test_layers_command_is_an_effect_body() -> None:
    """Layers go through the same packet shape as a single container."""
    containers = [commands.mask_container([commands.mask_plane([0])])]
    body = commands.layers_command(containers, colors=[])
    assert body.startswith(b"/setD?")
    payload = json.loads(body[len(b"/setD?") :])
    assert payload["a"] == [base64.b64encode(containers[0]).decode()]
    assert payload["e"] == {"c": []}


def test_layers_command_can_target_setdata_and_skip_slots() -> None:
    """`/setdata?` is cosmetic, and RGB24 layers carry their own colour."""
    containers = [commands.rgb_container([bytes(441 * 3)])]
    body = commands.layers_command(containers, color_slots=False, setdata=True)
    assert body.startswith(b"/setdata?")
    assert "e" not in json.loads(body[len(b"/setdata?") :])
