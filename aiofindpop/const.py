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
#: Base64 of a payload starting with ``6e 2b 51``. Without it the device accepts a
#: color command, updates ``hexColor``, and never lights the LEDs.
COLOR_TEMPLATE = (
    "bitREwgirlP73r4ZS914YCzkOKxVuJTMXiJhZyjhJtVCwV4gBjOZzDutYbMzr/036vT13HgmkJoX2HI"
    "Evr92rbb49rWF6HGHvGE+pAI+wO+EmUIidpEJt2S4e2i4Za7lwhMyhc+slCVPXyFcd2WNPj0Dutjf"
    "TPzbkel1/udUB0dhKL5YnNF9wtSWPMY3hqaeZwSE4hc2L9G5A5WbjolSaBl4"
)
#: Rows of the 21x21 curtain that the default color slot covers.
COLOR_ROWS = (0, 1, 2)

#: UDP port used for discovery. Replies come from this port; data frames use it too.
DISCOVERY_PORT = 8160
#: Broadcast address for discovery.
DISCOVERY_BROADCAST = "255.255.255.255"
#: Probes the firmware answers. The app sends the raw byte ``1``; the firmware also
#: accepts the base64 encoding of that byte.
DISCOVERY_PROBES = (b"1", b"MQ==")
