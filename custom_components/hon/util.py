import logging
from contextlib import suppress

from homeassistant.exceptions import HomeAssistantError
from pyhon.appliance import HonAppliance
from pyhon.exceptions import ApiError
from pyhon.parameter.range import HonParameterRange
from pyhon.typedefs import Parameter

from .const import HW_MACH_MODE
from .typedefs import HonEntityDescription, HonOptionEntityDescription, T

_LOGGER = logging.getLogger(__name__)


def unique_entities(
    base_entities: tuple[T, ...],
    new_entities: tuple[T, ...],
) -> tuple[T, ...]:
    result = list(base_entities)
    existing_entities = [entity.key for entity in base_entities]
    entity: HonEntityDescription
    for entity in new_entities:
        if entity.key not in existing_entities:
            result.append(entity)
    return tuple(result)


def get_readable(
    description: HonOptionEntityDescription, value: float | str
) -> float | str:
    if description.option_list is not None:
        with suppress(ValueError):
            return description.option_list.get(int(value), value)
    return value


def oven_runs_program(device: HonAppliance) -> bool:
    """Tell a cooking oven from one that is only out of standby."""
    return device.get("onOffStatus") == 1 and not (
        device.get("prCode") == 0 and device.get("remainingTimeMM") == 0
    )


def _is_grill_level(setting: Parameter | None) -> bool:
    return isinstance(setting, HonParameterRange) and setting.max <= 5


def oven_grills_by_level(device: HonAppliance) -> bool:
    """Tell whether the temperature of the program is a grill level, 1 to 5.

    This is the running program, or the one chosen for the next start.
    """
    if not oven_runs_program(device):
        return _is_grill_level(device.settings.get("startProgram.tempSel"))
    # By prCode, because programName is late after a start from Home Assistant
    return any(
        _is_grill_level(program.parameters.get("tempSel"))
        for program in device.commands["startProgram"].categories.values()
        if (code := program.parameters.get("prCode"))
        and float(code.value) == device.get("prCode")
    )


async def start_heat_pump_water_heater(
    device: HonAppliance, mode: str | None = None, temperature: float | None = None
) -> None:
    """Send a heat pump water heater a mode and a target temperature.

    What isn't given is sent as the heater reports it, because a start always
    carries both and switches the heater on. Never by the settings command: it
    also carries the eco schedule, the silent times and the holiday dates, and
    pyhon would send them empty.
    """
    if mode is None:
        with suppress(TypeError, ValueError):
            mode = HW_MACH_MODE.get(int(device.get("machMode")))
    if temperature is None:
        with suppress(TypeError, ValueError):
            temperature = float(device.get("tempSel"))
    start = device.commands["startProgram"]
    if mode not in start.categories or temperature is None:
        raise HomeAssistantError(
            f"{device.nick_name} reports no known mode or target temperature"
        )
    start.category = mode
    # The program of that mode: each one has a target temperature of its own
    program = device.commands["startProgram"]
    # The app sends a mode without its program name, and pyhon restores that mode
    # into the first program: "auto" would then start "eco"
    for key in ("machMode", "onOffStatus"):
        program.parameters[key].reset()
    if isinstance(target := program.parameters.get("tempSel"), HonParameterRange):
        # The heater reports tenths, for example 46.1
        steps = round((temperature - target.min) / target.step)
        target.value = min(
            max(target.min + steps * target.step, target.min), target.max
        )
    try:
        await program.send()
    except ApiError as error:
        raise HomeAssistantError("hOn didn't accept the command") from error


async def switch_heat_pump_water_heater(device: HonAppliance, turn_on: bool) -> None:
    """Switch a heat pump water heater on in the mode it was in, or off.

    There is no stop program, so off sends the power setting on its own, the way the
    hOn app does it.
    """
    if turn_on:
        # Vacation mode needs dates, so it can't be started again
        vacation = device.get("machMode") == 4
        await start_heat_pump_water_heater(device, "auto" if vacation else None)
        return
    await set_heat_pump_water_heater(device, {"onOffStatus": "0"})


async def set_heat_pump_water_heater(
    device: HonAppliance, values: dict[str, str]
) -> None:
    """Change only these settings, the way the hOn app does it."""
    settings = device.commands.get("settings")
    if settings is None or not values.keys() <= settings.parameters.keys():
        raise HomeAssistantError("The water heater doesn't offer this setting")
    if not await settings.api.send_command(device, "setParameters", values, {}):
        raise HomeAssistantError("hOn didn't accept the command")
    # Shown until the heater reports its settings again
    reported = device.attributes.get("parameters", {})
    for key, value in values.items():
        if key in reported:
            reported[key].update(value, shield=True)
