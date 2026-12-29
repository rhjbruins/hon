"""Workarounds for bugs in the pinned pyhon-revived release (0.22.0).

Re-check each one when bumping pyhon-revived.
"""

# The fixes replace private pyhon methods
# pylint: disable=protected-access

from typing import Any

from pyhon.appliance import HonAppliance
from pyhon.command_loader import HonCommandLoader
from pyhon.commands import HonCommand
from pyhon.helper import str_to_float
from pyhon.parameter.fixed import HonParameterFixed
from pyhon.parameter.program import HonParameterProgram
from pyhon.parameter.range import HonParameterRange
from pyhon.rules import HonRuleSet
from pyhon.typedefs import Parameter


def option_count(parameter: Parameter) -> int:
    """Return how many values a parameter allows, without listing them."""
    if isinstance(parameter, HonParameterRange):
        if parameter.max < parameter.min:
            return 0
        return int((parameter.max - parameter.min) // parameter.step) + 1
    return len(parameter.values)


_pyhon_create_parameters = HonCommand._create_parameters


def _create_parameters(
    self: HonCommand, data: dict[str, Any], name: str, parameter: str
) -> None:
    # hOn can give the oven program low_temp_cooking a default duration of 1
    # minute, below its range. pyhon refused the 1, so the program never started.
    # Such a duration now begins at the shortest one. Other defaults below their
    # range have a meaning, for example "no delay" on dishwashers.
    if (
        name == "prTime"
        and self.appliance.appliance_type == "OV"
        and data.get("typology") == "range"
        and "defaultValue" in data
        and str_to_float(data["defaultValue"])
        < str_to_float(data.get("minimumValue", 0))
    ):
        data = {**data, "defaultValue": data["minimumValue"]}
    _pyhon_create_parameters(self, data, name, parameter)


def _more_options(first: Parameter, second: Parameter) -> Parameter:
    # Same choice as pyhon's HonCommand._more_options, which builds the value
    # list of both parameters only to compare their lengths. Ovens report
    # assistedCookingSession as a range from 0 to 9999999999, so "Show Device
    # Info" filled the memory until the system killed Home Assistant.
    if isinstance(first, HonParameterFixed) and not isinstance(
        second, HonParameterFixed
    ):
        return second
    if option_count(second) > option_count(first):
        return second
    return first


def _parse_conditions(
    self: HonRuleSet,
    param_key: str,
    trigger_key: str,
    trigger_data: Any,
    extra: dict[str, str] | None = None,
) -> None:
    # pyhon's HonRuleSet._parse_conditions with two fixes.
    #
    # 1. Some rules hold a dict without "typology", for example ovens with a
    #    probe send tempSel -> {"probe": {"0": {"maximumValue": "250"}}}. pyhon
    #    treated {"maximumValue": "250"} as another condition and called
    #    .items() on "250", which stopped the whole setup (issue #1). Such
    #    values are skipped, as pyhon-revived does since 0.19.3.
    # 2. pyhon shared one `extra` dict between all values of a trigger, so a
    #    rule could carry the conditions of a sibling value. On ovens with a
    #    probe, "probe connected = 1, so set probe = 1" carried "probe
    #    connected = 0" and never applied. Each nested value now gets its own
    #    copy of the conditions.
    if not isinstance(trigger_data, dict):
        return
    trigger_key = trigger_key.replace("@", "")
    trigger_key = self._command.appliance.options.get(trigger_key, trigger_key)
    for multi_trigger_value, param_data in trigger_data.items():
        for trigger_value in multi_trigger_value.split("|"):
            if isinstance(param_data, dict) and "typology" in param_data:
                self._create_rule(
                    param_key, trigger_key, trigger_value, param_data, extra
                )
            elif isinstance(param_data, dict):
                nested = {**(extra or {}), trigger_key: trigger_value}
                for extra_key, extra_data in param_data.items():
                    self._parse_conditions(param_key, extra_key, extra_data, nested)
            else:
                fixed = {"typology": "fixed", "fixedValue": param_data}
                self._create_rule(param_key, trigger_key, trigger_value, fixed, extra)


_pyhon_sync_command = HonAppliance.sync_command


def _sync_command(self: HonAppliance, *args: Any, **kwargs: Any) -> None:
    # pyhon gives the settings the limits of the program: one value when the
    # program fixes it, as most oven programs do with the temperature. An oven
    # takes changes while it cooks, so its settings keep their own limits. An
    # air conditioner needs the limits of the program (_limit_settings).
    try:
        _pyhon_sync_command(self, *args, **kwargs)
    finally:
        if self.appliance_type == "OV" and (command := self.commands.get("settings")):
            for parameter in command.parameters.values():
                if isinstance(parameter, HonParameterRange):
                    parameter.reset_allowed_values()


_pyhon_send = HonCommand.send


async def _send(self: HonCommand, only_mandatory: bool = False) -> bool:
    # The start tells an oven whether to cook with the meat probe, and which one.
    # pyhon sends the defaults, so every start said "no probe".
    if (
        self.name == "startProgram"
        and self.appliance.appliance_type == "OV"
        and isinstance(probe := self.parameters.get("probe"), HonParameterRange)
    ):
        target = self.parameters.get("tempSelEmployedProbe1")
        use_probe = (
            self.appliance.get("connectionStatusEmployedProbe1") == 1
            and target is not None
            # 0 or empty: the program cooks without the probe
            and float(target.value or 0) > 0
        )
        probe.value = int(use_probe)
        if probe_id := self.parameters.get("idEmployedProbe1"):
            # str(), because .value turns an ID made of digits into a number
            reported = self.appliance.attributes["parameters"].get("idEmployedProbe1")
            probe_id.value = str(reported or "0") if use_probe else "0"
    return await _pyhon_send(self, only_mandatory)


def _hidden_programs(
    appliance: HonAppliance, programs: dict[str, HonCommand]
) -> set[str]:
    # hOn lists these two for ovens that don't have them, and then they never start.
    # It marks them remoteVisible 0. That alone isn't enough to hide a program,
    # because H2O Clean and Super Grill have it too.
    if appliance.appliance_type != "OV":
        return set()
    return {
        name
        for name in ("defrost", "low_temp_cooking")
        if (program := programs.get(name))
        and (visible := program.parameters.get("remoteVisible"))
        and str(visible.value) == "0"
    }


_pyhon_program_values: Any = vars(HonParameterProgram)["values"]


def _program_values(self: HonParameterProgram) -> list[str]:
    hidden = _hidden_programs(self._command.appliance, self._programs)
    return [v for v in _pyhon_program_values.fget(self) if v not in hidden]


_pyhon_recover_last_command_states = HonCommandLoader._recover_last_command_states


def _recover_last_command_states(self: HonCommandLoader) -> None:
    # pyhon chooses the last used program again, even a hidden one. Without one it
    # takes the first in hOn's list, a recipe that the program select can't show.
    start = self.commands.get("startProgram")
    if (
        start
        and (hidden := _hidden_programs(self.appliance, start.categories))
        and (selectable := start.parameters["program"].values)
    ):
        self._commands["startProgram"] = start.categories[str(selectable[0])]
        self._command_history = [
            entry
            for entry in self._command_history
            if self._clean_name(entry.get("command", {}).get("programName") or "")
            not in hidden
        ]
    _pyhon_recover_last_command_states(self)


def apply() -> None:
    """Install the workarounds."""
    setattr(
        HonParameterProgram, "values", _pyhon_program_values.getter(_program_values)
    )
    setattr(
        HonCommandLoader, "_recover_last_command_states", _recover_last_command_states
    )
    setattr(HonCommand, "_create_parameters", _create_parameters)
    setattr(HonCommand, "_more_options", staticmethod(_more_options))
    setattr(HonRuleSet, "_parse_conditions", _parse_conditions)
    setattr(HonAppliance, "sync_command", _sync_command)
    setattr(HonCommand, "send", _send)
