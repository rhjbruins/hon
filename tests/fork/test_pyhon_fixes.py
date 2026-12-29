"""Tests for the pyhon workarounds."""

# pylint: disable=protected-access

from functools import partial
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock, PropertyMock, patch

import pytest
from pyhon.appliance import HonAppliance
from pyhon.attributes import HonAttribute
from pyhon.command_loader import HonCommandLoader
from pyhon.commands import HonCommand
from pyhon.parameter.enum import HonParameterEnum
from pyhon.parameter.fixed import HonParameterFixed
from pyhon.parameter.range import HonParameterRange
from pyhon.rules import HonRuleSet

from custom_components.hon.pyhon_fixes import option_count

# fixedValue rules of an oven's startProgram command with a meat probe,
# as posted in pyhon-revived issue #10
FIXED = {"typology": "fixed", "fixedValue": "0"}
PROBE_RANGE = {
    "typology": "range",
    "defaultValue": "40",
    "minimumValue": "30",
    "maximumValue": "90",
    "incrementValue": "1",
}
OVEN_PROBE_RULES: dict[str, Any] = {
    "probe": {
        "@connectionStatusEmployedProbe1": {
            "0": {
                "@connectionStatusEmployedProbe2": {
                    "0": FIXED,
                    "1": {"typology": "fixed", "fixedValue": "1"},
                    "default": FIXED,
                }
            },
            "1": {"typology": "fixed", "fixedValue": "1"},
        }
    },
    "tempSelEmployedProbe1": {
        "@connectionStatusEmployedProbe1": {"1": PROBE_RANGE, "default": FIXED}
    },
    "tempSelEmployedProbe2": {
        "@connectionStatusEmployedProbe2": {"1": PROBE_RANGE, "default": FIXED}
    },
    "zoneEmployedProbe1": {"@connectionStatusEmployedProbe1": {"0": FIXED}},
    "zoneEmployedProbe2": {"@connectionStatusEmployedProbe2": {"0": FIXED}},
    # A dict without "typology": pyhon 0.19.2 raised AttributeError here
    "tempSel": {"probe": {"0": {"maximumValue": "250"}, "1": {"maximumValue": "200"}}},
}


def make_command(parameters: dict[str, Any] | None = None) -> Any:
    """The parts of HonCommand that HonRuleSet reads."""
    return SimpleNamespace(
        appliance=SimpleNamespace(options={}), parameters=parameters or {}
    )


@pytest.mark.parametrize("value", ["250", 250])
def test_rule_without_typology_is_skipped(value: str | int) -> None:
    # Issue #1 (str) and pyhon-revived issue #24 (int)
    rules = HonRuleSet(
        make_command(), {"tempSel": {"probe": {"0": {"maximumValue": value}}}}
    )
    assert not rules.rules


def test_oven_probe_rules_load() -> None:
    rules = HonRuleSet(make_command(), OVEN_PROBE_RULES)

    params = {r.param_key for values in rules.rules.values() for r in values}
    assert "tempSel" not in params
    assert len(rules.rules["connectionStatusEmployedProbe1"]) == 4
    assert len(rules.rules["connectionStatusEmployedProbe2"]) == 6


def test_rule_does_not_inherit_conditions_of_a_sibling_value() -> None:
    rules = HonRuleSet(make_command(), OVEN_PROBE_RULES)

    conditions = {
        (rule.param_key, rule.trigger_key, rule.trigger_value): rule.extras
        for values in rules.rules.values()
        for rule in values
    }
    # Nested under "probe 1 not connected", so it keeps that condition
    assert conditions[("probe", "connectionStatusEmployedProbe2", "1")] == {
        "connectionStatusEmployedProbe1": "0"
    }
    # A sibling of that branch: pyhon 0.19.2 gave it the same condition
    assert conditions[("probe", "connectionStatusEmployedProbe1", "1")] is None


def make_range(maximum: str, step: str = "1") -> HonParameterRange:
    return HonParameterRange(
        "assistedCookingSession",
        {"minimumValue": "0", "maximumValue": maximum, "incrementValue": step},
        "parameters",
    )


def test_more_options_does_not_list_range_values() -> None:
    small = make_range("10")
    huge = make_range("9999999999")
    # pyhon's own version lists both ranges; for this one that is 10 billion
    # strings. Listing raises here instead of filling the memory.
    with patch.object(
        HonParameterRange,
        "values",
        new_callable=PropertyMock,
        side_effect=AssertionError("range values were listed"),
    ):
        assert HonCommand._more_options(small, huge) is huge
        assert HonCommand._more_options(huge, small) is huge


def test_option_count_matches_listed_values() -> None:
    for maximum, step in (("10", "1"), ("5", "0.5"), ("0", "0"), ("100", "7")):
        parameter = make_range(maximum, step)
        assert option_count(parameter) == len(parameter.values), (maximum, step)

    enum = HonParameterEnum("mode", {"enumValues": ["1", "2", "3"]}, "parameters")
    assert option_count(enum) == 3


@pytest.mark.parametrize(
    ("appliance_type", "limits"), [("OV", (30, 250)), ("AC", (180, 180))]
)
def test_oven_settings_keep_their_limits_after_a_start(
    appliance_type: str, limits: tuple[int, int]
) -> None:
    temperature = HonParameterRange(
        "tempSel",
        {"minimumValue": "30", "maximumValue": "250", "incrementValue": "5"},
        "parameters",
    )
    fixed = HonParameterFixed("tempSel", {"fixedValue": "180"}, "parameters")
    appliance: Any = SimpleNamespace(
        appliance_type=appliance_type,
        commands={
            "startProgram": SimpleNamespace(parameters={"tempSel": fixed}),
            "settings": SimpleNamespace(parameters={"tempSel": temperature}),
        },
    )
    appliance.sync_parameter = partial(HonAppliance.sync_parameter, appliance)

    HonAppliance.sync_command(appliance, "startProgram", "settings")

    assert temperature.value == 180
    assert (temperature.min, temperature.max) == limits


@pytest.mark.parametrize(
    ("connected", "target", "probe"),
    [(1, "65", "1"), (0, "65", "0"), (None, "65", "0"), (1, "0", "0"), (1, "", "0")],
)
async def test_oven_start_uses_a_connected_probe(
    connected: int | None, target: str, probe: str
) -> None:
    probe_id = "0012345678"  # made up
    appliance = MagicMock(
        appliance_type="OV",
        attributes={"parameters": {"idEmployedProbe1": HonAttribute(probe_id)}},
    )
    appliance.get.side_effect = {"connectionStatusEmployedProbe1": connected}.get
    appliance.api.send_command = AsyncMock(return_value=True)
    command = HonCommand(
        "startProgram",
        {
            "parameters": {
                "tempSelEmployedProbe1": {"typology": "fixed", "fixedValue": target},
                "idEmployedProbe1": {"typology": "fixed", "mandatory": 1},
            },
            "ancillaryParameters": {
                "probe": {
                    "typology": "range",
                    "minimumValue": "0",
                    "maximumValue": "1",
                    "incrementValue": "1",
                }
            },
        },
        appliance,
    )

    await command.send()

    params, ancillary = appliance.api.send_command.call_args.args[2:4]
    assert ancillary == {"probe": probe}
    assert params["idEmployedProbe1"] == (probe_id if probe == "1" else "0")


@pytest.mark.parametrize(
    ("appliance_type", "default", "duration"),
    [("OV", "1", 60), ("OV", "90", 90), ("DW", "1", 1)],
)
def test_oven_duration_below_its_range(
    appliance_type: str, default: str, duration: int
) -> None:
    # Like prTime of the oven program low_temp_cooking
    program_time = {
        "typology": "range",
        "mandatory": 1,
        "defaultValue": default,
        "minimumValue": "60",
        "maximumValue": "180",
        "incrementValue": "1",
    }
    appliance: Any = SimpleNamespace(appliance_type=appliance_type)
    command = HonCommand(
        "startProgram", {"parameters": {"prTime": program_time}}, appliance
    )

    assert command.parameters["prTime"].value == duration
    command.reset()
    assert command.parameters["prTime"].value == duration


def load_start_command(
    appliance_type: str, flags: dict[str, str], history: list[str]
) -> Any:
    """Load startProgram from hOn data, the newest history entry first."""
    appliance: Any = SimpleNamespace(appliance_type=appliance_type)
    loader = HonCommandLoader(MagicMock(), appliance)
    loader._api_commands = {
        "startProgram": {
            f"PROGRAMS.{appliance_type}.{name.upper()}": {
                "description": "",
                "protocolType": "MQTT",
                "parameters": {
                    "prCode": {"typology": "fixed", "fixedValue": str(code)}
                },
                "ancillaryParameters": {
                    "remoteVisible": {"typology": "fixed", "fixedValue": flag}
                },
            }
            for code, (name, flag) in enumerate(flags.items(), start=1)
        }
    }
    loader._command_history = [
        {
            "command": {
                "commandName": "startProgram",
                "programName": f"PROGRAMS.{appliance_type}.{name.upper()}",
            }
        }
        for name in history
    ]
    loader._get_commands()
    loader._recover_last_command_states()
    return loader.commands["startProgram"]


@pytest.mark.parametrize(
    ("appliance_type", "visible", "hidden"),
    [("OV", "0", True), ("OV", "1", False), ("WM", "0", False)],
)
def test_oven_programs_not_shown_by_hon_are_hidden(
    appliance_type: str, visible: str, hidden: bool
) -> None:
    unsure = {"defrost": visible, "low_temp_cooking": visible}
    others = {"super_grill": "0", "h20_clean": "0", "conventional": "1"}

    command = load_start_command(
        appliance_type, others | unsure, ["defrost", "super_grill"]
    )
    program = command.parameters["program"]

    assert set(program.values) == set(others if hidden else others | unsure)
    # The last used program is chosen again, but not a hidden one
    assert program.value == ("super_grill" if hidden else "defrost")
    # A program started on the oven keeps its name
    assert "defrost" in program.ids.values()


def test_oven_with_only_hidden_programs_in_its_history() -> None:
    programs = {"iot_recipe_pie": "0", "pizza": "1", "conventional": "1"}

    command = load_start_command("OV", programs | {"defrost": "0"}, ["defrost"])

    # Not the recipe, which the program select can't show
    assert command.parameters["program"].value == "conventional"
