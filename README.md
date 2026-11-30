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
| `async_set_pixels(rgb)` | `/setD?<json>` | **Unverified** |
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

## Three things that can trip you up

1. **`power` is inverted.** `/getinfo?` reports `power: 0` while the strip is lit and
   `power: 1` while it is dark, matching the command byte (`\x01` = on). Read
   `FindPopInfo.is_on`, not `power`.
2. **`/edit?` does not paint.** It updates the reported `hexColor` and nothing else.
   Only the `/setdata?` body with the opaque `c` template and the `e` color wrapper
   lights the LEDs. `commands.color_command()` builds exactly that.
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

* Pixel frames (`/setD?`, color type 5 RGB24) are accepted but have never been
  observed to light the strip on firmware 2.1.13; something the app only sends over
  UDP appears to gate rendering. `async_set_pixels` is a starting point, not a
  supported feature.
* Playlists are pushed by the app, entry by entry. The device stores no playlist.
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