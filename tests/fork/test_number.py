"""Tests for the fork's hOn number entities."""

from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import entity_registry as er
from pyhon.parameter.range import HonParameterRange
from pytest_homeassistant.common import MockConfigEntry

from custom_components.hon.const import DOMAIN

from .conftest import FakeAppliance, FakeHon

DURATION = "startProgram.prTime"
TEMPERATURE = "startProgram.tempSel"
PROBE = "settings.tempSelEmployedProbe1"
OFF = {"onOffStatus": 0, "prCode": 0, "prTime": 0, "remainingTimeMM": 0}
GRILL = 55  # prCode
COOKING = {"onOffStatus": 1, "prCode": 6, "prTime": 15, "tempSel": 50}


def number_range(name: str, low: int, high: int, step: int) -> HonParameterRange:
    limits = {
        "minimumValue": str(low),
        "maximumValue": str(high),
        "incrementValue": str(step),
    }
    return HonParameterRange(name, limits, "parameters")


class OvenNumbers:
    """An oven whose numbers are read and set through Home Assistant."""

    def __init__(self, hass: HomeAssistant, hon: FakeHon, oven: FakeAppliance) -> None:
        self.hass = hass
        self.hon = hon
        self.oven = oven
        self.send = AsyncMock(side_effect=self._send)
        oven.commands["settings"] = MagicMock(send_specific=self.send)
        for command in ("startProgram", "settings"):
            for name, low, high, step in (
                ("prTime", 1, 240, 1),
                ("tempSel", 50, 280, 5),
                ("tempSelEmployedProbe1", 30, 90, 1),
            ):
                setting = number_range(name, low, high, step)
                oven.settings[f"{command}.{name}"] = setting
                oven.available_settings.append(f"{command}.{name}")
        programs = {
            6: number_range("tempSel", 50, 280, 5),
            GRILL: number_range("tempSel", 1, 5, 1),
        }
        oven.commands["startProgram"] = SimpleNamespace(
            categories={
                code: SimpleNamespace(
                    parameters={
                        "prCode": SimpleNamespace(value=str(code)),
                        "tempSel": temperature,
                    }
                )
                for code, temperature in programs.items()
            }
        )

    async def _send(self, names: list[str]) -> None:
        # As pyhon does: the sent value shows before the oven confirms it
        for name in names:
            self.oven.data[name] = self.oven.settings[f"settings.{name}"].value

    async def report(self, **data: Any) -> None:
        self.oven.data.update(data)
        assert self.hon.notify is not None
        self.hon.notify(None)
        await self.hass.async_block_till_done()

    def entity_id(self, key: str) -> str:
        registry = er.async_get(self.hass)
        entity_id = registry.async_get_entity_id("number", DOMAIN, f"ov_test{key}")
        assert entity_id is not None
        return entity_id

    def state(self, key: str) -> str:
        state = self.hass.states.get(self.entity_id(key))
        assert state is not None
        return state.state

    def unit(self, key: str) -> str | None:
        state = self.hass.states.get(self.entity_id(key))
        assert state is not None
        return state.attributes.get("unit_of_measurement")

    def limits(self, key: str) -> tuple[float, float]:
        state = self.hass.states.get(self.entity_id(key))
        assert state is not None
        return state.attributes["min"], state.attributes["max"]

    async def set(self, key: str, value: float) -> None:
        data = {"entity_id": self.entity_id(key), "value": value}
        await self.hass.services.async_call("number", "set_value", data, blocking=True)
        await self.hass.async_block_till_done()


@pytest.fixture(name="numbers")
async def numbers_fixture(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    fake_hon: FakeHon,
    appliances: list[FakeAppliance],
) -> OvenNumbers:
    oven = FakeAppliance("OV", dict(OFF))
    appliances.append(oven)
    numbers = OvenNumbers(hass, fake_hon, oven)
    config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    return numbers


async def test_oven_number_sets_the_next_start(numbers: OvenNumbers) -> None:
    await numbers.set(TEMPERATURE, 180)
    await numbers.set(DURATION, 15)
    assert (numbers.state(TEMPERATURE), numbers.state(DURATION)) == ("180.0", "15.0")
    assert numbers.oven.settings[TEMPERATURE].value == 180
    assert numbers.oven.settings[DURATION].value == 15
    numbers.send.assert_not_awaited()


async def test_oven_number_changes_the_running_program(numbers: OvenNumbers) -> None:
    await numbers.set(TEMPERATURE, 200)
    await numbers.report(**COOKING)
    assert numbers.state(TEMPERATURE) == "50.0"

    await numbers.set(TEMPERATURE, 180)
    numbers.send.assert_awaited_once_with(["tempSel"])
    assert numbers.oven.settings["settings.tempSel"].value == 180
    assert numbers.state(TEMPERATURE) == "180.0"
    # The next start keeps its own temperature
    await numbers.report(**OFF)
    assert numbers.state(TEMPERATURE) == "200.0"


async def test_grill_level_is_not_a_temperature(numbers: OvenNumbers) -> None:
    assert numbers.unit(TEMPERATURE) == "°C"
    grill = numbers.oven.commands["startProgram"].categories[GRILL]
    numbers.oven.settings[TEMPERATURE] = grill.parameters["tempSel"]
    await numbers.report()
    assert numbers.limits(TEMPERATURE) == (1, 5)
    assert numbers.unit(TEMPERATURE) is None
    await numbers.set(TEMPERATURE, 3)
    assert grill.parameters["tempSel"].value == 3

    # The running program decides, not the reported or the chosen value
    await numbers.report(**{**COOKING, "prCode": GRILL, "tempSel": 180})
    assert numbers.state(TEMPERATURE) == "unavailable"
    assert numbers.state(DURATION) == "15.0"
    await numbers.report(prCode=6)
    assert (numbers.state(TEMPERATURE), numbers.unit(TEMPERATURE)) == ("180.0", "°C")


async def test_duration_includes_the_minutes_already_cooked(
    numbers: OvenNumbers,
) -> None:
    sent = numbers.oven.settings["settings.prTime"]
    await numbers.report(**COOKING, remainingTimeMM=15)
    await numbers.report(remainingTimeMM=12)
    assert numbers.state(DURATION) == "15.0"
    assert numbers.limits(DURATION) == (4, 243)

    # 3 of 20 minutes are done; the oven counts the new time from now
    await numbers.set(DURATION, 20)
    numbers.send.assert_awaited_once_with(["prTime"])
    assert sent.value == 17
    assert numbers.state(DURATION) == "20.0"

    # Again before the oven has reported the new time left
    await numbers.set(DURATION, 21)
    assert sent.value == 18
    await numbers.report(remainingTimeMM=18)
    await numbers.report(remainingTimeMM=11)
    assert numbers.state(DURATION) == "21.0"
    await numbers.set(DURATION, 16)
    assert sent.value == 6
    with pytest.raises(ServiceValidationError):
        await numbers.set(DURATION, 10)

    await numbers.report(**OFF)
    await numbers.report(**COOKING, remainingTimeMM=15)
    assert numbers.state(DURATION) == "15.0"


async def test_duration_right_after_a_start(numbers: OvenNumbers) -> None:
    # The oven still reports the 0 minutes left from before the start
    await numbers.report(**COOKING)
    await numbers.set(DURATION, 20)
    assert numbers.oven.settings["settings.prTime"].value == 20


async def test_duration_survives_a_lost_connection(numbers: OvenNumbers) -> None:
    await numbers.report(**COOKING, remainingTimeMM=12)
    await numbers.set(DURATION, 20)
    numbers.oven.connection = False
    await numbers.report(onOffStatus=0, remainingTimeMM=0)
    assert numbers.state(DURATION) == "1.0"  # the next start
    numbers.oven.connection = True
    await numbers.report(onOffStatus=1, remainingTimeMM=10)
    assert numbers.state(DURATION) == "20.0"
    assert numbers.limits(DURATION) == (11, 250)


async def test_failed_change_keeps_the_count(numbers: OvenNumbers) -> None:
    await numbers.report(**COOKING, remainingTimeMM=12)
    numbers.send.side_effect = RuntimeError
    with pytest.raises(RuntimeError):
        await numbers.set(DURATION, 20)
    await numbers.report(remainingTimeMM=11)
    assert numbers.state(DURATION) == "15.0"


async def test_running_program_needs_remote_control(numbers: OvenNumbers) -> None:
    await numbers.report(remoteCtrValid=0)
    assert numbers.state(DURATION) == "1.0"
    await numbers.report(**COOKING)
    assert numbers.state(DURATION) == "unavailable"


async def test_probe_target_needs_a_connected_probe(numbers: OvenNumbers) -> None:
    assert numbers.state(PROBE) == "30.0"  # this oven doesn't report the connection
    await numbers.report(connectionStatusEmployedProbe1=0)
    assert numbers.state(PROBE) == "unavailable"
    await numbers.report(connectionStatusEmployedProbe1=1)
    await numbers.set(PROBE, 65)
    # A start would overwrite a target sent before it, so it goes with the start
    assert numbers.oven.settings["startProgram.tempSelEmployedProbe1"].value == 65
    numbers.send.assert_not_awaited()
    await numbers.report(**COOKING, tempSelEmployedProbe1=65)
    await numbers.set(PROBE, 70)
    numbers.send.assert_awaited_once_with(["tempSelEmployedProbe1"])
    assert numbers.state(PROBE) == "70.0"


async def test_running_duration_of_test_versions_is_removed(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    fake_hon: FakeHon,
) -> None:
    config_entry.add_to_hass(hass)
    registry = er.async_get(hass)
    old = registry.async_get_or_create(
        "number", DOMAIN, "ov_testsettings.prTime", config_entry=config_entry
    )
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    assert registry.async_get(old.entity_id) is None
