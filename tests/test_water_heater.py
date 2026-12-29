"""Heat pump water heater (hOn type "HW") in a real Home Assistant, with a fake API.

Run with:
    pip install pytest-homeassistant-custom-component pyhOn==0.17.5
    python -m pytest tests -p no:cacheprovider -o asyncio_mode=auto
"""

import copy
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

import pytest
from custom_components import hon
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from pyhon.appliance import HonAppliance
from pytest_homeassistant_custom_component.common import MockConfigEntry

HEATER = "water_heater.boiler_water_heater"

# What an HP250M7-F9 reports, reduced to what the integration reads
STATE = {
    "onOffStatus": "1",
    "machMode": "2",
    "temp": "50",
    "tempSel": "60.0",
    "remainingWaterLevel": "10",
    "boostStatus": "0",
    "compressorHeatingCurrentStatus": "1",
    "electricHeatingCurrentStatus": "0",
    "sterilizationCurrentStatus": "0",
    "energyConsumptionYearCp": "0;0;0;303;381",
    "energyConsumptionYearEc": "0;0;0;12;7",
    "accumulatedHeatYear": "0;0;0;1661;1896",
    "errors": "00",
    "opp2EcoStartTime1": "19:30",
}


def _range(low: str, high: str, default: str) -> dict[str, Any]:
    return {
        "category": "command",
        "typology": "range",
        "mandatory": 0,
        "minimumValue": low,
        "maximumValue": high,
        "defaultValue": default,
        "incrementValue": "1",
    }


def _fixed(value: str) -> dict[str, Any]:
    return {
        "category": "command",
        "typology": "fixed",
        "mandatory": 1,
        "fixedValue": value,
    }


def _command(parameters: dict[str, Any]) -> dict[str, Any]:
    return {"description": "", "protocolType": "MQTT", "parameters": parameters}


COMMANDS = {
    "settings": {
        "setParameters": _command(
            {
                "onOffStatus": _range("0", "1", "0"),
                "tempSel": _range("35", "75", "65"),
                "operationName": _fixed("grSetVacDate"),
                "opp2EcoStartTime1": _fixed(""),
            }
        )
    },
    "startProgram": {
        f"PROGRAMS.HW.{name}": _command(
            {
                "machMode": _fixed(mode),
                "onOffStatus": _fixed("1"),
                "tempSel": _range("35", "75", "65"),
            }
        )
        for name, mode in (("AUTO", "1"), ("ECO", "2"), ("ELEC", "3"), ("VAC", "4"))
    },
}
# The hOn app sends a mode without its program name
HISTORY = [{"command": {"commandName": "startProgram", "parameters": {"machMode": 2}}}]


class FakeApi:
    auth = SimpleNamespace(refresh_token="token")

    def __init__(self, state: dict[str, str]) -> None:
        self.state = {**STATE, **state}
        self.sent: list[tuple[Any, ...]] = []
        self.accept = True

    async def load_commands(self, _: Any) -> dict[str, Any]:
        return copy.deepcopy(COMMANDS)

    async def load_command_history(self, _: Any) -> list[Any]:
        return copy.deepcopy(HISTORY)

    async def load_favourites(self, _: Any) -> list[Any]:
        return []

    async def load_attributes(self, _: Any) -> dict[str, Any]:
        return {
            "shadow": {
                "parameters": {k: {"parNewVal": v} for k, v in self.state.items()}
            }
        }

    async def send_command(
        self, _: Any, name: str, params: Any, ancillary: Any, program: str = ""
    ) -> bool:
        self.sent.append((name, params, program))
        return self.accept


@pytest.fixture(autouse=True)
def _custom_integrations(enable_custom_integrations: None) -> None:
    pass


async def setup(hass: Any, **state: str) -> FakeApi:
    api = FakeApi(state)
    device = HonAppliance(
        api,  # type: ignore[arg-type]
        {
            "applianceTypeName": "HW",
            "applianceModelId": 13664,
            "macAddress": "test",
            "nickName": "Boiler",
            "modelName": "HP250M7-F9",
            "brand": "haier",
        },
    )
    await device.load_commands()
    await device.load_attributes()

    class FakeHon:
        def __init__(self, **_: Any) -> None:
            self.appliances = [device]
            self.api = api

        async def create(self) -> "FakeHon":
            return self

        def subscribe_updates(self, _: Any) -> None:
            pass

    entry = MockConfigEntry(
        domain="hon", unique_id="user", data={"email": "a", "password": "b"}
    )
    entry.add_to_hass(hass)
    with patch.object(hon, "Hon", FakeHon):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    return api


async def call(hass: Any, service: str, **data: Any) -> None:
    await hass.services.async_call(
        "water_heater", service, {"entity_id": HEATER, **data}, blocking=True
    )
    await hass.async_block_till_done()


def start(program: str, mode: str, temperature: str) -> tuple[Any, ...]:
    return (
        "startProgram",
        {"machMode": mode, "onOffStatus": "1", "tempSel": temperature},
        f"PROGRAMS.HW.{program}",
    )


async def test_state(hass: Any) -> None:
    await setup(hass)
    state = hass.states.get(HEATER)
    assert state.state == "eco"
    assert state.attributes["current_temperature"] == 50
    assert state.attributes["temperature"] == 60
    assert (state.attributes["min_temp"], state.attributes["max_temp"]) == (35, 75)
    assert state.attributes["operation_list"] == ["off", "auto", "eco", "electric"]


@pytest.mark.parametrize(
    ("reported", "expected"),
    [
        ({"onOffStatus": "0"}, "off"),
        ({"machMode": "1"}, "auto"),
        ({"machMode": "3"}, "electric"),
        ({"machMode": "4"}, "vacation"),
        ({"machMode": "9"}, "unknown"),
    ],
)
async def test_modes(hass: Any, reported: dict[str, str], expected: str) -> None:
    await setup(hass, **reported)
    assert hass.states.get(HEATER).state == expected


async def test_set_temperature_keeps_mode(hass: Any) -> None:
    api = await setup(hass)
    await call(hass, "set_temperature", temperature=55)
    assert api.sent == [start("ECO", "2", "55")]
    assert hass.states.get(HEATER).attributes["temperature"] == 55


async def test_set_mode_keeps_temperature(hass: Any) -> None:
    api = await setup(hass, tempSel="52.8")
    await call(hass, "set_operation_mode", operation_mode="auto")
    await call(hass, "set_operation_mode", operation_mode="electric")
    # Mode 1 for auto, although the last command left mode 2 in that program
    assert api.sent == [start("AUTO", "1", "53"), start("ELEC", "3", "53")]
    assert hass.states.get(HEATER).state == "electric"


async def test_off_sends_only_the_power_setting(hass: Any) -> None:
    api = await setup(hass)
    await call(hass, "turn_off")
    assert api.sent == [("setParameters", {"onOffStatus": "0"}, "")]
    assert hass.states.get(HEATER).state == "off"
    await call(hass, "turn_on")
    assert api.sent[1:] == [start("ECO", "2", "60")]
    assert hass.states.get(HEATER).state == "eco"


@pytest.mark.parametrize("reported", [{"onOffStatus": "0"}, {"machMode": "4"}])
async def test_temperature_refused(hass: Any, reported: dict[str, str]) -> None:
    api = await setup(hass, **reported)
    with pytest.raises(HomeAssistantError):
        await call(hass, "set_temperature", temperature=55)
    assert not api.sent


@pytest.mark.parametrize("service", ["turn_off", "turn_on"])
async def test_rejected_command_raises(hass: Any, service: str) -> None:
    api = await setup(hass)
    api.accept = False
    with pytest.raises(HomeAssistantError):
        await call(hass, service)


async def test_sensors(hass: Any) -> None:
    await setup(hass)
    registry = er.async_get(hass)

    def value(platform: str, key: str) -> str:
        entity_id = registry.async_get_entity_id(platform, "hon", f"test{key}")
        return hass.states.get(entity_id).state

    assert value("sensor", "temp") == "50"
    assert value("sensor", "remainingWaterLevel") == "83"
    assert value("sensor", "energyConsumptionYearCp") == "381"
    assert value("sensor", "energyConsumptionYearEc") == "7"
    assert value("sensor", "accumulatedHeatYear") == "1896"
    prefix = "attributes.parameters."
    assert value("binary_sensor", f"{prefix}compressorHeatingCurrentStatus") == "on"
    assert value("binary_sensor", f"{prefix}electricHeatingCurrentStatus") == "off"
    assert value("binary_sensor", "boostStatus") == "off"
