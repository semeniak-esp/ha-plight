# P-Light Aquarium Lamp for Home Assistant

Local Bluetooth control of P-Light / Pinying aquarium lamps (`PY4C-…` / `PYLamp-4C`,
controlled by the "P-light controller" app). No cloud.

## What you get (per lamp)

| Entity | Does |
|---|---|
| `light.<lamp>` | On/off, master brightness, RGBW colour; effects = Scene 1–8 and the timer programs (effect *off* = manual) |
| `number.<lamp>_red/green/blue/white` | Each channel 0–100 % |
| `select.<lamp>_mode` | Manual, Scene 1–8, Program: Japanese / Dutch / Jungle style, DIY 1–3 |

Setting a colour or channel switches the lamp to manual mode (that's how the lamp works).
In scene/program modes the channel values show the stored manual levels, not the live output.

The integration connects only when needed, so the phone app keeps working: a status
poll disconnects as soon as it is done, and after a command the connection stays open
for 20 s in case more commands follow. If a poll fails (for example because the phone
app is connected), the last known state is kept; entities become unavailable only
after 3 failed polls in a row. It polls status every 60 s and syncs the lamp clock
(used by the timer programs, in Home Assistant's time zone) every hour.

## Requirements

- Home Assistant 2025.3+ with working Bluetooth (USB adapter, or an ESPHome Bluetooth proxy
  near the tank). The lamp must be within Bluetooth range.
- The lamp PIN (factory default `12345678`, also on the silver sticker).

## Install

**HACS:** add `https://github.com/semeniak-esp/ha-plight` as a custom repository (type *Integration*), install
"P-Light Aquarium Lamp", restart Home Assistant.

**Manual:** copy `custom_components/plight` into your Home Assistant `config/custom_components/`
folder and restart.

**Zip:** download `plight-<version>.zip` from the [Releases](https://github.com/semeniak-esp/ha-plight/releases) page, upload it to the Home Assistant `config/` folder (Samba,
File editor or SSH), run `unzip -o plight-<version>.zip` there (it unpacks into
`custom_components/plight/`), and restart.

Then lamps are discovered automatically (Settings → Devices & services → Discovered), or add
via **Add integration → P-Light Aquarium Lamp**. Close the phone app before adding.

## Icon

The integration ships its own icon in `custom_components/plight/brand/` (shown by
Home Assistant 2026.3 and newer; older versions show a placeholder). The artwork was
generated with Nano Banana (Google Gemini) and is kept in `tools/icon_source.jpg`.
To rebuild the icon files from it:

    python tools/finish_icon.py tools/icon_source.jpg custom_components/plight/brand --clear-white 195,247,829,308

`tools/generate_icon_nano_banana.py` has the prompt and can generate new artwork
with a Gemini API key.

## Troubleshooting

Settings → Devices & services → P-Light → ⋮ → **Download diagnostics** gives the lamp's
last status, connection state, failed-poll count and the last reply it rejected. The PIN
is redacted, so the file can be attached to a bug report.

## Development

- `tester/`: standalone CLI to talk to a lamp directly (`plight_test.py`), plus the protocol notes.
- `tests/`: Home Assistant tests with a simulated lamp and a fake BLE client:
  `pip install -r requirements_test.txt && pytest`
- `.github/workflows/validate.yml`: runs hassfest, HACS validation and both test suites
  on every push and weekly.
