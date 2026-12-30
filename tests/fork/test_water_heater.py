"""Tests for the controls of a heat pump water heater (hOn type "HW")."""

# pylint: disable=redefined-outer-name

import copy
from typing import Any
from unittest.mock import patch

import pytest
from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from pyhon.appliance import HonAppliance
from pytest_homeassistant.common import MockConfigEntry

from tests.wine_cellar_data import FakeApi

from .conftest import FakeHon

MODE = "select.heater_mode"
TARGET = "number.heater_target_temperature"
TEMPERATURE = {
    "category": "command",
    "typology": "range",
    "mandatory": 0,
    "defaultValue": "65",
    "minimumValue": "35",
    "maximumValue": "75",
    "incrementValue": "1",
}


def fixed(value: str) -> dict[str, Any]:
    return {
        "category": "command",
        "typology": "fixed",
        "mandatory": 1,
        "fixedValue": value,
    }


def command(parameters: dict[str, Any]) -> dict[str, Any]:
    return {"description": "", "protocolType": "MQTT", "parameters": parameters}


SLOTS = {
    f"opp{period}Eco{edge}Time{slot}": "00:00"
    for period in (1, 2)
    for slot in (1, 2, 3)
    for edge in ("Start", "End")
}

# Cut down from the commands of a Haier HP80M8-9 (fork issue #3). hOn lists the
# holiday program first, so pyhon selects it. The settings command has
# mandatory schedule values that pyhon can only send empty.
COMMANDS: dict[str, Any] = {
    "settings": {
        "setParameters": command(
            {
                "onOffStatus": {
                    **TEMPERATURE,
                    "minimumValue": "0",
                    "maximumValue": "1",
                },
                **{key: fixed("") for key in (*SLOTS, "operationName")},
                "opp1EcoStartTime1": {**fixed(""), "fixedValue": None},
                "opp1EcoDays": {**TEMPERATURE, "mandatory": 1, "defaultValue": "00"},
                "tempSel": TEMPERATURE,
            }
        )
    },
    "startProgram": {
        f"PROGRAMS.HW.{name}": command(
            {
                "machMode": fixed(mode),
                "onOffStatus": fixed("1"),
                "tempSel": TEMPERATURE,
            }
        )
        for name, mode in (("VAC", "4"), ("ELEC", "3"), ("ECO", "2"), ("AUTO", "1"))
    },
}


class HeaterApi(FakeApi):
    def __init__(self, **state: str) -> None:
        appliance = {
            "macAddress": "hw-test",
            "applianceTypeName": "HW",
            "nickName": "Heater",
            "brand": "haier",
        }
        reported = {"machMode": "1", "onOffStatus": "1", "tempSel": "46.1"}
        super().__init__({**reported, **state}, appliance)

    async def load_commands(self, appliance: Any) -> dict[str, Any]:
        return copy.deepcopy(COMMANDS)


async def setup_heater(
    hass: HomeAssistant, entry: MockConfigEntry, fake_hon: FakeHon, api: HeaterApi
) -> None:
    heater = await HonAppliance(api, dict(api.appliance)).create()  # type: ignore[arg-type]
    await heater.load_commands()
    await heater.load_attributes()
    fake_hon.appliances.append(heater)  # type: ignore[arg-type]
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


def start(program: str, mode: str, temperature: str) -> dict[str, Any]:
    return {
        "command": "startProgram",
        "parameters": {"machMode": mode, "onOffStatus": "1", "tempSel": temperature},
        "ancillary": {},
        "program": f"PROGRAMS.HW.{program}",
    }


async def test_shows_what_the_heater_reports(
    hass: HomeAssistant, config_entry: MockConfigEntry, fake_hon: FakeHon
) -> None:
    await setup_heater(hass, config_entry, fake_hon, HeaterApi())

    mode = hass.states.get(MODE)
    # Not "vac", the program pyhon selects
    assert mode.state == "auto"
    assert mode.attributes["options"] == ["auto", "eco", "elec", "vac"]
    target = hass.states.get(TARGET)
    # Reported as 46.1
    assert target.state == "46.0"
    assert (target.attributes["min"], target.attributes["max"]) == (35, 75)


@pytest.mark.parametrize(("reported_mode", "program"), [("1", "AUTO"), ("3", "ELEC")])
async def test_temperature_keeps_the_reported_mode(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    fake_hon: FakeHon,
    reported_mode: str,
    program: str,
) -> None:
    api = HeaterApi(machMode=reported_mode)
    await setup_heater(hass, config_entry, fake_hon, api)

    await hass.services.async_call(
        "number", "set_value", {"entity_id": TARGET, "value": 50}, blocking=True
    )

    await hass.async_block_till_done()

    # Only a start: the settings command would send the schedule empty
    assert api.sent == [start(program, reported_mode, "50")]
    assert hass.states.get(TARGET).state == "50.0"


async def test_mode_keeps_the_reported_temperature(
    hass: HomeAssistant, config_entry: MockConfigEntry, fake_hon: FakeHon
) -> None:
    api = HeaterApi()
    await setup_heater(hass, config_entry, fake_hon, api)

    await hass.services.async_call(
        "select", "select_option", {"entity_id": MODE, "option": "eco"}, blocking=True
    )
    # A later change keeps the new mode, also before the heater reports it
    await hass.services.async_call(
        "number", "set_value", {"entity_id": TARGET, "value": 52}, blocking=True
    )

    await hass.async_block_till_done()

    # 46.1 as the whole degrees the program takes, not its default of 65
    assert api.sent == [start("ECO", "2", "46"), start("ECO", "2", "52")]
    assert hass.states.get(MODE).state == "eco"


async def test_temperature_does_not_switch_the_heater_on(
    hass: HomeAssistant, config_entry: MockConfigEntry, fake_hon: FakeHon
) -> None:
    await setup_heater(hass, config_entry, fake_hon, HeaterApi(onOffStatus="0"))

    assert hass.states.get(TARGET).state == STATE_UNAVAILABLE
    assert hass.states.get(MODE).state == "auto"


async def test_holiday_mode_is_not_sent(
    hass: HomeAssistant, config_entry: MockConfigEntry, fake_hon: FakeHon
) -> None:
    # Set in the app, with its dates
    api = HeaterApi(machMode="4")
    await setup_heater(hass, config_entry, fake_hon, api)

    assert hass.states.get(MODE).state == "vac"
    with pytest.raises(HomeAssistantError):
        await hass.services.async_call(
            "select",
            "select_option",
            {"entity_id": MODE, "option": "vac"},
            blocking=True,
        )
    assert not api.sent
    await hass.services.async_call(
        "select", "select_option", {"entity_id": MODE, "option": "auto"}, blocking=True
    )
    assert api.sent == [start("AUTO", "1", "46")]


async def test_unknown_mode_sends_nothing(
    hass: HomeAssistant, config_entry: MockConfigEntry, fake_hon: FakeHon
) -> None:
    api = HeaterApi(machMode="9")
    await setup_heater(hass, config_entry, fake_hon, api)

    assert hass.states.get(MODE).state == STATE_UNKNOWN
    with pytest.raises(HomeAssistantError):
        await hass.services.async_call(
            "number", "set_value", {"entity_id": TARGET, "value": 50}, blocking=True
        )
    assert not api.sent


HEATER = "water_heater.heater_water_heater"


async def call(hass: HomeAssistant, service: str, **data: Any) -> None:
    await hass.services.async_call(
        "water_heater", service, {"entity_id": HEATER, **data}, blocking=True
    )
    await hass.async_block_till_done()


async def test_entity_shows_the_state(
    hass: HomeAssistant, config_entry: MockConfigEntry, fake_hon: FakeHon
) -> None:
    await setup_heater(hass, config_entry, fake_hon, HeaterApi(machMode="2", temp="50"))

    state = hass.states.get(HEATER)
    assert state.state == "eco"
    assert state.attributes["current_temperature"] == 50
    assert state.attributes["temperature"] == 46
    assert (state.attributes["min_temp"], state.attributes["max_temp"]) == (35, 75)
    assert state.attributes["operation_list"] == ["off", "auto", "eco", "electric"]


@pytest.mark.parametrize(
    ("reported", "expected"),
    [
        ({"onOffStatus": "0"}, "off"),
        ({"machMode": "3"}, "electric"),
        ({"machMode": "4"}, "vacation"),
        ({"machMode": "9"}, STATE_UNKNOWN),
    ],
)
async def test_entity_modes(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    fake_hon: FakeHon,
    reported: dict[str, str],
    expected: str,
) -> None:
    await setup_heater(hass, config_entry, fake_hon, HeaterApi(**reported))
    assert hass.states.get(HEATER).state == expected


async def test_entity_sets_temperature_and_mode(
    hass: HomeAssistant, config_entry: MockConfigEntry, fake_hon: FakeHon
) -> None:
    api = HeaterApi()
    await setup_heater(hass, config_entry, fake_hon, api)

    await call(hass, "set_temperature", temperature=55)
    await call(hass, "set_operation_mode", operation_mode="electric")

    assert api.sent == [start("AUTO", "1", "55"), start("ELEC", "3", "55")]
    assert hass.states.get(HEATER).state == "electric"


async def test_mode_restored_from_the_app_is_not_sent(
    hass: HomeAssistant, config_entry: MockConfigEntry, fake_hon: FakeHon
) -> None:
    class AppHistoryApi(HeaterApi):
        async def load_command_history(self, _: Any) -> list[dict[str, Any]]:
            # The app sends a mode without its program name
            return [
                {
                    "command": {
                        "commandName": "startProgram",
                        "parameters": {"machMode": 2},
                    }
                }
            ]

        async def load_commands(self, appliance: Any) -> dict[str, Any]:
            commands = await super().load_commands(appliance)
            # Auto first, as the HP250M7-F9 lists its programs
            programs = commands["startProgram"]
            commands["startProgram"] = dict(reversed(programs.items()))
            return commands

    api = AppHistoryApi(machMode="2")
    await setup_heater(hass, config_entry, fake_hon, api)
    auto = fake_hon.appliances[0].commands["startProgram"].categories["auto"]
    assert str(auto.parameters["machMode"].value) == "2"

    await call(hass, "set_operation_mode", operation_mode="auto")

    assert api.sent == [start("AUTO", "1", "46")]


async def test_entity_off_sends_only_the_power_setting(
    hass: HomeAssistant, config_entry: MockConfigEntry, fake_hon: FakeHon
) -> None:
    api = HeaterApi()
    await setup_heater(hass, config_entry, fake_hon, api)

    await call(hass, "turn_off")
    assert [(s["command"], s["parameters"]) for s in api.sent] == [
        ("setParameters", {"onOffStatus": "0"})
    ]
    assert hass.states.get(HEATER).state == "off"

    await call(hass, "turn_on")
    assert api.sent[1:] == [start("AUTO", "1", "46")]
    assert hass.states.get(HEATER).state == "auto"


@pytest.mark.parametrize("reported", [{"onOffStatus": "0"}, {"machMode": "4"}])
async def test_entity_refuses_temperature(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    fake_hon: FakeHon,
    reported: dict[str, str],
) -> None:
    api = HeaterApi(**reported)
    await setup_heater(hass, config_entry, fake_hon, api)
    with pytest.raises(HomeAssistantError):
        await call(hass, "set_temperature", temperature=55)
    assert not api.sent


@pytest.mark.parametrize("service", ["turn_off", "turn_on"])
async def test_entity_reports_a_rejected_command(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    fake_hon: FakeHon,
    service: str,
) -> None:
    api = HeaterApi()
    await setup_heater(hass, config_entry, fake_hon, api)
    with (
        patch.object(api, "send_command", return_value=False),
        pytest.raises(HomeAssistantError),
    ):
        await call(hass, service)


async def test_power_switch(
    hass: HomeAssistant, config_entry: MockConfigEntry, fake_hon: FakeHon
) -> None:
    api = HeaterApi(machMode="2")
    await setup_heater(hass, config_entry, fake_hon, api)
    switch = {"entity_id": "switch.heater_power"}
    assert hass.states.get(switch["entity_id"]).state == "on"

    await hass.services.async_call("switch", "turn_off", switch, blocking=True)
    await hass.async_block_till_done()
    assert [(s["command"], s["parameters"]) for s in api.sent] == [
        ("setParameters", {"onOffStatus": "0"})
    ]
    assert hass.states.get(switch["entity_id"]).state == "off"
    assert hass.states.get(HEATER).state == "off"

    await hass.services.async_call("switch", "turn_on", switch, blocking=True)
    await hass.async_block_till_done()
    assert api.sent[1:] == [start("ECO", "2", "46")]
    assert hass.states.get(switch["entity_id"]).state == "on"
    assert hass.states.get(HEATER).state == "eco"


SCHEDULE = "text.heater_eco_schedule"
# As an HP250M7-F9 reports the slots 00:00-06:00 and 19:30-23:45
REPORTED_SLOTS = {
    **SLOTS,
    "opp2EcoStartTime1": "19:30",
    "opp2EcoEndTime1": "23:45",
    "opp2EcoEndTime2": "06:00",
}


async def set_schedule(hass: HomeAssistant, value: str) -> None:
    await hass.services.async_call(
        "text", "set_value", {"entity_id": SCHEDULE, "value": value}, blocking=True
    )
    await hass.async_block_till_done()


async def test_eco_schedule(
    hass: HomeAssistant, config_entry: MockConfigEntry, fake_hon: FakeHon
) -> None:
    # Slots of the other days, which only the app can set
    slots = {**REPORTED_SLOTS, "opp1EcoStartTime1": "12:00", "opp1EcoEndTime1": "14:00"}
    api = HeaterApi(machMode="2", **slots)
    await setup_heater(hass, config_entry, fake_hon, api)
    assert hass.states.get(SCHEDULE).state == "00:00-06:00, 19:30-23:45"

    await set_schedule(hass, "22:00 - 23:45,1:15-6:30")

    # Only the slots: no other setting is sent along
    assert [(s["command"], s["parameters"]) for s in api.sent] == [
        (
            "setParameters",
            {
                **SLOTS,
                "opp1EcoStartTime1": "12:00",
                "opp1EcoEndTime1": "14:00",
                "opp2EcoStartTime1": "01:15",
                "opp2EcoEndTime1": "06:30",
                "opp2EcoStartTime2": "22:00",
                "opp2EcoEndTime2": "23:45",
                "operationName": "grSetEcoTime",
            },
        )
    ]
    assert hass.states.get(SCHEDULE).state == "01:15-06:30, 22:00-23:45"

    await set_schedule(hass, "")
    assert hass.states.get(SCHEDULE).state == ""


@pytest.mark.parametrize(
    "value",
    [
        "nonsense",
        "06:10-07:00",
        "24:00-24:15",
        "22:00-06:00",
        "01:00-03:00, 02:00-04:00",
        "01:00-02:00, 03:00-04:00, 05:00-06:00, 07:00-08:00",
    ],
)
async def test_eco_schedule_refuses_other_times(
    hass: HomeAssistant, config_entry: MockConfigEntry, fake_hon: FakeHon, value: str
) -> None:
    api = HeaterApi(machMode="2", **REPORTED_SLOTS)
    await setup_heater(hass, config_entry, fake_hon, api)
    with pytest.raises(HomeAssistantError):
        await set_schedule(hass, value)
    assert not api.sent


@pytest.mark.parametrize("state", [{"machMode": "1"}, {"onOffStatus": "0"}])
async def test_eco_schedule_needs_eco_mode(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    fake_hon: FakeHon,
    state: dict[str, str],
) -> None:
    api = HeaterApi(**{"machMode": "2", **REPORTED_SLOTS, **state})
    await setup_heater(hass, config_entry, fake_hon, api)
    with pytest.raises(HomeAssistantError):
        await set_schedule(hass, "01:00-05:00")
    assert not api.sent


async def test_entity_has_what_the_card_draws(
    hass: HomeAssistant, config_entry: MockConfigEntry, fake_hon: FakeHon
) -> None:
    # As an HP250M7-F9 reports them
    api = HeaterApi(
        remainingWaterLevel="10",
        productVolume="250",
        compressorHeatingCurrentStatus="1",
        electricHeatingCurrentStatus="0",
    )
    await setup_heater(hass, config_entry, fake_hon, api)

    attributes = hass.states.get(HEATER).attributes
    assert attributes["hot_water_level"] == 83
    assert attributes["tank_volume"] == 250
    assert attributes["heat_pump_heating"] is True
    assert attributes["electric_heating"] is False


async def test_card_values_a_heater_does_not_report(
    hass: HomeAssistant, config_entry: MockConfigEntry, fake_hon: FakeHon
) -> None:
    await setup_heater(hass, config_entry, fake_hon, HeaterApi())
    attributes = hass.states.get(HEATER).attributes
    assert attributes["hot_water_level"] is None
    assert attributes["tank_volume"] is None


@pytest.mark.parametrize("with_heater", [True, False])
async def test_card_is_loaded_only_with_a_heater(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    fake_hon: FakeHon,
    hass_client_no_auth: Any,
    with_heater: bool,
) -> None:
    hass.config.components.add("frontend")
    with patch("custom_components.hon.dashboard_card.add_extra_js_url") as add_url:
        if with_heater:
            await setup_heater(hass, config_entry, fake_hon, HeaterApi())
        else:
            config_entry.add_to_hass(hass)
            assert await hass.config_entries.async_setup(config_entry.entry_id)
    urls = [args.args[1] for args in add_url.call_args_list]
    assert len(urls) == with_heater

    client = await hass_client_no_auth()
    for url in urls:
        response = await client.get(url)
        assert response.status == 200
        assert "hon-water-heater-card" in await response.text()
