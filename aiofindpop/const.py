"""Constants for the FindPop local control protocol.

The values here mirror the reverse engineered wire format of the KBD "CL441"
curtain light (ESP32, firmware 2.1.13). The opaque template in
:data:`COLOR_TEMPLATE` and the power bytes are load bearing: the device accepts
other payloads and silently does nothing with them.
"""

from __future__ import annotations

#: Default TCP port. The device only listens on 80.
DEFAULT_PORT = 80
#: Default request timeout, in seconds. ``/getinfo?`` answers in ~90 ms on a LAN.
DEFAULT_TIMEOUT = 5.0

#: URL path that carries every command. The body is the command and its arguments.
COMMAND_PATH = "kbd"
#: The ESP32 httpd drops the TCP connection for bodies shorter than this.
MIN_COMMAND_LENGTH = 3
#: Value of ``code`` in a successful ``/getinfo?`` reply.
INFO_SUCCESS_CODE = 11

# Commands, as they appear at the start of a ``/kbd`` body.
COMMAND_GET_INFO = b"/getinfo?"
COMMAND_POWER = b"/lightp?"
COMMAND_BRIGHTNESS = b"/setb?"
COMMAND_SENSITIVITY = b"/sets?"
COMMAND_MIRROR = b"/mirror?"
COMMAND_NAME = b"/setname?"
# ``/setdata?`` and ``/setD?`` take an **identical** body; the app picks between them
# with a boolean argument to ``devChangeExIndex(json, mac, flag)`` (``True`` ->
# ``/setdata?``, ``False`` -> ``/setD?``). ``/setD?`` is the "live" apply used for
# drawings, GIFs and single effects, so it is the default for frames.
COMMAND_COLOR = b"/setdata?"
COMMAND_EFFECT = b"/setD?"
COMMAND_CANCEL = b"/canc?"
COMMAND_TIMER = b"/settimer?"
COMMAND_PATTERN = b"/setp?"
COMMAND_SHOW_ON = b"/showon?"
COMMAND_SHOW_OFF = b"/showoff?"
COMMAND_WIFI = b"/configwifi?"

# Power arguments. Both this byte and the reported ``power`` field are inverted
# relative to intuition: ``\x01`` lights the strip and ``power == 0`` means on.
POWER_ON = b"\x01"
POWER_OFF = b"\x00"
#: Value of ``power`` in ``/getinfo?`` that means the strip is lit.
POWER_ON_VALUE = 0

#: Opaque device-side template (the app calls it ``changeColorFormat``).
#: The ``bit`` prefix is a coincidence of this particular blob: every one of them
#: decodes to ``6e 2b 51 ...``, the magic of a device-side template. Without it the
#: device accepts a color command, updates ``hexColor``, and never lights the LEDs.
COLOR_TEMPLATE = (
    "bitREwgirlP73r4ZS914YCzkOKxVuJTMXiJhZyjhJtVCwV4gBjOZzDutYbMzr/036vT13HgmkJoX2HI"
    "Evr92rbb49rWF6HGHvGE+pAI+wO+EmUIidpEJt2S4e2i4Za7lwhMyhc+slCVPXyFcd2WNPj0Dutjf"
    "TPzbkel1/udUB0dhKL5YnNF9wtSWPMY3hqaeZwSE4hc2L9G5A5WbjolSaBl4"
)
#: Rows of the 21x21 curtain that the default color slot covers.
COLOR_ROWS = (0, 1, 2)

#: First two bytes of every device-side template, :data:`COLOR_TEMPLATE` included.
#: The third byte selects the program: ``0x51`` paints the slot's colour (what
#: :data:`COLOR_TEMPLATE` does), ``0x55`` animates one (the vendor's bundled effects
#: carry a ``0x55`` template and get per-digit colour changes from it).
DEVICE_TEMPLATE_MAGIC = b"\x6e\x2b"


# Frame containers (``docs/FRAMES.md`` §3). A frame string is ``base64(container)``
# and the container's first byte is its type.

#: ``myCompress``: ``[0x00, len>>16, len>>8, len]`` + zlib(payload). The device
#: inflates *any* body whose first byte is ``0x00``, not just ``/ota`` uploads.
FRAME_TYPE_COMPRESSED = 0
#: 1-bit planes: ``[1, frameCount, hold]`` then ``frameCount`` x ``ceil(w*h/8)``
#: bytes. This is what every bundled example effect uses (masks + colour slots).
FRAME_TYPE_MASK = 1
#: Graffiti canvas: ``[3, step0, step1, step2]`` then the canvas cells.
FRAME_TYPE_CANVAS = 3
#: Full colour: ``[5, frameCount, hold]`` then ``frameCount`` x ``w*h*3`` RGB24 bytes.
FRAME_TYPE_RGB = 5

#: First byte of a compressed body. Command strings start with ``/``, so there is
#: no ambiguity.
COMPRESSED_PREFIX = FRAME_TYPE_COMPRESSED

#: Cells in the graffiti canvas. The drawing grid is coarser than the panel:
#: ``addPixel(x, y)`` indexes ``x + y*width`` over 20x18, not 21x21.
CANVAS_CELLS = 360

#: Panel geometry of the CL441. Other models ship 21x42 and 40x40 masks.
PANEL_WIDTH = 21
PANEL_HEIGHT = 21
DEFAULT_LED_COUNT = 441

#: Per-frame duration the app puts in ``ns``. Every bundled example uses 300.
#: The firmware ignores it (verified: ``ns`` of 5000 played at the same speed).
DEFAULT_FRAME_DELAY_MS = 300

#: Value the app writes into the third header byte of most containers (25 of the 90
#: vendor effects; the rest use 4, 100, 1 or 0). The device's own pacing field, so a
#: container is ``[type, frameCount, hold]`` (``docs/TIMING.md``).
DEFAULT_FRAME_HOLD = 2

#: Milliseconds each unit of the frame-hold byte adds to the interval between frames:
#: ``frame interval ≈ FRAME_TICK_MS * hold``. Measured on a CL441 (fw 2.1.13) by
#: timing whole loops at holds 2, 4 and 8 across both container types: ~52, ~92-98 and
#: ~185-195 ms, linear over 2..8 with no clamping. Human blink counting puts the
#: constant at ~±10 %, so 22.5 ms is within error; the byte is passed through
#: verbatim, so the exact tick only matters to a caller reasoning about duration.
FRAME_TICK_MS = 23

#: Interval between frames at the default hold, in ms. Measured on a CL441
#: (fw 2.1.13): a 44 frame RGB24 loop takes about two seconds and a 21 frame mask
#: sweep about one, so ~45 ms per frame for both container types. It is **not** a
#: fixed rate: the container's third byte scales it, see :data:`FRAME_TICK_MS` and
#: ``DEFAULT_FRAME_HOLD``. Neither ``ns`` nor ``dl`` changes it; raise the hold to slow
#: an effect down without spending frame budget, or repeat each frame (which does cost
#: budget, see :data:`MAX_BODY_BYTES`).
FRAME_INTERVAL_MS = 45

#: Largest ``POST /kbd`` body the device applies. A bigger body is answered with
#: ``200 OK`` and silently ignored, and whatever was already playing keeps playing,
#: which reads exactly like a rendering bug. Measured on fw 2.1.13 with 21x21 RGB24
#: frames: 115 frames (203 233 bytes of body) render, 116 (204 997 bytes) do not.
#: Bodies carry the frame container as base64 inside a JSON packet, so the ceiling is
#: about 115 RGB24 frames — or 255 mask frames (19 KB), i.e. never for masks.
MAX_BODY_BYTES = 204_800

#: Largest ``/kbd`` body the device accepts as a single UDP datagram on :8160, which is
#: one Ethernet frame after the IP and UDP headers. Measured on fw 2.1.13 with mask
#: effect bodies: 1419 bytes apply, 1491 do not. Bigger bodies go over HTTP.
#:
#: The device does take ``/kbd`` bodies over UDP — a colour command sent that way is
#: applied, with no reply. This library only posts over HTTP for now; the constant is
#: here so a UDP transport can be written against the measured limit.
UDP_DATA_MAX = 1472

#: UDP port used for discovery. Replies come from this port; data frames use it too.
DISCOVERY_PORT = 8160
#: Broadcast address for discovery.
DISCOVERY_BROADCAST = "255.255.255.255"
#: Probes the firmware answers. The app sends the raw byte ``1``; the firmware also
#: accepts the base64 encoding of that byte.
DISCOVERY_PROBES = (b"1", b"MQ==")
