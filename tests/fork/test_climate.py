"""Tests for hOn climate entities."""

from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from homeassistant.components.climate.const import ClimateEntityFeature
from homeassistant.core import HomeAssistant, State
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import entity_registry as er
from homeassistant.util.unit_system import US_CUSTOMARY_SYSTEM
from pyhon.parameter.enum import HonParameterEnum
from pyhon.parameter.range import HonParameterRange
from pytest_homeassistant.common import MockConfigEntry

from custom_components.hon.climate import HonACClimateEntity, HonClimateEntity
from custom_components.hon.const import DOMAIN

from .conftest import FakeAppliance, FakeHon

# Renamed with a native_ prefix in Home Assistant 2026.11; the old names
# stop working in 2027.11
DEPRECATED = {
    "current_temperature",
    "target_temperature",
    "target_temperature_high",
    "target_temperature_low",
    "temperature_unit",
}


def temperature_range(key: str, minimum: str, maximum: str) -> HonParameterRange:
    return HonParameterRange(
        key,
        {"minimumValue": minimum, "maximumValue": maximum, "incrementValue": "1"},
        "parameters",
    )


def choice(key: str, values: list[str]) -> HonParameterEnum:
    return HonParameterEnum(key, {"enumValues": values}, "parameters")


def make_fridge() -> FakeAppliance:
    fridge = FakeAppliance(
        "REF", {"tempSelZ1": 4, "tempZ1": 5, "settings": {"tempSelZ1": 4}}
    )
    fridge.settings["settings.tempSelZ1"] = temperature_range("tempSelZ1", "2", "8")
    fridge.available_settings.append("settings.tempSelZ1")
    fridge.commands["startProgram"] = SimpleNamespace(categories={})
    fridge.commands["settings"] = MagicMock(send=AsyncMock())
    return fridge


def make_air_conditioner() -> FakeAppliance:
    air_conditioner = FakeAppliance(
        "AC",
        {
            "tempSel": 22,
            "tempIndoor": 24.5,
            "onOffStatus": 1,
            "machMode": 1,
            "windSpeed": 3,
            "windDirectionHorizontal": 0,
            "windDirectionVertical": 5,
        },
    )
    air_conditioner.settings["settings.tempSel"] = temperature_range(
        "tempSel", "16", "30"
    )
    air_conditioner.settings["settings.machMode"] = choice("machMode", ["0", "1"])
    air_conditioner.settings["startProgram.program"] = choice(
        "program", ["iot_auto", "iot_cool"]
    )
    air_conditioner.settings["settings.windSpeed"] = choice(
        "windSpeed", ["1", "2", "3"]
    )
    air_conditioner.commands["settings"] = MagicMock(send=AsyncMock())
    return air_conditioner


async def set_up(
    hass: HomeAssistant, config_entry: MockConfigEntry, unique_id: str
) -> State:
    config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    entity_id = er.async_get(hass).async_get_entity_id("climate", DOMAIN, unique_id)
    assert entity_id is not None
    state = hass.states.get(entity_id)
    assert state is not None
    return state


@pytest.mark.parametrize("entity_class", [HonACClimateEntity, HonClimateEntity])
def test_no_deprecated_temperature_names(entity_class: type) -> None:
    names = DEPRECATED | {f"_attr_{name}" for name in DEPRECATED}
    for klass in entity_class.__mro__:
        if klass.__module__.startswith("custom_components."):
            assert names.isdisjoint(vars(klass)), klass


async def test_fridge_temperatures(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    fake_hon: FakeHon,
    appliances: list[FakeAppliance],
    caplog: pytest.LogCaptureFixture,
) -> None:
    appliances.append(make_fridge())
    state = await set_up(hass, config_entry, "ref_testsettings.tempSelZ1")

    assert state.state == "cool"
    assert state.attributes["temperature"] == 4
    assert state.attributes["current_temperature"] == 5
    assert state.attributes["temperature_unit"] == "°C"
    assert state.attributes["min_temp"] == 2
    assert state.attributes["max_temp"] == 8
    assert "deprecated" not in caplog.text


async def test_fridge_zone_without_reading_is_unknown(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    fake_hon: FakeHon,
    appliances: list[FakeAppliance],
) -> None:
    fridge = make_fridge()
    fridge.data["tempZ1"] = -38
    appliances.append(fridge)
    state = await set_up(hass, config_entry, "ref_testsettings.tempSelZ1")

    assert state.attributes["temperature"] == 4
    assert state.attributes["current_temperature"] is None


async def test_fridge_temperatures_in_fahrenheit(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    fake_hon: FakeHon,
    appliances: list[FakeAppliance],
) -> None:
    # The fridge reports Celsius; Home Assistant converts to the user's units
    hass.config.units = US_CUSTOMARY_SYSTEM
    appliances.append(make_fridge())
    state = await set_up(hass, config_entry, "ref_testsettings.tempSelZ1")

    assert state.attributes["temperature"] == 39
    assert state.attributes["current_temperature"] == 41
    assert state.attributes["temperature_unit"] == "°F"


async def test_air_conditioner_temperatures(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    fake_hon: FakeHon,
    appliances: list[FakeAppliance],
    caplog: pytest.LogCaptureFixture,
) -> None:
    air_conditioner = make_air_conditioner()
    appliances.append(air_conditioner)
    state = await set_up(hass, config_entry, "ac_testsettings")

    assert state.state == "cool"
    assert state.attributes["temperature"] == 22
    assert state.attributes["current_temperature"] == 24.5
    assert state.attributes["temperature_unit"] == "°C"

    await hass.services.async_call(
        "climate",
        "set_temperature",
        {"entity_id": state.entity_id, "temperature": 21},
        blocking=True,
    )
    assert air_conditioner.settings["settings.tempSel"].value == 21
    air_conditioner.commands["settings"].send.assert_awaited_once()
    assert "deprecated" not in caplog.text


OVEN = "ov_testsettings.tempSel"


class FakeOven(FakeAppliance):  # pylint: disable=too-few-public-methods
    """Oven with two programs, each with its own command as in pyhon."""

    def __init__(self, data: dict[str, Any]) -> None:
        super().__init__("OV", {"settings": {"tempSel": 200}, **data})
        program = choice("program", ["conventional", "convection_fan"])
        self.settings["startProgram.program"] = program
        self.settings["startProgram.tempSel"] = temperature_range("tempSel", "50", "90")
        self.settings["settings.tempSel"] = temperature_range("tempSel", "30", "250")
        self.available_settings.append("settings.tempSel")
        category = SimpleNamespace(parameters={"program": program})
        self.commands["startProgram"] = MagicMock(
            send=AsyncMock(),
            categories=dict.fromkeys(program.values, category),
        )
        self.commands["stopProgram"] = MagicMock(send=AsyncMock())
        self.commands["settings"] = MagicMock(send_specific=AsyncMock())

    def get(self, item: str, default: Any = None) -> Any:
        if item.startswith("startProgram."):
            return self.settings[item].value
        return super().get(item, default)


async def update(hass: HomeAssistant, fake_hon: FakeHon) -> State:
    assert fake_hon.notify is not None
    fake_hon.notify(None)
    await hass.async_block_till_done()
    entity_id = er.async_get(hass).async_get_entity_id("climate", DOMAIN, OVEN)
    assert entity_id is not None
    state = hass.states.get(entity_id)
    assert state is not None
    return state


async def call(hass: HomeAssistant, service: str, **data: Any) -> State:
    entity_id = er.async_get(hass).async_get_entity_id("climate", DOMAIN, OVEN)
    assert entity_id is not None
    await hass.services.async_call(
        "climate", service, {"entity_id": entity_id, **data}, blocking=True
    )
    await hass.async_block_till_done()
    state = hass.states.get(entity_id)
    assert state is not None
    return state


@pytest.mark.parametrize("on_off", [0, 1])
async def test_oven_program_waits_for_the_start(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    fake_hon: FakeHon,
    appliances: list[FakeAppliance],
    on_off: int,
) -> None:
    oven = FakeOven({"onOffStatus": on_off, "prCode": 0, "remainingTimeMM": 0})
    appliances.append(oven)
    await set_up(hass, config_entry, OVEN)

    state = await call(hass, "set_preset_mode", preset_mode="convection_fan")
    assert state.attributes["preset_mode"] == "convection_fan"
    assert (state.attributes["min_temp"], state.attributes["max_temp"]) == (50, 90)
    state = await call(hass, "set_temperature", temperature=80)
    assert state.attributes["temperature"] == 80
    assert oven.settings["startProgram.tempSel"].value == 80
    oven.commands["startProgram"].send.assert_not_awaited()
    oven.commands["settings"].send_specific.assert_not_awaited()

    await call(hass, "set_hvac_mode", hvac_mode="heat")
    oven.commands["startProgram"].send.assert_awaited_once_with()


async def test_cooking_oven_takes_a_new_temperature(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    fake_hon: FakeHon,
    appliances: list[FakeAppliance],
) -> None:
    oven = FakeOven({"onOffStatus": 1, "prCode": 5, "programName": "conventional"})
    appliances.append(oven)
    state = await set_up(hass, config_entry, OVEN)
    assert state.attributes["preset_mode"] == "conventional"
    assert state.attributes["temperature"] == 200

    await call(hass, "set_temperature", temperature=210)
    assert oven.settings["settings.tempSel"].value == 210
    oven.commands["settings"].send_specific.assert_awaited_once_with(["tempSel"])


@pytest.mark.parametrize("cooking", [False, True])
async def test_grill_level_is_not_shown_in_degrees(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    fake_hon: FakeHon,
    appliances: list[FakeAppliance],
    cooking: bool,
) -> None:
    oven = FakeOven({"onOffStatus": int(cooking), "prCode": 5})
    appliances.append(oven)
    state = await set_up(hass, config_entry, OVEN)
    dial = ClimateEntityFeature.TARGET_TEMPERATURE
    assert state.attributes["supported_features"] & dial
    before = dict(state.attributes)

    level = temperature_range("tempSel", "1", "5")
    degrees = oven.settings["startProgram.tempSel"]
    grill = {"tempSel": level, "prCode": SimpleNamespace(value="55")}
    programs = oven.commands["startProgram"].categories
    programs["super_grill"] = SimpleNamespace(parameters=grill)
    if cooking:
        oven.data["prCode"] = 55
    else:
        oven.settings["startProgram.tempSel"] = level
    state = await update(hass, fake_hon)
    assert not state.attributes["supported_features"] & dial
    assert "temperature" not in state.attributes
    assert (state.attributes["min_temp"], state.attributes["max_temp"]) == (30, 250)
    with pytest.raises(ServiceValidationError):
        await call(hass, "set_temperature", temperature=3)

    oven.data["prCode"] = 5
    oven.settings["startProgram.tempSel"] = degrees
    state = await update(hass, fake_hon)
    assert dict(state.attributes) == before


@pytest.mark.parametrize(
    ("data", "action"),
    [
        ({"onOffStatus": 0}, "off"),
        ({"onOffStatus": 1, "prCode": 0, "remainingTimeMM": 0}, "idle"),
        ({"onOffStatus": 1, "prCode": 5, "preheatStatus": 2}, "preheating"),
        ({"onOffStatus": 1, "prCode": 5, "preheatStatus": 0}, "heating"),
    ],
)
async def test_oven_shows_what_it_does(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    fake_hon: FakeHon,
    appliances: list[FakeAppliance],
    data: dict[str, int],
    action: str,
) -> None:
    appliances.append(FakeOven({"programName": "conventional", **data}))
    state = await set_up(hass, config_entry, OVEN)
    assert state.attributes["hvac_action"] == action
