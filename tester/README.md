# P-Light BLE tester

Interactive tester for P-Light / Pinying `PYLamp-4C` aquarium lamps, used to
confirm the protocol before building the Home Assistant integration.

## Run

```bash
python3 -m venv .venv && .venv/bin/pip install bleak
.venv/bin/python plight_test.py scan
.venv/bin/python plight_test.py connect AA:BB:CC:DD:EE:FF --pin 12345678
```

Close the P-light controller app on your phone first: the lamp accepts only one
Bluetooth connection at a time. Type `help` at the `plight>` prompt for commands.

Offline tests: `.venv/bin/pip install pytest && .venv/bin/python -m pytest -q`

`plight_protocol.py` is a small shim that loads the integration's
`custom_components/plight/protocol.py`, so the tester and Home Assistant always
use the same protocol code. Keep the tester inside this repository next to
`custom_components/`.

## Protocol (decoded from the Android app, v1.1.2)

- Advertised name starts with `PY4C` or `PYLamp-4C`
- GATT service `FFE0`, characteristic `FFE1` (write without response + notify)
- Frames are 9 bytes: `head 06 code p1 p2 p3 p4 p5 checksum`, unused params `FF`,
  checksum = sum of the first 8 bytes & 0xFF
- `AD` = command, `BD` = query; replies start with `BD` and use `code | 0x80`

| Action | Frame (before checksum) |
|---|---|
| Authenticate (PIN `12345678`) | `BD 06 0A 78 56 34 12 FF` → reply `BD 06 8A 01 FF FF FF FF 4A` = OK |
| Query status | `BD 06 01 FF FF FF FF FF` |
| Power on / off | `AD 06 01 01/00 FF FF FF FF` |
| Brightness 0-100 | `AD 06 02 vv FF FF FF FF` |
| Effect speed | `AD 06 03 vv FF FF FF FF` |
| White 0-100 | `AD 06 04 vv 03 FF FF FF` |
| RGB 0-100 each | `AD 06 05 rr gg bb FF FF` |
| Set clock | `AD 06 06 hh mm ss dow FF` (Mon=1 … Sun=7) |
| Scene 0-7 | `AD 06 07 id FF FF FF FF` |
| Timer program | `AD 06 08 id FF FF FF FF` (0 Japanese, 1 Dutch, 2 Jungle, 0x80-0x82 DIY 1-3) |
| Demo | `AD 06 0B FF FF FF FF FF` |

Status reply `BD 0A 81`: power, brightness, speed, mode (0 manual, 1 scene,
2 program), scene/program id, R, G, B, W, checksum.

Replies use the same layout as commands: `head len code … checksum`, `len + 3`
bytes in total, checksum = sum of all preceding bytes & 0xFF. Captured from a
PY4C lamp:

```
<< bd 06 8a 01 ff ff ff ff 4a                  auth OK
<< bd 0a 81 00 28 00 00 01 00 00 64 05 da      off, 40 %, manual, R0 G0 B100 W5
```

The PIN is the one on the silver sticker / manual (factory default `12345678`).
