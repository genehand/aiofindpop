"""Build the command bodies sent to ``POST /kbd``.

Each function returns a complete body: the ASCII command followed by its raw
arguments. They are pure functions, so they are cheap to test against captures.
"""

from __future__ import annotations

import base64
import binascii
from collections.abc import Iterable, Mapping, Sequence
import json
import re
import time
from typing import Any
import zlib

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
    COMPRESSED_PREFIX,
    DEFAULT_FRAME_DELAY_MS,
    DEFAULT_FRAME_HOLD,
    DEFAULT_LED_COUNT,
    DEVICE_TEMPLATE_MAGIC,
    FRAME_TYPE_CANVAS,
    FRAME_TYPE_MASK,
    FRAME_TYPE_RGB,
    MAX_BODY_BYTES,
    PANEL_HEIGHT,
    PANEL_WIDTH,
    POWER_OFF,
    POWER_ON,
)

_HEX_COLOR_RE = re.compile(r"^#?(?P<hex>[0-9a-fA-F]{6})$")

#: Sentinel appended to a few commands (``/sets?``). The app always sends it.
_ARG_TERMINATOR = b"\x01"


def _json_bytes(payload: Any) -> bytes:
    """Serialize a payload the way the app does: compact, no spaces."""
    return json.dumps(payload, separators=(",", ":")).encode()


def _default_slots() -> list[Any]:
    """Return the colour slot list the app sends with a frame."""
    return [[[[0, list(COLOR_ROWS)]], "#ffffff", 0]]


def _as_frames(
    rgb: bytes | bytearray | memoryview | Sequence[bytes],
) -> list[bytes]:
    """Return ``rgb`` as a list of frames, accepting a single bytes-like frame.

    ``bytearray`` and ``memoryview`` are one frame, not a sequence of integers: buffers
    are what a caller naturally has in hand for pixel data.
    """
    if isinstance(rgb, (bytes, bytearray, memoryview)):
        return [bytes(rgb)]
    return [bytes(frame) for frame in rgb]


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
        COMMAND_SENSITIVITY + bytes([clamp_percentage(sensitivity)]) + _ARG_TERMINATOR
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


def _check_body(body: bytes) -> bytes:
    """Return ``body``, refusing what the device would silently drop.

    The firmware answers ``200 OK`` to a body over :data:`MAX_BODY_BYTES` and then
    applies none of it, leaving whatever was playing in place. That is
    indistinguishable from a packet that does not render, so it is caught here.
    """
    if len(body) > MAX_BODY_BYTES:
        raise ValueError(
            f"Body is {len(body)} bytes, over the {MAX_BODY_BYTES} byte limit the "
            "device accepts; it would answer 200 and ignore it, so send fewer frames "
            "or lower frame_repeat"
        )
    return body


def compress(data: bytes) -> bytes:
    """Compress a command body the way the app's ``myCompress`` does.

    The wire format is a 4 byte big endian length followed by **zlib** data (pako's
    ``deflate``, i.e. not raw), prefixed with ``0x00`` so the device knows to
    inflate it::

        [0x00, len>>16, len>>8, len&0xff] + zlib(payload)

    The app compresses ``path + args`` for ``/ota`` and keeps the compressed form for
    any command when it is shorter than the plain body. The firmware does inflate a
    body whose first byte is ``0x00``: a compressed ``/getinfo?`` answers normally.

    Warning:
        Do not compress **effect** bodies. A compressed ``/setD?`` is accepted and then
        applied as the template's own colour instead of painting frames (verified on fw
        2.1.13), so :func:`pixels_command` and :func:`mask_command` never do it.
    """
    payload = zlib.compress(data)
    if len(payload) > 0xFFFFFF:
        raise ValueError(f"Compressed body is too large: {len(payload)} bytes")
    return (
        bytes(
            (
                COMPRESSED_PREFIX,
                (len(payload) >> 16) & 0xFF,
                (len(payload) >> 8) & 0xFF,
                len(payload) & 0xFF,
            )
        )
        + payload
    )


def maybe_compress(data: bytes) -> bytes:
    """Return ``data`` compressed when that is shorter, otherwise unchanged.

    This is the app's own rule, and it is fine for small commands. Not for effect
    bodies: see the warning on :func:`compress`.
    """
    compressed = compress(data)
    return compressed if len(compressed) < len(data) else data


def _frame_count(frames: Sequence[bytes]) -> int:
    """Validate a frame count against the header byte the container stores it in.

    Types 1 and 5 keep the count in a single header byte, so 255 is the ceiling even
    though the packet's ``nd`` field is a wider integer.
    """
    count = len(frames)
    if not 1 <= count <= 0xFF:
        raise ValueError(f"Frame count must be between 1 and 255, got {count}")
    return count


def _frame_hold(hold: int) -> int:
    """Validate the third header byte, the device's frame-hold field.

    The byte scales the interval between frames (``docs/TIMING.md``), so it is a real
    setting rather than the constant ``2`` earlier rounds assumed; ``0`` would ask for
    a zero-length frame and the header has one byte per field.
    """
    value = int(hold)
    if not 1 <= value <= 0xFF:
        raise ValueError(f"Frame hold must be between 1 and 255, got {value}")
    return value


def _template(blob: str) -> str:
    """Validate one device-side template blob and return it unchanged."""
    try:
        raw = base64.b64decode(blob, validate=True)
    except (binascii.Error, ValueError) as err:
        raise ValueError(f"Template is not base64: {blob[:16]!r}") from err
    if not raw.startswith(DEVICE_TEMPLATE_MAGIC):
        raise ValueError(
            "Template does not start with the device template magic "
            f"{DEVICE_TEMPLATE_MAGIC!r}: got {raw[:4].hex()}"
        )
    return blob


def _templates(template: str | Sequence[str] | None) -> str | list[str]:
    """Return the ``c`` payload: one device-side program, or one per layer.

    ``c`` carries a program the device runs itself: the shipped
    :data:`~aiofindpop.const.COLOR_TEMPLATE` paints a slot one colour, while the
    vendor's bundled effects carry their own template and get an animated colour
    out of it. Both decode to the :data:`~aiofindpop.const.DEVICE_TEMPLATE_MAGIC`
    header, which is what makes them work where a slot list does not.

    A bundled effect is a stack of layers and the app sends ``c`` as an *array* with
    one program per layer, so a sequence is accepted and passed through as an array.
    A single program stays a bare string, the shape the colour path sends.
    """
    if template is None:
        return COLOR_TEMPLATE
    if isinstance(template, str):
        return _template(template)
    programs = [_template(program) for program in template]
    if not programs:
        raise ValueError("At least one template is required")
    return programs


def mask_container(
    frames: Sequence[bytes], *, frame_hold: int = DEFAULT_FRAME_HOLD
) -> bytes:
    """Wrap packed 1-bit planes in a type 1 container.

    ``frames`` are the planes alone: ``ceil(width * height / 8)`` bytes each (56 for
    the 21x21 panel), row-major with the first LED of each byte in the **least
    significant bit** — verified on fw 2.1.13, see :func:`mask_plane`. Every bundled
    example effect ("Ghost", "Draw_*", ...) is this container plus a colour slot
    list: the device is fed on/off masks and takes its colours from the slots, which
    is why the bundled effects are so cheap.

    ``frame_hold`` is the container's third byte, the device's pacing field: the
    interval between frames is roughly :data:`~aiofindpop.const.FRAME_TICK_MS` times
    it, so the default of 2 plays at ~45 ms per frame and 4 at ~95 ms. Vendor effects
    carry their own value (2, 4, 100 or 1) and the app copies it through from the
    asset rather than inventing one — pass it on the same way to keep an effect's
    speed.
    """
    return bytes(
        (FRAME_TYPE_MASK, _frame_count(frames), _frame_hold(frame_hold))
    ) + b"".join(frames)


def mask_plane(indices: Iterable[int], *, led_count: int = DEFAULT_LED_COUNT) -> bytes:
    """Pack LED indices into one type 1 plane, LSB first.

    The firmware reads a mask byte least-significant bit first, so LED ``n`` is bit
    ``n % 8`` of byte ``n // 8``. Packing the obvious way round (MSB first) shifts
    every LED: sending indices ``{0}`` lights LED 7 instead. Verified on fw 2.1.13 by
    lighting isolated LEDs and reading back where they appeared.

    Indices are row-major with the origin top left, exactly the order
    :func:`pixels_command` takes its RGB24 data in, and indices beyond ``led_count``
    are dropped (the last plane byte has 7 unused bits).
    """
    plane = bytearray((led_count + 7) // 8)
    for raw_index in indices:
        index = int(raw_index)
        if not 0 <= index < led_count:
            raise ValueError(f"LED index {index} is outside 0..{led_count - 1}")
        plane[index // 8] |= 0x01 << (index % 8)
    return bytes(plane)


def rgb_container(
    frames: Sequence[bytes], *, frame_hold: int = DEFAULT_FRAME_HOLD
) -> bytes:
    """Wrap row-major RGB24 planes in a type 5 container.

    ``[5, frameCount, hold]`` then ``frameCount`` x ``width * height * 3`` bytes, i.e.
    1323 bytes per frame for the 21x21 panel. The app's ``rgbToMask()`` accepts only
    this container (it rejects any other with ``不是rgb``), then bit-packs it into a
    type 1 mask. Full colour is therefore designed in, not just masks.

    ``frame_hold`` is the container's third byte, the frame-hold field, and it paces
    both container types: measured on fw 2.1.13 at ~52 ms per frame for a hold of 2,
    ~92-98 ms for 4 and ~185-195 ms for 8 (``docs/TIMING.md``).
    """
    return bytes(
        (FRAME_TYPE_RGB, _frame_count(frames), _frame_hold(frame_hold))
    ) + b"".join(frames)


def canvas_container(steps: Sequence[int], cells: bytes) -> bytes:
    """Wrap the graffiti canvas in a type 3 container.

    ``[3, step0, step1, step2]`` then the raw canvas. The app's ``drawSource`` sends
    ``base64([3, ...stepParam, ...drawCanvas])``, where ``stepParam`` is
    ``drawLists.step_param`` (reset to ``[0, 0, 0]`` on clear) and the canvas is
    coarse: :data:`~aiofindpop.const.CANVAS_CELLS` cells indexed ``x + y*width``,
    row-major top-left, not the 441 LEDs of the panel. The cell encoding is not
    confirmed, so ``cells`` is passed through untouched.
    """
    if len(steps) != 3:
        raise ValueError(f"Expected 3 step parameters, got {len(steps)}")
    step_bytes = bytes(_u8(step, "step") for step in steps)
    return bytes((FRAME_TYPE_CANVAS,)) + step_bytes + bytes(cells)


def effect_packet(
    frame: bytes | Sequence[bytes],
    *,
    colors: Any = None,
    template: str | Sequence[str] | None = None,
    width: int = PANEL_WIDTH,
    height: int = PANEL_HEIGHT,
    led_count: int = DEFAULT_LED_COUNT,
    start_x: int = 0,
    start_y: int = 0,
    frame_index: int = 0,
    frame_delay_ms: int = DEFAULT_FRAME_DELAY_MS,
    repeat: bool = False,
    color_slots: bool = True,
    now: float | None = None,
    tz_hours: int = 0,
) -> dict[str, Any]:
    """Build the packet the app's ``getSendParams`` produces (``FRAMES.md`` §4).

    ``frame`` is one container (:func:`rgb_container`, :func:`mask_container` or
    :func:`canvas_container`) or a sequence of them, one per **layer**. ``a`` carries
    them in order. A bundled effect is usually a stack: Wreath is a green ring plus a
    red bow, Lollipop a candy plus a stick, and the app draws every layer at once from
    one packet. ``nd`` is read back out of the first container header and ``d`` packs
    it with the frame index as ``(frame_index << 8) | (nd & 0xff)``; ``mer`` is
    ``[width, height, 1, start_x, start_y, 0, led_count, 0]``.

    ``c`` is the device-side colour program(s): one per layer when the effect has its
    own, otherwise the flat :data:`~aiofindpop.const.COLOR_TEMPLATE` blob. That is the
    shape the colour path uses and, as verified on fw 2.1.13, the **only** shape in
    which frames render: with a slot list in ``c`` the device accepts the packet and
    paints nothing. ``color_slots`` adds the ``e`` wrapper that carries ``colors``.

    Slots are only needed by mask frames that have no program of their own, which is
    what :data:`~aiofindpop.const.COLOR_TEMPLATE` paints. A bundled effect carries its
    own program and is sent with an *empty* slot list instead, because a slot list
    overrides the program and one all-panel white slot plays the effect white. RGB24
    frames carry their own colour, so they leave ``e`` out entirely: a slot colour can
    race the frames and leave the panel in the colour path instead.

    A slot's row list has to cover the whole panel (``[0, 1, 2]``, the
    :data:`~aiofindpop.const.COLOR_ROWS` the colour path uses) for the named colour to
    be used: verified on fw 2.1.13, an all-lit frame with rows ``[0, 1, 2]`` paints the
    slot's ``#ff00ff``, while a slot scoped to row ``[0]`` leaves the device animating
    its own palette and the colour is ignored.

    There is no ``dl``. Per-frame delays were tried on the device and every packet
    carrying ``dl`` was accepted and then ignored; frames advance on their own, so a
    plain packet with ``nd`` frames already loops.
    """
    containers = (
        [bytes(frame)]
        if isinstance(frame, (bytes, bytearray, memoryview))
        else [bytes(item) for item in frame]
    )
    if not containers:
        raise ValueError("At least one frame container is required")
    first = containers[0]
    nd = 1
    if len(first) >= 2 and first[0] in (FRAME_TYPE_MASK, FRAME_TYPE_RGB):
        nd = max(1, first[1])
    slots = _default_slots() if colors is None else colors
    packet: dict[str, Any] = {
        "c": _templates(template),
        "a": [base64.b64encode(item).decode("ascii") for item in containers],
        "mer": [
            int(width),
            int(height),
            1,
            int(start_x),
            int(start_y),
            0,
            int(led_count),
            0,
        ],
        "d": (int(frame_index) << 8) | (nd & 0xFF),
        "nd": nd,
        "ns": int(frame_delay_ms),
        "time": int(time.time() if now is None else now),
        "ho": int(tz_hours),
        "rp": bool(repeat),
    }
    if color_slots:
        packet["e"] = {"c": slots}
    return packet


def layers_command(
    containers: Sequence[bytes],
    *,
    colors: Any = None,
    template: str | Sequence[str] | None = None,
    width: int = PANEL_WIDTH,
    height: int = PANEL_HEIGHT,
    led_count: int = DEFAULT_LED_COUNT,
    start_x: int = 0,
    start_y: int = 0,
    frame_index: int = 0,
    frame_delay_ms: int = DEFAULT_FRAME_DELAY_MS,
    repeat: bool = False,
    color_slots: bool = True,
    setdata: bool = False,
) -> bytes:
    """Build a layered effect command from finished frame containers.

    ``containers`` are already-packed frames (:func:`mask_container`,
    :func:`rgb_container`), one per layer. Each layer keeps its own pacing byte, which
    is what the vendor's effects do -- all layers of an effect share a hold, but it is
    the layer's container that carries it.

    ``template`` is the effect's colour program, or one per layer: the app sends ``c``
    as an array with a program per layer and the device draws them together. Verified
    on fw 2.1.13 with Wreath (ring + bow): one container shows only the ring, both
    containers and both programs show the ring and its bow.

    This is the general form of :func:`mask_command` and :func:`pixels_command`, for
    callers that model an effect as layers; those two stay the shortcuts for one
    layer. A body over :data:`~aiofindpop.const.MAX_BODY_BYTES` raises here rather
    than being accepted and ignored by the device.
    """
    packet = effect_packet(
        list(containers),
        colors=colors,
        template=template,
        width=width,
        height=height,
        led_count=led_count,
        start_x=start_x,
        start_y=start_y,
        frame_index=frame_index,
        frame_delay_ms=frame_delay_ms,
        repeat=repeat,
        color_slots=color_slots,
    )
    return _check_body(
        (COMMAND_COLOR if setdata else COMMAND_EFFECT) + _json_bytes(packet)
    )


def pixels_command(
    rgb: bytes | bytearray | memoryview | Sequence[bytes],
    *,
    width: int = PANEL_WIDTH,
    height: int = PANEL_HEIGHT,
    led_count: int = DEFAULT_LED_COUNT,
    frame_index: int = 0,
    frame_delay_ms: int = DEFAULT_FRAME_DELAY_MS,
    frame_repeat: int = 1,
    frame_hold: int = DEFAULT_FRAME_HOLD,
    repeat: bool = False,
    setdata: bool = False,
    template: str | Sequence[str] | None = None,
) -> bytes:
    """Build a per-pixel frame command (``/setD?``).

    ``rgb`` is one frame of row-major RGB24 data, or a sequence of frames for an
    animation: 1323 bytes per frame for the 21x21 curtain, index ``x + y * 21`` from
    the top left. The frames go into a **type 5** container (:func:`rgb_container`),
    the plain RGB24 plane the app's ``rgbToMask`` accepts.

    Verified on firmware 2.1.13: a blue panel sent this way lights the strip blue, and
    a top-red / bottom-blue frame comes out that way round. What it needs is the packet
    shape from :func:`effect_packet`: the opaque ``c`` template. Without it the device
    accepts the body and paints nothing, which is how the earlier "frames do not
    render" reading came about.

    ``frame_hold`` is the container's third byte and the real speed control: the
    device plays frames at roughly :data:`~aiofindpop.const.FRAME_TICK_MS` times it
    (2 ≈ 45 ms, 4 ≈ 95 ms), and the vendor's own effects advertise their value there.

    ``frame_repeat`` duplicates each frame to stretch an animation further, costing a
    frame on the wire per repeat; it is not how speed is normally set. The device
    ignores both ``ns`` and ``dl``, so raising ``frame_hold`` is the cheap lever.
    Repeats are real frames, so they count against the body size the device accepts; a
    stretched animation that grows past :data:`~aiofindpop.const.MAX_BODY_BYTES`
    raises here instead of being dropped silently on the wire.

    ``setdata=True`` sends the byte-identical body to ``/setdata?``: the app picks
    between the two URIs with a boolean flag and nothing else, so the choice is
    cosmetic.

    Warning:
        The body is deliberately never compressed. A ``myCompress`` envelope is
        inflated by the firmware for other commands (``/getinfo?`` answers normally
        when compressed), but a compressed effect body is applied as the template's own
        colour and paints no frames.
    """
    frames = _stretch(_as_frames(rgb), frame_repeat)
    expected = width * height * 3
    for frame in frames:
        if len(frame) != expected:
            raise ValueError(
                f"Expected {expected} bytes of RGB24 per frame "
                f"({width}x{height}), got {len(frame)}"
            )
    packet = effect_packet(
        rgb_container(frames, frame_hold=frame_hold),
        color_slots=False,  # RGB24 frames carry their own colour
        template=template,
        width=width,
        height=height,
        led_count=led_count,
        frame_index=frame_index,
        frame_delay_ms=frame_delay_ms,
        repeat=repeat,
    )
    return _check_body(
        (COMMAND_COLOR if setdata else COMMAND_EFFECT) + _json_bytes(packet)
    )


def _stretch(frames: Sequence[bytes], times: int) -> list[bytes]:
    """Repeat each frame ``times`` times to stretch a fixed-rate animation.

    The device paces frames from the container's hold byte, so this is the second
    lever, not the first: it holds a frame longer at the cost of packet size, since
    every repeat is a frame on the wire.
    """
    times = int(times)
    if times < 1:
        raise ValueError(f"frame_repeat must be 1 or more, got {times}")
    return [frame for frame in frames for _ in range(times)]


def _mask_frames(masks: Iterable[int] | Sequence[Iterable[int]]) -> list[list[int]]:
    """Normalize ``masks`` into one list of LED indices per frame."""
    if isinstance(masks, (set, frozenset)):
        raise ValueError("A frame is an ordered iterable of indices, not a set")
    items: list[Any] = list(masks)
    if not items:
        raise ValueError("At least one frame is required")
    if all(isinstance(item, int) for item in items):
        return [[int(item) for item in items]]  # a flat list of indices is one frame
    return [[int(index) for index in frame] for frame in items]


def mask_command(
    masks: Iterable[int] | Sequence[Iterable[int]],
    *,
    colors: Any = None,
    led_count: int = DEFAULT_LED_COUNT,
    frame_repeat: int = 1,
    frame_hold: int = DEFAULT_FRAME_HOLD,
    repeat: bool = False,
    setdata: bool = False,
    template: str | Sequence[str] | None = None,
) -> bytes:
    """Build a 1-bit mask effect command, the cheap way to drive the panel.

    ``masks`` is one frame or a sequence of frames, each an iterable of LED indices
    that should be lit (``x + y * 21``, top left first). Frames are packed with
    :func:`mask_plane`, which is LSB first because that is what the firmware reads,
    and the device takes the colour from the ``colors`` slot list rather than from
    the frames.

    ``colors`` is not a neutral default once ``template`` is given. The vendor's
    bundled effects carry their own colour program and are sent with an *empty* slot
    list (``colors=[]``, which is the ``{"c": []}`` the app itself puts in ``e``), so
    the program's palette paints; a slot list overrides it, and one all-panel white
    slot plays such an effect white. Leave ``colors`` at ``None`` only when ``template``
    is ``None`` too: the flat template paints whatever single colour the slot names.

    A single frame is a still image; several frames loop on their own, so an
    animation is one command. Verified on fw 2.1.13: two frames alternating the top
    and bottom rows blink continuously.

    ``frame_hold`` is the container's third byte, the device's pacing field, and is
    how an effect's speed is set: the interval is roughly
    :data:`~aiofindpop.const.FRAME_TICK_MS` times it (2 ≈ 45 ms, 4 ≈ 95 ms).
    ``frame_repeat`` holds every frame for that many extra frames on the wire, which
    is the expensive way to stretch one and counts against the body size limit. Masks
    are 56 bytes per frame, so even the 255 frame ceiling stays far below it.
    """
    frames = _stretch(
        [mask_plane(frame, led_count=led_count) for frame in _mask_frames(masks)],
        frame_repeat,
    )
    planes = frames
    packet = effect_packet(
        mask_container(planes, frame_hold=frame_hold),
        colors=colors,
        template=template,
        led_count=led_count,
        repeat=repeat,
    )
    return _check_body(
        (COMMAND_COLOR if setdata else COMMAND_EFFECT) + _json_bytes(packet)
    )
