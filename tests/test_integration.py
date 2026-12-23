"""Config flow, setup and entity tests with a simulated lamp."""

from __future__ import annotations

import asyncio
from dataclasses import replace
from unittest.mock import MagicMock, patch

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from homeassistant import config_entries
from homeassistant.const import CONF_ADDRESS, STATE_OFF, STATE_ON, STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.exceptions import HomeAssistantError

from custom_components.plight import protocol as p
from custom_components.plight.const import CONF_PIN, DOMAIN

from .conftest import ADDRESS, FakeLamp, service_info

LIGHT = "light.big_tank"
MODE = "select.big_tank_mode"
WHITE = "number.big_tank_white"
RED = "number.big_tank_red"


@pytest.fixture
def lamp_patches():
    lamps: list[FakeLamp] = []

    def make(ble, pin):
        lamp = FakeLamp(ble, pin)
        lamps.append(lamp)
        return lamp

    with (
        patch("custom_components.plight.PLightDevice", side_effect=make),
        patch("custom_components.plight.config_flow.PLightDevice", side_effect=make),
        patch(
            "custom_components.plight.bluetooth.async_ble_device_from_address",
            return_value=MagicMock(address=ADDRESS, name="PY4C-Big Tank"),
        ),
        patch("custom_components.plight.bluetooth.async_register_callback", return_value=lambda: None),
        patch(
            "custom_components.plight.config_flow.bluetooth.async_discovered_service_info",
            return_value=[service_info(), service_info("SomeOtherThing", "11:22:33:44:55:66")],
        ),
    ):
        yield lamps


async def _setup(hass: HomeAssistant) -> MockConfigEntry:
    entry = MockConfigEntry(
        domain=DOMAIN, title="Big Tank", unique_id=ADDRESS,
        data={CONF_ADDRESS: ADDRESS, CONF_PIN: p.DEFAULT_PIN},
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def test_bluetooth_discovery_flow(hass: HomeAssistant, lamp_patches) -> None:
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_BLUETOOTH}, data=service_info()
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "bluetooth_confirm"

    result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_PIN: "11112222"})
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "invalid_auth"}

    result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_PIN: "12345678"})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Big Tank"
    assert result["data"] == {CONF_ADDRESS: ADDRESS, CONF_PIN: "12345678"}


async def test_user_flow_lists_only_plight(hass: HomeAssistant, lamp_patches) -> None:
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM
    options = result["data_schema"].schema[CONF_ADDRESS].container
    assert list(options) == [ADDRESS]

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_ADDRESS: ADDRESS, CONF_PIN: "abc"}
    )
    assert result["errors"] == {"base": "invalid_pin"}
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_ADDRESS: ADDRESS, CONF_PIN: "12345678"}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY


async def test_entities_and_commands(hass: HomeAssistant, lamp_patches) -> None:
    entry = await _setup(hass)
    lamp = lamp_patches[-1]

    st = hass.states.get(LIGHT)
    assert st.state == STATE_ON
    assert st.attributes["brightness"] == 255
    assert st.attributes["rgbw_color"] == (0, 0, 255, 0)
    assert hass.states.get(MODE).state == "scene_1"
    assert hass.states.get(WHITE).state == "0"

    await hass.services.async_call("light", "turn_off", {"entity_id": LIGHT}, blocking=True)
    assert hass.states.get(LIGHT).state == STATE_OFF
    assert lamp.sent[-1] == p.power(False)

    await hass.services.async_call(
        "light", "turn_on", {"entity_id": LIGHT, "brightness": 102}, blocking=True
    )
    assert lamp.sent[-2:] == [p.power(True), p.brightness(40)]
    assert hass.states.get(LIGHT).attributes["brightness"] == 102

    await hass.services.async_call(
        "number", "set_value", {"entity_id": WHITE, "value": 80}, blocking=True
    )
    assert lamp.sent[-1] == p.white(80)
    assert hass.states.get(WHITE).state == "80"
    assert hass.states.get(MODE).state == "manual"

    await hass.services.async_call(
        "number", "set_value", {"entity_id": RED, "value": 55}, blocking=True
    )
    assert lamp.sent[-1] == p.color(55, 0, 100)

    await hass.services.async_call(
        "select", "select_option", {"entity_id": MODE, "option": "program_diy_2"}, blocking=True
    )
    assert lamp.sent[-1] == p.program(4)
    assert hass.states.get(MODE).state == "program_diy_2"

    await hass.services.async_call(
        "select", "select_option", {"entity_id": MODE, "option": "scene_4"}, blocking=True
    )
    assert lamp.sent[-1] == p.scene(3)

    await hass.services.async_call(
        "select", "select_option", {"entity_id": MODE, "option": "manual"}, blocking=True
    )
    assert lamp.sent[-2:] == [p.color(55, 0, 100), p.white(80)]
    assert hass.states.get(MODE).state == "manual"

    await hass.services.async_call(
        "light", "turn_on", {"entity_id": LIGHT, "rgbw_color": (255, 0, 0, 128)}, blocking=True
    )
    assert lamp.sent[-2:] == [p.color(100, 0, 0), p.white(50)]

    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_setup_retries_when_lamp_not_seen(hass: HomeAssistant, lamp_patches) -> None:
    with patch(
        "custom_components.plight.bluetooth.async_ble_device_from_address", return_value=None
    ):
        entry = MockConfigEntry(
            domain=DOMAIN, unique_id=ADDRESS, data={CONF_ADDRESS: ADDRESS, CONF_PIN: p.DEFAULT_PIN}
        )
        entry.add_to_hass(hass)
        await hass.config_entries.async_setup(entry.entry_id)
        assert entry.state is config_entries.ConfigEntryState.SETUP_RETRY


async def test_concurrent_channel_changes_both_apply(hass: HomeAssistant, lamp_patches) -> None:
    """Setting red and green at the same time must not lose either change."""
    await _setup(hass)
    lamp = lamp_patches[-1]
    green = "number.big_tank_green"

    await asyncio.gather(
        hass.services.async_call("number", "set_value", {"entity_id": RED, "value": 10}, blocking=True),
        hass.services.async_call("number", "set_value", {"entity_id": green, "value": 20}, blocking=True),
    )
    assert (lamp.status.red, lamp.status.green, lamp.status.blue) == (10, 20, 100)
    assert hass.states.get(RED).state == "10"
    assert hass.states.get(green).state == "20"


def _reauth_flows(hass: HomeAssistant) -> list:
    return [
        f for f in hass.config_entries.flow.async_progress()
        if f["context"]["source"] == config_entries.SOURCE_REAUTH
    ]


async def test_reauth_flow_updates_pin(hass: HomeAssistant, lamp_patches) -> None:
    entry = MockConfigEntry(
        domain=DOMAIN, title="Big Tank", unique_id=ADDRESS,
        data={CONF_ADDRESS: ADDRESS, CONF_PIN: "11112222"},
    )
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is config_entries.ConfigEntryState.SETUP_ERROR

    flows = _reauth_flows(hass)
    assert len(flows) == 1
    flow_id = flows[0]["flow_id"]

    result = await hass.config_entries.flow.async_configure(flow_id, {CONF_PIN: "99999999"})
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "invalid_auth"}

    result = await hass.config_entries.flow.async_configure(flow_id, {CONF_PIN: p.DEFAULT_PIN})
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reauth_successful"
    await hass.async_block_till_done()
    assert entry.data[CONF_PIN] == p.DEFAULT_PIN
    assert entry.state is config_entries.ConfigEntryState.LOADED


async def test_reauth_lamp_not_in_range(hass: HomeAssistant, lamp_patches) -> None:
    entry = await _setup(hass)
    result = await entry.start_reauth_flow(hass)
    with patch(
        "custom_components.plight.bluetooth.async_ble_device_from_address", return_value=None
    ):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_PIN: p.DEFAULT_PIN}
        )
    assert result["errors"] == {"base": "cannot_connect"}


async def test_pin_rejected_during_command_starts_reauth(hass: HomeAssistant, lamp_patches) -> None:
    await _setup(hass)
    lamp_patches[-1].fail_auth = True
    with pytest.raises(HomeAssistantError):
        await hass.services.async_call("light", "turn_off", {"entity_id": LIGHT}, blocking=True)
    await hass.async_block_till_done()
    assert len(_reauth_flows(hass)) == 1


async def test_brief_poll_failures_keep_last_state(hass: HomeAssistant, lamp_patches) -> None:
    entry = await _setup(hass)
    coordinator = entry.runtime_data
    lamp = lamp_patches[-1]

    lamp.unreachable = True
    for _ in range(2):
        await coordinator.async_refresh()
        assert hass.states.get(LIGHT).state == STATE_ON
    await coordinator.async_refresh()
    assert hass.states.get(LIGHT).state == STATE_UNAVAILABLE

    lamp.unreachable = False
    await coordinator.async_refresh()
    assert hass.states.get(LIGHT).state == STATE_ON

    # The count restarts after a success.
    lamp.unreachable = True
    await coordinator.async_refresh()
    assert hass.states.get(LIGHT).state == STATE_ON


async def test_advertisement_updates_ble_device(hass: HomeAssistant, lamp_patches) -> None:
    """When another adapter or proxy hears the lamp, the device uses that path."""
    with patch(
        "custom_components.plight.bluetooth.async_register_callback", return_value=lambda: None
    ) as register:
        await _setup(hass)
    on_advertisement = register.call_args.args[1]
    newer = service_info()
    on_advertisement(newer, None)
    assert lamp_patches[-1].ble_device is newer.device


async def test_bluetooth_discovery_of_configured_lamp_aborts(hass: HomeAssistant, lamp_patches) -> None:
    await _setup(hass)
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_BLUETOOTH}, data=service_info()
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


async def test_user_flow_without_lamps_aborts(hass: HomeAssistant, lamp_patches) -> None:
    with patch(
        "custom_components.plight.config_flow.bluetooth.async_discovered_service_info",
        return_value=[service_info("SomeOtherThing", "11:22:33:44:55:66")],
    ):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "no_devices_found"


async def test_flow_reports_cannot_connect(hass: HomeAssistant, lamp_patches, monkeypatch) -> None:
    monkeypatch.setattr(FakeLamp, "default_unreachable", True)
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_BLUETOOTH}, data=service_info()
    )
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_PIN: p.DEFAULT_PIN})
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "cannot_connect"}


def test_title_from_advertised_name() -> None:
    from custom_components.plight.config_flow import _title

    assert _title("PY4C-Big Tank", ADDRESS) == "Big Tank"
    assert _title("PYLamp-4C_Reef", ADDRESS) == "Reef"
    assert _title("PY4C", ADDRESS) == "PY4C"
    assert _title("Other lamp", ADDRESS) == "Other lamp"
    assert _title(None, ADDRESS) == "P-Light 34:56"


async def test_failed_command_raises_and_keeps_state(hass: HomeAssistant, lamp_patches) -> None:
    await _setup(hass)
    lamp_patches[-1].unreachable = True
    with pytest.raises(HomeAssistantError, match="command failed"):
        await hass.services.async_call("light", "turn_off", {"entity_id": LIGHT}, blocking=True)
    assert hass.states.get(LIGHT).state == STATE_ON
    assert not _reauth_flows(hass)


async def test_turn_on_without_arguments_when_already_on(hass: HomeAssistant, lamp_patches) -> None:
    await _setup(hass)
    lamp = lamp_patches[-1]
    await hass.services.async_call("light", "turn_on", {"entity_id": LIGHT}, blocking=True)
    assert lamp.sent[-1] == p.power(True)


async def test_unknown_lamp_mode_shows_unknown(hass: HomeAssistant, lamp_patches) -> None:
    entry = await _setup(hass)
    lamp = lamp_patches[-1]
    lamp.status = replace(lamp.status, work_mode=3, scene=None, program=None)  # e.g. demo
    await entry.runtime_data.async_refresh()
    assert hass.states.get(MODE).state == STATE_UNKNOWN
    assert hass.states.get(LIGHT).attributes["mode"] == "unknown(3)"


async def test_light_effects(hass: HomeAssistant, lamp_patches) -> None:
    await _setup(hass)
    lamp = lamp_patches[-1]

    attrs = hass.states.get(LIGHT).attributes
    assert attrs["effect_list"][:2] == ["off", "scene_1"]
    assert "program_diy_3" in attrs["effect_list"]
    assert attrs["effect"] == "scene_1"  # the fake lamp starts in scene 1

    await hass.services.async_call(
        "light", "turn_on", {"entity_id": LIGHT, "effect": "program_dutch"}, blocking=True
    )
    assert lamp.sent[-1] == p.program(1)
    assert hass.states.get(LIGHT).attributes["effect"] == "program_dutch"
    assert hass.states.get(MODE).state == "program_dutch"  # select follows

    # "off" = manual: re-sends the stored channel levels.
    await hass.services.async_call(
        "light", "turn_on", {"entity_id": LIGHT, "effect": "off"}, blocking=True
    )
    assert lamp.sent[-2:] == [p.color(0, 0, 100), p.white(0)]
    assert hass.states.get(LIGHT).attributes["effect"] == "off"
    assert hass.states.get(MODE).state == "manual"


async def test_effect_with_brightness_and_power(hass: HomeAssistant, lamp_patches) -> None:
    await _setup(hass)
    lamp = lamp_patches[-1]
    await hass.services.async_call("light", "turn_off", {"entity_id": LIGHT}, blocking=True)

    await hass.services.async_call(
        "light", "turn_on", {"entity_id": LIGHT, "effect": "scene_7", "brightness": 255}, blocking=True
    )
    assert lamp.sent[-3:] == [p.power(True), p.brightness(100), p.scene(6)]
    st = hass.states.get(LIGHT)
    assert st.state == STATE_ON and st.attributes["effect"] == "scene_7"


async def test_effect_off_with_colour_sends_colour_once(hass: HomeAssistant, lamp_patches) -> None:
    await _setup(hass)
    lamp = lamp_patches[-1]
    before = len(lamp.sent)
    await hass.services.async_call(
        "light", "turn_on",
        {"entity_id": LIGHT, "effect": "off", "rgbw_color": (255, 0, 0, 0)}, blocking=True,
    )
    assert lamp.sent[before:] == [p.color(100, 0, 0), p.white(0)]


async def test_unknown_mode_has_no_effect(hass: HomeAssistant, lamp_patches) -> None:
    entry = await _setup(hass)
    lamp = lamp_patches[-1]
    lamp.status = replace(lamp.status, work_mode=3, scene=None, program=None)
    await entry.runtime_data.async_refresh()
    assert hass.states.get(LIGHT).attributes["effect"] is None


async def test_diagnostics_redacts_pin(hass: HomeAssistant, lamp_patches) -> None:
    from custom_components.plight.diagnostics import async_get_config_entry_diagnostics

    entry = await _setup(hass)
    entry.runtime_data.device.last_rejected_reply = {"type": "bad_checksum", "raw": "bd 0a 81"}
    diag = await async_get_config_entry_diagnostics(hass, entry)

    assert diag["entry"]["data"][CONF_PIN] == "**REDACTED**"
    assert diag["entry"]["data"][CONF_ADDRESS] == ADDRESS
    assert p.DEFAULT_PIN not in repr(diag)
    assert diag["status"]["brightness"] == 100
    assert diag["status"]["mode_name"] == "scene"
    assert diag["coordinator"]["consecutive_poll_failures"] == 0
    assert diag["coordinator"]["update_interval_seconds"] == 60
    assert diag["device"]["last_rejected_reply"]["type"] == "bad_checksum"


async def test_lowercase_address_is_normalised(hass: HomeAssistant, lamp_patches) -> None:
    """An entry stored with a lower-case address still finds the lamp and its adverts."""
    import custom_components.plight as integration

    entry = MockConfigEntry(
        domain=DOMAIN, title="Big Tank", unique_id=ADDRESS,
        data={CONF_ADDRESS: ADDRESS.lower(), CONF_PIN: p.DEFAULT_PIN},
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    integration.bluetooth.async_ble_device_from_address.assert_called_with(
        hass, ADDRESS, connectable=True
    )
    matcher = integration.bluetooth.async_register_callback.call_args[0][2]
    assert matcher["address"] == ADDRESS
    assert hass.states.get(LIGHT).state == STATE_ON


async def test_discovery_with_lowercase_address_stores_upper_case(
    hass: HomeAssistant, lamp_patches
) -> None:
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_BLUETOOTH},
        data=service_info(address=ADDRESS.lower()),
    )
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_PIN: "12345678"})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"][CONF_ADDRESS] == ADDRESS
    assert result["result"].unique_id == ADDRESS


async def test_turn_on_after_the_phone_app_switched_the_lamp_off(
    hass: HomeAssistant, lamp_patches
) -> None:
    await _setup(hass)
    lamp = lamp_patches[-1]
    lamp.status = replace(lamp.status, power=False)  # Home Assistant still thinks it is on
    assert hass.states.get(LIGHT).state == STATE_ON

    await hass.services.async_call(
        "light", "turn_on", {"entity_id": LIGHT, "brightness_pct": 50}, blocking=True
    )
    assert lamp.sent[-2:] == [p.power(True), p.brightness(50)]
    assert hass.states.get(LIGHT).state == STATE_ON


async def test_non_ascii_digits_are_an_invalid_pin(hass: HomeAssistant, lamp_patches) -> None:
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_BLUETOOTH}, data=service_info()
    )
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_PIN: "1234567²"})
    assert result["errors"] == {"base": "invalid_pin"}
    with pytest.raises(ValueError, match="PIN must be"):
        p.auth("²")
