<p align="center">
  <img src="https://raw.githubusercontent.com/semeniak-esp/ha-plight/main/custom_components/plight/brand/icon@2x.png" alt="P-Light Aquarium Lamp" width="160">
</p>

<h1 align="center">P-Light Aquarium Lamp for Home Assistant</h1>

<p align="center">
  Local Bluetooth control of P-Light / Pinying aquarium lamps. No cloud, no phone needed.
</p>

<p align="center">
  <a href="https://github.com/semeniak-esp/ha-plight/releases"><img src="https://img.shields.io/github/v/release/semeniak-esp/ha-plight?style=flat-square" alt="Release"></a>
  <a href="https://github.com/hacs/integration"><img src="https://img.shields.io/badge/HACS-Custom-41BDF5?style=flat-square" alt="HACS Custom"></a>
  <img src="https://img.shields.io/badge/Home%20Assistant-2025.3%2B-18BCF2?style=flat-square&logo=homeassistant&logoColor=white" alt="Home Assistant 2025.3+">
  <a href="https://github.com/semeniak-esp/ha-plight/actions/workflows/validate.yml"><img src="https://img.shields.io/github/actions/workflow/status/semeniak-esp/ha-plight/validate.yml?branch=main&style=flat-square&label=tests" alt="Tests"></a>
  <a href="LICENSE"><img src="https://img.shields.io/github/license/semeniak-esp/ha-plight?style=flat-square" alt="MIT License"></a>
</p>

<p align="center">
  <a href="https://my.home-assistant.io/redirect/hacs_repository/?owner=semeniak-esp&repository=ha-plight&category=integration"><img src="https://my.home-assistant.io/badges/hacs_repository.svg" alt="Open in HACS"></a>
</p>

---

Works with lamps that show up in Bluetooth as `PY4C-…` or `PYLamp-4C…` and are normally
controlled with the **P-light controller** phone app.

## Features

- 💡 **Full colour control**: on/off, brightness and RGBW colour from the standard light card
- 🎚️ **Per-channel sliders**: red, green, blue and white, each 0–100 %
- 🌅 **Scenes and timer programs**: Scene 1–8 and the lamp's built-in day programs
  (Japanese, Dutch, Jungle style, DIY 1–3)
- 🕒 **Clock sync**: keeps the lamp clock on Home Assistant's time, so the timer programs
  run on time, including after daylight-saving changes
- 🔍 **Auto-discovery**: lamps in range appear under *Discovered*, just enter the PIN
- 📱 **Plays nice with the phone app**: connects only when needed, so the app still works
- 🏠 **100 % local**: direct Bluetooth, also through ESPHome Bluetooth proxies

## Requirements

- Home Assistant **2025.3** or newer with working Bluetooth: a USB adapter, or an
  [ESPHome Bluetooth proxy](https://esphome.io/components/bluetooth_proxy.html) near the tank
- The lamp PIN (factory default `12345678`, also on the silver sticker)

## Installation

### HACS (recommended)

1. Click the **Open in HACS** button above, or in HACS open ⋮ → **Custom repositories**
   and add `https://github.com/semeniak-esp/ha-plight` with type **Integration**.
2. Download **P-Light Aquarium Lamp**.
3. Restart Home Assistant.

<details>
<summary>Manual install</summary>

Copy `custom_components/plight` into your Home Assistant `config/custom_components/`
folder and restart.

Or download `plight-<version>.zip` from the [Releases](https://github.com/semeniak-esp/ha-plight/releases)
page, put it in the `config/` folder (Samba, File editor or SSH), run
`unzip -o plight-<version>.zip` there (it unpacks into `custom_components/plight/`) and restart.

</details>

## Setup

Close the phone app first: the lamp accepts only one Bluetooth connection at a time.

- **Automatic:** Settings → Devices & services → **Discovered** → P-Light → enter the PIN.
- **By hand:** Settings → Devices & services → **Add integration** → *P-Light Aquarium Lamp*.

[![Add integration](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=plight)

If the PIN is later changed in the phone app, Home Assistant asks you for the new one.

## Entities

Each lamp becomes one device with these entities:

| Entity | What it does |
|---|---|
| `light.<lamp>` | On/off, brightness, RGBW colour. Effects: Scene 1–8 and the timer programs (effect *Manual* = normal colour mode) |
| `number.<lamp>_red` / `_green` / `_blue` / `_white` | One channel, 0–100 % |
| `select.<lamp>_mode` | Manual, Scene 1–8, Program: Japanese / Dutch / Jungle style, DIY 1–3 |

Setting a colour or a channel switches the lamp to manual mode; that is how the lamp works.
In scene and program modes the channel values show the stored manual levels, not the
live output.

## Example automation

Run the lamp's Dutch-style day program in the morning and a dim blue moonlight at night:

```yaml
automation:
  - alias: "Aquarium: day program"
    triggers:
      - trigger: time
        at: "08:00:00"
    actions:
      - action: light.turn_on
        target:
          entity_id: light.aquarium_lamp
        data:
          effect: program_dutch
          brightness_pct: 100

  - alias: "Aquarium: moonlight"
    triggers:
      - trigger: time
        at: "22:00:00"
    actions:
      - action: light.turn_on
        target:
          entity_id: light.aquarium_lamp
        data:
          rgbw_color: [0, 0, 255, 0]
          brightness_pct: 10
```

Replace `light.aquarium_lamp` with your lamp's entity ID.

## How it works

- Status is polled every **60 s**. A poll disconnects as soon as it is done.
- After a command the connection stays open for **20 s**, so several quick changes
  don't each need a new connection.
- If a poll fails (for example while the phone app is connected), the last known state
  is kept. Entities become unavailable only after **3** failed polls in a row.
- The lamp clock is synced every hour, and right after a daylight-saving change, in
  Home Assistant's time zone.

## Troubleshooting

| Problem | Try |
|---|---|
| Lamp not discovered | Make sure it is powered, in range of a Bluetooth adapter or proxy, and the phone app is closed |
| "Could not connect" | Close the phone app (it holds the only connection), or move a Bluetooth proxy closer |
| PIN rejected | Use the PIN from the sticker, or the one you set in the phone app |
| Entities unavailable | The lamp was unreachable for 3 polls in a row; it recovers by itself once reachable |

For a bug report, attach diagnostics: Settings → Devices & services → P-Light → ⋮ →
**Download diagnostics**. The file has the lamp's last status, connection state and
Bluetooth services; the PIN is removed.

Problems and ideas: [open an issue](https://github.com/semeniak-esp/ha-plight/issues).

## Development

- `tester/`: standalone command-line tool that talks to a lamp directly (`plight_test.py`),
  plus the protocol notes.
- `tests/`: Home Assistant tests with a simulated lamp and a fake Bluetooth client:
  `pip install -r requirements_test.txt && pytest`
- `.github/workflows/validate.yml`: runs hassfest, HACS validation and the tests on every
  push and weekly.
- Icon: the artwork was generated with Nano Banana (Google Gemini) and is kept in
  `tools/icon_source.jpg`. The icon files in `custom_components/plight/brand/` (shown by
  Home Assistant 2026.3 and newer) are rebuilt with
  `python tools/finish_icon.py tools/icon_source.jpg custom_components/plight/brand`.

## Disclaimer

This is a community project, not affiliated with or endorsed by Pinying or P-Light.
Released under the [MIT License](LICENSE).
