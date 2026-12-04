# aiofindpop

Async Python client for **FindPop / KBD "CL441" curtain lights**.

The device is an ESP32 with a small HTTP server on port 80. Every command is a
`POST /kbd` whose body is an ASCII command plus raw arguments. There is no
authentication, no cloud dependency, and no push channel. This library wraps that
protocol behind a small async API and is intended to back a Home Assistant
integration.

```python
import asyncio
from collections.abc import AsyncIterator
import aiohttp
from aiofindpop import FindPopConnection, FindPopDevice


async def main() -> None:
    async with aiohttp.ClientSession() as session:
        device = FindPopDevice("192.168.1.x", session=session)

        info = await device.async_update()
        print(info.name, info.version, info.led_count, info.is_on)

        await device.async_turn_on()
        await device.async_set_color("#1e90ff")
        await device.async_set_brightness(40)


asyncio.run(main())
```

## Installation

```bash
pip install aiofindpop
```

Requires Python 3.11+ and `aiohttp`. `py.typed` is included.

## Design

Following the [Home Assistant API library guidelines](https://contributors.home-assistant.io/core/integrations/api-library/),
the package is split in two:

| Module | Role |
|---|---|
| `connection.py` | The transport (the "auth" layer). The only code that talks to the device. Holds the caller's `aiohttp.ClientSession`, the host, the timeout, and an `asyncio.Lock` that serializes commands. |
| `device.py` | `FindPopDevice`: writes as methods, state as a separate snapshot. |
| `models.py` | `FindPopInfo`: everything `/getinfo?` reports, unconverted, with the device's own units. |
| `commands.py` | Pure functions that build command bodies; tested against captures. |
| `discovery.py` | UDP broadcast discovery, returning MAC → host. |
| `exceptions.py` | `FindPopError`, `FindPopConnectionError`, `FindPopProtocolError`. |

No session is created internally: pass Home Assistant's shared session. The library
never polls and never converts units — brightness stays on the device's 0-100 scale,
and the integration scales to 0-255.

## API

```python
FindPopDevice(host, *, session, port=80, timeout=5.0)   # what an integration uses
FindPopConnection(host, *, session, port=80, timeout=5.0)  # lower level transport
```

Both take the host first and the caller's session as a keyword, matching other
Home Assistant libraries. `FindPopDevice` creates and exposes its `connection`.

| Method | Wire command | Notes |
|---|---|---|
| `async_update()` | `/getinfo?` | Returns `FindPopInfo`; requires `code == 11`. |
| `async_turn_on()` / `async_turn_off()` / `async_set_power(on)` | `/lightp?\x01` / `\x00` | Byte polarity is inverted, see below. |
| `async_set_brightness(0-100)` | `/setb?<byte>` | Clamped; leaves the strip on. |
| `async_set_color("#rrggbb", zone=, rows=, slot=)` | `/setdata?<json>` | The verified paint path. |
| `async_set_sensitivity(0-100)` | `/sets?<byte>\x01` | Microphone sensitivity. |
| `async_set_mirror(bool)` | `/mirror?<0|1>` | Layout mirror. |
| `async_set_name(str)` | `/setname?<ascii>` | Rename the device. |
| `async_cancel_effect(bool)` | `/canc?<0|1>` | Stop the running effect. |
| `async_set_timer(on_min, off_min, current_time=0)` | `/settimer?` | 10-byte big-endian payload. |
| `async_play_pattern(index)` | `/setp?<u16 LE>` | Built-in pattern; re-asserts power. |
| `async_send_playlist(entry)` | `/setp?<json>` | One playlist entry (the playlist lives in the app). |
| `async_set_masks(masks, *, colors=, frame_repeat=, frame_hold=, repeat=, power_on=)` | `/setD?<json>` | LED indices per frame, packed LSB first. **Verified** |
| `async_set_pixels(rgb_or_frames, *, frame_index=, frame_delay_ms=, frame_repeat=, frame_hold=, repeat=, setdata=, power_on=)` | `/setD?<json>` (or `/setdata?`) | Type 5 RGB24 frames. **Verified** |
| `async_set_layers(containers, *, colors=, template=, repeat=, color_slots=, setdata=, power_on=)` | `/setD?<json>` | A stack of pre-built containers, one colour program each. **Verified** |
| `async_show_demo(bool)` | `/showon?` / `/showoff?` | Demo overlay. |
| `async_configure_wifi(ssid, password)` | `/configwifi?<json>` | Wi-Fi provisioning. |

`FindPopInfo` exposes `code`, `name`, `version`, `ip`, `ssid`, `leds`, `led_count`,
`model`, `brightness`, `sensitivity`, `power`, `is_on`, `hex_color`, `mirror`,
`run_time`, `on_timer`, `off_timer`, `mqtt_connected`, plus the untouched `raw_data`.

Discovery, for a config flow:

```python
from aiofindpop import async_discover_devices

for mac, dev in (await async_discover_devices(timeout=2.0)).items():
    print(mac, dev.host)
```

## Frames and effects

The device is a **frame sink**, not an effect engine: anything animated is streamed
to it, and the app's own effects are 1-bit masks plus colour slots. `async_set_masks`
and `async_set_pixels` are the ready-made paths, and `commands` exposes the containers
and the packet around them so a bridge can build its own effect.

A frame string is `base64(container)` and the container's first byte is its type:

| Type | Layout | Used for |
|---|---|---|
| 0 | `[0x00, len>>16, len>>8, len] + zlib(payload)` | `myCompress`; wraps a *whole command body* |
| 1 | `[1, frameCount, hold] + frameCount * ceil(w*h/8)` | 1-bit mask animation (every bundled effect); bits are **LSB first** |
| 3 | `[3, step0, step1, step2] + canvas cells` | graffiti canvas, 360 cells for 21x21 |
| 5 | `[5, frameCount, hold] + frameCount * w*h*3` | RGB24 animation |

`hold` is the device's pacing field, not a constant: the interval between frames is
roughly `FRAME_TICK_MS * hold` (~45 ms at the default 2, ~95 ms at 4, ~190 ms at 8),
and both container types honour it. `frame_hold=` passes a vendor effect's own value
through; `frame_repeat=` is the blunt alternative that costs a frame per repeat.

Two ways to paint, both verified on a CL441 (fw 2.1.13):

```python
from aiofindpop import FindPopDevice

device = FindPopDevice(host, session=session)

# 1-bit masks: 56 bytes per frame, colour comes from a slot. Cheap, and every
# bundled app effect is built this way. Indices are x + y*21, top left first.
await device.async_set_masks([range(0, 21), range(420, 441)])  # two rows, blinking

# Full colour: 1323 bytes per frame, index x + y*21.
rgb = bytes([255, 0, 0] * 441)  # a solid red panel
await device.async_set_pixels(rgb)  # several frames in one call loop

# Slow it down: the third header byte is the frame-hold field, so a hold of 4 halves
# the speed at no extra cost. frame_repeat=3 also works, but costs three frames a step.
await device.async_set_masks(
    [range(0, 21), range(210, 231), range(420, 441)], frame_hold=4
)
await device.async_set_masks(
    [range(0, 21), range(210, 231), range(420, 441)], frame_repeat=3
)
```

The builders behind them are public and pure:

```python
from aiofindpop import commands

plane = commands.mask_plane([0, 21, 220, 440])  # LED indices -> 56 byte plane
body = commands.mask_command([range(0, 21), range(420, 441)])  # /setD? body
body = commands.pixels_command(bytes([255, 0, 0] * 441))  # /setD? body
packet = commands.effect_packet(commands.mask_container([plane]))
commands.compress(body)  # [0x00, len…] + zlib; the device inflates it
commands.maybe_compress(body)  # the app's rule: keep it only when shorter
```

### Layers

An app effect is usually a **stack**: Wreath is a green ring plus a red bow, Lollipop a
candy plus a stick, the US flag three colour layers. ``c`` is then an *array* with one
colour program per layer and ``a`` an array of frame containers — exactly what the app
sends — and the device draws them together:

```python
ring = commands.mask_container(ring_planes, frame_hold=2)
bow = commands.mask_container(bow_planes, frame_hold=2)
await device.async_set_layers(
    [ring, bow], colors=[], template=[ring_program, bow_program]
)
```

Verified on fw 2.1.13: one container paints the ring only, the stack paints the ring
and the bow. ``colors=[]`` is the effect's own-programme case — a slot list overrides
the programmes, and one all-panel white slot plays such an effect white.

The byte-level frame notes (containers, `mer`, `d`, the LSB-first mask rule) live in
the reverse-engineering repo as `findpop-rea/docs/FRAMES.md` §8; this README is the
summary of what was verified on hardware.

`effect_packet` builds `{c, a, mer, d, nd, ns, time, ho, rp}` plus the `e` wrapper:
`mer = [w, h, 1, startX, startY, 0, ledCount, 0]`, `d = (frameIndex << 8) | (nd & 0xff)`.
`/setD?` and `/setdata?` are byte-identical bodies — the app picks between them with
a boolean (`setdata=True` here). Bodies over 200 KiB never reach the device:
`pixels_command`, `mask_command` and `layers_command` raise `ValueError` first.

### Streaming your own frames

The device renders whatever arrives, so a bridge can push frames instead of describing
an effect. Measured on a CL441: one `POST /kbd` per frame, uncompressed, sustained at
**~9 fps** (a red bar walking down the panel) — that is the device pacing its request
handler, not the network, since a bare round trip is 46-50 ms.

A **pre-buffered** animation is faster: one packet carrying all the frames runs at
~45 ms per frame at the default hold (`FRAME_INTERVAL_MS`), so a 44 frame loop is about
two seconds; raise `frame_hold` to slow that down without spending frames. Push frames
in one packet when the effect is known ahead of time, and stream only what you cannot
precompute.

`FRAME_INTERVAL_MS` is the device's rendering interval, not the rate a per-request
stream reaches: the handler already paces requests at ~110 ms, so sleeping between
them only makes the loop slower than the ~9 fps it manages on its own.

```python
while streaming:
    await device.async_set_pixels(frame)  # plain body, no e wrapper; no sleep
```

Practical shape for a bridge: 21x21 RGB24, row-major, top-left origin, 1323 bytes of
payload per frame (2133 bytes as a request). `async_set_pixels` never compresses and
never sends the `e` slot wrapper — both of those are for the colour/mask paths and both
cost frames when misapplied.

### Why frames used to look like they did not render

The packet has to carry the **opaque `c` template** (the same blob the colour path
uses), with the colour slots in `e`. Send the slot list in `c` instead — which is what
a literal reading of the app's `getSendParams` produces — and the device answers 200,
switches to image mode (`hexColor: null`) and paints nothing. That is one field apart
from a packet that works, which is why this looked like a UDP-gated mystery.

Things measured on the device:

* **Mask bits are least-significant first.** LED `n` is bit `n % 8` of byte `n // 8`.
  Pack the obvious way round and every LED shifts: index 0 lights LED 7, index 21
  lights LED 18. `commands.mask_plane` packs the way the firmware reads.
* **`dl` (per-frame delays) makes the device ignore the packet.** Any `dl`, one value
  or one per frame, is accepted and dark. `ns` is inert too: `ns` of 300 and of 5000
  play at the same speed. Per-frame timing is the firmware's, not the packet's.
* **The frame interval is the firmware's, and the third header byte scales it.** Both
  container types honour the byte, measured by timing whole loops on fw 2.1.13: ~52 ms
  per frame at a hold of 2, ~92-98 ms at 4 and ~185-195 ms at 8, linear over that range
  (`FRAME_TICK_MS` = ~23 ms per count, ±10 %). `ns` and `dl` are ignored, so `frame_hold`
  is the cheap way to set an effect's speed and `frame_repeat` the blunt one, at a frame
  per repeat on the wire. Vendor effects carry their own hold (2, 4, 100 or 1); copy it
  through rather than flattening it to the default.
* **A body over 200 KiB is dropped with `200 OK`.** The firmware accepts the request,
  answers success, applies nothing, and leaves the previous animation playing, so a
  too-large effect looks like a packet that does not render. Measured: 115 RGB24
  frames (203 233 bytes of body) render, 116 (204 997) do not. `pixels_command`
  raises `ValueError` instead of building one, and `MAX_BODY_BYTES` documents the
  limit. Mask frames are 56 bytes each, so the whole 255 frame ceiling is nowhere
  near it.
* **A mask's colour slot has to cover the panel.** A slot scoped to `[0, 1, 2]` rows
  (what `COLOR_ROWS` and the colour path use) applies its colour; a narrower slot such
  as `[0]` is ignored and the device animates its own palette instead, so the effect
  shows a colour its data does not name. Verified: an all-lit frame with rows
  `[0, 1, 2]` paints the slot's `#ff00ff`, the same colour on row `[0]` renders green.
* **A compressed effect body does not render.** `myCompress` is inflated for other
  commands (a compressed `/getinfo?` answers normally), but a compressed `/setD?` is
  applied as the template's colour and paints no frames — the library never compresses
  frames.
* **The device also takes `POST /kbd` bodies over UDP :8160**, as single datagrams of
  up to ~1472 bytes (one Ethernet frame): a `/setdata?` colour body sent that way is
  applied, with no reply, and a 1419 byte effect body is applied while a 1491 byte one
  is dropped. This library posts over HTTP only; `UDP_DATA_MAX` records the limit.
* **The app sends one packet per effect, not one frame per request**, and the packet
  carries the effect's own hold. An earlier round read the app's ~4 s Christmas as
  per-frame streaming at 90-110 ms; it is a pacing field, not a transport.
* **`hexColor: null` is image mode, not an error**, and image mode is where frames
  render. `power` stays `0` while a frame effect runs.
* **The `e` wrapper is optional and mildly dangerous for RGB frames.** It carries the
  colour slots and can win the race against a frame, leaving the panel in the template's
  or the slot's colour. Masks need it (that is where their colour comes from), RGB24
  frames do not: `async_set_pixels` omits it, `async_set_masks` sends it.
* **A frame command does not switch the strip on.** With `power: 1` the packet is
  applied and the panel stays dark, so both helpers re-assert power afterwards
  (`power_on=True`).

## Three things that can trip you up

1. **`power` is inverted.** `/getinfo?` reports `power: 0` while the strip is lit and
   `power: 1` while it is dark, matching the command byte (`\x01` = on). Read
   `FindPopInfo.is_on`, not `power`.
2. **`/edit?` does not paint.** It updates the reported `hexColor` and nothing else.
   Only the `/setdata?` body with the opaque `c` template and the `e` color wrapper
   lights the LEDs. `commands.color_command()` builds exactly that, and frames need
   the same template.
3. **Never send a body shorter than 3 bytes.** The firmware drops the TCP connection.
   The library rejects short bodies before they reach the socket.

Also: `POST /kbd` returns `200` with an empty body for almost everything, so a
successful write means "accepted", not "applied" — poll `/getinfo?` to confirm. And
`/setb?` already leaves the strip on; sending a power command after a brightness
change turns it **off**.

The ESP32 httpd is small and drops connections when requests overlap, so
`FindPopConnection` serializes every command behind one lock. Keep one connection per
device and reuse it.

## Using it from Home Assistant

```python
from aiofindpop import FindPopDevice, FindPopConnectionError

device = FindPopDevice(host, session=async_get_clientsession(hass))
```

* In the coordinator, call `await device.async_update()` and raise
  `UpdateFailed` on `FindPopConnectionError`. There are no credentials, so there is
  nothing to reauthenticate; a device that stops answering is just unavailable.
* Map `FindPopProtocolError` to `UpdateFailed` too, but log it: it means the firmware
  answered something unexpected, which usually precedes a bug report.
* The light entity derives `is_on` from `info.is_on`, scales
  `brightness * 255 // 100` and back, and parses `info.hex_color` (`None` in
  effect/image mode).
* There is no push channel. Poll every 10 s; `/getinfo?` answers in ~90 ms on a LAN.
* Unique ID: query the MAC with `async_discover_devices(addresses=[host])` once
  during the config flow, and fall back to the host if the device does not answer
  discovery. The UDP reply contains the raw 6-byte MAC.
* Device registry: `manufacturer="Findpop"`, `model=f"CL{info.led_count}"`,
  `sw_version=info.version`, name from `info.name`.

## Limitations

* **An effect's speed is quantised.** The device runs frames at ~23 ms times the
  container's hold byte and ignores `ns` and `dl`, so speed is set by `frame_hold`:
  a hold of 1 plays at ~22 fps, 2 at ~45 ms per frame, 4 at ~95 ms. `frame_repeat`
  stretches further but costs a frame per repeat; durations always land on multiples
  of the interval the hold selects.
* **One packet holds what fits in 200 KiB.** An RGB24 frame is 1323 bytes of payload
  plus base64 and JSON overhead, so ~115 frames per `/setD?` body; longer animations
  have to be streamed (§Streaming your own frames), and `frame_repeat` can push a
  packet over the limit, which fails loudly in `pixels_command` (and `mask_command`,
  though 255 mask frames only reach 19 KB).
* **The graffiti canvas (type 3) is unverified for rendering.**
  `commands.canvas_container` builds it, but the cell encoding is unconfirmed and it
  has never been observed to paint. The mask and RGB24 paths are the verified ones.
* Playlists are pushed by the app, entry by entry. The device stores no playlist, and
  the app's batch form (`/setp?` with `a`/`t`/`s`/`d`/`m`) is not exposed here because
  the meaning of `t`, `s` and `d` is still unconfirmed.
* No BLE support: the app's BLE side is unencrypted BLUFI, but it is out of scope
  here. Wi-Fi/HTTP is enough for Home Assistant.
* Timers are sent, not interpreted; the device does not report them back in a form
  the app displays.

## Development

```bash
python -m venv .venv
.venv/bin/pip install -e ".[dev]"

.venv/bin/pytest
.venv/bin/ruff check .
.venv/bin/mypy aiofindpop
```

The tests run against an `aiohttp` test server that records `/kbd` bodies, so no
hardware is needed. To exercise a real device:

```bash
.venv/bin/python examples/usage.py 192.168.1.x
```

## Releasing

`pyproject.toml` carries the version. Publishing is automated: push a tag matching
`v<version>` (for example `v0.1.0`) and `.github/workflows/release.yml` builds the
sdist/wheel and uploads to PyPI via trusted publishing. CI refuses a tag that does
not match the version, and every release must have a matching tag in the public
repository, as Home Assistant requires.